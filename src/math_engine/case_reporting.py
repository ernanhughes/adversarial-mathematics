"""Output handling for generic case runs.

The P2 bundle owns only the files listed in its owner manifest. Cleanup never
removes arbitrary user files.
"""

from __future__ import annotations

import contextlib
import json
from pathlib import Path

from pydantic import BaseModel

from math_engine.canonical import safe_relative_path
from math_engine.cases import CaseManifest
from math_engine.models import QualificationReport
from math_engine.reporting import render_markdown

OWNER_FILE = ".p2-bundle-owner.json"
ROOT_FILES = (
    "report.json",
    "report.md",
    "capabilities.json",
    "case-manifest.snapshot.json",
    "execution-map.json",
)
PARITY_FILE = "parity-report.json"
PROTECTED_OUTPUT_DIRS = (
    "artifacts/math01",
    "artifacts/math01-r3",
    "artifacts/math01-r4",
)


class CaseOutputError(ValueError):
    """Raised when a P2 output path or ownership record is unsafe."""


def ensure_case_output(repo_root: Path, output_dir: Path) -> Path:
    """Resolve an output directory inside the repository and outside evidence."""

    root = repo_root.resolve()
    resolved = output_dir if output_dir.is_absolute() else root / output_dir
    resolved = resolved.resolve()
    if resolved == root:
        raise CaseOutputError("case output must be a dedicated subdirectory")
    if root not in resolved.parents:
        raise CaseOutputError("case output must remain inside the repository")
    for protected in PROTECTED_OUTPUT_DIRS:
        protected_path = (root / protected).resolve()
        if resolved == protected_path or protected_path in resolved.parents:
            raise CaseOutputError(
                f"case output may not be written under protected evidence path {protected}"
            )
    return resolved


def _write_json(path: Path, value: BaseModel | list[dict[str, object]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = value.model_dump(mode="json") if isinstance(value, BaseModel) else value
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(
        json.dumps(payload, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    temporary.replace(path)


def _read_owned_files(output_dir: Path) -> tuple[str, ...]:
    owner = output_dir / OWNER_FILE
    if not owner.is_file():
        return ()
    try:
        payload = json.loads(owner.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise CaseOutputError(f"cannot read P2 owner manifest: {exc}") from exc
    files = payload.get("owned_files")
    if not isinstance(files, list) or not all(isinstance(item, str) for item in files):
        raise CaseOutputError("P2 owner manifest has an invalid owned_files list")
    return tuple(files)


def clean_case_bundle(output_dir: Path) -> None:
    """Remove only files owned by a previous P2 case run."""

    if not output_dir.is_dir():
        return
    for relative in _read_owned_files(output_dir):
        safe = safe_relative_path(relative)
        candidate = (output_dir / safe).resolve()
        root = output_dir.resolve()
        if candidate != root and root not in candidate.parents:
            raise CaseOutputError("owned file escapes the P2 output bundle")
        if candidate.is_file():
            candidate.unlink()
    for name in (*ROOT_FILES, PARITY_FILE):
        (output_dir / name).unlink(missing_ok=True)
    (output_dir / OWNER_FILE).unlink(missing_ok=True)
    for subdirectory in ("claims", "results"):
        directory = output_dir / subdirectory
        if directory.is_dir():
            with contextlib.suppress(OSError):
                directory.rmdir()


def render_case_markdown(report: QualificationReport) -> str:
    markdown = render_markdown(report)
    _, _, rest = markdown.partition("\n")
    return f"# {report.investigation_id} qualification report\n{rest}"


def write_case_bundle(
    report: QualificationReport,
    manifest: CaseManifest,
    execution_map: BaseModel,
    output_dir: Path,
    *,
    clean: bool = False,
) -> None:
    """Write the complete P2 bundle after the report has validated."""

    if clean:
        clean_case_bundle(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    owned: list[str] = []
    _write_json(output_dir / "report.json", report)
    (output_dir / "report.md").write_text(
        render_case_markdown(report), encoding="utf-8"
    )
    _write_json(
        output_dir / "capabilities.json",
        [item.model_dump(mode="json") for item in report.capabilities],
    )
    _write_json(output_dir / "case-manifest.snapshot.json", manifest)
    _write_json(output_dir / "execution-map.json", execution_map)
    owned.extend(ROOT_FILES)

    for claim in report.claims:
        relative = f"claims/{claim.claim_id}-{claim.version}.json"
        _write_json(output_dir / relative, claim)
        owned.append(relative)
    for result in report.results:
        relative = f"results/{result.result_id}.json"
        _write_json(output_dir / relative, result)
        owned.append(relative)

    owner = {
        "schema_version": "math-case-bundle-owner-v1",
        "owned_files": sorted(owned),
        "classification": "P2 execution bundle; not a validation dossier",
    }
    _write_json(output_dir / OWNER_FILE, owner)
