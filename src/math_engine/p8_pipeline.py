"""P8 acquisition, external execution, and fail-closed qualification."""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from math_engine.canonical import safe_relative_path, sha256_file
from math_engine.external_formalization import (
    ChallengePlaceholderState,
    ComparatorStanding,
    DependencyStanding,
    KernelStanding,
    P8AcquisitionManifest,
    P8ChallengePlaceholderAudit,
    P8CommandRecord,
    P8ComparatorResult,
    P8ComparatorStatusRecord,
    P8DiscussionSnapshot,
    P8ExecutionCounts,
    P8ExecutionRecord,
    P8PlaceholderSpan,
    P8Plan,
    P8RepositoryRecord,
    P8RightsRecord,
    P8SolutionKernelResult,
    P8SourceFileRecord,
    P8StageOwner,
    P8StaticDependencyScan,
    PlaceholderInterpretation,
    SourceRole,
    load_p8_plan,
)

ACQUISITION_OWNER = "p8-acquisition-owner.json"
EXECUTION_OWNER = "p8-execution-owner.json"
PROTECTED_DIRS = (
    "artifacts",
    "experiments",
    "formal",
    "docs",
    "book",
    ".ci/math01",
    ".ci/math-val01-p2",
    ".ci/math-val01-p3",
    ".ci/math-val01-p4",
    ".ci/math-val01-p5",
    ".ci/math-val01-p6",
    ".ci/math-val01-p7",
)


class P8PipelineError(ValueError):
    """Raised when P8 acquisition or qualification cannot complete safely."""


@dataclass(frozen=True)
class P8CommandOutcome:
    record: P8CommandRecord
    stdout: str
    stderr: str


def _json_bytes(value) -> bytes:
    payload = value.model_dump(mode="json") if hasattr(value, "model_dump") else value
    return (json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False) + "\n").encode(
        "utf-8"
    )


def _write_json(path: Path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(_json_bytes(value))


def _read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _resolve(repo_root: Path, path: Path | None, label: str) -> Path | None:
    if path is None:
        return None
    candidate = path if path.is_absolute() else repo_root / path
    return candidate.resolve()


def _ensure_output(
    repo_root: Path,
    output_dir: Path,
    protected: tuple[str, ...] = PROTECTED_DIRS,
    label: str = "P8 output",
) -> Path:
    root = repo_root.resolve()
    path = (output_dir if output_dir.is_absolute() else root / output_dir).resolve()
    if path == root or root not in path.parents:
        raise P8PipelineError(f"{label} must be a dedicated repository subdirectory")
    for relative in protected:
        protected_path = (root / relative).resolve()
        if path == protected_path or protected_path in path.parents:
            raise P8PipelineError(f"{label} may not be written under {relative}")
    return path


def _clean_owned(output: Path, owner_name: str, known_roots: tuple[str, ...]) -> None:
    if not output.is_dir():
        return
    owner_path = output / owner_name
    if owner_path.is_file():
        owner = P8StageOwner.model_validate_json(owner_path.read_text(encoding="utf-8"))
        for relative in owner.owned_files:
            candidate = (output / safe_relative_path(relative)).resolve()
            root = output.resolve()
            if candidate != root and root not in candidate.parents:
                raise P8PipelineError("owned file escapes the stage directory")
            if candidate.is_file():
                candidate.unlink()
    elif any((output / item).is_dir() for item in known_roots):
        raise P8PipelineError("refusing to clean an unowned P8 stage with evidence subdirectories")
    owner_path.unlink(missing_ok=True)
    for item in known_roots:
        directory = output / item
        if directory.is_dir():
            for path in sorted(directory.rglob("*"), reverse=True):
                if path.is_file():
                    path.unlink()
                elif path.is_dir():
                    with contextlib.suppress(OSError):
                        path.rmdir()
            with contextlib.suppress(OSError):
                directory.rmdir()
    with contextlib.suppress(OSError):
        output.rmdir()


def _run(
    *,
    argv: tuple[str, ...],
    cwd: Path,
    timeout: int,
    role: str,
    tool_version: str,
    env: dict[str, str] | None = None,
    log_prefix: str = "",
    executable_path: Path | None = None,
) -> P8CommandOutcome:
    started = datetime.now(UTC)
    merged_env = dict(os.environ)
    if env:
        merged_env.update(env)
    timed_out = False
    try:
        completed = subprocess.run(
            list(argv),
            cwd=cwd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            env=merged_env,
            check=False,
        )
        stdout = completed.stdout
        stderr = completed.stderr
        returncode = completed.returncode
    except subprocess.TimeoutExpired as exc:
        timed_out = True
        stdout = (
            (exc.stdout or b"").decode("utf-8", "replace")
            if isinstance(exc.stdout, bytes)
            else (exc.stdout or "")
        )
        stderr = (
            (exc.stderr or b"").decode("utf-8", "replace")
            if isinstance(exc.stderr, bytes)
            else (exc.stderr or "")
        )
        returncode = -1
    finished = datetime.now(UTC)
    record = P8CommandRecord(
        command_id="",
        argv=argv,
        cwd=str(cwd),
        executable_role=role,
        executable_path=str((executable_path or Path(argv[0])).resolve()),
        tool_version=tool_version,
        returncode=returncode,
        duration_seconds=(finished - started).total_seconds(),
        timed_out=timed_out,
        started_at=started,
        finished_at=finished,
        stdout_sha256=_sha(stdout.encode("utf-8")),
        stderr_sha256=_sha(stderr.encode("utf-8")),
        stdout_excerpt=stdout[:4000],
        stderr_excerpt=stderr[:4000],
        execution_mode="actual",
        limitations=(),
    )
    return P8CommandOutcome(record=record, stdout=stdout, stderr=stderr)


def _log(outcome: P8CommandOutcome, output: Path, prefix: str) -> None:
    (output / "logs").mkdir(parents=True, exist_ok=True)
    (output / "logs" / f"{prefix}.stdout.txt").write_text(
        outcome.stdout, encoding="utf-8", newline="\n"
    )
    (output / "logs" / f"{prefix}.stderr.txt").write_text(
        outcome.stderr, encoding="utf-8", newline="\n"
    )


def _git(repo: Path, *args: str) -> str:
    completed = subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if completed.returncode != 0:
        raise P8PipelineError(f"git {' '.join(args)} failed in {repo}: {completed.stderr.strip()}")
    return completed.stdout.strip()


def _git_blob(repo: Path, path: str) -> str:
    return _git(repo, "rev-parse", f"HEAD:{path}")


def _verify_protected(repo_root: Path, plan: P8Plan) -> None:
    for item in plan.protected_paths:
        path = repo_root / item.path
        if not path.is_file():
            raise P8PipelineError(f"protected path is missing: {item.path}")
        observed = sha256_file(path, normalize_lf=True)
        if observed != item.sha256:
            raise P8PipelineError(
                f"protected path changed: {item.path} ({observed} != {item.sha256})"
            )


def validate_p8_plan(repo_root: Path, plan_path: Path) -> P8Plan:
    repo_root = repo_root.resolve()
    path = plan_path if plan_path.is_absolute() else repo_root / plan_path
    plan = load_p8_plan(path)
    if not plan.case_id.strip():
        raise P8PipelineError("P8 plan case_id is empty")
    _verify_protected(repo_root, plan)
    notebook_path = repo_root / plan.notebook_plan_path
    if not notebook_path.is_file():
        raise P8PipelineError("P8 notebook plan is missing")
    from math_engine.external_formalization import load_p8_notebook_plan

    notebook_plan = load_p8_notebook_plan(notebook_path)
    if notebook_plan.notebook_plan_id != plan.expected_notebook_plan_id:
        raise P8PipelineError("P8 notebook plan ID does not match the plan")
    for snapshot in plan.snapshots:
        snapshot_path = repo_root / snapshot.path
        if not snapshot_path.is_file():
            raise P8PipelineError(f"discussion snapshot is missing: {snapshot.path}")
        if sha256_file(snapshot_path) != snapshot.sha256:
            raise P8PipelineError(f"discussion snapshot hash changed: {snapshot.path}")
    for repository in plan.repositories:
        for item in repository.files:
            if item.role is SourceRole.TOOLCHAIN and item.path.endswith("lean-toolchain"):
                continue
            if not item.path.strip():
                raise P8PipelineError("source pin has an empty path")
    return plan


def _source_cache_path(source_cache: Path | None, source_id: str) -> Path | None:
    if source_cache is None:
        return None
    candidate = source_cache / source_id
    if candidate.is_dir():
        return candidate.resolve()
    return None


def _clone_repository(
    repository,
    destination: Path,
    *,
    clock,
) -> tuple[Path, bool]:
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.exists():
        shutil.rmtree(destination)
    destination.mkdir(parents=True)
    _git(destination, "init", "--quiet")
    _git(destination, "remote", "add", "origin", repository.repository_url)
    if repository.sparse_paths:
        _git(destination, "config", "remote.origin.promisor", "true")
        _git(
            destination,
            "config",
            "remote.origin.partialclonefilter",
            "blob:none",
        )
        _git(destination, "sparse-checkout", "init", "--cone")
        _git(destination, "sparse-checkout", "set", *repository.sparse_paths)
        _git(
            destination,
            "fetch",
            "--depth",
            "1",
            "--filter=blob:none",
            "origin",
            repository.commit,
        )
    else:
        _git(destination, "fetch", "--depth", "1", "origin", repository.commit)
    _git(destination, "checkout", "--detach", "FETCH_HEAD")
    return destination, True


def _copy_repository_files(
    checkout: Path,
    repository,
    output: Path,
    *,
    network_used: bool,
    clock,
) -> P8RepositoryRecord:
    head = _git(checkout, "rev-parse", "HEAD")
    tree = _git(checkout, "rev-parse", "HEAD^{tree}")
    if head != repository.commit:
        raise P8PipelineError(
            f"{repository.source_id} checkout HEAD {head} does not match pin {repository.commit}"
        )
    if tree != repository.tree:
        raise P8PipelineError(
            f"{repository.source_id} tree {tree} does not match pin {repository.tree}"
        )
    status = _git(checkout, "status", "--porcelain", "--untracked-files=no")
    if status:
        raise P8PipelineError(f"{repository.source_id} checkout has tracked modifications")
    records: list[P8SourceFileRecord] = []
    for item in repository.files:
        source_path = checkout / item.path
        if not source_path.is_file():
            raise P8PipelineError(f"{repository.source_id} file is missing: {item.path}")
        observed_blob = _git_blob(checkout, item.path)
        if observed_blob != item.git_blob:
            raise P8PipelineError(
                f"{repository.source_id} blob mismatch for {item.path}: "
                f"{observed_blob} != {item.git_blob}"
            )
        data = source_path.read_bytes()
        if _sha(data) != item.sha256:
            raise P8PipelineError(f"{repository.source_id} SHA-256 mismatch for {item.path}")
        local_path = f"source/{repository.source_id}/{item.path}"
        target = output / local_path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        records.append(
            P8SourceFileRecord(
                source_id=repository.source_id,
                path=item.path,
                git_blob=item.git_blob,
                sha256=item.sha256,
                role=item.role,
                byte_length=item.byte_length,
                local_path=local_path,
            )
        )
    license_path = output / "source" / repository.source_id / repository.license_file
    if not license_path.is_file():
        raise P8PipelineError(
            f"{repository.source_id} license file was not acquired: {repository.license_file}"
        )
    return P8RepositoryRecord(
        source_id=repository.source_id,
        repository_url=repository.repository_url,
        commit=repository.commit,
        tree=repository.tree,
        license=repository.license,
        license_file=repository.license_file,
        files=tuple(records),
        acquisition_method=repository.acquisition_method,
        network_used=network_used,
        captured_at=clock(UTC),
        limitations=repository.limitations,
    )


def _rights(plan: P8Plan) -> P8RightsRecord:
    return P8RightsRecord(
        rights_id="",
        sources=tuple(
            {
                "source_id": repo.source_id,
                "repository_url": repo.repository_url,
                "commit": repo.commit,
                "license": repo.license,
                "license_file": repo.license_file,
            }
            for repo in plan.repositories
        ),
        redistribution_scope=(
            "Only the pinned source files, normalized discussion snapshots, "
            "comparator status row, and project-authored evidence are stored. "
            "No complete external repository or manuscript is vendored."
        ),
        discussion_snapshot_scope=(
            "GitHub issue/PR metadata and short attributed excerpts are stored "
            "for evidence. Full discussion bodies are not redistributed."
        ),
        excluded_material=(
            "manuscript PDFs and LaTeX sources",
            "full issue and pull-request bodies",
            "complete external repository trees",
            "third-party package source and build caches",
        ),
        limitations=(
            "This is a rights assessment, not legal advice.",
            "GitHub user content is used only as short attributed evidence.",
        ),
    )


def acquire_p8_sources(
    repo_root: Path,
    plan_path: Path,
    output_dir: Path,
    *,
    source_cache: Path | None = None,
    clean: bool = False,
    clock=datetime.now,
) -> P8AcquisitionManifest:
    repo_root = repo_root.resolve()
    plan = validate_p8_plan(repo_root, plan_path)
    output = _ensure_output(repo_root, output_dir, label="P8 acquisition")
    if clean:
        _clean_owned(output, ACQUISITION_OWNER, ("source", "snapshots"))
    output.mkdir(parents=True, exist_ok=True)
    repositories: list[P8RepositoryRecord] = []
    network_used = False
    temp_root = Path(tempfile.mkdtemp(prefix=".p8-acquire-", dir=output.parent))
    try:
        for repository in plan.repositories:
            cached = _source_cache_path(source_cache, repository.source_id)
            if cached is not None:
                checkout = cached
                used_network = False
            else:
                checkout, used_network = _clone_repository(
                    repository,
                    temp_root / repository.source_id,
                    clock=clock,
                )
                network_used = network_used or used_network
            repositories.append(
                _copy_repository_files(
                    checkout,
                    repository,
                    output,
                    network_used=used_network,
                    clock=clock,
                )
            )
    finally:
        shutil.rmtree(temp_root, ignore_errors=True)
    discussions: list[P8DiscussionSnapshot] = []
    for snapshot in plan.snapshots:
        source = repo_root / snapshot.path
        if sha256_file(source) != snapshot.sha256:
            raise P8PipelineError(f"snapshot hash changed: {snapshot.path}")
        target = output / "snapshots" / f"{snapshot.snapshot_id}.json"
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)
        discussions.append(
            P8DiscussionSnapshot.model_validate_json(target.read_text(encoding="utf-8"))
        )
    rights = _rights(plan)
    manifest = P8AcquisitionManifest(
        acquisition_id="",
        plan_id=plan.plan_id,
        repositories=tuple(repositories),
        discussions=tuple(discussions),
        rights=rights,
        network_used=network_used,
        acquisition_method="mixed" if source_cache is not None else "git_clone_sparse",
        captured_at=clock(UTC),
        limitations=(
            "Acquisition is distinct from offline verification.",
            "Mutable issue and PR records are committed normalized snapshots.",
        ),
    )
    _write_json(output / "external-source-manifest.json", manifest)
    _write_json(output / "rights.json", rights)
    owned = sorted(
        path.relative_to(output).as_posix()
        for path in output.rglob("*")
        if path.is_file() and path.name != ACQUISITION_OWNER
    )
    _write_json(
        output / ACQUISITION_OWNER,
        P8StageOwner(stage="acquisition", owned_files=tuple(owned)),
    )
    return manifest


def _mask_lean(text: str) -> str:
    """Replace comments and strings with spaces while preserving positions."""

    chars = list(text)
    i = 0
    depth = 0
    in_line = False
    in_string = False
    while i < len(chars):
        if in_line:
            if chars[i] == "\n":
                in_line = False
            else:
                chars[i] = " "
            i += 1
            continue
        if in_string:
            if chars[i] == "\\" and i + 1 < len(chars):
                chars[i] = " "
                chars[i + 1] = " "
                i += 2
                continue
            if chars[i] == '"':
                in_string = False
                chars[i] = " "
            elif chars[i] != "\n":
                chars[i] = " "
            i += 1
            continue
        if depth:
            if text.startswith("/-", i):
                depth += 1
                chars[i] = chars[i + 1] = " "
                i += 2
                continue
            if text.startswith("-/", i):
                depth -= 1
                chars[i] = chars[i + 1] = " "
                i += 2
                continue
            if chars[i] != "\n":
                chars[i] = " "
            i += 1
            continue
        if text.startswith("--", i):
            in_line = True
            chars[i] = chars[i + 1] = " "
            i += 2
            continue
        if text.startswith("/-", i):
            depth = 1
            chars[i] = chars[i + 1] = " "
            i += 2
            continue
        if chars[i] == '"':
            in_string = True
            chars[i] = " "
            i += 1
            continue
        i += 1
    return "".join(chars)


def _spans(masked: str, pattern: str, kind: str) -> tuple[P8PlaceholderSpan, ...]:
    spans: list[P8PlaceholderSpan] = []
    for match in re.finditer(pattern, masked):
        line = masked.count("\n", 0, match.start()) + 1
        line_start = masked.rfind("\n", 0, match.start()) + 1
        column = match.start() - line_start + 1
        spans.append(
            P8PlaceholderSpan(
                line=line,
                column=column,
                length=len(match.group(0)),
                kind=kind,  # type: ignore[arg-type]
            )
        )
    return tuple(spans)


def _theorem_header(text: str, theorem: str) -> str:
    start = text.find(f"theorem {theorem}")
    if start < 0:
        raise P8PipelineError(f"theorem {theorem} was not found")
    end = text.find(":= by", start)
    if end < 0:
        raise P8PipelineError(f"theorem {theorem} has no ':=' body marker")
    header = text[start:end].strip()
    if not header:
        raise P8PipelineError("theorem header is empty")
    return header


def _normalized_signature(header: str) -> str:
    return " ".join(header.split())


def _imports(text: str) -> tuple[str, ...]:
    result: list[str] = []
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("import "):
            result.extend(stripped[7:].split())
    return tuple(result)


def _module_file(lean_root: Path, module: str) -> Path | None:
    relative = module.replace(".", "/") + ".lean"
    path = lean_root / relative
    return path if path.is_file() else None


def _import_closure(lean_root: Path, root_module: str) -> tuple[tuple[str, ...], tuple[str, ...]]:
    seen: set[str] = set()
    stack = [root_module]
    missing: set[str] = set()
    while stack:
        module = stack.pop()
        if module in seen:
            continue
        seen.add(module)
        path = _module_file(lean_root, module)
        if path is None:
            missing.add(module)
            continue
        stack.extend(_imports(path.read_text(encoding="utf-8")))
    local = tuple(sorted(item for item in seen if item != "Mathlib"))
    external = tuple(sorted(item for item in seen if item == "Mathlib"))
    return local, tuple(sorted(missing | set(external)))


def _static_scan(lean_root: Path, root_module: str) -> P8StaticDependencyScan:
    local, missing = _import_closure(lean_root, root_module)
    scanned: list[str] = []
    sorry_hits: list[str] = []
    admit_hits: list[str] = []
    axiom_hits: list[str] = []
    unsafe_hits: list[str] = []
    native_hits: list[str] = []
    for module in local:
        path = _module_file(lean_root, module)
        if path is None:
            continue
        relative = path.relative_to(lean_root).as_posix()
        scanned.append(relative)
        text = path.read_text(encoding="utf-8")
        masked = _mask_lean(text)
        for match in re.finditer(r"\bsorry\b", masked):
            line = masked.count("\n", 0, match.start()) + 1
            sorry_hits.append(f"{relative}:{line}")
        for match in re.finditer(r"\badmit\b", masked):
            line = masked.count("\n", 0, match.start()) + 1
            admit_hits.append(f"{relative}:{line}")
        for match in re.finditer(r"(?m)^\s*axiom\s+", masked):
            line = masked.count("\n", 0, match.start()) + 1
            axiom_hits.append(f"{relative}:{line}")
        for match in re.finditer(r"\bunsafe\b", masked):
            line = masked.count("\n", 0, match.start()) + 1
            unsafe_hits.append(f"{relative}:{line}")
        for match in re.finditer(r"\bnative_decide\b", masked):
            line = masked.count("\n", 0, match.start()) + 1
            native_hits.append(f"{relative}:{line}")
    if missing and missing != ("Mathlib",):
        raise P8PipelineError(f"unresolved import closure entries: {missing}")
    return P8StaticDependencyScan(
        scan_id="",
        scanned_files=tuple(scanned),
        scanned_count=len(scanned),
        sorry_hits=tuple(sorry_hits),
        admit_hits=tuple(admit_hits),
        custom_axiom_hits=tuple(axiom_hits),
        unsafe_hits=tuple(unsafe_hits),
        native_decide_hits=tuple(native_hits),
        import_closure_count=len(local),
        limitations=(
            "Static scan covers the local OAI import closure; Mathlib is an external dependency.",
            "Kernel #print axioms is the authority for the theorem's actual axiom use.",
            "Text scanning cannot prove the absence of every possible escape hatch.",
        ),
    )


def _axioms_from_log(text: str) -> tuple[str, ...]:
    pattern = re.compile(r"'OAI\.CannonRelease\.cannon' depends on axioms: \[(.*?)\]", re.S)
    match = pattern.search(text)
    if match is None:
        if "'OAI.CannonRelease.cannon' does not depend on any axioms" in text:
            return ()
        raise P8PipelineError("axiom audit did not report OAI.CannonRelease.cannon")
    items = tuple(
        sorted(
            item.strip() for item in match.group(1).replace("\n", " ").split(",") if item.strip()
        )
    )
    return items


def _check_signature(text: str) -> str:
    lines = text.replace("\r\n", "\n").replace("\r", "\n").splitlines()
    start = next(
        (
            index
            for index, line in enumerate(lines)
            if line.strip().startswith("OAI.CannonRelease.cannon")
        ),
        None,
    )
    if start is None:
        raise P8PipelineError("#check did not print the solution theorem signature")
    collected = [lines[start].strip()]
    for line in lines[start + 1 :]:
        if not line.strip():
            break
        if line.strip().startswith("'OAI.CannonRelease.cannon' depends on axioms"):
            break
        if line.strip().startswith("OAI.CannonRelease.cannon' depends on axioms"):
            break
        collected.append(line.rstrip())
    return "\n".join(collected)


def _tool_version(
    executable: Path, args: tuple[str, ...], cwd: Path, env: dict[str, str] | None = None
) -> str:
    completed = subprocess.run(
        [str(executable), *args],
        cwd=cwd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=120,
        env={**os.environ, **(env or {})},
        check=False,
    )
    text = (completed.stdout or completed.stderr).strip().splitlines()
    if not text:
        raise P8PipelineError(f"cannot determine tool version for {executable}")
    return text[0].strip()


def _resolve_tool(repo_root: Path, explicit: Path | None, name: str) -> Path:
    if explicit is not None:
        path = (explicit if explicit.is_absolute() else repo_root / explicit).resolve()
        if not path.is_file():
            raise P8PipelineError(f"{name} executable is missing: {path}")
        return path
    found = shutil.which(name)
    if found is None:
        raise P8PipelineError(f"{name} executable was not found on PATH")
    return Path(found).resolve()


def _read_acquired_file(acquisition: Path, record) -> Path:
    path = acquisition / record.local_path
    if not path.is_file():
        raise P8PipelineError(f"acquired file is missing: {record.local_path}")
    if _sha(path.read_bytes()) != record.sha256:
        raise P8PipelineError(f"acquired file hash changed: {record.local_path}")
    return path


def _verify_acquisition(plan: P8Plan, acquisition: Path) -> P8AcquisitionManifest:
    manifest_path = acquisition / "external-source-manifest.json"
    if not manifest_path.is_file():
        raise P8PipelineError("P8 acquisition manifest is missing")
    manifest = P8AcquisitionManifest.model_validate_json(manifest_path.read_text(encoding="utf-8"))
    if manifest.plan_id != plan.plan_id:
        raise P8PipelineError("acquisition manifest does not bind the plan")
    by_source = {item.source_id: item for item in manifest.repositories}
    for repository in plan.repositories:
        record = by_source.get(repository.source_id)
        if record is None:
            raise P8PipelineError(f"acquisition is missing {repository.source_id}")
        if record.commit != repository.commit or record.tree != repository.tree:
            raise P8PipelineError(f"{repository.source_id} acquisition pin changed")
        for item in record.files:
            _read_acquired_file(acquisition, item)
    snapshot_files = sorted((acquisition / "snapshots").glob("*.json"))
    if len(snapshot_files) != len(plan.snapshots):
        raise P8PipelineError("acquisition discussion snapshot set is not exact")
    for snapshot in plan.snapshots:
        path = acquisition / "snapshots" / f"{snapshot.snapshot_id}.json"
        if not path.is_file() or sha256_file(path) != snapshot.sha256:
            raise P8PipelineError(
                f"acquisition discussion snapshot is missing or changed: {snapshot.snapshot_id}"
            )
    return manifest


def _status_record(
    plan: P8Plan, acquisition: Path, manifest: P8AcquisitionManifest
) -> P8ComparatorStatusRecord:
    mathvet = next(item for item in manifest.repositories if item.source_id == "mathvet")
    csv_record = next(item for item in mathvet.files if item.role is SourceRole.COMPARATOR_STATUS)
    path = _read_acquired_file(acquisition, csv_record)
    lines = path.read_text(encoding="utf-8").splitlines(keepends=True)
    next(line for line in lines if line.startswith("challenge,"))
    columns = next(
        row for row in _csv_rows(lines) if row.get("challenge") == "CannonGeometricAction"
    )
    row_line = next(line for line in lines if line.startswith("CannonGeometricAction,"))
    return P8ComparatorStatusRecord(
        status_record_id="",
        source_id="mathvet",
        repository_url=mathvet.repository_url,
        commit=mathvet.commit,
        path=csv_record.path,
        git_blob=csv_record.git_blob,
        file_sha256=csv_record.sha256,
        row_sha256=_sha(row_line.encode("utf-8")),
        row_fields=columns,
        used_as_substitute=False,
        pre_referee=True,
        limitations=(
            "MathVet's status row is pre-referee and model-assisted, not peer review.",
            "The row is corroborating provenance; it is not the executed comparator result.",
            "The family_verdict is a statement-fidelity label, not a proof "
            "of semantic equivalence.",
        ),
    )


def _csv_rows(lines: list[str]) -> list[dict[str, str]]:
    import csv
    import io

    reader = csv.DictReader(io.StringIO("".join(lines)))
    return list(reader)


def _verify_toolchain(plan: P8Plan, lean_root: Path, acquisition: Path) -> None:
    oai = next(item for item in plan.repositories if item.source_id == "oai-math")
    toolchain_pin = next(item for item in oai.files if item.role is SourceRole.TOOLCHAIN)
    manifest_pin = next(item for item in oai.files if item.role is SourceRole.LAKE_MANIFEST)
    toolchain = (lean_root / toolchain_pin.path).read_text(encoding="utf-8").strip()
    if plan.tools.lean_version not in toolchain:
        raise P8PipelineError(
            f"external toolchain {toolchain!r} does not declare Lean {plan.tools.lean_version}"
        )
    manifest_path = lean_root / manifest_pin.path
    if sha256_file(manifest_path) != manifest_pin.sha256:
        raise P8PipelineError("external lake-manifest.json does not match the plan")


def _verify_checkout(plan: P8Plan, lean_root: Path) -> None:
    repository = next(item for item in plan.repositories if item.source_id == "oai-math")
    head = _git(lean_root, "rev-parse", "HEAD")
    tree = _git(lean_root, "rev-parse", "HEAD^{tree}")
    if head != repository.commit:
        raise P8PipelineError(f"external checkout HEAD {head} != pin {repository.commit}")
    if tree != repository.tree:
        raise P8PipelineError(f"external checkout tree {tree} != pin {repository.tree}")
    tracked = _git(lean_root, "status", "--porcelain", "--untracked-files=no")
    if tracked:
        raise P8PipelineError("external checkout has tracked modifications")


def _config_check(
    plan: P8Plan, acquisition: Path, manifest: P8AcquisitionManifest
) -> tuple[Path, str]:
    oai = next(item for item in manifest.repositories if item.source_id == "oai-math")
    record = next(item for item in oai.files if item.role is SourceRole.CHALLENGE_CONFIG)
    path = _read_acquired_file(acquisition, record)
    config = json.loads(path.read_text(encoding="utf-8"))
    if config.get("challenge_module") != plan.challenge.challenge_module:
        raise P8PipelineError("comparator challenge module differs from the plan")
    if config.get("solution_module") != plan.challenge.solution_module:
        raise P8PipelineError("comparator solution module differs from the plan")
    if tuple(config.get("theorem_names", ())) != (plan.challenge.challenge_theorem,):
        raise P8PipelineError("comparator theorem mapping differs from the plan")
    if set(config.get("permitted_axioms", ())) != set(plan.challenge.permitted_axioms):
        raise P8PipelineError("comparator permitted axioms differ from the plan")
    if config.get("definition_names"):
        raise P8PipelineError("P8 does not accept definition holes")
    if config.get("enable_nanoda"):
        raise P8PipelineError("P8 comparator unexpectedly enables nanoda")
    return path, _sha(path.read_bytes())


def _tool_hashes(paths: dict[str, Path]) -> dict[str, str]:
    return {name: sha256_file(path) for name, path in paths.items()}


def _build_audit_source(theorem: str) -> str:
    return f"import OAI.Geometry.Cannon.Main\n\n#check {theorem}\n#print axioms {theorem}\n"


def qualify_p8(
    repo_root: Path,
    plan_path: Path,
    sources_dir: Path,
    output_dir: Path,
    *,
    lean_root: Path,
    comparator: Path | None = None,
    lean4export: Path | None = None,
    landrun: Path | None = None,
    lake: Path | None = None,
    lean: Path | None = None,
    clean: bool = False,
    clock=datetime.now,
) -> P8ExecutionRecord:
    repo_root = repo_root.resolve()
    plan = validate_p8_plan(repo_root, plan_path)
    sources = (sources_dir if sources_dir.is_absolute() else repo_root / sources_dir).resolve()
    acquisition = _verify_acquisition(plan, sources)
    external_root = (lean_root if lean_root.is_absolute() else repo_root / lean_root).resolve()
    if not (external_root / "lean").is_dir():
        raise P8PipelineError("--lean-root must point at the external repository root")
    _verify_checkout(plan, external_root)
    _verify_toolchain(plan, external_root, sources)
    output = _ensure_output(repo_root, output_dir, label="P8 execution")
    if clean:
        _clean_owned(output, EXECUTION_OWNER, ("logs",))
    output.mkdir(parents=True, exist_ok=True)

    lake_path = _resolve_tool(repo_root, lake, "lake")
    lean_path = _resolve_tool(repo_root, lean, "lean")
    comparator_path = _resolve_tool(repo_root, comparator, "comparator")
    export_path = _resolve_tool(repo_root, lean4export, "lean4export")
    landrun_path = _resolve_tool(repo_root, landrun, "landrun")
    lake_version = _tool_version(lake_path, ("--version",), external_root)
    lean_version = _tool_version(lean_path, ("--version",), external_root)
    landrun_version = _tool_version(landrun_path, ("--version",), external_root)
    hashes = _tool_hashes(
        {
            "lake": lake_path,
            "lean": lean_path,
            "comparator": comparator_path,
            "lean4export": export_path,
            "landrun": landrun_path,
        }
    )

    oai = next(item for item in acquisition.repositories if item.source_id == "oai-math")
    challenge_record = next(item for item in oai.files if item.role is SourceRole.CHALLENGE)
    solution_record = next(item for item in oai.files if item.role is SourceRole.SOLUTION)
    model_record = next(item for item in oai.files if item.role is SourceRole.MODEL)
    challenge_path = _read_acquired_file(sources, challenge_record)
    solution_path = _read_acquired_file(sources, solution_record)
    challenge_text = challenge_path.read_text(encoding="utf-8")
    solution_text = solution_path.read_text(encoding="utf-8")
    if _sha(challenge_text.encode("utf-8")) != plan.challenge.expected_challenge_sha256:
        raise P8PipelineError("challenge SHA-256 does not match the plan")
    if _sha(solution_text.encode("utf-8")) != plan.challenge.expected_solution_sha256:
        raise P8PipelineError("solution SHA-256 does not match the plan")
    challenge_header = _theorem_header(
        challenge_text, plan.challenge.challenge_theorem.split(".")[-1]
    )
    _theorem_header(solution_text, plan.challenge.solution_theorem.split(".")[-1])
    masked = _mask_lean(challenge_text)
    sorry_spans = _spans(masked, r"\bsorry\b", "sorry")
    admit_spans = _spans(masked, r"\badmit\b", "admit")
    extra_axiom = _spans(masked, r"(?m)^\s*axiom\s+", "other")
    extra_unsafe = _spans(masked, r"\bunsafe\b", "other")
    extra_native = _spans(masked, r"\bnative_decide\b", "other")
    additional = (*admit_spans, *extra_axiom, *extra_unsafe, *extra_native)
    if len(sorry_spans) != plan.challenge.expected_placeholder_count:
        raise P8PipelineError(
            f"challenge has {len(sorry_spans)} sorry placeholders; "
            f"expected {plan.challenge.expected_placeholder_count}"
        )
    if additional:
        raise P8PipelineError(f"challenge contains unexpected placeholders: {additional!r}")
    challenge_audit = P8ChallengePlaceholderAudit(
        audit_id="",
        challenge_path=challenge_record.path,
        challenge_sha256=challenge_record.sha256,
        challenge_module=plan.challenge.challenge_module,
        challenge_theorem=plan.challenge.challenge_theorem,
        theorem_header=challenge_header,
        placeholder_state=ChallengePlaceholderState.PRESENT,
        placeholder_spans=sorry_spans,
        expected_placeholder_count=plan.challenge.expected_placeholder_count,
        additional_placeholders=(),
        interpretation=PlaceholderInterpretation.WRAPPER_ONLY,
        proof_evidence=False,
        compilation_warning=None,
        limitations=(
            "A Lean file containing sorry can compile while introducing sorryAx.",
            "This challenge wrapper is interface scope, not proof evidence.",
            "The separate solution module is audited independently.",
        ),
    )

    build_spec = plan.commands["solution_build"]
    build_cwd = external_root / build_spec.cwd
    build_env = {"PATH": f"{lake_path.parent}{os.pathsep}{os.environ.get('PATH', '')}"}
    build = _run(
        argv=(str(lake_path), *build_spec.args),
        cwd=build_cwd,
        timeout=build_spec.timeout_seconds,
        role="lake",
        tool_version=lake_version,
        env=build_env,
        log_prefix="solution-build",
    )
    _log(build, output, "solution-build")
    if build.record.returncode != 0 or build.record.timed_out:
        status = KernelStanding.TIMED_OUT if build.record.timed_out else KernelStanding.REJECTED
        solution = P8SolutionKernelResult(
            result_id="",
            solution_path=solution_record.path,
            solution_sha256=solution_record.sha256,
            solution_module=plan.challenge.solution_module,
            solution_theorem=plan.challenge.solution_theorem,
            command=build.record,
            kernel_status=status,
            theorem_signature="",
            axiom_dependencies=(),
            permitted_axioms=plan.challenge.permitted_axioms,
            dependency_status=DependencyStanding.NOT_RUN,
            unexpected_axioms=(),
            static_scan_id="",
            lean_binary_sha256=hashes["lean"],
            process_isolation="landrun_best_effort",
            limitations=("Solution build did not succeed; no proof claim is made.",),
        )
        static = _static_scan(external_root / "lean", plan.challenge.solution_module)
        solution = solution.model_copy(update={"static_scan_id": static.scan_id})
        _write_json(output / "challenge-placeholder-audit.json", challenge_audit)
        _write_json(output / "solution-kernel-result.json", solution)
        _write_json(output / "solution-dependencies.json", static)
        raise P8PipelineError("external solution build failed; see execution logs")

    static = _static_scan(external_root / "lean", plan.challenge.solution_module)
    audit_dir = external_root / "lean" / ".p8-audit"
    audit_dir.mkdir(parents=True, exist_ok=True)
    audit_file = audit_dir / "P8AxiomAudit.lean"
    audit_file.write_text(
        _build_audit_source(plan.challenge.solution_theorem),
        encoding="utf-8",
        newline="\n",
    )
    audit_spec = plan.commands["solution_audit"]
    audit_args = tuple(
        str(audit_file.relative_to(external_root / "lean")) if item == "{audit_file}" else item
        for item in audit_spec.args
    )
    try:
        audit = _run(
            argv=(str(lake_path), *audit_args),
            cwd=external_root / audit_spec.cwd,
            timeout=audit_spec.timeout_seconds,
            role="lake",
            tool_version=lake_version,
            env=build_env,
            log_prefix="axiom-audit",
        )
        _log(audit, output, "axiom-audit")
    finally:
        shutil.rmtree(audit_dir, ignore_errors=True)

    axioms = _axioms_from_log(audit.stdout + "\n" + audit.stderr)
    signature = _check_signature(audit.stdout + "\n" + audit.stderr)
    unexpected = tuple(sorted(set(axioms) - set(plan.challenge.permitted_axioms)))
    static_hits = (
        static.sorry_hits
        + static.admit_hits
        + static.custom_axiom_hits
        + static.unsafe_hits
        + static.native_decide_hits
    )
    if audit.record.returncode != 0 or audit.record.timed_out:
        kernel_status = (
            KernelStanding.TIMED_OUT if audit.record.timed_out else KernelStanding.REJECTED
        )
        dependency_status = DependencyStanding.INCONCLUSIVE
    elif unexpected or static_hits:
        kernel_status = KernelStanding.ACCEPTED
        dependency_status = DependencyStanding.FAILED
    else:
        kernel_status = KernelStanding.ACCEPTED
        dependency_status = DependencyStanding.PASSED
    solution = P8SolutionKernelResult(
        result_id="",
        solution_path=solution_record.path,
        solution_sha256=solution_record.sha256,
        solution_module=plan.challenge.solution_module,
        solution_theorem=plan.challenge.solution_theorem,
        command=audit.record,
        kernel_status=kernel_status,
        theorem_signature=signature,
        axiom_dependencies=axioms,
        permitted_axioms=plan.challenge.permitted_axioms,
        dependency_status=dependency_status,
        unexpected_axioms=unexpected,
        static_scan_id=static.scan_id,
        lean_binary_sha256=hashes["lean"],
        process_isolation="landrun_best_effort",
        limitations=(
            "Kernel acceptance is evidence for the exact Lean proposition.",
            "The audit checks OAI.CannonRelease.cannon, not the paper's theorem.",
            "Static source scanning is limited to the local OAI import closure.",
        ),
    )

    config_path, config_sha = _config_check(plan, sources, acquisition)
    status_record = _status_record(plan, sources, acquisition)
    comparator_spec = plan.commands["comparator"]
    comparator_env = {
        "COMPARATOR_LEAN4EXPORT": str(export_path),
        "COMPARATOR_LANDRUN": str(landrun_path),
        "PATH": os.pathsep.join(
            [
                str(lean_path.parent),
                str(lake_path.parent),
                str(landrun_path.parent),
                os.environ.get("PATH", ""),
            ]
        ),
    }
    comparator_run = _run(
        argv=(str(lake_path), "env", str(comparator_path), *comparator_spec.args),
        cwd=external_root / comparator_spec.cwd,
        timeout=comparator_spec.timeout_seconds,
        role="comparator",
        tool_version=f"comparator@{plan.tools.comparator_commit}",
        env=comparator_env,
        log_prefix="comparator",
        executable_path=comparator_path,
    )
    _log(comparator_run, output, "comparator")
    acceptance_phrases = tuple(
        phrase
        for phrase in (
            "Lean default kernel accepts the solution",
            "Your solution is okay!",
        )
        if phrase in comparator_run.stdout
    )
    if comparator_run.record.timed_out:
        standing = ComparatorStanding.INCONCLUSIVE
    elif comparator_run.record.returncode != 0:
        standing = ComparatorStanding.REJECTED
    elif len(acceptance_phrases) == 2:
        standing = ComparatorStanding.ACCEPTED
    else:
        standing = ComparatorStanding.INCONCLUSIVE
    comparator_result = P8ComparatorResult(
        comparator_id="",
        command=comparator_run.record,
        comparator_commit=plan.tools.comparator_commit,
        comparator_tree=plan.tools.comparator_tree,
        lean4export_commit=plan.tools.lean4export_commit,
        comparator_binary_sha256=hashes["comparator"],
        lean4export_binary_sha256=hashes["lean4export"],
        landrun_binary_sha256=hashes["landrun"],
        landrun_version=landrun_version,
        config_path=config_path.relative_to(sources).as_posix(),
        config_sha256=config_sha,
        challenge_module=plan.challenge.challenge_module,
        solution_module=plan.challenge.solution_module,
        theorem_names=(plan.challenge.challenge_theorem,),
        standing=standing,
        acceptance_phrases=acceptance_phrases,
        status_record_id=status_record.status_record_id,
        status_record_used_as_substitute=False,
        limitations=(
            "Comparator acceptance is evidence for its implemented relationship.",
            "It does not establish natural-language or historical equivalence.",
            "The status CSV row is corroborating provenance, not the execution.",
            "landrun used --best-effort on this host; see the command log.",
        ),
    )
    warning = None
    if "declaration uses `sorry`" in comparator_run.stdout + comparator_run.stderr:
        warning = "declaration uses `sorry` in the challenge wrapper"
    audit_payload = challenge_audit.model_dump(mode="json")
    audit_payload["audit_id"] = ""
    audit_payload["compilation_warning"] = warning
    challenge_audit = P8ChallengePlaceholderAudit.model_validate(audit_payload)
    execution = P8ExecutionRecord(
        execution_id="",
        plan_id=plan.plan_id,
        acquisition_id=acquisition.acquisition_id,
        challenge_audit=challenge_audit,
        solution=solution,
        static_scan=static,
        comparator=comparator_result,
        status_record=status_record,
        commands=(build.record, audit.record, comparator_run.record),
        mathematical_executions=2,
        comparator_executions=1,
        notebook_executions=0,
        generated_at=clock(UTC),
        limitations=(
            "One external solution build, one axiom audit, and one comparator run were performed.",
            "No retry was attempted.",
            "The external checkout was pinned to the declared commit.",
        ),
    )
    _write_json(output / "challenge-placeholder-audit.json", challenge_audit)
    _write_json(output / "solution-kernel-result.json", solution)
    _write_json(output / "solution-dependencies.json", static)
    _write_json(output / "comparator-result.json", comparator_result)
    _write_json(output / "comparator-status-record.json", status_record)
    _write_json(output / "execution-record.json", execution)
    _write_json(
        output / "execution-counts.json",
        P8ExecutionCounts(
            external_solution_builds=1,
            external_axiom_audits=1,
            comparator_executions=1,
            notebook_executions=0,
        ),
    )
    _write_json(
        output / "tool-versions.json",
        {
            "lean": lean_version,
            "lake": lake_version,
            "landrun": landrun_version,
            "comparator_commit": plan.tools.comparator_commit,
            "comparator_tree": plan.tools.comparator_tree,
            "lean4export_commit": plan.tools.lean4export_commit,
            "lean4export_tag": plan.tools.lean4export_tag,
            "binary_sha256": hashes,
            "model_source_sha256": model_record.sha256,
        },
    )
    _write_json(
        output / "environment.json",
        {
            "platform": os.name,
            "cwd": str(external_root),
            "network_expected": False,
            "process_isolation": "landrun --best-effort",
            "python": os.sys.version.split()[0],
        },
    )
    owned = sorted(
        path.relative_to(output).as_posix()
        for path in output.rglob("*")
        if path.is_file() and path.name != EXECUTION_OWNER
    )
    _write_json(
        output / EXECUTION_OWNER,
        P8StageOwner(stage="execution", owned_files=tuple(owned)),
    )
    if solution.kernel_status is not KernelStanding.ACCEPTED:
        raise P8PipelineError("external solution theorem was not kernel-accepted")
    if solution.dependency_status is not DependencyStanding.PASSED:
        raise P8PipelineError("external solution dependency audit did not pass")
    if comparator_result.standing is not ComparatorStanding.ACCEPTED:
        raise P8PipelineError("external comparator did not accept the solution")
    return execution
