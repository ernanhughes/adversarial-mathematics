"""Kernel-visible extraction for P9 cross-kernel correspondence.

The extractor never parses a handwritten copy of a theorem. It runs the pinned
Lean and Rocq tools against the declared source files and reads the actual
``#check`` / ``Check`` and ``#print axioms`` / ``Print Assumptions`` output.
"""

from __future__ import annotations

import hashlib
import platform
import re
import shutil
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path

from math_engine.canonical import sha256_file
from math_engine.cross_kernel import (
    P9DeclarationRecord,
    P9DeclarationSpec,
    P9Error,
    P9KernelCommand,
    P9ParseStatus,
    P9Plan,
    P9SourceManifest,
    P9SourceRecord,
    P9System,
)
from math_engine.statement_ast import (
    StatementParseError,
    canonical_dict,
    parse_kernel_signature,
)

_ANSI_RE = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")


@dataclass(frozen=True)
class ExtractionResult:
    declarations: tuple[P9DeclarationRecord, ...]
    manifest: P9SourceManifest
    lean_audit_stdout: str
    rocq_audit_stdout: str


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _clean(text: str) -> str:
    return _ANSI_RE.sub("", text.replace("\r\n", "\n").replace("\r", "\n"))


def _display(argv: list[str], repo_root: Path, work_dir: Path) -> str:
    parts = []
    for index, item in enumerate(argv):
        if index == 0:
            parts.append(Path(item).name)
            continue
        text = str(item)
        text = text.replace(str(repo_root.resolve()), "<repo>")
        text = text.replace(str(work_dir.resolve()), "<work>")
        parts.append(text.replace("\\", "/"))
    return " ".join(parts)


def _run(
    *,
    command_id: str,
    system: P9System,
    argv: list[str],
    cwd: Path,
    log_dir: Path,
    repo_root: Path,
    work_dir: Path,
    timeout_seconds: int,
) -> tuple[P9KernelCommand, str, str]:
    log_dir.mkdir(parents=True, exist_ok=True)
    started = time.perf_counter()
    try:
        completed = subprocess.run(
            argv,
            cwd=str(cwd),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout_seconds,
            check=False,
        )
        stdout = _clean(completed.stdout)
        stderr = _clean(completed.stderr)
        return_code = completed.returncode
    except FileNotFoundError as exc:
        raise P9Error(f"{system} executable not found: {argv[0]}") from exc
    except subprocess.TimeoutExpired as exc:
        stdout = _clean(exc.stdout or "") if isinstance(exc.stdout, str) else ""
        stderr = f"timeout after {timeout_seconds}s"
        return_code = 124
    duration = time.perf_counter() - started
    (log_dir / f"{command_id}.stdout.log").write_text(stdout, encoding="utf-8")
    (log_dir / f"{command_id}.stderr.log").write_text(stderr, encoding="utf-8")
    command = P9KernelCommand(
        command_id=command_id,
        system=system,
        executable=Path(argv[0]).name,
        command_display=_display(argv, repo_root, work_dir),
        return_code=return_code,
        status="succeeded" if return_code == 0 else "failed",
        stdout_sha256=_sha256_text(stdout),
        stderr_sha256=_sha256_text(stderr),
        duration_seconds=round(duration, 6),
    )
    return command, stdout, stderr


def _version(argv: list[str], timeout_seconds: int = 60) -> str:
    try:
        completed = subprocess.run(
            argv,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout_seconds,
            check=False,
        )
    except OSError as exc:
        raise P9Error(f"cannot execute {argv[0]}: {exc}") from exc
    text = _clean(completed.stdout + completed.stderr).strip()
    if completed.returncode != 0:
        raise P9Error(f"version command failed for {argv[0]}: {text}")
    return text.splitlines()[0] if text else ""


def _require_pin(label: str, observed: str, expected: str) -> None:
    if expected not in observed:
        raise P9Error(
            f"{label} version mismatch: expected {expected!r}, observed {observed!r}"
        )


def _lean_block(text: str, name: str, next_name: str | None) -> str:
    lines = text.splitlines()
    start = None
    for index, line in enumerate(lines):
        stripped = line.strip()
        if stripped.startswith(f"{name} :") or stripped.startswith(f"@{name} :"):
            start = index
            break
    if start is None:
        raise P9Error(f"Lean kernel type for {name!r} was not printed")
    end = len(lines)
    if next_name is not None:
        for index in range(start + 1, len(lines)):
            stripped = lines[index].strip()
            if stripped.startswith(f"{next_name} :") or stripped.startswith(
                f"@{next_name} :"
            ):
                end = index
                break
    block: list[str] = []
    for line in lines[start:end]:
        if line.lstrip().startswith("'"):
            break
        block.append(line.rstrip())
    while block and not block[-1].strip():
        block.pop()
    if not block:
        raise P9Error(f"Lean kernel block for {name!r} is empty")
    return "\n".join(block)


def _lean_axioms(text: str, name: str) -> tuple[str, ...]:
    pattern = re.compile(
        re.escape(f"'{name}'") + r" depends on axioms: \[(.*?)\]", re.DOTALL
    )
    match = pattern.search(text)
    if match is not None:
        return tuple(
            sorted(item.strip() for item in match.group(1).split(",") if item.strip())
        )
    if f"'{name}' does not depend on any axioms" in text:
        return ()
    raise P9Error(f"Lean axiom output for {name!r} was not found")


def _rocq_block(text: str, name: str, next_name: str | None) -> tuple[str, tuple[str, ...]]:
    lines = text.splitlines()
    start = next(
        (index for index, line in enumerate(lines) if line.strip() == name),
        None,
    )
    if start is None:
        raise P9Error(f"Rocq kernel type for {name!r} was not printed")
    end = len(lines)
    if next_name is not None:
        for index in range(start + 1, len(lines)):
            if lines[index].strip() == next_name:
                end = index
                break
    slice_lines = [line.rstrip() for line in lines[start:end]]
    axiom_index = next(
        (index for index, line in enumerate(slice_lines) if line.strip() == "Axioms:"),
        None,
    )
    if axiom_index is None:
        if any("Closed under the global context" in line for line in slice_lines):
            signature_lines = slice_lines
            axioms: tuple[str, ...] = ()
        else:
            raise P9Error(f"Rocq assumption block for {name!r} was not printed")
    else:
        signature_lines = slice_lines[:axiom_index]
        axiom_names: list[str] = []
        for line in slice_lines[axiom_index + 1 :]:
            stripped = line.strip()
            if not stripped:
                continue
            match = re.match(r"^([A-Za-z_][A-Za-z0-9_'.]*)\s*:", stripped)
            if match is not None:
                axiom_names.append(match.group(1))
        axioms = tuple(sorted(set(axiom_names)))
    while signature_lines and not signature_lines[-1].strip():
        signature_lines.pop()
    if not signature_lines:
        raise P9Error(f"Rocq kernel block for {name!r} is empty")
    return "\n".join(signature_lines), axioms


def _parse_statement(signature: str) -> tuple[dict[str, object] | None, str | None]:
    try:
        parsed = parse_kernel_signature(signature)
    except StatementParseError as exc:
        return None, f"{type(exc).__name__}: {exc}"
    except (ValueError, IndexError) as exc:
        return None, f"{type(exc).__name__}: {exc}"
    return canonical_dict(parsed.theorem), None


def _declaration_order(declarations: tuple[P9DeclarationSpec, ...], system: P9System):
    return tuple(item for item in declarations if item.system is system)


def _source_record(source, repo_root: Path, system_dir: Path) -> P9SourceRecord:
    path = repo_root / source.path
    if not path.is_file():
        raise P9Error(f"declared source is missing: {source.path}")
    observed = sha256_file(path, normalize_lf=True)
    if observed != source.sha256:
        raise P9Error(
            f"source hash mismatch for {source.path}: {observed} != {source.sha256}"
        )
    target = system_dir / path.name
    system_dir.mkdir(parents=True, exist_ok=True)
    shutil.copy2(path, target)
    return P9SourceRecord(
        source_id=source.source_id,
        system=source.system,
        path=source.path,
        sha256=observed,
        role=source.role,
        module=source.module,
        size_bytes=path.stat().st_size,
    )


def run_extraction(
    *,
    repo_root: Path,
    plan: P9Plan,
    work_dir: Path,
    lean_executable: Path,
    lake_executable: Path,
    rocq_executable: Path,
    timeout_seconds: int = 1800,
) -> ExtractionResult:
    repo_root = repo_root.resolve()
    work_dir = work_dir.resolve()
    work_dir.mkdir(parents=True, exist_ok=True)
    log_dir = work_dir / "logs"
    lean_source_dir = work_dir / "sources" / "lean4"
    rocq_source_dir = work_dir / "sources" / "rocq"
    rocq_work = work_dir / "rocq"
    rocq_work.mkdir(parents=True, exist_ok=True)

    commands: list[P9KernelCommand] = []
    source_records: list[P9SourceRecord] = []
    for source in plan.sources:
        target_dir = lean_source_dir if source.system is P9System.LEAN4 else rocq_source_dir
        source_records.append(_source_record(source, repo_root, target_dir))
        if source.system is P9System.ROCQ:
            shutil.copy2(repo_root / source.path, rocq_work / Path(source.path).name)

    lean_version = _version([str(lean_executable), "--version"])
    lake_version = _version([str(lake_executable), "--version"])
    rocq_version = _version([str(rocq_executable), "--version"])
    _require_pin("Lean", lean_version, plan.toolchain.lean_version)
    _require_pin("Lake", lake_version, plan.toolchain.lake_version)
    _require_pin("Rocq", rocq_version, plan.toolchain.rocq_version)
    _require_pin("Python", platform.python_version(), plan.toolchain.python_version)

    lean_cwd = repo_root / "formal" / "lean"
    lean_build, build_stdout, build_stderr = _run(
        command_id="lean-build",
        system=P9System.LEAN4,
        argv=[str(lake_executable), "build"],
        cwd=lean_cwd,
        log_dir=log_dir,
        repo_root=repo_root,
        work_dir=work_dir,
        timeout_seconds=timeout_seconds,
    )
    commands.append(lean_build)
    if lean_build.return_code != 0:
        raise P9Error(
            "Lean build failed: "
            + (build_stderr.strip() or build_stdout.strip())[-4000:]
        )

    for module in plan.build_lean_modules:
        source = lean_cwd / f"{module}.lean"
        if not source.is_file():
            raise P9Error(f"Lean build module source is missing: {module}")
        olean = lean_cwd / ".lake" / "build" / "lib" / "lean" / f"{module}.olean"
        command, stdout, stderr = _run(
            command_id=f"lean-olean-{module.lower()}",
            system=P9System.LEAN4,
            argv=[
                str(lake_executable),
                "env",
                "lean",
                "-o",
                str(olean),
                str(source),
            ],
            cwd=lean_cwd,
            log_dir=log_dir,
            repo_root=repo_root,
            work_dir=work_dir,
            timeout_seconds=timeout_seconds,
        )
        commands.append(command)
        if command.return_code != 0:
            raise P9Error(
                f"Lean module {module} failed: "
                + (stderr.strip() or stdout.strip())[-4000:]
            )

    lean_audit = repo_root / plan.source(
        next(
            item.audit_source_id
            for item in plan.declarations
            if item.system is P9System.LEAN4
        )
    ).path
    lean_audit_command, lean_stdout, lean_stderr = _run(
        command_id="lean-audit",
        system=P9System.LEAN4,
        argv=[str(lake_executable), "env", "lean", str(lean_audit)],
        cwd=lean_cwd,
        log_dir=log_dir,
        repo_root=repo_root,
        work_dir=work_dir,
        timeout_seconds=timeout_seconds,
    )
    commands.append(lean_audit_command)
    if lean_audit_command.return_code != 0:
        raise P9Error(
            "Lean audit failed: " + (lean_stderr.strip() or lean_stdout.strip())[-4000:]
        )

    rocq_compile = rocq_executable
    rocq_prefix = (
        [str(rocq_compile)]
        if rocq_compile.name.lower() in {"coqc", "coqc.exe"}
        else [str(rocq_compile), "compile"]
    )
    for module in plan.build_rocq_modules:
        source = rocq_work / f"{module}.v"
        if not source.is_file():
            raise P9Error(f"Rocq build module source is missing: {module}")
        command, stdout, stderr = _run(
            command_id=f"rocq-compile-{module.lower()}",
            system=P9System.ROCQ,
            argv=[
                *rocq_prefix,
                "-Q",
                str(rocq_work),
                "",
                str(source),
            ],
            cwd=rocq_work,
            log_dir=log_dir,
            repo_root=repo_root,
            work_dir=work_dir,
            timeout_seconds=timeout_seconds,
        )
        commands.append(command)
        if command.return_code != 0:
            raise P9Error(
                f"Rocq module {module} failed: "
                + (stderr.strip() or stdout.strip())[-4000:]
            )

    rocq_audit = repo_root / plan.source(
        next(
            item.audit_source_id
            for item in plan.declarations
            if item.system is P9System.ROCQ
        )
    ).path
    rocq_audit_target = rocq_work / rocq_audit.name
    shutil.copy2(rocq_audit, rocq_audit_target)
    rocq_audit_command, rocq_stdout, rocq_stderr = _run(
        command_id="rocq-audit",
        system=P9System.ROCQ,
        argv=[
            *rocq_prefix,
            "-Q",
            str(rocq_work),
            "",
            str(rocq_audit_target),
        ],
        cwd=rocq_work,
        log_dir=log_dir,
        repo_root=repo_root,
        work_dir=work_dir,
        timeout_seconds=timeout_seconds,
    )
    commands.append(rocq_audit_command)
    if rocq_audit_command.return_code != 0:
        raise P9Error(
            "Rocq audit failed: "
            + (rocq_stderr.strip() or rocq_stdout.strip())[-4000:]
        )

    records = parse_declarations(
        plan=plan,
        lean_stdout=lean_stdout,
        rocq_stdout=rocq_stdout,
        lean_version=plan.toolchain.lean_version,
        rocq_version=plan.toolchain.rocq_version,
        lean_command_id=lean_audit_command.command_id,
        rocq_command_id=rocq_audit_command.command_id,
    )

    manifest = P9SourceManifest(
        manifest_id="",
        plan_id=plan.plan_id,
        files=tuple(sorted(source_records, key=lambda item: item.source_id)),
        toolchain=plan.toolchain,
        kernel_commands=tuple(commands),
        limitations=(
            "Kernel commands are recorded with machine-local durations and paths "
            "excluded from semantic identities.",
            "The local Lean run may consume the pinned Mathlib build cache; a hosted "
            "clean build remains a separate qualification requirement.",
        ),
    )
    return ExtractionResult(
        declarations=tuple(sorted(records, key=lambda item: item.declaration_id)),
        manifest=manifest,
        lean_audit_stdout=lean_stdout,
        rocq_audit_stdout=rocq_stdout,
    )


def parse_declarations(
    *,
    plan: P9Plan,
    lean_stdout: str,
    rocq_stdout: str,
    lean_version: str,
    rocq_version: str,
    lean_command_id: str,
    rocq_command_id: str,
) -> tuple[P9DeclarationRecord, ...]:
    """Parse recorded kernel auditor output into declaration records."""

    lean_declarations = _declaration_order(plan.declarations, P9System.LEAN4)
    rocq_declarations = _declaration_order(plan.declarations, P9System.ROCQ)
    records: list[P9DeclarationRecord] = []
    for index, declaration in enumerate(lean_declarations):
        next_name = (
            lean_declarations[index + 1].name
            if index + 1 < len(lean_declarations)
            else None
        )
        signature = _lean_block(lean_stdout, declaration.name, next_name)
        axioms = _lean_axioms(lean_stdout, declaration.name)
        records.append(
            _record(
                plan=plan,
                declaration=declaration,
                signature=signature,
                axioms=axioms,
                tool_version=lean_version,
                command_id=lean_command_id,
                repo_root=None,
            )
        )
    for index, declaration in enumerate(rocq_declarations):
        next_name = (
            rocq_declarations[index + 1].name
            if index + 1 < len(rocq_declarations)
            else None
        )
        signature, axioms = _rocq_block(rocq_stdout, declaration.name, next_name)
        records.append(
            _record(
                plan=plan,
                declaration=declaration,
                signature=signature,
                axioms=axioms,
                tool_version=rocq_version,
                command_id=rocq_command_id,
                repo_root=None,
            )
        )
    return tuple(sorted(records, key=lambda item: item.declaration_id))


def _record(
    *,
    plan: P9Plan,
    declaration: P9DeclarationSpec,
    signature: str,
    axioms: tuple[str, ...],
    tool_version: str,
    command_id: str,
    repo_root: Path | None,
) -> P9DeclarationRecord:
    source = plan.source(declaration.source_id)
    statement_ir, parse_error = _parse_statement(signature)
    parse_status = P9ParseStatus.PARSED if statement_ir is not None else P9ParseStatus.UNSUPPORTED
    if axioms != declaration.expected_axioms:
        raise P9Error(
            f"declaration {declaration.declaration_id} axiom inventory changed: "
            f"{list(axioms)!r} != {list(declaration.expected_axioms)!r}"
        )
    limitations: list[str] = []
    if parse_status is P9ParseStatus.UNSUPPORTED:
        limitations.append(
            "The restricted P9 statement IR does not support this declaration; "
            "no structural correspondence claim is made."
        )
    limitations.append(
        "Kernel acceptance is specific to the pinned toolchain and imported environment."
    )
    return P9DeclarationRecord(
        record_id="",
        declaration_id=declaration.declaration_id,
        system=declaration.system,
        name=declaration.name,
        short_name=declaration.short_name,
        source_id=source.source_id,
        source_path=source.path,
        source_sha256=source.sha256,
        module=declaration.module,
        kernel_signature=signature,
        kernel_accepted=True,
        kernel_return_code=0,
        axioms=axioms,
        expected_axioms=declaration.expected_axioms,
        axiom_status="verified",
        statement_ir=statement_ir,
        parse_status=parse_status,
        parse_error=parse_error,
        tool_version=tool_version,
        command_id=command_id,
        limitations=tuple(limitations),
    )


__all__ = ["ExtractionResult", "parse_declarations", "run_extraction"]
