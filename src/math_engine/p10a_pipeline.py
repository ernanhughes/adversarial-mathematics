"""Build, archive, and independently verify a P10-A certificate bundle."""

from __future__ import annotations

import contextlib
import hashlib
import json
import platform
import re
import shutil
import subprocess
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

from math_engine.canonical import derived_id, safe_relative_path, sha256_file, sha256_text
from math_engine.notebook_execution import NotebookExecutionRecord, execute_notebook
from math_engine.notebook_plans import NotebookExecutionPolicy
from math_engine.p10a import (
    P10ABundleOwner,
    P10ACertificate,
    P10ACommand,
    P10AControl,
    P10ACorpus,
    P10AError,
    P10AExecutionRecord,
    P10AInterpretation,
    P10AObservedToolchain,
    P10APlan,
    P10AQualificationIndex,
    P10ASharedSpec,
    P10ASourceManifest,
    P10ASourceRecord,
    P10AValidationVector,
    load_model,
)
from math_engine.p10a_certificate import (
    build_certificate,
    build_interpretation,
    build_vector,
    evaluate_baselines,
    evaluate_controls,
    generated_source_mismatches,
    parse_lean_audit,
    parse_rocq_audit,
    spec_binding_matches,
)
from math_engine.p10a_notebook import (
    DATA_FILE,
    P10ANotebookProjection,
    RenderedP10ANotebook,
    render_p10a_notebook,
)

OWNER_FILE = "p10a-bundle-owner.json"
INDEX_FILE = "qualification-index.json"
REPORT_FILE = "qualification-report.md"

EXPECTED_KERNEL_COMMANDS = frozenset(
    {
        "lean-build",
        "lean-olean-p10acanonical",
        "lean-olean-p10sharedringcertificate",
        "lean-olean-p10mutations",
        "lean-audit",
        "lean-mutation-audit",
        "lean-kernel-rejected",
        "rocq-algebraic-interface",
        "rocq-canonical",
        "rocq-certificate",
        "rocq-mutations",
        "rocq-audit",
        "rocq-mutation-audit",
        "rocq-kernel-rejected",
    }
)
REJECTED_KERNEL_COMMANDS = frozenset(
    {"lean-kernel-rejected", "rocq-kernel-rejected"}
)


def _kernel_return_codes(manifest: P10ASourceManifest) -> dict[str, int]:
    commands = {item.command_id: item for item in manifest.commands}
    if set(commands) != EXPECTED_KERNEL_COMMANDS:
        raise P10AError("kernel command inventory does not match the frozen set")
    for command_id, command in commands.items():
        if command_id in REJECTED_KERNEL_COMMANDS:
            if command.return_code == 0 or command.status != "failed":
                raise P10AError(
                    f"rejection fixture {command_id} was not recorded as rejected"
                )
        elif command.return_code != 0 or command.status != "succeeded":
            raise P10AError(f"kernel command {command_id} did not succeed")
    return {
        command_id: command.return_code for command_id, command in commands.items()
    }


@dataclass(frozen=True)
class P10ABuildResult:
    plan: P10APlan
    spec: P10ASharedSpec
    corpus: P10ACorpus
    manifest: P10ASourceManifest
    execution: P10AExecutionRecord
    lean: P10AInterpretation
    rocq: P10AInterpretation
    controls: tuple[P10AControl, ...]
    certificate: P10ACertificate
    vector: P10AValidationVector
    baselines: dict[str, object]
    projection: P10ANotebookProjection
    rendered: RenderedP10ANotebook
    notebook_execution: object
    index: P10AQualificationIndex


def _json_bytes(value) -> bytes:
    payload = value.model_dump(mode="json") if hasattr(value, "model_dump") else value
    return (json.dumps(payload, sort_keys=True, indent=2, ensure_ascii=False) + "\n").encode(
        "utf-8"
    )


def _write_json(path: Path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(_json_bytes(value))


def _load(repo_root: Path, path: Path, model, label: str):
    target = path if path.is_absolute() else repo_root / path
    try:
        return load_model(target, model, label)
    except ValueError as exc:
        raise P10AError(str(exc)) from exc


def _resolve(repo_root: Path, value: Path) -> Path:
    return value if value.is_absolute() else repo_root / value


def _display(argv: list[str], repo_root: Path, work_dir: Path) -> str:
    parts = []
    for index, item in enumerate(argv):
        if index == 0:
            parts.append(Path(item).name)
            continue
        text = str(item).replace(str(repo_root.resolve()), "<repo>")
        text = text.replace(str(work_dir.resolve()), "<work>")
        parts.append(text.replace("\\", "/"))
    return " ".join(parts)


def _run(
    *,
    command_id: str,
    system: str,
    argv: list[str],
    cwd: Path,
    log_dir: Path,
    repo_root: Path,
    work_dir: Path,
    timeout: int,
    allow_failure: bool = False,
) -> tuple[P10ACommand, str, str]:
    log_dir.mkdir(parents=True, exist_ok=True)
    started = time.perf_counter()
    completed = subprocess.run(
        argv,
        cwd=str(cwd),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        check=False,
    )
    stdout = completed.stdout.replace("\r\n", "\n").replace("\r", "\n")
    stderr = completed.stderr.replace("\r\n", "\n").replace("\r", "\n")
    stdout = stdout.replace(str(work_dir.resolve()), "<work>").replace(
        str(repo_root.resolve()), "<repo>"
    )
    stderr = stderr.replace(str(work_dir.resolve()), "<work>").replace(
        str(repo_root.resolve()), "<repo>"
    )
    duration = time.perf_counter() - started
    (log_dir / f"{command_id}.stdout.log").write_text(stdout, encoding="utf-8")
    (log_dir / f"{command_id}.stderr.log").write_text(stderr, encoding="utf-8")
    command = P10ACommand(
        command_id=command_id,
        system=system,
        executable=Path(argv[0]).name,
        command_display=_display(argv, repo_root, work_dir),
        return_code=completed.returncode,
        status="succeeded" if completed.returncode == 0 else "failed",
        stdout_sha256=sha256_text(stdout),
        stderr_sha256=sha256_text(stderr),
        duration_seconds=round(duration, 6),
    )
    if completed.returncode != 0 and not allow_failure:
        raise P10AError(
            f"{command_id} failed: " + (stderr.strip() or stdout.strip())[-4000:]
        )
    return command, stdout, stderr


def _source(plan: P10APlan, role: str, system: str | None = None):
    for item in plan.sources:
        if item.role == role and (system is None or item.system == system):
            return item
    raise P10AError(f"plan has no {role} source for {system or 'shared'}")


def validate_plan(
    repo_root: Path, plan_path: Path
) -> tuple[P10APlan, P10ASharedSpec, P10ACorpus]:
    repo_root = repo_root.resolve()
    plan = _load(repo_root, plan_path, P10APlan, "P10-A plan")
    spec = _load(repo_root, Path(plan.spec_path), P10ASharedSpec, "P10-A spec")
    corpus = _load(repo_root, Path(plan.corpus_path), P10ACorpus, "P10-A corpus")
    if sha256_file(repo_root / plan.spec_path, normalize_lf=True) != plan.spec_sha256:
        raise P10AError("P10-A spec hash does not match the plan")
    if sha256_file(repo_root / plan.corpus_path, normalize_lf=True) != plan.corpus_sha256:
        raise P10AError("P10-A corpus hash does not match the plan")
    if corpus.spec_id != spec.spec_id:
        raise P10AError("corpus spec ID does not match the shared spec")
    for source in plan.sources:
        path = repo_root / source.path
        if not path.is_file():
            raise P10AError(f"source is missing: {source.path}")
        if sha256_file(path, normalize_lf=True) != source.sha256:
            raise P10AError(f"source hash changed: {source.path}")
    if len({Path(item.path).name for item in plan.sources}) != len(plan.sources):
        raise P10AError("source snapshots require unique basenames")
    for artifact in plan.protected_artifacts:
        path = repo_root / artifact.path
        if not path.is_file():
            raise P10AError(f"protected artifact is missing: {artifact.path}")
        if sha256_file(path, normalize_lf=True) != artifact.sha256:
            raise P10AError(f"protected artifact changed: {artifact.path}")
    p9_claim_path = repo_root / "experiments/cross-kernel/p9/claim.json"
    if not p9_claim_path.is_file():
        raise P10AError("P9 claim is missing")
    p9_claim = json.loads(p9_claim_path.read_text(encoding="utf-8"))
    if p9_claim.get("claim_id") != spec.claim_id:
        raise P10AError("shared spec is not bound to the intended P9 claim")
    if p9_claim.get("version") != spec.claim_version:
        raise P10AError("shared spec version is not bound to the intended P9 claim")
    return plan, spec, corpus


def _spec_binding_ok(repo_root: Path, plan: P10APlan, spec: P10ASharedSpec) -> bool:
    manifest_source = _source(plan, "build_config", "shared")
    manifest_path = repo_root / manifest_source.path
    if not manifest_path.is_file():
        return False
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if not spec_binding_matches(
        spec,
        manifest.get("spec_id", ""),
        manifest.get("spec_content_hash", ""),
    ):
        return False
    generator = next(
        (item for item in plan.sources if item.role == "generator"), None
    )
    if generator is None or manifest.get("generator_sha256") != generator.sha256:
        return False
    reconstruction = {
        item.path: item.sha256
        for item in plan.sources
        if item.role == "reconstruction"
    }
    if manifest.get("reconstruction_sha256") != reconstruction:
        return False
    generated_sources: dict[str, bytes] = {}
    for item in manifest.get("files", []):
        path = repo_root / item["path"]
        if not path.is_file():
            return False
        generated_sources[item["path"]] = path.read_bytes()
    return not generated_source_mismatches(manifest, generated_sources)


def _version_output(argv: list[str], cwd: Path) -> str:
    completed = subprocess.run(
        argv,
        cwd=str(cwd),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=120,
        check=False,
    )
    if completed.returncode != 0:
        raise P10AError(
            f"version probe failed for {Path(argv[0]).name}: "
            f"{(completed.stderr or completed.stdout).strip()[-500:]}"
        )
    return (completed.stdout or "") + (completed.stderr or "")


def _first(pattern: str, text: str, label: str) -> str:
    match = re.search(pattern, text)
    if match is None:
        raise P10AError(f"cannot parse {label} version output")
    return match.group(1)


def probe_toolchain(
    *,
    repo_root: Path,
    plan: P10APlan,
    lean: Path,
    lake: Path,
    rocq: Path,
) -> P10AObservedToolchain:
    """Probe and enforce the frozen toolchain before any proof execution."""

    lean_text = _version_output([str(lean), "--version"], repo_root)
    lake_text = _version_output([str(lake), "--version"], repo_root)
    rocq_text = _version_output([str(rocq), "--version"], repo_root)
    observed = P10AObservedToolchain(
        lean_version=_first(r"Lean \(version ([^,\s]+)", lean_text, "Lean"),
        lake_version=_first(r"Lake version ([^\s]+)", lake_text, "Lake"),
        mathlib_version=_mathlib_pin(repo_root, "inputRev"),
        mathlib_rev=_mathlib_pin(repo_root, "rev"),
        rocq_version=_first(r"version ([0-9][^\s]*)", rocq_text, "Rocq"),
        python_version=platform.python_version(),
    )
    pins = plan.toolchain
    checks = [
        ("Lean", observed.lean_version, pins.lean_version),
        ("Lake", observed.lake_version, pins.lake_version),
        ("Mathlib", observed.mathlib_version, pins.mathlib_version),
        ("Mathlib rev", observed.mathlib_rev, pins.mathlib_rev),
        ("Rocq", observed.rocq_version, pins.rocq_version),
    ]
    mismatches = [
        f"{name}: observed {actual!r} != pinned {expected!r}"
        for name, actual, expected in checks
        if actual != expected
    ]
    if not observed.python_version.startswith(pins.python_version):
        mismatches.append(
            f"Python: observed {observed.python_version!r} "
            f"does not start with pinned {pins.python_version!r}"
        )
    if mismatches:
        raise P10AError("toolchain identity mismatch: " + "; ".join(mismatches))
    return observed


def _mathlib_pin(repo_root: Path, field: str) -> str:
    manifest_path = repo_root / "formal/lean/lake-manifest.json"
    try:
        payload = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise P10AError(f"cannot read the Mathlib manifest: {exc}") from exc
    for package in payload.get("packages", []):
        if package.get("name") == "mathlib":
            value = package.get(field)
            if not isinstance(value, str) or not value.strip():
                raise P10AError(f"Mathlib manifest lacks {field}")
            return value
    raise P10AError("Mathlib is absent from lake-manifest.json")


def run_kernels(
    *,
    repo_root: Path,
    plan: P10APlan,
    spec: P10ASharedSpec,
    work_dir: Path,
    lean: Path,
    lake: Path,
    rocq: Path,
    timeout: int,
) -> tuple[
    P10ASourceManifest,
    P10AExecutionRecord,
    P10AInterpretation,
    P10AInterpretation,
    tuple[P10AControl, ...],
    dict[str, object],
]:
    repo_root = repo_root.resolve()
    work_dir = work_dir.resolve()
    log_dir = work_dir / "logs"
    files: list[P10ASourceRecord] = []
    for source in plan.sources:
        path = repo_root / source.path
        files.append(
            P10ASourceRecord(
                source_id=source.source_id,
                system=source.system,
                path=source.path,
                sha256=source.sha256,
                role=source.role,
                module=source.module,
                size_bytes=len(path.read_bytes().replace(b"\r\n", b"\n")),
            )
        )
    observed_toolchain = probe_toolchain(
        repo_root=repo_root,
        plan=plan,
        lean=lean,
        lake=lake,
        rocq=rocq,
    )
    commands: list[P10ACommand] = []
    lean_cwd = repo_root / "formal/lean"
    rocq_work = work_dir / "rocq"
    rocq_work.mkdir(parents=True, exist_ok=True)
    for source in plan.sources:
        if source.system == "rocq" and source.path.endswith(".v"):
            shutil.copy2(repo_root / source.path, rocq_work / Path(source.path).name)

    build, _build_out, _build_err = _run(
        command_id="lean-build",
        system="lean4",
        argv=[str(lake), "build"],
        cwd=lean_cwd,
        log_dir=log_dir,
        repo_root=repo_root,
        work_dir=work_dir,
        timeout=timeout,
    )
    commands.append(build)
    for module in ("P10ACanonical", "P10SharedRingCertificate", "P10Mutations"):
        olean = lean_cwd / ".lake" / "build" / "lib" / "lean" / f"{module}.olean"
        command, stdout, _stderr = _run(
            command_id=f"lean-olean-{module.lower()}",
            system="lean4",
            argv=[str(lake), "env", "lean", "-o", str(olean), f"{module}.lean"],
            cwd=lean_cwd,
            log_dir=log_dir,
            repo_root=repo_root,
            work_dir=work_dir,
            timeout=timeout,
        )
        commands.append(command)
    audit_source = repo_root / _source(plan, "audit", "lean4").path
    lean_audit, lean_stdout, _lean_stderr = _run(
        command_id="lean-audit",
        system="lean4",
        argv=[str(lake), "env", "lean", str(audit_source)],
        cwd=lean_cwd,
        log_dir=log_dir,
        repo_root=repo_root,
        work_dir=work_dir,
        timeout=timeout,
    )
    commands.append(lean_audit)
    mutation_audit_source = repo_root / next(
        item.path for item in plan.sources if item.source_id == "p10a-mutation-audit-lean"
    )
    lean_mutation, lean_mutation_stdout, _ = _run(
        command_id="lean-mutation-audit",
        system="lean4",
        argv=[str(lake), "env", "lean", str(mutation_audit_source)],
        cwd=lean_cwd,
        log_dir=log_dir,
        repo_root=repo_root,
        work_dir=work_dir,
        timeout=timeout,
    )
    commands.append(lean_mutation)
    lean_rejected, _, _ = _run(
        command_id="lean-kernel-rejected",
        system="lean4",
        argv=[str(lake), "env", "lean", "P10KernelRejected.lean"],
        cwd=lean_cwd,
        log_dir=log_dir,
        repo_root=repo_root,
        work_dir=work_dir,
        timeout=timeout,
        allow_failure=True,
    )
    commands.append(lean_rejected)

    rocq_prefix = [str(rocq)] if rocq.name.lower().startswith("coqc") else [str(rocq), "compile"]
    rocq_commands = [
        ("rocq-algebraic-interface", "AlgebraicInterface.v"),
        ("rocq-canonical", "P10ACanonical.v"),
        ("rocq-certificate", "P10SharedRingCertificate.v"),
        ("rocq-mutations", "P10Mutations.v"),
        ("rocq-audit", "P10AAudit.v"),
        ("rocq-mutation-audit", "P10AMutationAudit.v"),
        ("rocq-kernel-rejected", "P10KernelRejected.v"),
    ]
    rocq_outputs: dict[str, str] = {}
    for command_id, filename in rocq_commands:
        command, stdout, _stderr = _run(
            command_id=command_id,
            system="rocq",
            argv=[*rocq_prefix, "-Q", str(rocq_work), "", str(rocq_work / filename)],
            cwd=rocq_work,
            log_dir=log_dir,
            repo_root=repo_root,
            work_dir=work_dir,
            timeout=timeout,
            allow_failure=command_id == "rocq-kernel-rejected",
        )
        commands.append(command)
        rocq_outputs[command_id] = stdout

    lean_blocks = parse_lean_audit(lean_stdout)
    rocq_blocks = parse_rocq_audit(rocq_outputs["rocq-audit"])
    lean = build_interpretation(
        system="lean4",
        spec=spec,
        blocks=lean_blocks,
        audit_text=lean_stdout,
        source_paths=(
            _source(plan, "certificate", "lean4").path,
            _source(plan, "generated", "lean4").path,
        ),
        source_hashes=(
            _source(plan, "certificate", "lean4").sha256,
            _source(plan, "generated", "lean4").sha256,
        ),
        kernel_return_code=lean_audit.return_code,
    )
    rocq_i = build_interpretation(
        system="rocq",
        spec=spec,
        blocks=rocq_blocks,
        audit_text=rocq_outputs["rocq-audit"],
        source_paths=(
            _source(plan, "certificate", "rocq").path,
            _source(plan, "generated", "rocq").path,
        ),
        source_hashes=(
            _source(plan, "certificate", "rocq").sha256,
            _source(plan, "generated", "rocq").sha256,
        ),
        kernel_return_code=next(
            item.return_code for item in commands if item.command_id == "rocq-audit"
        ),
    )
    generated_manifest = json.loads(
        (repo_root / _source(plan, "build_config", "shared").path).read_text(encoding="utf-8")
    )
    generated_sources = {
        item["path"]: (repo_root / item["path"]).read_bytes()
        for item in generated_manifest.get("files", [])
    }
    controls = evaluate_controls(
        spec=spec,
        corpus=_load(repo_root, Path(plan.corpus_path), P10ACorpus, "P10-A corpus"),
        lean_mutation_blocks=parse_lean_audit(lean_mutation_stdout),
        rocq_mutation_blocks=parse_rocq_audit(rocq_outputs["rocq-mutation-audit"]),
        lean_mutation_return_code=lean_mutation.return_code,
        rocq_mutation_return_code=next(
            item.return_code for item in commands if item.command_id == "rocq-mutation-audit"
        ),
        lean_mutation_audit_text=lean_mutation_stdout,
        rocq_mutation_audit_text=rocq_outputs["rocq-mutation-audit"],
        lean_rejected_return_code=lean_rejected.return_code,
        rocq_rejected_return_code=next(
            item.return_code for item in commands if item.command_id == "rocq-kernel-rejected"
        ),
        generated_manifest=generated_manifest,
        generated_sources=generated_sources,
        intended_spec_id=spec.spec_id,
        intended_spec_content_hash=spec.content_hash,
    )
    manifest = P10ASourceManifest(
        manifest_id="",
        plan_id=plan.plan_id,
        files=tuple(sorted(files, key=lambda item: item.source_id)),
        commands=tuple(commands),
        toolchain=plan.toolchain,
        observed_toolchain=observed_toolchain,
        generator_sha256=next(
            item.sha256 for item in plan.sources if item.role == "generator"
        ),
        reconstruction_sha256={
            item.path: item.sha256
            for item in plan.sources
            if item.role == "reconstruction"
        },
        limitations=(
            "Command durations and paths are excluded from the semantic manifest identity.",
            "Hosted qualification is paused; this is a local execution record.",
        ),
    )
    counts = {"lean4": 0, "rocq": 0}
    for item in commands:
        counts[item.system] += 1
    execution = P10AExecutionRecord(
        execution_id="",
        manifest_id=manifest.manifest_id,
        lean_audit_stdout_sha256=lean_audit.stdout_sha256,
        rocq_audit_stdout_sha256=next(
            item.stdout_sha256 for item in commands if item.command_id == "rocq-audit"
        ),
        lean_mutation_stdout_sha256=lean_mutation.stdout_sha256,
        rocq_mutation_stdout_sha256=next(
            item.stdout_sha256 for item in commands if item.command_id == "rocq-mutation-audit"
        ),
        kernel_execution_counts=counts,
        command_return_codes={
            item.command_id: item.return_code for item in commands
        },
        limitations=("Local kernel execution only; not hosted evidence.",),
    )
    baselines = evaluate_baselines(
        spec=spec,
        corpus=_load(repo_root, Path(plan.corpus_path), P10ACorpus, "P10-A corpus"),
        controls=controls,
        lean_positive_signature=lean.canonical_holds_signature,
        rocq_positive_signature=rocq_i.canonical_holds_signature,
        lean_mutation_blocks=parse_lean_audit(lean_mutation_stdout),
        rocq_mutation_blocks=parse_rocq_audit(rocq_outputs["rocq-mutation-audit"]),
    )
    return manifest, execution, lean, rocq_i, controls, baselines


def _build_projection(
    *,
    plan: P10APlan,
    spec: P10ASharedSpec,
    corpus: P10ACorpus,
    manifest: P10ASourceManifest,
    lean: P10AInterpretation,
    rocq: P10AInterpretation,
    controls: tuple[P10AControl, ...],
    certificate: P10ACertificate,
    vector: P10AValidationVector,
) -> P10ANotebookProjection:
    return P10ANotebookProjection(
        projection_id="",
        plan_id=plan.plan_id,
        spec=spec,
        corpus=corpus,
        lean=lean,
        rocq=rocq,
        certificate=certificate,
        controls=controls,
        vector=vector,
        source_manifest_id=manifest.manifest_id,
        limitations=(
            "P10-A is an abstract commutative-ring certificate.",
            "Concrete real-number model equivalence is not established.",
            "Hosted qualification is paused.",
        ),
    )


def _build_index(
    *,
    plan: P10APlan,
    spec: P10ASharedSpec,
    corpus: P10ACorpus,
    manifest: P10ASourceManifest,
    execution: P10AExecutionRecord,
    certificate: P10ACertificate,
    vector: P10AValidationVector,
    controls: tuple[P10AControl, ...],
    baselines: dict[str, object],
    rendered: RenderedP10ANotebook,
    notebook_execution,
    repo_root: Path,
    owner_files: int,
) -> P10AQualificationIndex:
    return P10AQualificationIndex(
        index_id="",
        plan_id=plan.plan_id,
        plan_content_hash=plan.content_hash,
        spec_id=spec.spec_id,
        spec_content_hash=spec.content_hash,
        corpus_id=corpus.corpus_id,
        corpus_content_hash=corpus.content_hash,
        source_manifest_id=manifest.manifest_id,
        execution_id=execution.execution_id,
        certificate_id=certificate.certificate_id,
        vector_id=vector.vector_id,
        controls_id=derived_id(
            "p10a-controls",
            {
                "controls": [item.model_dump(mode="json") for item in controls],
                "baselines": baselines,
            },
        ),
        notebook_data_sha256=rendered.data_sha256,
        source_notebook_sha256=hashlib.sha256(rendered.source_bytes).hexdigest(),
        executed_notebook_sha256=notebook_execution.executed_sha256,
        canonical_executed_sha256=notebook_execution.canonical_sha256,
        execution_record_id=notebook_execution.record.execution_record_id,
        toolchain_id=derived_id(
            "p10a-toolchain",
            manifest.observed_toolchain.model_dump(mode="json"),
        ),
        generator_source_sha256=next(
            item.sha256 for item in plan.sources if item.role == "generator"
        ),
        reconstruction_source_hashes={
            item.path: item.sha256
            for item in plan.sources
            if item.role == "reconstruction"
        },
        owner_files=owner_files,
        protected_artifacts={
            item.path: sha256_file(repo_root / item.path, normalize_lf=True)
            for item in plan.protected_artifacts
        },
        limitations=(
            "Local qualification only; hosted qualification is not_run_billing_pause.",
            "Concrete real-number model equivalence is not established.",
        ),
    )


def _report(
    *,
    plan: P10APlan,
    spec: P10ASharedSpec,
    certificate: P10ACertificate,
    controls: tuple[P10AControl, ...],
    baselines: dict[str, object],
    vector: P10AValidationVector,
    index: P10AQualificationIndex,
    observed_toolchain: P10AObservedToolchain,
) -> str:
    index_toolchain = (
        observed_toolchain.lean_version,
        observed_toolchain.lake_version,
        observed_toolchain.mathlib_version,
        observed_toolchain.rocq_version,
    )
    lines = [
        "# MATH-VAL01-P10-A checked translation certificate",
        "",
        f"- Spec: `{spec.spec_id}`",
        f"- Certificate: `{certificate.certificate_id}`",
        f"- Classification: `{certificate.classification.value}`",
        f"- Index: `{index.index_id}`",
        f"- Canonical executed notebook: `{index.canonical_executed_sha256}`",
        f"- Hosted qualification: `{index.hosted_qualification}`",
        "",
        "## Declaration",
        "",
        f"- Lean: `{certificate.lean.declaration_names['canonical_holds']}` "
        f"(`{certificate.lean.interpretation_id}`)",
        f"- Rocq: `{certificate.rocq.declaration_names['canonical_holds']}` "
        f"(`{certificate.rocq.interpretation_id}`)",
        "",
        "## Kernel acceptance",
        "",
        f"- Lean: `{certificate.lean.status.value}`; axioms "
        f"`{', '.join(certificate.lean.axioms) or 'none'}`",
        f"- Rocq: `{certificate.rocq.status.value}`; assumptions "
        f"`{', '.join(certificate.rocq.axioms) or 'none'}`",
        f"- Toolchain: Lean `{index_toolchain[0]}`, Lake `{index_toolchain[1]}`, "
        f"Mathlib `{index_toolchain[2]}`, Rocq `{index_toolchain[3]}`",
        f"- Lean relation-law witnesses: "
        f"`{len(certificate.lean.relation_witness_signatures)}`",
        f"- Rocq relation-law witnesses: "
        f"`{len(certificate.rocq.relation_witness_signatures)}`",
        f"- Relation laws: "
        f"`{', '.join(certificate.mapping.relation_laws)}`",
        "",
        "## Obligations",
        "",
        "| Obligation | Status | Evidence |",
        "|---|---|---|",
    ]
    for item in certificate.obligations:
        lines.append(f"| `{item.obligation_id}` | `{item.status.value}` | {item.evidence} |")
    lines.extend(
        [
            "",
            "## Negative controls",
            "",
            "| Control | Layer | Detected | Lean | Rocq | Detail |",
            "|---|---|---|---|---|---|",
        ]
    )
    for item in controls:
        lines.append(
            f"| `{item.control_id}` | `{item.observed_layer.value}` | "
            f"{item.detected} | `{item.lean_standing.value}`/"
            f"{item.lean_detected} | `{item.rocq_standing.value}`/"
            f"{item.rocq_detected} | {item.detail} |"
        )
    lines.extend(
        [
            "",
            "## Baseline arms",
            "",
            "| Arm | Detected | False acceptance | False rejection | Inconclusive |",
            "|---|---:|---:|---:|---:|",
        ]
    )
    for arm, metrics in baselines["arms"].items():
        lines.append(
            f"| {arm} | {metrics['detected']} | {metrics['false_acceptance']} | "
            f"{metrics['false_rejection']} | {metrics['inconclusive']} |"
        )
    lines.extend(
        [
            "",
            "## Strongest result",
            "",
            f"- Cross-kernel: `{vector.cross_kernel_classification.value}`",
            f"- Concrete real-model equivalence: "
            f"`{vector.concrete_real_model_equivalence}`",
            f"- Hosted qualification: `{vector.hosted_qualification_standing}`",
            "",
            "The certificate is for the abstract commutative-ring schema. It is not",
            "a proof that the concrete Lean and Rocq real-number constructions are",
            "model-equivalent.",
            "",
            "## Archive",
            "",
            f"- Source manifest: `{index.source_manifest_id}`",
            f"- Execution: `{index.execution_id}`",
            f"- Vector: `{index.vector_id}`",
            f"- Controls: `{index.controls_id}`",
            f"- Owner files: {index.owner_files}",
            "",
            "## Preservation",
            "",
            "| Artifact | SHA-256 |",
            "|---|---|",
        ]
    )
    for path, digest in sorted(index.protected_artifacts.items()):
        lines.append(f"| `{path}` | `{digest}` |")
    lines.extend(
        [
            "",
            "## Limits",
            "",
            "- Local qualification only; automatic hosted qualification is paused.",
            "- Lean equality and Rocq setoid equality are mapped, not identified.",
            "- Concrete real-number model equivalence is not established.",
            "- The generator and Python reconstruction are trusted components.",
            "",
        ]
    )
    return "\n".join(lines)


def _expected_files(stage: Path) -> tuple[str, ...]:
    return tuple(
        sorted(
            path.relative_to(stage).as_posix()
            for path in stage.rglob("*")
            if path.is_file() and path.name != OWNER_FILE
        )
    )


def _stage(
    *,
    stage: Path,
    plan: P10APlan,
    spec: P10ASharedSpec,
    corpus: P10ACorpus,
    manifest: P10ASourceManifest,
    execution: P10AExecutionRecord,
    lean: P10AInterpretation,
    rocq: P10AInterpretation,
    controls: tuple[P10AControl, ...],
    baselines: dict[str, object],
    certificate: P10ACertificate,
    vector: P10AValidationVector,
    projection: P10ANotebookProjection,
    rendered: RenderedP10ANotebook,
    notebook_execution,
    index: P10AQualificationIndex,
    report: str,
    work_dir: Path,
    repo_root: Path,
) -> None:
    stage.mkdir(parents=True, exist_ok=True)
    _write_json(stage / "qualification-plan.snapshot.json", plan)
    _write_json(stage / "spec" / "spec.json", spec)
    _write_json(stage / "corpus" / "corpus.json", corpus)
    _write_json(stage / "source" / "manifest.json", manifest)
    _write_json(stage / "execution" / "execution-record.json", execution)
    _write_json(stage / "execution" / "lean-interpretation.json", lean)
    _write_json(stage / "execution" / "rocq-interpretation.json", rocq)
    _write_json(
        stage / "execution" / "controls.json",
        {
            "controls": [item.model_dump(mode="json") for item in controls],
            "baselines": baselines,
        },
    )
    _write_json(stage / "execution" / "certificate.json", certificate)
    _write_json(stage / "execution" / "validation-vector.json", vector)
    for source in manifest.files:
        src = repo_root / source.path
        target = stage / "source" / "files" / source.system / Path(source.path).name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, target)
    for log in sorted((work_dir / "logs").glob("*")):
        target = stage / "source" / "logs" / log.name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(log, target)
    (stage / DATA_FILE).write_bytes(rendered.data_bytes)
    (stage / plan.notebook.output_filename).write_bytes(rendered.source_bytes)
    executed_name = f"{Path(plan.notebook.output_filename).stem}.executed.ipynb"
    (stage / executed_name).write_bytes(notebook_execution.executed_bytes)
    _write_json(stage / "notebook-execution.json", notebook_execution.record)
    _write_json(stage / INDEX_FILE, index)
    (stage / REPORT_FILE).write_text(report, encoding="utf-8")
    owner = P10ABundleOwner(owned_files=_expected_files(stage))
    _write_json(stage / OWNER_FILE, owner)


def _clean(output: Path) -> None:
    if not output.is_dir():
        return
    owner_path = output / OWNER_FILE
    if not any(output.iterdir()):
        return
    if not owner_path.is_file():
        raise P10AError("refusing to clean an unowned P10-A output directory")
    owner = load_model(owner_path, P10ABundleOwner, "P10-A owner manifest")
    root = output.resolve()
    for relative in owner.owned_files:
        candidate = (output / safe_relative_path(relative)).resolve()
        if candidate != root and root not in candidate.parents:
            raise P10AError("owned file escapes the bundle")
        if candidate.is_file():
            candidate.unlink()
    owner_path.unlink(missing_ok=True)
    for path in sorted(root.rglob("*"), reverse=True):
        if path.is_dir():
            with contextlib.suppress(OSError):
                path.rmdir()
    with contextlib.suppress(OSError):
        output.rmdir()


def _publish(stage: Path, output: Path, *, clean: bool) -> None:
    if output.exists() and any(output.iterdir()):
        if not clean:
            raise P10AError("P10-A output exists; pass --clean")
        _clean(output)
    output.mkdir(parents=True, exist_ok=True)
    files = sorted(path for path in stage.rglob("*") if path.is_file())
    ordered = [path for path in files if path.name != OWNER_FILE]
    ordered.extend(path for path in files if path.name == OWNER_FILE)
    for path in ordered:
        target = output / path.relative_to(stage)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, target)


def build_bundle(
    *,
    repo_root: Path,
    plan_path: Path,
    output: Path,
    lean: Path,
    lake: Path,
    rocq: Path,
    clean: bool = False,
    timeout: int = 1800,
) -> P10ABuildResult:
    repo_root = repo_root.resolve()
    output = _resolve(repo_root, output)
    plan, spec, corpus = validate_plan(repo_root, plan_path)
    output.parent.mkdir(parents=True, exist_ok=True)
    work_dir = Path(tempfile.mkdtemp(prefix="p10a-work-", dir=str(output.parent)))
    try:
        manifest, execution, lean_i, rocq_i, controls, baselines = run_kernels(
            repo_root=repo_root,
            plan=plan,
            spec=spec,
            work_dir=work_dir,
            lean=lean,
            lake=lake,
            rocq=rocq,
            timeout=timeout,
        )
        certificate = build_certificate(
            spec=spec,
            corpus=corpus,
            lean=lean_i,
            rocq=rocq_i,
            controls=controls,
            intended_claim_bound=True,
            spec_binding_ok=_spec_binding_ok(repo_root, plan, spec),
        )
        vector = build_vector(
            spec=spec,
            certificate=certificate,
            controls=controls,
        )
        projection = _build_projection(
            plan=plan,
            spec=spec,
            corpus=corpus,
            manifest=manifest,
            lean=lean_i,
            rocq=rocq_i,
            controls=controls,
            certificate=certificate,
            vector=vector,
        )
        rendered = render_p10a_notebook(plan, projection)
        stage = work_dir / "stage"
        stage.mkdir(parents=True, exist_ok=True)
        (stage / DATA_FILE).write_bytes(rendered.data_bytes)
        notebook_execution = execute_notebook(
            NotebookExecutionPolicy(
                kernel_name=plan.notebook.kernel_name,
                timeout_seconds=plan.notebook.timeout_seconds,
            ),
            rendered.source_bytes,
            stage,
            data_filename=DATA_FILE,
        )
        owner_files = len(_expected_files(stage)) + 1
        index = _build_index(
            plan=plan,
            spec=spec,
            corpus=corpus,
            manifest=manifest,
            execution=execution,
            certificate=certificate,
            vector=vector,
            controls=controls,
            baselines=baselines,
            rendered=rendered,
            notebook_execution=notebook_execution,
            repo_root=repo_root,
            owner_files=owner_files,
        )
        report = _report(
            plan=plan,
            spec=spec,
            certificate=certificate,
            controls=controls,
            baselines=baselines,
            vector=vector,
            index=index,
            observed_toolchain=manifest.observed_toolchain,
        )
        _stage(
            stage=stage,
            plan=plan,
            spec=spec,
            corpus=corpus,
            manifest=manifest,
            execution=execution,
            lean=lean_i,
            rocq=rocq_i,
            controls=controls,
            baselines=baselines,
            certificate=certificate,
            vector=vector,
            projection=projection,
            rendered=rendered,
            notebook_execution=notebook_execution,
            index=index,
            report=report,
            work_dir=work_dir,
            repo_root=repo_root,
        )
        actual_owner_count = len(_expected_files(stage))
        if index.owner_files != actual_owner_count:
            index = _build_index(
                plan=plan,
                spec=spec,
                corpus=corpus,
                manifest=manifest,
                execution=execution,
                certificate=certificate,
                vector=vector,
                controls=controls,
                baselines=baselines,
                rendered=rendered,
                notebook_execution=notebook_execution,
                repo_root=repo_root,
                owner_files=actual_owner_count,
            )
            report = _report(
                plan=plan,
                spec=spec,
                certificate=certificate,
                controls=controls,
                baselines=baselines,
                vector=vector,
                index=index,
                observed_toolchain=manifest.observed_toolchain,
            )
            _write_json(stage / INDEX_FILE, index)
            (stage / REPORT_FILE).write_text(report, encoding="utf-8")
            owner = P10ABundleOwner(owned_files=_expected_files(stage))
            _write_json(stage / OWNER_FILE, owner)
        _publish(stage, output, clean=clean)
        return P10ABuildResult(
            plan=plan,
            spec=spec,
            corpus=corpus,
            manifest=manifest,
            execution=execution,
            lean=lean_i,
            rocq=rocq_i,
            controls=controls,
            baselines=baselines,
            certificate=certificate,
            vector=vector,
            projection=projection,
            rendered=rendered,
            notebook_execution=notebook_execution,
            index=index,
        )
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)


def verify_bundle(
    *,
    repo_root: Path,
    bundle: Path,
    plan_path: Path,
    replay_notebook: bool = True,
) -> dict[str, object]:
    repo_root = repo_root.resolve()
    bundle = _resolve(repo_root, bundle)
    if not bundle.is_dir():
        raise P10AError(f"P10-A bundle does not exist: {bundle}")
    plan, spec, corpus = validate_plan(repo_root, plan_path)
    owner = load_model(bundle / OWNER_FILE, P10ABundleOwner, "P10-A owner manifest")
    actual = tuple(
        sorted(
            path.relative_to(bundle).as_posix()
            for path in bundle.rglob("*")
            if path.is_file() and path.name != OWNER_FILE
        )
    )
    if tuple(owner.owned_files) != actual:
        raise P10AError("P10-A owner manifest does not match the bundle")
    snap = load_model(
        bundle / "qualification-plan.snapshot.json", P10APlan, "P10-A plan snapshot"
    )
    if snap.model_dump(mode="json") != plan.model_dump(mode="json"):
        raise P10AError("bundle plan snapshot does not match the committed plan")
    if load_model(bundle / "spec/spec.json", P10ASharedSpec, "P10-A spec") != spec:
        raise P10AError("bundle spec does not match the committed spec")
    if load_model(bundle / "corpus/corpus.json", P10ACorpus, "P10-A corpus") != corpus:
        raise P10AError("bundle corpus does not match the committed corpus")
    manifest = load_model(
        bundle / "source/manifest.json", P10ASourceManifest, "P10-A source manifest"
    )
    expected_generator = next(
        item.sha256 for item in plan.sources if item.role == "generator"
    )
    expected_reconstruction = {
        item.path: item.sha256
        for item in plan.sources
        if item.role == "reconstruction"
    }
    if manifest.generator_sha256 != expected_generator:
        raise P10AError("source manifest generator hash does not match the plan")
    if manifest.reconstruction_sha256 != expected_reconstruction:
        raise P10AError("source manifest reconstruction hashes do not match the plan")
    return_codes = _kernel_return_codes(manifest)
    execution_record = load_model(
        bundle / "execution/execution-record.json",
        P10AExecutionRecord,
        "P10-A execution record",
    )
    if execution_record.command_return_codes != return_codes:
        raise P10AError("execution record command statuses do not match the manifest")
    for record in manifest.files:
        snapshot = bundle / "source" / "files" / record.system / Path(record.path).name
        if not snapshot.is_file() or sha256_file(snapshot, normalize_lf=True) != record.sha256:
            raise P10AError(f"source snapshot mismatch: {record.source_id}")
    for command in manifest.commands:
        for suffix in ("stdout", "stderr"):
            log = bundle / "source" / "logs" / f"{command.command_id}.{suffix}.log"
            if not log.is_file():
                raise P10AError(f"missing log {log.name}")
            if sha256_text(log.read_text(encoding="utf-8")) != (
                command.stdout_sha256 if suffix == "stdout" else command.stderr_sha256
            ):
                raise P10AError(f"log hash mismatch: {log.name}")
    lean_audit = (bundle / "source/logs/lean-audit.stdout.log").read_text(encoding="utf-8")
    rocq_audit = (bundle / "source/logs/rocq-audit.stdout.log").read_text(encoding="utf-8")
    lean_mutation = (
        bundle / "source/logs/lean-mutation-audit.stdout.log"
    ).read_text(encoding="utf-8")
    rocq_mutation = (
        bundle / "source/logs/rocq-mutation-audit.stdout.log"
    ).read_text(encoding="utf-8")
    lean = build_interpretation(
        system="lean4",
        spec=spec,
        blocks=parse_lean_audit(lean_audit),
        audit_text=lean_audit,
        source_paths=(
            _source(plan, "certificate", "lean4").path,
            _source(plan, "generated", "lean4").path,
        ),
        source_hashes=(
            _source(plan, "certificate", "lean4").sha256,
            _source(plan, "generated", "lean4").sha256,
        ),
        kernel_return_code=return_codes["lean-audit"],
    )
    rocq = build_interpretation(
        system="rocq",
        spec=spec,
        blocks=parse_rocq_audit(rocq_audit),
        audit_text=rocq_audit,
        source_paths=(
            _source(plan, "certificate", "rocq").path,
            _source(plan, "generated", "rocq").path,
        ),
        source_hashes=(
            _source(plan, "certificate", "rocq").sha256,
            _source(plan, "generated", "rocq").sha256,
        ),
        kernel_return_code=return_codes["rocq-audit"],
    )
    generated_manifest = json.loads(
        (repo_root / _source(plan, "build_config", "shared").path).read_text(encoding="utf-8")
    )
    generated_sources = {
        item["path"]: (repo_root / item["path"]).read_bytes()
        for item in generated_manifest.get("files", [])
    }
    controls = evaluate_controls(
        spec=spec,
        corpus=corpus,
        lean_mutation_blocks=parse_lean_audit(lean_mutation),
        rocq_mutation_blocks=parse_rocq_audit(rocq_mutation),
        lean_mutation_return_code=return_codes["lean-mutation-audit"],
        rocq_mutation_return_code=return_codes["rocq-mutation-audit"],
        lean_mutation_audit_text=lean_mutation,
        rocq_mutation_audit_text=rocq_mutation,
        lean_rejected_return_code=return_codes["lean-kernel-rejected"],
        rocq_rejected_return_code=return_codes["rocq-kernel-rejected"],
        generated_manifest=generated_manifest,
        generated_sources=generated_sources,
        intended_spec_id=spec.spec_id,
        intended_spec_content_hash=spec.content_hash,
    )
    certificate = build_certificate(
        spec=spec,
        corpus=corpus,
        lean=lean,
        rocq=rocq,
        controls=controls,
        intended_claim_bound=True,
        spec_binding_ok=_spec_binding_ok(repo_root, plan, spec),
    )
    embedded_certificate = load_model(
        bundle / "execution/certificate.json", P10ACertificate, "P10-A certificate"
    )
    if embedded_certificate != certificate:
        raise P10AError("recomputed certificate differs from the archive")
    vector = build_vector(
        spec=spec, certificate=certificate, controls=controls
    )
    if load_model(
        bundle / "execution/validation-vector.json",
        P10AValidationVector,
        "P10-A vector",
    ) != vector:
        raise P10AError("recomputed vector differs from the archive")
    controls_payload = json.loads(
        (bundle / "execution/controls.json").read_text(encoding="utf-8")
    )
    embedded_controls = controls_payload["controls"]
    if [item.model_dump(mode="json") for item in controls] != embedded_controls:
        raise P10AError("recomputed controls differ from the archive")
    baselines = evaluate_baselines(
        spec=spec,
        corpus=corpus,
        controls=controls,
        lean_positive_signature=lean.canonical_holds_signature,
        rocq_positive_signature=rocq.canonical_holds_signature,
        lean_mutation_blocks=parse_lean_audit(lean_mutation),
        rocq_mutation_blocks=parse_rocq_audit(rocq_mutation),
    )
    if baselines != controls_payload.get("baselines"):
        raise P10AError("recomputed baseline arms differ from the archive")
    projection = _build_projection(
        plan=plan,
        spec=spec,
        corpus=corpus,
        manifest=manifest,
        lean=lean,
        rocq=rocq,
        controls=controls,
        certificate=certificate,
        vector=vector,
    )
    rendered = render_p10a_notebook(plan, projection)
    if (bundle / DATA_FILE).read_bytes() != rendered.data_bytes:
        raise P10AError("notebook data does not match the projection")
    if (bundle / plan.notebook.output_filename).read_bytes() != rendered.source_bytes:
        raise P10AError("source notebook does not match the rendered notebook")
    index = load_model(bundle / INDEX_FILE, P10AQualificationIndex, "P10-A index")
    if replay_notebook:
        with tempfile.TemporaryDirectory(prefix="p10a-verify-") as temp:
            temp_path = Path(temp)
            (temp_path / DATA_FILE).write_bytes(rendered.data_bytes)
            replay = execute_notebook(
                NotebookExecutionPolicy(
                    kernel_name=plan.notebook.kernel_name,
                    timeout_seconds=plan.notebook.timeout_seconds,
                ),
                rendered.source_bytes,
                temp_path,
                data_filename=DATA_FILE,
            )
        if replay.canonical_sha256 != index.canonical_executed_sha256:
            raise P10AError("replayed canonical notebook differs from the index")
        checks = ["notebook_replayed"]
    else:
        checks = ["notebook_not_replayed"]
    expected_index = _build_index(
        plan=plan,
        spec=spec,
        corpus=corpus,
        manifest=manifest,
        execution=execution_record,
        certificate=certificate,
        vector=vector,
        controls=controls,
        baselines=baselines,
        rendered=rendered,
        notebook_execution=type(
            "E",
            (),
            {
                "executed_sha256": index.executed_notebook_sha256,
                "canonical_sha256": index.canonical_executed_sha256,
                "record": load_model(
                    bundle / "notebook-execution.json",
                    NotebookExecutionRecord,
                    "P10-A notebook execution",
                ),
            },
        )(),
        repo_root=repo_root,
        owner_files=len(owner.owned_files),
    )
    if expected_index != index:
        raise P10AError("recomputed index differs from the archive")
    report = _report(
        plan=plan,
        spec=spec,
        certificate=certificate,
        controls=controls,
        baselines=baselines,
        vector=vector,
        index=index,
        observed_toolchain=manifest.observed_toolchain,
    )
    if (bundle / REPORT_FILE).read_text(encoding="utf-8") != report:
        raise P10AError("recomputed report differs from the archive")
    return {
        "ok": True,
        "schema_version": "math-p10a-verification-transcript-v1",
        "index_id": index.index_id,
        "certificate_id": index.certificate_id,
        "vector_id": index.vector_id,
        "canonical_executed_sha256": index.canonical_executed_sha256,
        "owner_files": len(owner.owned_files),
        "checks": [
            "plan_snapshot",
            "spec_and_corpus",
            "source_manifest_and_logs",
            "kernel_command_statuses",
            "certificate_recomputed",
            "controls_recomputed",
            "vector_recomputed",
            "index_recomputed",
            "report_recomputed",
            *checks,
        ],
        "kernel_executions": 0,
        "hosted_qualification": "not_run_billing_pause",
    }


__all__ = [
    "P10ABuildResult",
    "build_bundle",
    "run_kernels",
    "validate_plan",
    "verify_bundle",
]
