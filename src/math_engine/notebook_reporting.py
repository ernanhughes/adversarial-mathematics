"""P4 notebook index, Markdown report, owned output, and verification."""

from __future__ import annotations

import contextlib
import hashlib
import json
import re
import shutil
import tempfile
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from pydantic import field_validator, model_validator

from math_engine.canonical import (
    canonical_json,
    content_hash,
    derived_id,
    is_sha256,
    safe_relative_path,
)
from math_engine.dossier_reporting import DossierIndex
from math_engine.dossiers import ConclusionStatus
from math_engine.models import FrozenModel
from math_engine.notebook_execution import (
    ExecutedNotebook,
    NotebookExecutionError,
    NotebookExecutionRecord,
    canonical_executed_hash,
    execute_notebook,
)
from math_engine.notebook_plans import NotebookPlan, load_validated_plan
from math_engine.notebook_policy import CODE_ROLES, audit_code_cells
from math_engine.notebook_projection import (
    P3_R1_PHRASE,
    NotebookProjection,
    build_projection,
    load_verified_p3_bundle,
    p3_r1_scoping_violations,
    projection_bytes,
)
from math_engine.notebook_rendering import RenderedNotebook, render_notebook

OWNER_FILE = "p4-bundle-owner.json"
LEGACY_OWNER_FILE = ".p4-bundle-owner.json"
ROOT_FILES = (
    "notebook-plan.snapshot.json",
    "notebook-data.json",
    "notebook-index.json",
    "notebook-execution.json",
    "notebook-report.md",
)
PROTECTED_OUTPUT_DIRS = (
    "artifacts/math01",
    "artifacts/math01-r3",
    "artifacts/math01-r4",
    "artifacts/history",
)
DETERMINISM_CHECKS = (
    "Source notebook rendered twice: byte-identical.",
    "Notebook data snapshot rendered twice: byte-identical.",
    "Execution record classification: actual Python-kernel execution.",
    "Mathematical adapters invoked by notebook execution: 0.",
)
_FIXED_NOTEBOOK_METADATA = {
    "kernelspec": {
        "display_name": "Python 3",
        "language": "python",
        "name": "python3",
    },
    "language_info": {"name": "python"},
}
_ABSOLUTE_OUTPUT_PATTERNS = (
    re.compile(r"[A-Za-z]:[\\/]"),
    re.compile(r"file://"),
    re.compile(r"/(?:home|Users|tmp|var|opt)/"),
)


class NotebookOutputError(ValueError):
    """Raised when P4 output or verification is unsafe."""


class NotebookCaseSummary(FrozenModel):
    case_id: str
    dossier_id: str
    dossier_content_hash: str
    claim_role: str
    conclusion_status: ConclusionStatus
    supporting_result_ids: tuple[str, ...]
    supporting_audit_ids: tuple[str, ...]
    correspondence_statuses: tuple[str, ...]
    unresolved_obligations: tuple[str, ...]

    @field_validator("case_id", "dossier_id", "claim_role")
    @classmethod
    def _non_empty(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("notebook case summary fields must be non-empty")
        return value

    @field_validator("dossier_content_hash")
    @classmethod
    def _hash(cls, value: str) -> str:
        if not is_sha256(value):
            raise ValueError("dossier content hash must be lowercase SHA-256")
        return value


class NotebookCellRef(FrozenModel):
    cell_id: str
    cell_type: Literal["markdown", "code"]
    role: str

    @field_validator("cell_id", "role")
    @classmethod
    def _non_empty(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("notebook cell reference fields must be non-empty")
        return value


class NotebookCellCounts(FrozenModel):
    total: int
    markdown: int
    code: int

    @field_validator("total", "markdown", "code")
    @classmethod
    def _non_negative(cls, value: int) -> int:
        if isinstance(value, bool) or value < 0:
            raise ValueError("cell counts must be non-negative integers")
        return value

    @model_validator(mode="after")
    def _sum(self) -> NotebookCellCounts:
        if self.markdown + self.code != self.total:
            raise ValueError("cell counts must sum to the total")
        return self


class NotebookBundleOwner(FrozenModel):
    schema_version: Literal["math-notebook-bundle-owner-v1"] = (
        "math-notebook-bundle-owner-v1"
    )
    owned_files: tuple[str, ...]
    classification: Literal[
        "P4 notebook bundle; reader-facing projection over a P3 dossier bundle"
    ] = "P4 notebook bundle; reader-facing projection over a P3 dossier bundle"

    @field_validator("owned_files")
    @classmethod
    def _owned_files(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if not value:
            raise ValueError("owner manifest needs at least one owned file")
        if len(value) != len(set(value)):
            raise ValueError("owner manifest owned files must be unique")
        return tuple(safe_relative_path(item) for item in value)

    @model_validator(mode="after")
    def _sorted(self) -> NotebookBundleOwner:
        if self.owned_files != tuple(sorted(self.owned_files)):
            raise ValueError("owner manifest owned files must be sorted")
        return self


class NotebookIndex(FrozenModel):
    schema_version: Literal["math-notebook-index-v1"] = "math-notebook-index-v1"
    index_id: str = ""
    classification: Literal["reader-facing-projection-not-new-evidence"] = (
        "reader-facing-projection-not-new-evidence"
    )
    plan_id: str
    plan_content_hash: str
    p3_plan_id: str
    p3_plan_content_hash: str
    p3_index_id: str
    p3_index_content_hash: str
    p2_manifest_id: str
    p2_execution_map_id: str
    p2_report_sha256: str
    projection_id: str
    projection_content_hash: str
    notebook_data_sha256: str
    source_notebook_sha256: str
    executed_notebook_sha256: str
    canonical_executed_sha256: str
    execution_record_id: str
    execution_record_sha256: str
    execution_status: Literal["succeeded"] = "succeeded"
    kernel_name: str
    cells_executed: int
    cell_counts: NotebookCellCounts
    cells: tuple[NotebookCellRef, ...]
    cases: tuple[NotebookCaseSummary, ...]
    generated_at: datetime
    limitations: tuple[str, ...] = ()
    provenance: tuple[str, ...] = ()

    @field_validator(
        "plan_id",
        "p3_plan_id",
        "p3_index_id",
        "p2_manifest_id",
        "p2_execution_map_id",
        "projection_id",
        "execution_record_id",
        "kernel_name",
    )
    @classmethod
    def _non_empty(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("notebook index identity fields must be non-empty")
        return value

    @field_validator(
        "plan_content_hash",
        "p3_plan_content_hash",
        "p3_index_content_hash",
        "p2_report_sha256",
        "projection_content_hash",
        "notebook_data_sha256",
        "source_notebook_sha256",
        "executed_notebook_sha256",
        "canonical_executed_sha256",
        "execution_record_sha256",
    )
    @classmethod
    def _hash(cls, value: str) -> str:
        if not is_sha256(value):
            raise ValueError("notebook index hashes must be lowercase SHA-256")
        return value

    @field_validator("cells_executed")
    @classmethod
    def _cells_executed(cls, value: int) -> int:
        if isinstance(value, bool) or value <= 0:
            raise ValueError("cells_executed must be positive")
        return value

    def semantic_payload(self) -> dict[str, object]:
        return self.model_dump(
            mode="json",
            exclude={
                "index_id",
                "generated_at",
                "execution_record_sha256",
            },
        )

    @property
    def semantic_id(self) -> str:
        return derived_id("notebook-index", self.semantic_payload())

    @property
    def content_hash(self) -> str:
        return content_hash(self)

    @model_validator(mode="after")
    def _validate_index(self) -> NotebookIndex:
        expected = self.semantic_id
        if self.index_id and self.index_id != expected:
            raise ValueError("index_id does not match semantic identity")
        object.__setattr__(self, "index_id", expected)
        if not self.cases:
            raise ValueError("notebook index needs at least one case")
        case_ids = [item.case_id for item in self.cases]
        if len(case_ids) != len(set(case_ids)):
            raise ValueError("notebook index case IDs must be unique")
        cell_ids = [item.cell_id for item in self.cells]
        if len(cell_ids) != len(set(cell_ids)):
            raise ValueError("notebook index cell IDs must be unique")
        if self.cell_counts.total != len(self.cells):
            raise ValueError("notebook index cell count does not match its cells")
        return self


def ensure_notebook_output(
    repo_root: Path, output_dir: Path, *, dossier_bundle: Path | None = None
) -> Path:
    root = repo_root.resolve()
    path = output_dir if output_dir.is_absolute() else root / output_dir
    path = path.resolve()
    if path == root or root not in path.parents:
        raise NotebookOutputError(
            "notebook output must be a dedicated repository subdirectory"
        )
    for protected in (*PROTECTED_OUTPUT_DIRS, ".git"):
        protected_path = (root / protected).resolve()
        if path == protected_path or protected_path in path.parents:
            raise NotebookOutputError(
                f"notebook output may not be written under {protected}"
            )
    if path.exists() and not path.is_dir():
        raise NotebookOutputError("notebook output path exists and is not a directory")
    if dossier_bundle is not None:
        dossier = (
            dossier_bundle
            if dossier_bundle.is_absolute()
            else root / dossier_bundle
        )
        dossier = dossier.resolve()
        if path == dossier or dossier in path.parents:
            raise NotebookOutputError("notebook output may not contain the P3 bundle")
        if path in dossier.parents:
            raise NotebookOutputError("notebook output may not be inside the P3 bundle")
    return path


def _write_json(path: Path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = value.model_dump(mode="json") if hasattr(value, "model_dump") else value
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(
        json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    temporary.replace(path)


def _read_owned_files(output_dir: Path) -> tuple[str, ...]:
    owner = output_dir / OWNER_FILE
    if not owner.is_file():
        return ()
    try:
        payload = NotebookBundleOwner.model_validate_json(
            owner.read_text(encoding="utf-8")
        )
    except (OSError, ValueError) as exc:
        raise NotebookOutputError(f"cannot read P4 owner manifest: {exc}") from exc
    return payload.owned_files


def clean_notebook_bundle(
    output_dir: Path, *, plan: NotebookPlan | None = None
) -> None:
    if not output_dir.is_dir():
        return
    for relative in _read_owned_files(output_dir):
        safe = safe_relative_path(relative)
        candidate = (output_dir / safe).resolve()
        root = output_dir.resolve()
        if candidate != root and root not in candidate.parents:
            raise NotebookOutputError("owned file escapes the P4 bundle")
        if candidate.is_file():
            candidate.unlink()
    for name in (*ROOT_FILES, OWNER_FILE, LEGACY_OWNER_FILE):
        (output_dir / name).unlink(missing_ok=True)
    if plan is not None:
        (output_dir / _source_name(plan)).unlink(missing_ok=True)
        (output_dir / _executed_name(plan)).unlink(missing_ok=True)
    with contextlib.suppress(OSError):
        output_dir.rmdir()


def _source_name(plan: NotebookPlan) -> str:
    return plan.output_filename


def _executed_name(plan: NotebookPlan) -> str:
    path = Path(plan.output_filename)
    return f"{path.stem}.executed{path.suffix}"


def _expected_owned_files(plan: NotebookPlan) -> tuple[str, ...]:
    return tuple(
        sorted(
            (
                "notebook-plan.snapshot.json",
                "notebook-data.json",
                _source_name(plan),
                _executed_name(plan),
                "notebook-execution.json",
                "notebook-index.json",
                "notebook-report.md",
            )
        )
    )


def _case_summaries(projection: NotebookProjection) -> tuple[NotebookCaseSummary, ...]:
    return tuple(
        NotebookCaseSummary(
            case_id=case.case_id,
            dossier_id=case.dossier_id,
            dossier_content_hash=case.dossier_content_hash,
            claim_role=case.claim_role.value,
            conclusion_status=case.conclusion.status,
            supporting_result_ids=case.conclusion.supporting_result_ids,
            supporting_audit_ids=case.conclusion.supporting_audit_ids,
            correspondence_statuses=tuple(
                audit.status.value for audit in case.correspondence_audits
            ),
            unresolved_obligations=case.conclusion.unresolved_obligations,
        )
        for case in projection.cases
    )


def build_index(
    plan: NotebookPlan,
    projection: NotebookProjection,
    rendered: RenderedNotebook,
    execution: ExecutedNotebook,
    p3_index: DossierIndex,
    *,
    generated_at: datetime,
) -> NotebookIndex:
    source_sha256 = hashlib.sha256(rendered.source_bytes).hexdigest()
    if execution.record.source_notebook_sha256 != source_sha256:
        raise NotebookOutputError("execution record source hash does not match rendering")
    if execution.record.notebook_data_sha256 != rendered.data_sha256:
        raise NotebookOutputError("execution record data hash does not match rendering")
    markdown = sum(1 for cell in rendered.notebook.cells if cell.cell_type == "markdown")
    code = sum(1 for cell in rendered.notebook.cells if cell.cell_type == "code")
    if execution.record.cells_executed != code:
        raise NotebookOutputError("execution record code-cell count does not match")
    cells = tuple(
        NotebookCellRef(
            cell_id=cell.id,
            cell_type=cell.cell_type,
            role=role,
        )
        for cell, (cell_id, role) in zip(
            rendered.notebook.cells, rendered.cell_roles, strict=True
        )
        if cell.id == cell_id
    )
    if len(cells) != len(rendered.notebook.cells):
        raise NotebookOutputError("rendered cell IDs do not match the cell roles")
    return NotebookIndex(
        index_id="",
        plan_id=plan.plan_id,
        plan_content_hash=plan.content_hash,
        p3_plan_id=projection.p3_plan_id,
        p3_plan_content_hash=projection.p3_plan_content_hash,
        p3_index_id=projection.p3_index_id,
        p3_index_content_hash=projection.p3_index_content_hash,
        p2_manifest_id=projection.p2_manifest_id,
        p2_execution_map_id=projection.p2_execution_map_id,
        p2_report_sha256=projection.p2_report_sha256,
        projection_id=projection.projection_id,
        projection_content_hash=projection.content_hash,
        notebook_data_sha256=rendered.data_sha256,
        source_notebook_sha256=source_sha256,
        executed_notebook_sha256=execution.executed_sha256,
        canonical_executed_sha256=execution.canonical_sha256,
        execution_record_id=execution.record.execution_record_id,
        execution_record_sha256=execution.record.content_hash,
        execution_status=execution.record.status,
        kernel_name=execution.record.kernel_name,
        cells_executed=execution.record.cells_executed,
        cell_counts=NotebookCellCounts(total=len(cells), markdown=markdown, code=code),
        cells=cells,
        cases=_case_summaries(projection),
        generated_at=generated_at,
        limitations=plan.limitations,
        provenance=(
            f"p3-index:{p3_index.index_id}",
            f"p3-plan:{projection.p3_plan_id}",
            f"projection:{projection.projection_id}",
            "classification:reader-facing-projection-not-new-evidence",
        ),
    )


def render_notebook_report(
    plan: NotebookPlan,
    projection: NotebookProjection,
    rendered: RenderedNotebook,
    execution: ExecutedNotebook,
    index: NotebookIndex,
    p3_index: DossierIndex,
) -> str:
    role_counts = Counter(role for _, role in rendered.cell_roles)
    role_rows = [
        [role, count, ", ".join(
            cell_id
            for cell_id, cell_role in rendered.cell_roles
            if cell_role == role
        )]
        for role, count in sorted(role_counts.items())
    ]
    lines = [
        "# P4 investigation notebook report",
        "",
        "This companion report describes the notebook projection. It does not "
        "independently rewrite the mathematical conclusion.",
        "",
        "## Input P3 bundle",
        "",
        f"- P3 dossier-plan: `{projection.p3_plan_id}`",
        f"- P3 dossier-plan content hash: `{projection.p3_plan_content_hash}`",
        f"- P3 dossier index: `{projection.p3_index_id}`",
        f"- P3 dossier index content hash: `{projection.p3_index_content_hash}`",
        f"- P2 case manifest: `{projection.p2_manifest_id}`",
        f"- P2 execution map: `{projection.p2_execution_map_id}`",
        f"- P2 source report SHA-256: `{projection.p2_report_sha256}`",
        "",
        "## Notebook identity",
        "",
        f"- Notebook plan: `{plan.plan_id}`",
        f"- Notebook plan content hash: `{plan.content_hash}`",
        f"- Notebook projection: `{projection.projection_id}`",
        f"- Projection content hash: `{projection.content_hash}`",
        f"- Notebook data SHA-256: `{rendered.data_sha256}`",
        f"- Source notebook SHA-256: `{index.source_notebook_sha256}`",
        f"- Executed notebook SHA-256: `{index.executed_notebook_sha256}`",
        f"- Canonical executed semantic SHA-256: "
        f"`{index.canonical_executed_sha256}`",
        f"- Execution record: `{index.execution_record_id}`",
        f"- Execution record SHA-256: `{index.execution_record_sha256}`",
        f"- Notebook index: `{index.index_id}`",
        f"- Cells: {index.cell_counts.total} "
        f"({index.cell_counts.markdown} Markdown, "
        f"{index.cell_counts.code} code)",
        "",
    ]
    if projection.manuscript_reference is not None:
        reference = projection.manuscript_reference
        lines.extend(
            [
                "## Manuscript reference",
                "",
                f"- Reference: `{reference.reference_id}`",
                f"- Reference content hash: `{reference.content_hash}`",
                f"- Chapter: `{reference.chapter_path}`",
                f"- Canonical derivation: `{reference.derivation_id}`",
                f"- Canonical derivation SHA-256: "
                f"`{reference.derivation_sha256}`",
                "",
            ]
        )
    lines.extend(
        [
            "## Cell counts by role",
            "",
            "| Role | Cells | Cell IDs |",
            "| --- | --- | --- |",
        ]
    )
    for role, count, cell_ids in role_rows:
        lines.append(f"| `{role}` | {count} | {cell_ids} |")
    lines.extend(
        [
            "",
            "## Execution",
            "",
            f"- Status: `{execution.record.status}`",
            f"- Classification: `{execution.record.classification}`",
            f"- Kernel: `{execution.record.kernel_name}`",
            f"- Code cells executed: {execution.record.cells_executed}",
            f"- Timeout: {execution.record.timeout_seconds} seconds",
            f"- Retries: {execution.record.retries}",
            f"- Mathematical adapters invoked: "
            f"{execution.record.mathematical_adapters_invoked}",
            f"- Network used: {execution.record.network_used}",
            f"- Shell used: {execution.record.shell_used}",
        ]
    )
    for name in (
        "python",
        "implementation",
        "ipykernel",
        "nbclient",
        "nbformat",
        "jupyter_client",
    ):
        if name in execution.record.environment:
            lines.append(
                f"- {name}: `{execution.record.environment[name]}`"
            )
    lines.extend(
        [
            "",
            "## Conclusions copied from P3",
            "",
            "| Case | Dossier | Claim role | Conclusion | Supporting results | "
            "Supporting audits | Correspondence | Unresolved obligations |",
            "| --- | --- | --- | --- | --- | --- | --- | --- |",
        ]
    )
    for case in index.cases:
        lines.append(
            f"| `{case.case_id}` | `{case.dossier_id}` | `{case.claim_role}` | "
            f"`{case.conclusion_status.value}` | "
            f"{', '.join(case.supporting_result_ids) or 'none'} | "
            f"{', '.join(case.supporting_audit_ids) or 'none'} | "
            f"{', '.join(case.correspondence_statuses) or 'none'} | "
            f"{len(case.unresolved_obligations)} |"
        )
    lines.extend(
        [
            "",
            "## Integrity checks",
            "",
            "- The P3 bundle was independently verified before projection.",
            "- The notebook data snapshot is SHA-256-bound in the integrity cell.",
            "- The source notebook was reconstructed byte-for-byte from the exact "
            "P3 projection.",
            "- The executed notebook retains only deterministic stdout outputs.",
            "- Trusted code-cell roles are exactly `integrity` and `summary`.",
            "- The forbidden-operation audit passed.",
            "- P4 performed zero mathematical executions.",
            "",
            "## Determinism checks",
            "",
        ]
    )
    lines.extend(f"- {item}" for item in DETERMINISM_CHECKS)
    lines.extend(
        [
            "",
            "## Limitations",
            "",
        ]
    )
    lines.extend(f"- {item}" for item in plan.limitations)
    lines.extend(f"- P3 index: {item}" for item in projection.p3_index_limitations)
    lines.extend(
        [
            "",
            "## Reproduction",
            "",
            "```bash",
            "uv run math-engine notebook validate "
            "experiments/relativity/notebooks/math01.notebook-plan.json",
            "uv run math-engine notebook build "
            "experiments/relativity/notebooks/math01.notebook-plan.json "
            "--dossier-bundle .ci/math-val01-p3 --clean "
            "--output .ci/math-val01-p4",
            "uv run math-engine notebook verify .ci/math-val01-p4 "
            "--dossier-bundle .ci/math-val01-p3",
            "uv run python scripts/ci_math_val01_p4_consistency.py "
            "--dossier-bundle .ci/math-val01-p3 "
            "--notebook-bundle .ci/math-val01-p4",
            "```",
            "",
        ]
    )
    return "\n".join(lines)


def _stage_bundle(
    staged: Path,
    plan: NotebookPlan,
    projection: NotebookProjection,
    rendered: RenderedNotebook,
    execution: ExecutedNotebook,
    index: NotebookIndex,
    report_text: str,
) -> None:
    staged.mkdir(parents=True, exist_ok=True)
    _write_json(staged / "notebook-plan.snapshot.json", plan)
    (staged / "notebook-data.json").write_bytes(rendered.data_bytes)
    (staged / _source_name(plan)).write_bytes(rendered.source_bytes)
    (staged / _executed_name(plan)).write_bytes(execution.executed_bytes)
    _write_json(staged / "notebook-execution.json", execution.record)
    _write_json(staged / "notebook-index.json", index)
    (staged / "notebook-report.md").write_bytes(report_text.encode("utf-8"))
    owner = NotebookBundleOwner(owned_files=_expected_owned_files(plan))
    _write_json(staged / OWNER_FILE, owner)


def _publish(
    staged: Path, output: Path, *, clean: bool, plan: NotebookPlan
) -> None:
    output.parent.mkdir(parents=True, exist_ok=True)
    if clean:
        clean_notebook_bundle(output, plan=plan)
    else:
        (output / "notebook-index.json").unlink(missing_ok=True)
        (output / OWNER_FILE).unlink(missing_ok=True)
        (output / LEGACY_OWNER_FILE).unlink(missing_ok=True)
    output.mkdir(parents=True, exist_ok=True)
    staged_files = sorted(
        path for path in staged.iterdir() if path.is_file()
    )
    ordered = [
        path
        for path in staged_files
        if path.name not in {"notebook-index.json", OWNER_FILE}
    ]
    ordered.extend(
        path
        for path in staged_files
        if path.name == "notebook-index.json"
    )
    ordered.extend(path for path in staged_files if path.name == OWNER_FILE)
    copied: list[Path] = []
    try:
        for path in ordered:
            target = output / path.name
            shutil.copy2(path, target)
            copied.append(target)
    except Exception:
        for path in copied:
            with contextlib.suppress(OSError):
                path.unlink()
        raise


def write_notebook_bundle(
    repo_root: Path,
    dossier_bundle: Path,
    output_dir: Path,
    plan: NotebookPlan,
    projection: NotebookProjection,
    rendered: RenderedNotebook,
    execution: ExecutedNotebook,
    *,
    plan_path: Path,
    clean: bool = False,
    clock=datetime.now,
) -> NotebookIndex:
    output = ensure_notebook_output(
        repo_root, output_dir, dossier_bundle=dossier_bundle
    )
    p3 = load_verified_p3_bundle(repo_root, dossier_bundle)
    index = build_index(
        plan,
        projection,
        rendered,
        execution,
        p3.index,
        generated_at=clock(UTC),
    )
    report_text = render_notebook_report(
        plan,
        projection,
        rendered,
        execution,
        index,
        p3.index,
    )
    output.parent.mkdir(parents=True, exist_ok=True)
    staged = Path(tempfile.mkdtemp(prefix=".p4-stage-", dir=output.parent))
    try:
        _stage_bundle(
            staged,
            plan,
            projection,
            rendered,
            execution,
            index,
            report_text,
        )
        verify_notebook_bundle(
            repo_root,
            staged,
            dossier_bundle=dossier_bundle,
            plan_path=plan_path,
            reexecute=False,
        )
        _publish(staged, output, clean=clean, plan=plan)
    finally:
        shutil.rmtree(staged, ignore_errors=True)
    return index


def _validate_executed_outputs(source, executed) -> None:
    if len(source.cells) != len(executed.cells):
        raise NotebookOutputError("executed notebook cell count changed")
    if dict(source.metadata) != _FIXED_NOTEBOOK_METADATA:
        raise NotebookOutputError("source notebook metadata is not fixed")
    if dict(executed.metadata) != _FIXED_NOTEBOOK_METADATA:
        raise NotebookOutputError("executed notebook metadata is not fixed")
    if source.nbformat != 4 or source.nbformat_minor != 5:
        raise NotebookOutputError("source notebook format is not nbformat 4.5")
    if executed.nbformat != 4 or executed.nbformat_minor != 5:
        raise NotebookOutputError("executed notebook format is not nbformat 4.5")
    expected_code_count = 0
    for original, cell in zip(source.cells, executed.cells, strict=True):
        if cell.cell_type != original.cell_type:
            raise NotebookOutputError("executed notebook cell type changed")
        if cell.id != original.id:
            raise NotebookOutputError("executed notebook cell ID changed")
        if cell.source != original.source:
            raise NotebookOutputError("executed notebook cell source changed")
        if cell.cell_type == "markdown":
            if cell.metadata != {}:
                raise NotebookOutputError("markdown cell metadata is not fixed")
            if getattr(cell, "attachments", None):
                raise NotebookOutputError("markdown attachments are not allowed")
            continue
        if cell.cell_type != "code":
            raise NotebookOutputError("unexpected executed cell type")
        expected_code_count += 1
        role = original.metadata.get("p4_role")
        if role not in CODE_ROLES:
            raise NotebookOutputError("untrusted executed code-cell role")
        if cell.metadata != {"p4_role": role}:
            raise NotebookOutputError("executed code-cell metadata is not fixed")
        if cell.execution_count != expected_code_count:
            raise NotebookOutputError("execution count is not deterministic")
        if not cell.outputs:
            raise NotebookOutputError("executed code cell has no output")
        for output in cell.outputs:
            if output.output_type != "stream":
                raise NotebookOutputError("unexpected executed output type")
            if output.name != "stdout":
                raise NotebookOutputError("unexpected executed stream name")
            text = str(output.text)
            if not text.strip():
                raise NotebookOutputError("executed stdout output is empty")
            if "\x1b[" in text:
                raise NotebookOutputError("executed output contains control sequences")
            for pattern in _ABSOLUTE_OUTPUT_PATTERNS:
                if pattern.search(text):
                    raise NotebookOutputError(
                        "executed output contains an absolute machine path"
                    )
    if expected_code_count != len(CODE_ROLES):
        raise NotebookOutputError("unexpected number of executed code cells")


def _summary_output_lines(executed) -> tuple[str, ...]:
    lines: list[str] = []
    for cell in executed.cells:
        if cell.cell_type != "code" or cell.metadata.get("p4_role") != "summary":
            continue
        for output in cell.outputs:
            if output.output_type == "stream" and output.name == "stdout":
                lines.extend(str(output.text).splitlines())
    return tuple(lines)


def _expected_summary_lines(projection: NotebookProjection) -> tuple[str, ...]:
    lines: list[str] = []
    for case in projection.cases:
        systems = sorted({item.system for item in case.evidence})
        correspondence = (
            ", ".join(
                audit.status.value for audit in case.correspondence_audits
            )
            or "none"
        )
        supporting_results = ", ".join(
            case.conclusion.supporting_result_ids
        ) or "none"
        supporting_audits = ", ".join(
            case.conclusion.supporting_audit_ids
        ) or "none"
        lines.append(
            f"{case.case_id} | {case.claim_role.value} | "
            f"{case.conclusion.status.value} | {case.dossier_id} | "
            f"{supporting_results} | {supporting_audits} | "
            f"{systems} | {correspondence} | "
            f"{len(case.conclusion.unresolved_obligations)}"
        )
    return tuple(lines)


def _check_index_against_projection(
    index: NotebookIndex,
    projection: NotebookProjection,
    rendered: RenderedNotebook,
    execution: ExecutedNotebook,
    p3: object,
) -> None:
    if index.plan_id != projection.plan_id:
        raise NotebookOutputError("notebook index plan ID mismatch")
    if index.p3_plan_id != projection.p3_plan_id:
        raise NotebookOutputError("notebook index P3 plan mismatch")
    if index.p3_plan_content_hash != projection.p3_plan_content_hash:
        raise NotebookOutputError("notebook index P3 plan hash mismatch")
    if index.p3_index_id != projection.p3_index_id:
        raise NotebookOutputError("notebook index P3 index mismatch")
    if index.p3_index_content_hash != projection.p3_index_content_hash:
        raise NotebookOutputError("notebook index P3 index hash mismatch")
    if index.p2_manifest_id != projection.p2_manifest_id:
        raise NotebookOutputError("notebook index P2 manifest mismatch")
    if index.p2_execution_map_id != projection.p2_execution_map_id:
        raise NotebookOutputError("notebook index P2 execution map mismatch")
    if index.p2_report_sha256 != projection.p2_report_sha256:
        raise NotebookOutputError("notebook index P2 report hash mismatch")
    if index.projection_id != projection.projection_id:
        raise NotebookOutputError("notebook index projection mismatch")
    if index.projection_content_hash != projection.content_hash:
        raise NotebookOutputError("notebook index projection hash mismatch")
    if index.notebook_data_sha256 != rendered.data_sha256:
        raise NotebookOutputError("notebook index data hash mismatch")
    if index.source_notebook_sha256 != hashlib.sha256(
        rendered.source_bytes
    ).hexdigest():
        raise NotebookOutputError("notebook index source hash mismatch")
    if index.executed_notebook_sha256 != execution.executed_sha256:
        raise NotebookOutputError("notebook index executed hash mismatch")
    if index.canonical_executed_sha256 != execution.canonical_sha256:
        raise NotebookOutputError("notebook index canonical hash mismatch")
    if index.execution_record_id != execution.record.execution_record_id:
        raise NotebookOutputError("notebook index execution record ID mismatch")
    if index.execution_record_sha256 != execution.record.content_hash:
        raise NotebookOutputError("notebook index execution record hash mismatch")
    if index.execution_status != execution.record.status:
        raise NotebookOutputError("notebook index execution status mismatch")
    if index.kernel_name != execution.record.kernel_name:
        raise NotebookOutputError("notebook index kernel mismatch")
    if index.cells_executed != execution.record.cells_executed:
        raise NotebookOutputError("notebook index executed-cell count mismatch")
    if index.cell_counts.total != len(rendered.notebook.cells):
        raise NotebookOutputError("notebook index total-cell count mismatch")
    if index.cell_counts.markdown != sum(
        1 for cell in rendered.notebook.cells if cell.cell_type == "markdown"
    ):
        raise NotebookOutputError("notebook index Markdown-cell count mismatch")
    if index.cell_counts.code != sum(
        1 for cell in rendered.notebook.cells if cell.cell_type == "code"
    ):
        raise NotebookOutputError("notebook index code-cell count mismatch")
    expected_cells = tuple(
        NotebookCellRef(cell_id=cell.id, cell_type=cell.cell_type, role=role)
        for cell, (cell_id, role) in zip(
            rendered.notebook.cells, rendered.cell_roles, strict=True
        )
        if cell.id == cell_id
    )
    if index.cells != expected_cells:
        raise NotebookOutputError("notebook index cells do not match rendering")
    if index.cases != _case_summaries(projection):
        raise NotebookOutputError("notebook index cases do not match projection")
    if index.limitations != projection.limitations:
        raise NotebookOutputError("notebook index limitations mismatch")
    if p3.index_id != projection.p3_index_id:
        raise NotebookOutputError("P3 index changed during notebook verification")


def verify_notebook_bundle(
    repo_root: Path,
    bundle_dir: Path,
    *,
    dossier_bundle: Path,
    plan_path: Path,
    reexecute: bool = True,
) -> NotebookIndex:
    """Independently verify a P4 bundle against its exact P3 input and plan."""

    bundle = bundle_dir if bundle_dir.is_absolute() else repo_root / bundle_dir
    bundle = bundle.resolve()
    root = repo_root.resolve()
    if bundle == root or root not in bundle.parents:
        raise NotebookOutputError("notebook bundle must be inside the repository")
    if not bundle.is_dir():
        raise NotebookOutputError("notebook bundle does not exist")

    p3 = load_verified_p3_bundle(repo_root, dossier_bundle)
    try:
        committed_plan = load_validated_plan(repo_root, plan_path)
        snapshot_plan = NotebookPlan.model_validate_json(
            (bundle / "notebook-plan.snapshot.json").read_text(encoding="utf-8")
        )
        index = NotebookIndex.model_validate_json(
            (bundle / "notebook-index.json").read_text(encoding="utf-8")
        )
        projection = NotebookProjection.model_validate_json(
            (bundle / "notebook-data.json").read_text(encoding="utf-8")
        )
        execution_record = NotebookExecutionRecord.model_validate_json(
            (bundle / "notebook-execution.json").read_text(encoding="utf-8")
        )
        owner = NotebookBundleOwner.model_validate_json(
            (bundle / OWNER_FILE).read_text(encoding="utf-8")
        )
        if (bundle / LEGACY_OWNER_FILE).exists():
            raise NotebookOutputError(
                "legacy hidden owner manifest is not permitted"
            )
    except (OSError, ValueError) as exc:
        raise NotebookOutputError(f"cannot load the P4 bundle: {exc}") from exc

    if snapshot_plan != committed_plan:
        raise NotebookOutputError(
            "notebook plan snapshot does not match the committed plan"
        )
    if canonical_json(snapshot_plan.model_dump(mode="json")) != canonical_json(
        committed_plan.model_dump(mode="json")
    ):
        raise NotebookOutputError(
            "notebook plan snapshot is not canonical with the committed plan"
        )
    plan = committed_plan
    expected_owned_files = _expected_owned_files(plan)
    if owner.owned_files != expected_owned_files:
        raise NotebookOutputError("owner manifest does not list the exact bundle files")
    for relative in owner.owned_files:
        safe = safe_relative_path(relative)
        if not (bundle / safe).is_file():
            raise NotebookOutputError(
                f"owner manifest references a missing file: {relative}"
            )

    if index.plan_id != plan.plan_id:
        raise NotebookOutputError("notebook index plan ID does not match the plan")
    if index.plan_content_hash != plan.content_hash:
        raise NotebookOutputError("notebook index plan hash does not match the plan")

    expected_projection = build_projection(plan, p3)
    if projection.projection_id != expected_projection.projection_id:
        raise NotebookOutputError("projection ID does not match the P3 bundle")
    if projection.content_hash != expected_projection.content_hash:
        raise NotebookOutputError("projection hash does not match the P3 bundle")
    if projection_bytes(expected_projection) != (
        bundle / "notebook-data.json"
    ).read_bytes():
        raise NotebookOutputError("notebook data snapshot drift")

    expected_rendered = render_notebook(plan, expected_projection)
    source_bytes = (bundle / _source_name(plan)).read_bytes()
    if source_bytes != expected_rendered.source_bytes:
        raise NotebookOutputError("source notebook does not match trusted rendering")
    if hashlib.sha256(source_bytes).hexdigest() != index.source_notebook_sha256:
        raise NotebookOutputError("source notebook hash mismatch")

    try:
        import nbformat
    except ImportError as exc:  # pragma: no cover
        raise NotebookOutputError("nbformat is unavailable") from exc
    try:
        source_notebook = nbformat.reads(source_bytes.decode("utf-8"), as_version=4)
        executed_notebook = nbformat.reads(
            (bundle / _executed_name(plan)).read_text(encoding="utf-8"),
            as_version=4,
        )
    except Exception as exc:
        raise NotebookOutputError(f"cannot read notebooks: {exc}") from exc

    data_bytes = (bundle / "notebook-data.json").read_bytes()
    if hashlib.sha256(data_bytes).hexdigest() != index.notebook_data_sha256:
        raise NotebookOutputError("notebook data hash mismatch")
    if data_bytes != expected_rendered.data_bytes:
        raise NotebookOutputError("notebook data does not match trusted rendering")
    executed_bytes = (bundle / _executed_name(plan)).read_bytes()
    if hashlib.sha256(executed_bytes).hexdigest() != index.executed_notebook_sha256:
        raise NotebookOutputError("executed notebook hash mismatch")
    if canonical_executed_hash(executed_notebook) != index.canonical_executed_sha256:
        raise NotebookOutputError("canonical executed hash mismatch")
    if execution_record.source_notebook_sha256 != index.source_notebook_sha256:
        raise NotebookOutputError("execution source hash mismatch")
    if execution_record.notebook_data_sha256 != index.notebook_data_sha256:
        raise NotebookOutputError("execution data hash mismatch")
    if execution_record.executed_notebook_sha256 != index.executed_notebook_sha256:
        raise NotebookOutputError("execution output hash mismatch")
    if execution_record.canonical_executed_sha256 != index.canonical_executed_sha256:
        raise NotebookOutputError("execution canonical hash mismatch")
    if execution_record.execution_record_id != index.execution_record_id:
        raise NotebookOutputError("execution record ID mismatch")
    if execution_record.content_hash != index.execution_record_sha256:
        raise NotebookOutputError("execution record hash mismatch")
    if execution_record.status != "succeeded" or execution_record.errors:
        raise NotebookOutputError("notebook execution did not succeed cleanly")
    if execution_record.retries != 0:
        raise NotebookOutputError("notebook execution used a retry")
    if execution_record.mathematical_adapters_invoked != 0:
        raise NotebookOutputError("notebook execution invoked a mathematical adapter")
    if execution_record.network_used or execution_record.shell_used:
        raise NotebookOutputError("notebook execution used network or shell access")
    if execution_record.cells_executed != index.cells_executed:
        raise NotebookOutputError("execution record cell count mismatch")
    if execution_record.kernel_name != plan.execution_policy.kernel_name:
        raise NotebookOutputError("execution record kernel does not match the plan")
    if execution_record.timeout_seconds != plan.execution_policy.timeout_seconds:
        raise NotebookOutputError("execution record timeout does not match the plan")

    source_errors = audit_code_cells(source_notebook)
    executed_errors = audit_code_cells(executed_notebook)
    if source_errors or executed_errors:
        raise NotebookOutputError(
            "forbidden code-cell operation: "
            + "; ".join((*source_errors, *executed_errors))
        )
    _validate_executed_outputs(source_notebook, executed_notebook)
    if _summary_output_lines(executed_notebook) != _expected_summary_lines(
        expected_projection
    ):
        raise NotebookOutputError("executed summary output does not match P3")
    if p3_r1_scoping_violations(expected_projection):
        raise NotebookOutputError("P3-R1 limitation scoping violation")
    global_roles = {
        "title",
        "manuscript_reference",
        "reading_guide",
        "integrity_intro",
        "summary",
        "cross_system",
        "negative_control",
        "open_obligations",
        "provenance",
    }
    for cell, (_cell_id, role) in zip(
        source_notebook.cells, expected_rendered.cell_roles, strict=True
    ):
        if role in global_roles and P3_R1_PHRASE in cell.source:
            raise NotebookOutputError(
                "P3-R1 phrase escaped into a global notebook cell"
            )

    _check_index_against_projection(
        index,
        expected_projection,
        expected_rendered,
        _replace_execution_hashes(execution_record),
        p3.index,
    )
    if index.plan_content_hash != plan.content_hash:
        raise NotebookOutputError("notebook index plan hash mismatch")
    if index.limitations != plan.limitations:
        raise NotebookOutputError("notebook index plan limitations mismatch")
    expected_report = render_notebook_report(
        plan,
        expected_projection,
        expected_rendered,
        _replace_execution_hashes(execution_record),
        index,
        p3.index,
    )
    if (bundle / "notebook-report.md").read_bytes() != expected_report.encode("utf-8"):
        raise NotebookOutputError("notebook report does not match trusted rendering")

    if reexecute:
        import tempfile

        with tempfile.TemporaryDirectory(prefix="math-p4-verify-") as directory:
            workdir = Path(directory)
            (workdir / "notebook-data.json").write_bytes(
                (bundle / "notebook-data.json").read_bytes()
            )
            try:
                reexecution = execute_notebook(plan, source_bytes, workdir)
            except NotebookExecutionError as exc:
                raise NotebookOutputError(
                    f"independent notebook re-execution failed: {exc}"
                ) from exc
        if reexecution.canonical_sha256 != index.canonical_executed_sha256:
            raise NotebookOutputError(
                "independent notebook re-execution changed canonical outputs"
            )
        if _summary_output_lines(reexecution.notebook) != _summary_output_lines(
            executed_notebook
        ):
            raise NotebookOutputError(
                "independent notebook re-execution changed summary output"
            )
    return index


def _replace_execution_hashes(record: NotebookExecutionRecord) -> ExecutedNotebook:
    """Reconstruct the execution value object from its verified record."""

    return ExecutedNotebook(
        notebook=None,
        executed_bytes=b"",
        executed_sha256=record.executed_notebook_sha256,
        canonical_sha256=record.canonical_executed_sha256,
        record=record,
    )
