"""P5 qualification index, report, owned bundle, and independent verification."""

from __future__ import annotations

import contextlib
import hashlib
import json
import shutil
import tempfile
from dataclasses import dataclass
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
    sha256_bytes,
)
from math_engine.dossiers import ConclusionStatus
from math_engine.external_notebook import (
    DATA_FILE,
    RenderedExternalNotebook,
    render_external_notebook,
)
from math_engine.external_qualification import (
    ExternalQualificationError,
    VerifiedExternalPilot,
    load_validated_external_pilot,
)
from math_engine.external_sources import (
    ExternalNotebookProjection,
    ExternalPilotPlan,
    SourceIntegrityDimensions,
    SourceProcessingStatus,
    external_projection_bytes,
)
from math_engine.models import FrozenModel
from math_engine.notebook_execution import (
    ExecutedNotebook,
    NotebookExecutionError,
    NotebookExecutionRecord,
    canonical_executed_hash,
    execute_notebook,
)
from math_engine.notebook_policy import audit_code_cells
from math_engine.notebook_reporting import (
    NotebookCellCounts,
    NotebookCellRef,
    NotebookOutputError,
    _replace_execution_hashes,
    _validate_executed_outputs,
    ensure_notebook_output,
)

OWNER_FILE = "p5-bundle-owner.json"
ROOT_FILES = (
    "pilot-plan.snapshot.json",
    "dossier.json",
    "dependency-graph.json",
    "invalidation-projection.json",
    "qualification-index.json",
    "qualification-report.md",
    DATA_FILE,
    "notebook-execution.json",
)


def _executed_name(filename: str) -> str:
    path = Path(filename)
    return f"{path.stem}.executed{path.suffix}"


PROTECTED_OUTPUT_DIRS = (
    "artifacts/math01",
    "artifacts/math01-r3",
    "artifacts/math01-r4",
    "artifacts/history",
)


class ExternalOutputError(ValueError):
    """Raised when a P5 bundle is unsafe or inconsistent."""


class ExternalBundleOwner(FrozenModel):
    schema_version: Literal["math-p5-bundle-owner-v1"] = "math-p5-bundle-owner-v1"
    owned_files: tuple[str, ...]
    classification: Literal[
        "P5 external-source bundle; projection over a qualified external source"
    ] = "P5 external-source bundle; projection over a qualified external source"

    @field_validator("owned_files")
    @classmethod
    def _files(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if not value or len(value) != len(set(value)):
            raise ValueError("P5 owner files must be unique and non-empty")
        return tuple(safe_relative_path(item) for item in value)

    @model_validator(mode="after")
    def _sorted(self) -> ExternalBundleOwner:
        if self.owned_files != tuple(sorted(self.owned_files)):
            raise ValueError("P5 owner files must be sorted")
        return self


class ExternalQualificationIndex(FrozenModel):
    schema_version: Literal["math-external-qualification-index-v2"] = (
        "math-external-qualification-index-v2"
    )
    index_id: str = ""
    classification: Literal["external-source-projection-not-new-evidence"] = (
        "external-source-projection-not-new-evidence"
    )
    plan_id: str
    plan_content_hash: str
    investigation_id: str
    pilot_id: str
    source_manifest_id: str
    source_manifest_sha256: str
    source_artifact_id: str
    upstream_file_sha1: str
    parent_file_sha256: str
    page_capture_sha256: str
    transcription_sha256: str
    normalized_sha256: str
    source_page: str
    source_pdf_page_index: int
    span_id: str
    claim_id: str
    claim_version: str
    claim_fingerprint: str
    communication_id: str
    profile_id: str
    formalization_scope_id: str
    review_set_id: str
    revision_ledger_id: str
    revision_status: Literal["active", "inactive"]
    repair_plan_id: str
    repair_proposal_ids: tuple[str, ...]
    dossier_id: str
    dossier_content_hash: str
    dossier_conclusion: ConclusionStatus
    dependency_graph_id: str
    invalidation_projection_id: str
    invalidation_status: Literal["current", "stale"]
    notebook_plan_id: str
    notebook_plan_content_hash: str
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
    source_processing_status: SourceProcessingStatus
    bundle_integrity: Literal["verified"] = "verified"
    integrity: SourceIntegrityDimensions
    mathematical_conclusion: ConclusionStatus
    limitations: tuple[str, ...] = ()
    provenance: tuple[str, ...] = ()
    generated_at: datetime

    @field_validator(
        "plan_id",
        "investigation_id",
        "pilot_id",
        "source_manifest_id",
        "source_artifact_id",
        "source_page",
        "span_id",
        "claim_id",
        "claim_version",
        "communication_id",
        "profile_id",
        "formalization_scope_id",
        "review_set_id",
        "revision_ledger_id",
        "repair_plan_id",
        "dossier_id",
        "dependency_graph_id",
        "invalidation_projection_id",
        "notebook_plan_id",
        "execution_record_id",
        "kernel_name",
    )
    @classmethod
    def _non_empty(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("P5 index identity fields must be non-empty")
        return value

    @field_validator(
        "plan_content_hash",
        "source_manifest_sha256",
        "parent_file_sha256",
        "page_capture_sha256",
        "transcription_sha256",
        "normalized_sha256",
        "claim_fingerprint",
        "dossier_content_hash",
        "notebook_plan_content_hash",
        "notebook_data_sha256",
        "source_notebook_sha256",
        "executed_notebook_sha256",
        "canonical_executed_sha256",
        "execution_record_sha256",
    )
    @classmethod
    def _hash(cls, value: str) -> str:
        if not is_sha256(value):
            raise ValueError("P5 index hashes must be lowercase SHA-256")
        return value

    @field_validator("upstream_file_sha1")
    @classmethod
    def _sha1(cls, value: str) -> str:
        if len(value) != 40 or any(char not in "0123456789abcdef" for char in value):
            raise ValueError("P5 upstream SHA-1 must be lowercase 40-hex")
        return value

    @field_validator("source_pdf_page_index")
    @classmethod
    def _page_index(cls, value: int) -> int:
        if isinstance(value, bool) or value <= 0:
            raise ValueError("P5 source PDF page index must be positive")
        return value

    @field_validator("cells_executed")
    @classmethod
    def _cells(cls, value: int) -> int:
        if isinstance(value, bool) or value <= 0:
            raise ValueError("P5 cells_executed must be positive")
        return value

    def semantic_payload(self) -> dict[str, object]:
        return self.model_dump(
            mode="json",
            exclude={"index_id", "generated_at", "execution_record_sha256"},
        )

    @property
    def semantic_id(self) -> str:
        return derived_id("external-index", self.semantic_payload())

    @property
    def content_hash(self) -> str:
        return content_hash(self)

    @model_validator(mode="after")
    def _id(self) -> ExternalQualificationIndex:
        expected = self.semantic_id
        if self.index_id and self.index_id != expected:
            raise ValueError("index_id does not match semantic identity")
        object.__setattr__(self, "index_id", expected)
        if self.cell_counts.total != len(self.cells):
            raise ValueError("cell count does not match cells")
        return self


@dataclass(frozen=True)
class ExternalBuild:
    pilot: VerifiedExternalPilot
    projection: ExternalNotebookProjection
    rendered: RenderedExternalNotebook
    execution: ExecutedNotebook
    index: ExternalQualificationIndex


def ensure_external_output(repo_root: Path, output_dir: Path, *, source_dir: Path) -> Path:
    try:
        path = ensure_notebook_output(repo_root, output_dir, dossier_bundle=source_dir)
    except NotebookOutputError as exc:
        raise ExternalOutputError(str(exc)) from exc
    return path


def _write_json(path: Path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = value.model_dump(mode="json") if hasattr(value, "model_dump") else value
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_bytes(
        (json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False) + "\n").encode("utf-8")
    )
    temporary.replace(path)


def _expected_bundle_files(pilot: VerifiedExternalPilot) -> tuple[str, ...]:
    source = pilot.source
    raw_name = Path(source.artifact.snapshot_path).name
    names = (
        "pilot-plan.snapshot.json",
        "source/source-manifest.json",
        "source/normalized-source.txt",
        f"source/{raw_name}",
        f"source/{Path(source.transcription.transcription_path).name}",
        f"source/{Path(source.upstream.rights_notice_path).name}",
        "source/source-spans.json",
        "source/source-claim.json",
        "source/communication.json",
        "source/profile.json",
        "source/formalization-scope.json",
        "source/review-records.json",
        "source/revision-ledger.json",
        "source/repair-plan.json",
        "source/notebook-plan.json",
        "dossier.json",
        "dependency-graph.json",
        "invalidation-projection.json",
        "qualification-index.json",
        "qualification-report.md",
        DATA_FILE,
        pilot.notebook_plan.output_filename,
        f"{Path(pilot.notebook_plan.output_filename).stem}.executed{Path(pilot.notebook_plan.output_filename).suffix}",
        "notebook-execution.json",
    )
    return tuple(sorted(names))


def _read_bundle_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def _model_bytes(value) -> bytes:
    return (
        json.dumps(
            value.model_dump(mode="json"),
            indent=2,
            sort_keys=True,
            ensure_ascii=False,
        )
        + "\n"
    ).encode("utf-8")


def build_external_projection(pilot: VerifiedExternalPilot) -> ExternalNotebookProjection:
    return ExternalNotebookProjection(
        projection_id="",
        plan_id=pilot.plan.plan_id,
        pilot_id=pilot.plan.pilot_id,
        source=pilot.source,
        span=pilot.span,
        claim=pilot.claim,
        selected_interpretation=next(
            (
                item
                for item in pilot.communication.interpretations
                if item.interpretation_id == pilot.communication.selected_interpretation_id
            ),
            None,
        ),
        normalizations=pilot.communication.claim_normalizations,
        profile=pilot.profile,
        formalization_scope=pilot.formalization_scope,
        review_records=pilot.review_records,
        revision_ledger=pilot.revision_ledger,
        repair_plan=pilot.repair_plan,
        dossier_id=pilot.dossier.dossier_id,
        dossier_content_hash=pilot.dossier.content_hash,
        conclusion=pilot.dossier.conclusion,
        dependency_graph=pilot.dependency_graph,
        invalidation=pilot.invalidation,
        source_processing_status=pilot.source_processing_status,
        integrity=pilot.integrity,
        limitations=(
            *pilot.plan.limitations,
            *pilot.source.limitations,
            "The notebook is a projection of validated records; it does not create evidence.",
        ),
        provenance=(
            *pilot.plan.provenance,
            f"source:{pilot.source.source_manifest_id}",
            f"claim:{pilot.claim.fingerprint}",
            f"dossier:{pilot.dossier.dossier_id}",
            "notebook:external-source-projection",
        ),
    )


def _report(
    pilot: VerifiedExternalPilot,
    projection: ExternalNotebookProjection,
    rendered: RenderedExternalNotebook,
    execution: ExecutedNotebook,
    index: ExternalQualificationIndex,
) -> str:
    formal_kind = (
        pilot.formalization_scope.formal_claim_kind.value
        if pilot.formalization_scope.formal_claim_kind
        else "none"
    )
    integrity = projection.integrity
    source = pilot.source
    lines = [
        "# MATH-VAL01-P5 external-source qualification report",
        "",
        "This report is a projection of the committed P5 records. It does not "
        "rewrite the mathematical conclusion and does not create evidence.",
        "",
        "## Pilot and plan",
        "",
        f"- Investigation: `{pilot.plan.investigation_id}`",
        f"- Pilot: `{pilot.plan.pilot_id}`",
        f"- External pilot plan: `{pilot.plan.plan_id}`",
        f"- Plan content hash: `{pilot.plan.content_hash}`",
        f"- Source manifest: `{source.source_manifest_id}`",
        f"- Source span: `{pilot.span.external_span_id}`",
        f"- Claim: `{pilot.claim.claim_id}@{pilot.claim.version}`",
        f"- Claim fingerprint: `{pilot.claim.fingerprint}`",
        f"- Dossier: `{pilot.dossier.dossier_id}`",
        f"- Dossier content hash: `{pilot.dossier.content_hash}`",
        "",
        "## Upstream source",
        "",
        f"- Authority: {source.upstream.authority}",
        f"- File page: {source.upstream.file_page_url}",
        f"- File-page revision: `{source.upstream.file_page_revision_id}` "
        f"({source.upstream.file_page_revision_timestamp.isoformat()})",
        f"- File revision timestamp: {source.upstream.file_revision_timestamp.isoformat()}",
        f"- Internet Archive item: `{source.upstream.ia_identifier}`",
        f"- Revision kind: `{source.upstream.revision.kind.value}`",
        f"- File SHA-1: `{source.upstream.file_sha1}`",
        f"- File SHA-256: `{source.upstream.file_sha256}`",
        f"- File bytes / pages: {source.upstream.file_byte_length} / {source.upstream.page_count}",
        f"- Parent bytes committed: {source.upstream.parent_bytes_committed}",
        f"- Exact page: printed p. {source.upstream.printed_page}; "
        f"PDF page {source.upstream.page_index}",
        f"- Filename note: {source.upstream.filename_note}",
        "",
        "### Rights assessment",
        "",
        f"- Work: {source.upstream.rights.work_title}",
        f"- Translator: {source.upstream.rights.translator} "
        f"(died {source.upstream.rights.translator_death_date})",
        f"- Publication date: {source.upstream.rights.publication_date}",
        f"- Public-domain basis: {source.upstream.rights.public_domain_basis}",
        f"- Scan rights basis: {source.upstream.rights.scan_rights_basis}",
        f"- Transcription rights basis: {source.upstream.rights.transcription_rights_basis}",
        f"- Project redistribution decision: "
        f"`{source.upstream.rights.project_redistribution_decision.value}`",
        f"- Redistribution scope: {source.upstream.rights.redistribution_scope}",
        f"- Jurisdiction: {source.upstream.rights.jurisdiction}",
        f"- Disclaimer: {source.upstream.rights.disclaimer}",
        "",
        "## Capture, transcription, normalization, and span",
        "",
        f"- Page capture: `{source.artifact.snapshot_path}`",
        f"- Capture kind: `{source.capture.capture_kind}`",
        f"- Capture media type: `{source.capture.media_type}`",
        f"- Capture bytes: {source.capture.byte_length}",
        f"- Page capture SHA-256: `{source.capture.page_capture_sha256}`",
        f"- Capture method: `{source.capture.acquisition_method}` "
        f"({source.capture.tool} {source.capture.tool_version})",
        f"- Capture bytes stored: {source.capture.capture_bytes_stored}",
        f"- Transcription: `{source.transcription.transcription_path}`",
        f"- Transcription SHA-256: `{source.transcription.transcription_sha256}`",
        f"- Transcription bytes: {source.transcription.transcription_byte_length}",
        f"- Transcription method: `{source.transcription.transcription_method}`",
        f"- Text origin: `{source.transcription.text_origin.value}`",
        f"- OCR standing: `{source.transcription.ocr_standing.value}`",
        f"- Translation: `{source.transcription.translation_standing.method.value}` / "
        f"`{source.transcription.translation_standing.review_standing.value}`",
        f"- Normalized source: `{source.normalized.normalized_text_path}`",
        f"- Normalized SHA-256: `{source.normalized.normalized_sha256}`",
        f"- Normalization policy: {source.normalized.normalization_policy}",
        f"- Span page / PDF page: {pilot.span.page} / {pilot.span.pdf_page_index}",
        f"- Span offsets: `{pilot.span.start_offset}..{pilot.span.end_offset}`",
        f"- Span parent SHA-256: `{pilot.span.parent_file_sha256}`",
        f"- Span page SHA-256: `{pilot.span.page_capture_sha256}`",
        f"- Span transcription SHA-256: `{pilot.span.transcription_sha256}`",
        "",
        "### Extraction lineage",
        "",
        "| Step | Operation | Input SHA-256 | Output SHA-256 | Tool | Locator |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for step in source.lineage.steps:
        lines.append(
            f"| {step.sequence} | `{step.operation.value}` | "
            f"`{step.input_sha256 or 'external input'}` | `{step.output_sha256}` | "
            f"`{step.tool} {step.tool_version}` | {step.locator or 'none'} |"
        )
    lines.extend(
        [
            "",
            "## Integrity dimensions",
            "",
            "These are separate dimensions. Passing one does not pass another.",
            "",
            "| Dimension | Standing | Meaning |",
            "| --- | --- | --- |",
            f"| Bundle integrity | `{index.bundle_integrity}` | "
            "The staged bundle was reconstructed and verified before publication. |",
            f"| Capture integrity | `{integrity.capture_integrity.value}` | "
            "The committed page image matches its recorded SHA-256 and byte length. |",
            f"| Transcription integrity | `{integrity.transcription_integrity.value}` | "
            "The committed transcription matches its recorded SHA-256; normalized "
            "text and span hashes are internally consistent. |",
            f"| Transcription fidelity to capture | "
            f"`{integrity.transcription_fidelity_to_capture.value}` | "
            "No independent comparison of the manual transcription with the page "
            "image is recorded. |",
            f"| Upstream source fidelity | "
            f"`{integrity.upstream_source_fidelity.value}` | "
            "The full parent scan is not committed and page derivation is not "
            "replayed in CI. |",
            f"| Statement correspondence | "
            f"`{integrity.statement_correspondence.value}` | "
            "The canonical formulation is a project-authored interpretation, "
            "not a source quotation. |",
            f"| Semantic equivalence | `{integrity.semantic_equivalence}` | "
            "No semantic-equivalence proof or audit exists. |",
            "",
            "## Formalization scope",
            "",
            f"- Scope: `{pilot.formalization_scope.scope.value}`",
            f"- Formal claim kind: `{formal_kind}`",
            f"- Proof status: `{pilot.formalization_scope.proof_status.value}`",
            f"- Proof system: `{pilot.formalization_scope.proof_system or 'none'}`",
            f"- Relationship: {pilot.formalization_scope.relationship_to_external_claim}",
            "",
            "## Reviews",
            "",
            "| Dimension | Outcome | Method | Reviewer type | Automation | Human inspected |",
            "| --- | --- | --- | --- | --- | --- |",
        ]
    )
    for review in pilot.review_records.reviews:
        lines.append(
            f"| `{review.dimension.value}` | `{review.outcome.value}` | "
            f"`{review.method}` | `{review.reviewer_type.value}` | "
            f"`{review.automation_assistance.value}` | {review.human_inspected} |"
        )
    lines.extend(
        [
            "",
            "## Revision ledger",
            "",
            f"- Ledger: `{pilot.revision_ledger.ledger_id}`",
            f"- Current status: `{pilot.revision_ledger.current_status}`",
            "",
            "| Sequence | Event | Rationale |",
            "| --- | --- | --- |",
        ]
    )
    for event in pilot.revision_ledger.events:
        lines.append(f"| {event.sequence} | `{event.event_type.value}` | {event.rationale} |")
    lines.extend(
        [
            "",
            "## Repairs",
            "",
        ]
    )
    if not pilot.repair_plan.proposals:
        lines.extend(
            [
                "No repair is proposed. The source states a classical theorem; "
                "P5 does not invent a defect.",
                "",
            ]
        )
    else:
        for proposal in pilot.repair_plan.proposals:
            lines.append(
                f"- `{proposal.proposal_id}`: `{proposal.status.value}`, "
                f"`{proposal.delta.direction}`, changed fields: "
                f"{', '.join(proposal.delta.changed_fields) or 'none'}"
            )
        lines.append("")
    lines.extend(
        [
            "## Source processing and mathematical conclusion",
            "",
            f"- Source processing: `{projection.source_processing_status.value}`",
            f"- Bundle integrity: `{index.bundle_integrity}`",
            f"- Capture integrity: `{integrity.capture_integrity.value}`",
            f"- Transcription integrity: `{integrity.transcription_integrity.value}`",
            f"- Transcription fidelity to capture: "
            f"`{integrity.transcription_fidelity_to_capture.value}`",
            f"- Upstream source fidelity: `{integrity.upstream_source_fidelity.value}`",
            f"- Statement correspondence: `{integrity.statement_correspondence.value}`",
            f"- Semantic equivalence: `{integrity.semantic_equivalence}`",
            f"- Mathematical conclusion: `{pilot.dossier.conclusion.status.value}`",
            f"- Supporting results: "
            f"{', '.join(pilot.dossier.conclusion.supporting_result_ids) or 'none'}",
            f"- Supporting audits: "
            f"{', '.join(pilot.dossier.conclusion.supporting_audit_ids) or 'none'}",
            "",
            "Source integrity is not mathematical truth. The mathematical conclusion "
            "is copied from the validation dossier. No review, source capture, or "
            "repair record upgrades it.",
            "",
            "## Dependency status",
            "",
            f"- Graph: `{pilot.dependency_graph.graph_id}`",
            f"- Nodes/edges: {len(pilot.dependency_graph.nodes)} / "
            f"{len(pilot.dependency_graph.edges)}",
            f"- Invalidation: `{pilot.invalidation.status}`",
            "",
            "## Notebook identity",
            "",
            f"- Notebook plan: `{pilot.notebook_plan.notebook_plan_id}`",
            f"- Projection: `{projection.projection_id}`",
            f"- Notebook data SHA-256: `{rendered.data_sha256}`",
            f"- Source notebook SHA-256: `{index.source_notebook_sha256}`",
            f"- Executed notebook SHA-256: `{index.executed_notebook_sha256}`",
            f"- Canonical executed SHA-256: `{index.canonical_executed_sha256}`",
            f"- Execution record: `{execution.record.execution_record_id}`",
            f"- Cells: {index.cell_counts.total} "
            f"({index.cell_counts.markdown} Markdown, {index.cell_counts.code} code)",
            "",
            "## Limitations",
            "",
        ]
    )
    lines.extend(f"- {item}" for item in projection.limitations)
    lines.extend(
        [
            "",
            "## Reproduction",
            "",
            "```bash",
            "uv run python scripts/generate_math_val01_p5_fixtures.py --check",
            "uv run math-engine external validate experiments/external/euclid-i47/pilot-plan.json",
            "uv run math-engine external build "
            "experiments/external/euclid-i47/pilot-plan.json --clean "
            "--output .ci/math-val01-p5",
            "uv run math-engine external verify .ci/math-val01-p5 "
            "--plan experiments/external/euclid-i47/pilot-plan.json",
            "```",
            "",
        ]
    )
    return "\n".join(lines)


def _proposal_ids(pilot: VerifiedExternalPilot) -> tuple[str, ...]:
    return tuple(item.proposal_id for item in pilot.repair_plan.proposals)


def build_index(
    pilot: VerifiedExternalPilot,
    projection: ExternalNotebookProjection,
    rendered: RenderedExternalNotebook,
    execution: ExecutedNotebook,
    *,
    generated_at: datetime,
) -> ExternalQualificationIndex:
    source_sha = sha256_bytes(pilot.artifact_bytes[pilot.plan.source_manifest_path])
    source_notebook_sha = hashlib.sha256(rendered.source_bytes).hexdigest()
    markdown = sum(1 for cell in rendered.notebook.cells if cell.cell_type == "markdown")
    code = sum(1 for cell in rendered.notebook.cells if cell.cell_type == "code")
    cells = tuple(
        NotebookCellRef(cell_id=cell.id, cell_type=cell.cell_type, role=role)
        for cell, (cell_id, role) in zip(rendered.notebook.cells, rendered.cell_roles, strict=True)
        if cell.id == cell_id
    )
    if len(cells) != len(rendered.notebook.cells):
        raise ExternalOutputError("P5 notebook cell IDs drifted")
    if execution.record.cells_executed != code:
        raise ExternalOutputError("P5 execution code-cell count drifted")
    return ExternalQualificationIndex(
        index_id="",
        plan_id=pilot.plan.plan_id,
        plan_content_hash=pilot.plan.content_hash,
        investigation_id=pilot.plan.investigation_id,
        pilot_id=pilot.plan.pilot_id,
        source_manifest_id=pilot.source.source_manifest_id,
        source_manifest_sha256=source_sha,
        source_artifact_id=pilot.source.artifact.artifact_id,
        upstream_file_sha1=pilot.source.upstream.file_sha1,
        parent_file_sha256=pilot.source.upstream.file_sha256,
        page_capture_sha256=pilot.source.capture.page_capture_sha256,
        transcription_sha256=pilot.source.transcription.transcription_sha256,
        normalized_sha256=pilot.source.normalized.normalized_sha256,
        source_page=pilot.source.upstream.printed_page,
        source_pdf_page_index=pilot.source.upstream.page_index,
        span_id=pilot.span.external_span_id,
        claim_id=pilot.claim.claim_id,
        claim_version=pilot.claim.version,
        claim_fingerprint=pilot.claim.fingerprint,
        communication_id=pilot.communication.communication_id,
        profile_id=pilot.profile.profile_id,
        formalization_scope_id=pilot.formalization_scope.formalization_scope_id,
        review_set_id=pilot.review_records.review_set_id,
        revision_ledger_id=pilot.revision_ledger.ledger_id,
        revision_status=pilot.revision_ledger.current_status,
        repair_plan_id=pilot.repair_plan.repair_plan_id,
        repair_proposal_ids=_proposal_ids(pilot),
        dossier_id=pilot.dossier.dossier_id,
        dossier_content_hash=pilot.dossier.content_hash,
        dossier_conclusion=pilot.dossier.conclusion.status,
        dependency_graph_id=pilot.dependency_graph.graph_id,
        invalidation_projection_id=pilot.invalidation.projection_id,
        invalidation_status=pilot.invalidation.status,
        notebook_plan_id=pilot.notebook_plan.notebook_plan_id,
        notebook_plan_content_hash=pilot.notebook_plan.content_hash,
        notebook_data_sha256=rendered.data_sha256,
        source_notebook_sha256=source_notebook_sha,
        executed_notebook_sha256=execution.executed_sha256,
        canonical_executed_sha256=execution.canonical_sha256,
        execution_record_id=execution.record.execution_record_id,
        execution_record_sha256=execution.record.content_hash,
        execution_status=execution.record.status,
        kernel_name=execution.record.kernel_name,
        cells_executed=execution.record.cells_executed,
        cell_counts=NotebookCellCounts(total=len(cells), markdown=markdown, code=code),
        cells=cells,
        source_processing_status=projection.source_processing_status,
        bundle_integrity="verified",
        integrity=projection.integrity,
        mathematical_conclusion=pilot.dossier.conclusion.status,
        limitations=projection.limitations,
        provenance=(
            f"pilot:{pilot.plan.pilot_id}",
            f"source:{pilot.source.source_manifest_id}",
            f"upstream:{pilot.source.upstream.file_sha256}",
            f"page-capture:{pilot.source.capture.page_capture_sha256}",
            f"transcription:{pilot.source.transcription.transcription_sha256}",
            f"claim:{pilot.claim.fingerprint}",
            f"dossier:{pilot.dossier.dossier_id}",
            "classification:external-source-projection-not-new-evidence",
        ),
        generated_at=generated_at,
    )


def _stage(
    staged: Path,
    pilot: VerifiedExternalPilot,
    projection: ExternalNotebookProjection,
    rendered: RenderedExternalNotebook,
    execution: ExecutedNotebook,
    index: ExternalQualificationIndex,
    report: str,
) -> None:
    staged.mkdir(parents=True, exist_ok=True)
    _write_json(staged / "pilot-plan.snapshot.json", pilot.plan)
    source = pilot.source
    raw_name = Path(source.artifact.snapshot_path).name
    source_files = {
        "source/source-manifest.json": _model_bytes(source),
        "source/normalized-source.txt": pilot.artifact_bytes[
            source.normalized.normalized_text_path
        ],
        f"source/{raw_name}": pilot.artifact_bytes[source.artifact.snapshot_path],
        f"source/{Path(source.transcription.transcription_path).name}": pilot.artifact_bytes[
            source.transcription.transcription_path
        ],
        f"source/{Path(source.upstream.rights_notice_path).name}": pilot.artifact_bytes[
            source.upstream.rights_notice_path
        ],
        "source/source-spans.json": _model_bytes(pilot.span),
        "source/source-claim.json": _model_bytes(pilot.claim),
        "source/communication.json": _model_bytes(pilot.communication),
        "source/profile.json": _model_bytes(pilot.profile),
        "source/formalization-scope.json": _model_bytes(pilot.formalization_scope),
        "source/review-records.json": _model_bytes(pilot.review_records),
        "source/revision-ledger.json": _model_bytes(pilot.revision_ledger),
        "source/repair-plan.json": _model_bytes(pilot.repair_plan),
        "source/notebook-plan.json": _model_bytes(pilot.notebook_plan),
        "dossier.json": _model_bytes(pilot.dossier),
        "dependency-graph.json": _model_bytes(pilot.dependency_graph),
        "invalidation-projection.json": _model_bytes(pilot.invalidation),
        DATA_FILE: rendered.data_bytes,
        pilot.notebook_plan.output_filename: rendered.source_bytes,
        _executed_name(pilot.notebook_plan.output_filename): execution.executed_bytes,
        "notebook-execution.json": _model_bytes(execution.record),
        "qualification-index.json": _model_bytes(index),
        "qualification-report.md": report.encode("utf-8"),
    }
    for relative, data in source_files.items():
        path = staged / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    owner = ExternalBundleOwner(owned_files=_expected_bundle_files(pilot))
    _write_json(staged / OWNER_FILE, owner)


def _publish(staged: Path, output: Path, *, clean: bool, pilot: VerifiedExternalPilot) -> None:
    output.parent.mkdir(parents=True, exist_ok=True)
    if clean:
        _clean(output, pilot)
    else:
        (output / "qualification-index.json").unlink(missing_ok=True)
        (output / OWNER_FILE).unlink(missing_ok=True)
    output.mkdir(parents=True, exist_ok=True)
    files = sorted(path for path in staged.rglob("*") if path.is_file())
    ordered = [path for path in files if path.name not in {"qualification-index.json", OWNER_FILE}]
    ordered.extend(path for path in files if path.name == "qualification-index.json")
    ordered.extend(path for path in files if path.name == OWNER_FILE)
    copied: list[Path] = []
    try:
        for path in ordered:
            target = output / path.relative_to(staged)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, target)
            copied.append(target)
    except Exception:
        for path in copied:
            with contextlib.suppress(OSError):
                path.unlink()
        raise


def _clean(output: Path, pilot: VerifiedExternalPilot) -> None:
    owner = output / OWNER_FILE
    if owner.is_file():
        try:
            payload = ExternalBundleOwner.model_validate_json(owner.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise ExternalOutputError(f"cannot read P5 owner manifest: {exc}") from exc
        for relative in payload.owned_files:
            candidate = (output / safe_relative_path(relative)).resolve()
            root = output.resolve()
            if candidate != root and root not in candidate.parents:
                raise ExternalOutputError("P5 owned file escapes the bundle")
            if candidate.is_file():
                candidate.unlink()
    for relative in _expected_bundle_files(pilot):
        (output / relative).unlink(missing_ok=True)
    (output / OWNER_FILE).unlink(missing_ok=True)
    with contextlib.suppress(OSError):
        output.rmdir()


def write_external_bundle(
    repo_root: Path,
    plan_path: Path,
    output_dir: Path,
    pilot: VerifiedExternalPilot,
    projection: ExternalNotebookProjection,
    rendered: RenderedExternalNotebook,
    execution: ExecutedNotebook,
    *,
    clean: bool = False,
    clock=datetime.now,
) -> ExternalQualificationIndex:
    source_dir = (repo_root / pilot.plan.source_manifest_path).resolve().parent
    output = ensure_external_output(repo_root, output_dir, source_dir=source_dir)
    index = build_index(
        pilot,
        projection,
        rendered,
        execution,
        generated_at=clock(UTC),
    )
    report = _report(pilot, projection, rendered, execution, index)
    output.parent.mkdir(parents=True, exist_ok=True)
    staged = Path(tempfile.mkdtemp(prefix=".p5-stage-", dir=output.parent))
    try:
        _stage(staged, pilot, projection, rendered, execution, index, report)
        verify_external_bundle(
            repo_root,
            staged,
            plan_path=plan_path,
            reexecute=False,
        )
        _publish(staged, output, clean=clean, pilot=pilot)
    finally:
        shutil.rmtree(staged, ignore_errors=True)
    return index


def _stdout_lines(notebook) -> tuple[str, ...]:
    lines: list[str] = []
    for cell in notebook.cells:
        if cell.cell_type != "code" or cell.metadata.get("p4_role") != "summary":
            continue
        for output in cell.outputs:
            if output.output_type == "stream" and output.name == "stdout":
                lines.extend(str(output.text).splitlines())
    return tuple(lines)


def _expected_summary(projection: ExternalNotebookProjection) -> tuple[str, ...]:
    lines = [
        f"source: {projection.source.source_id}",
        f"source-processing: {projection.source_processing_status.value}",
        f"capture-integrity: {projection.integrity.capture_integrity.value}",
        f"transcription-integrity: {projection.integrity.transcription_integrity.value}",
        f"transcription-fidelity-to-capture: "
        f"{projection.integrity.transcription_fidelity_to_capture.value}",
        f"upstream-source-fidelity: {projection.integrity.upstream_source_fidelity.value}",
        f"statement-correspondence: {projection.integrity.statement_correspondence.value}",
        f"semantic-equivalence: {projection.integrity.semantic_equivalence}",
        f"claim: {projection.claim.claim_id}@{projection.claim.version}",
        f"claim-fingerprint: {projection.claim.fingerprint}",
        f"formalization-scope: {projection.formalization_scope.scope.value}",
        f"formal-proof-status: {projection.formalization_scope.proof_status.value}",
    ]
    for review in projection.review_records.reviews:
        lines.append(
            f"review: {review.dimension.value} | {review.outcome.value} | "
            f"{review.reviewer_type.value} | {review.automation_assistance.value}"
        )
    lines.extend(
        [
            f"revision-status: {projection.revision_ledger.current_status}",
            f"repair-proposals: {len(projection.repair_plan.proposals)}",
            f"mathematical-conclusion: {projection.conclusion.status.value}",
        ]
    )
    return tuple(lines)


def verify_external_bundle(
    repo_root: Path,
    bundle_dir: Path,
    *,
    plan_path: Path,
    reexecute: bool = True,
) -> ExternalQualificationIndex:
    bundle = bundle_dir if bundle_dir.is_absolute() else repo_root / bundle_dir
    bundle = bundle.resolve()
    root = repo_root.resolve()
    if bundle == root or root not in bundle.parents:
        raise ExternalOutputError("P5 bundle must be inside the repository")
    if not bundle.is_dir():
        raise ExternalOutputError("P5 bundle does not exist")
    try:
        pilot = load_validated_external_pilot(repo_root, plan_path)
    except ExternalQualificationError as exc:
        raise ExternalOutputError(str(exc)) from exc
    try:
        snapshot = ExternalPilotPlan.model_validate_json(
            (bundle / "pilot-plan.snapshot.json").read_text(encoding="utf-8")
        )
        owner = ExternalBundleOwner.model_validate_json(
            (bundle / OWNER_FILE).read_text(encoding="utf-8")
        )
        index = ExternalQualificationIndex.model_validate_json(
            (bundle / "qualification-index.json").read_text(encoding="utf-8")
        )
        projection = ExternalNotebookProjection.model_validate_json(
            (bundle / DATA_FILE).read_text(encoding="utf-8")
        )
        execution_record = NotebookExecutionRecord.model_validate_json(
            (bundle / "notebook-execution.json").read_text(encoding="utf-8")
        )
        dossier = type(pilot.dossier).model_validate_json(
            (bundle / "dossier.json").read_text(encoding="utf-8")
        )
        graph = type(pilot.dependency_graph).model_validate_json(
            (bundle / "dependency-graph.json").read_text(encoding="utf-8")
        )
        invalidation = type(pilot.invalidation).model_validate_json(
            (bundle / "invalidation-projection.json").read_text(encoding="utf-8")
        )
    except (OSError, ValueError) as exc:
        raise ExternalOutputError(f"cannot load P5 bundle: {exc}") from exc

    if snapshot != pilot.plan:
        raise ExternalOutputError("P5 plan snapshot does not match the committed plan")
    if canonical_json(snapshot.model_dump(mode="json")) != canonical_json(
        pilot.plan.model_dump(mode="json")
    ):
        raise ExternalOutputError("P5 plan snapshot is not canonical with the committed plan")
    expected_owner = ExternalBundleOwner(owned_files=_expected_bundle_files(pilot))
    if owner != expected_owner:
        raise ExternalOutputError("P5 owner manifest does not list the exact bundle files")
    for relative in owner.owned_files:
        if not (bundle / safe_relative_path(relative)).is_file():
            raise ExternalOutputError(f"P5 owner file is missing: {relative}")

    expected_projection = build_external_projection(pilot)
    if projection.projection_id != expected_projection.projection_id:
        raise ExternalOutputError("P5 projection does not match the committed records")
    if projection.content_hash != expected_projection.content_hash:
        raise ExternalOutputError("P5 projection hash does not match the committed records")
    if external_projection_bytes(expected_projection) != (bundle / DATA_FILE).read_bytes():
        raise ExternalOutputError("P5 notebook data snapshot drift")
    if dossier != pilot.dossier:
        raise ExternalOutputError("P5 dossier differs from the committed records")
    if graph != pilot.dependency_graph:
        raise ExternalOutputError("P5 dependency graph differs from the committed records")
    if invalidation != pilot.invalidation:
        raise ExternalOutputError("P5 invalidation projection differs from the committed records")
    if index.dossier_id != pilot.dossier.dossier_id:
        raise ExternalOutputError("P5 index dossier ID mismatch")
    if index.dossier_content_hash != pilot.dossier.content_hash:
        raise ExternalOutputError("P5 index dossier hash mismatch")
    if index.mathematical_conclusion is not pilot.dossier.conclusion.status:
        raise ExternalOutputError("P5 index mathematical conclusion mismatch")
    if index.source_manifest_id != pilot.source.source_manifest_id:
        raise ExternalOutputError("P5 index source manifest mismatch")
    if index.claim_fingerprint != pilot.claim.fingerprint:
        raise ExternalOutputError("P5 index claim fingerprint mismatch")
    if index.revision_status != pilot.revision_ledger.current_status:
        raise ExternalOutputError("P5 index revision status mismatch")
    if index.invalidation_status != pilot.invalidation.status:
        raise ExternalOutputError("P5 index invalidation status mismatch")
    if index.invalidation_projection_id != pilot.invalidation.projection_id:
        raise ExternalOutputError("P5 index invalidation projection mismatch")
    if index.dependency_graph_id != pilot.dependency_graph.graph_id:
        raise ExternalOutputError("P5 index dependency graph mismatch")
    if index.notebook_plan_id != pilot.notebook_plan.notebook_plan_id:
        raise ExternalOutputError("P5 index notebook plan mismatch")
    if index.plan_id != pilot.plan.plan_id:
        raise ExternalOutputError("P5 index plan ID mismatch")
    if index.plan_content_hash != pilot.plan.content_hash:
        raise ExternalOutputError("P5 index plan hash mismatch")
    if index.source_manifest_sha256 != sha256_bytes(
        pilot.artifact_bytes[pilot.plan.source_manifest_path]
    ):
        raise ExternalOutputError("P5 index source manifest hash mismatch")
    if index.source_artifact_id != pilot.source.artifact.artifact_id:
        raise ExternalOutputError("P5 index source artifact mismatch")
    if index.upstream_file_sha1 != pilot.source.upstream.file_sha1:
        raise ExternalOutputError("P5 index upstream SHA-1 mismatch")
    if index.parent_file_sha256 != pilot.source.upstream.file_sha256:
        raise ExternalOutputError("P5 index parent file hash mismatch")
    if index.page_capture_sha256 != pilot.source.capture.page_capture_sha256:
        raise ExternalOutputError("P5 index page capture hash mismatch")
    if index.transcription_sha256 != pilot.source.transcription.transcription_sha256:
        raise ExternalOutputError("P5 index transcription hash mismatch")
    if index.normalized_sha256 != pilot.source.normalized.normalized_sha256:
        raise ExternalOutputError("P5 index normalized hash mismatch")
    if index.source_page != pilot.source.upstream.printed_page:
        raise ExternalOutputError("P5 index printed page mismatch")
    if index.source_pdf_page_index != pilot.source.upstream.page_index:
        raise ExternalOutputError("P5 index PDF page index mismatch")
    if index.span_id != pilot.span.external_span_id:
        raise ExternalOutputError("P5 index span mismatch")
    if index.claim_id != pilot.claim.claim_id or index.claim_version != pilot.claim.version:
        raise ExternalOutputError("P5 index claim mismatch")
    if index.communication_id != pilot.communication.communication_id:
        raise ExternalOutputError("P5 index communication mismatch")
    if index.profile_id != pilot.profile.profile_id:
        raise ExternalOutputError("P5 index profile mismatch")
    if index.formalization_scope_id != pilot.formalization_scope.formalization_scope_id:
        raise ExternalOutputError("P5 index formalization scope mismatch")
    if index.review_set_id != pilot.review_records.review_set_id:
        raise ExternalOutputError("P5 index review set mismatch")
    if index.repair_plan_id != pilot.repair_plan.repair_plan_id:
        raise ExternalOutputError("P5 index repair plan mismatch")
    if index.repair_proposal_ids != tuple(
        proposal.proposal_id for proposal in pilot.repair_plan.proposals
    ):
        raise ExternalOutputError("P5 index repair proposals mismatch")
    if index.dossier_conclusion is not pilot.dossier.conclusion.status:
        raise ExternalOutputError("P5 index dossier conclusion mismatch")
    if index.source_processing_status is not projection.source_processing_status:
        raise ExternalOutputError("P5 index source processing status mismatch")
    if index.bundle_integrity != "verified":
        raise ExternalOutputError("P5 index bundle integrity is not verified")
    if index.integrity != projection.integrity:
        raise ExternalOutputError("P5 index integrity dimensions mismatch")
    if index.mathematical_conclusion is not pilot.dossier.conclusion.status:
        raise ExternalOutputError("P5 index mathematical conclusion mismatch")
    if index.notebook_plan_content_hash != pilot.notebook_plan.content_hash:
        raise ExternalOutputError("P5 index notebook plan hash mismatch")
    if index.execution_status != execution_record.status:
        raise ExternalOutputError("P5 index execution status mismatch")
    if index.kernel_name != execution_record.kernel_name:
        raise ExternalOutputError("P5 index kernel mismatch")
    if index.cells_executed != execution_record.cells_executed:
        raise ExternalOutputError("P5 index executed cell count mismatch")
    expected_rendered = render_external_notebook(pilot.notebook_plan, expected_projection)
    expected_cells = tuple(
        NotebookCellRef(cell_id=cell.id, cell_type=cell.cell_type, role=role)
        for cell, (cell_id, role) in zip(
            expected_rendered.notebook.cells,
            expected_rendered.cell_roles,
            strict=True,
        )
        if cell.id == cell_id
    )
    if index.cells != expected_cells:
        raise ExternalOutputError("P5 index cells do not match rendering")
    if index.cell_counts.total != len(expected_cells):
        raise ExternalOutputError("P5 index total cell count mismatch")
    if index.cell_counts.markdown != sum(
        1 for cell in expected_rendered.notebook.cells if cell.cell_type == "markdown"
    ):
        raise ExternalOutputError("P5 index Markdown cell count mismatch")
    if index.cell_counts.code != sum(
        1 for cell in expected_rendered.notebook.cells if cell.cell_type == "code"
    ):
        raise ExternalOutputError("P5 index code cell count mismatch")
    if (bundle / "pilot-plan.snapshot.json").read_bytes() != _model_bytes(pilot.plan):
        raise ExternalOutputError("P5 plan snapshot bytes drift")
    if (bundle / "qualification-index.json").read_bytes() != _model_bytes(index):
        raise ExternalOutputError("P5 qualification index bytes drift")
    if (bundle / "notebook-execution.json").read_bytes() != _model_bytes(execution_record):
        raise ExternalOutputError("P5 execution record bytes drift")

    source_files = {
        "source/source-manifest.json": _model_bytes(pilot.source),
        "source/normalized-source.txt": pilot.artifact_bytes[
            pilot.source.normalized.normalized_text_path
        ],
        f"source/{Path(pilot.source.artifact.snapshot_path).name}": pilot.artifact_bytes[
            pilot.source.artifact.snapshot_path
        ],
        f"source/{Path(pilot.source.transcription.transcription_path).name}": (
            pilot.artifact_bytes[pilot.source.transcription.transcription_path]
        ),
        f"source/{Path(pilot.source.upstream.rights_notice_path).name}": (
            pilot.artifact_bytes[pilot.source.upstream.rights_notice_path]
        ),
        "source/source-spans.json": _model_bytes(pilot.span),
        "source/source-claim.json": _model_bytes(pilot.claim),
        "source/communication.json": _model_bytes(pilot.communication),
        "source/profile.json": _model_bytes(pilot.profile),
        "source/formalization-scope.json": _model_bytes(pilot.formalization_scope),
        "source/review-records.json": _model_bytes(pilot.review_records),
        "source/revision-ledger.json": _model_bytes(pilot.revision_ledger),
        "source/repair-plan.json": _model_bytes(pilot.repair_plan),
        "source/notebook-plan.json": _model_bytes(pilot.notebook_plan),
        "dossier.json": _model_bytes(pilot.dossier),
        "dependency-graph.json": _model_bytes(pilot.dependency_graph),
        "invalidation-projection.json": _model_bytes(pilot.invalidation),
    }
    for relative, expected in source_files.items():
        if (bundle / relative).read_bytes() != expected:
            raise ExternalOutputError(f"P5 bundle file drift: {relative}")

    expected_rendered = render_external_notebook(pilot.notebook_plan, expected_projection)
    source_bytes = (bundle / pilot.notebook_plan.output_filename).read_bytes()
    if source_bytes != expected_rendered.source_bytes:
        raise ExternalOutputError("P5 source notebook does not match trusted rendering")
    if hashlib.sha256(source_bytes).hexdigest() != index.source_notebook_sha256:
        raise ExternalOutputError("P5 source notebook hash mismatch")
    data_bytes = (bundle / DATA_FILE).read_bytes()
    if hashlib.sha256(data_bytes).hexdigest() != index.notebook_data_sha256:
        raise ExternalOutputError("P5 notebook data hash mismatch")
    executed_name = Path(pilot.notebook_plan.output_filename)
    executed_path = bundle / f"{executed_name.stem}.executed{executed_name.suffix}"
    executed_bytes = executed_path.read_bytes()
    if hashlib.sha256(executed_bytes).hexdigest() != index.executed_notebook_sha256:
        raise ExternalOutputError("P5 executed notebook hash mismatch")
    try:
        import nbformat
    except ImportError as exc:  # pragma: no cover
        raise ExternalOutputError("nbformat is unavailable") from exc
    source_notebook = nbformat.reads(source_bytes.decode("utf-8"), as_version=4)
    executed_notebook = nbformat.reads(executed_bytes.decode("utf-8"), as_version=4)
    if canonical_executed_hash(executed_notebook) != index.canonical_executed_sha256:
        raise ExternalOutputError("P5 canonical executed hash mismatch")
    if execution_record.source_notebook_sha256 != index.source_notebook_sha256:
        raise ExternalOutputError("P5 execution source hash mismatch")
    if execution_record.notebook_data_sha256 != index.notebook_data_sha256:
        raise ExternalOutputError("P5 execution data hash mismatch")
    if execution_record.executed_notebook_sha256 != index.executed_notebook_sha256:
        raise ExternalOutputError("P5 execution output hash mismatch")
    if execution_record.canonical_executed_sha256 != index.canonical_executed_sha256:
        raise ExternalOutputError("P5 execution canonical hash mismatch")
    if execution_record.execution_record_id != index.execution_record_id:
        raise ExternalOutputError("P5 execution record ID mismatch")
    if execution_record.content_hash != index.execution_record_sha256:
        raise ExternalOutputError("P5 execution record hash mismatch")
    if execution_record.status != "succeeded" or execution_record.errors:
        raise ExternalOutputError("P5 notebook execution did not succeed cleanly")
    if execution_record.mathematical_adapters_invoked != 0:
        raise ExternalOutputError("P5 notebook invoked a mathematical adapter")
    if execution_record.network_used or execution_record.shell_used:
        raise ExternalOutputError("P5 notebook used network or shell access")
    if execution_record.retries != 0:
        raise ExternalOutputError("P5 notebook used a retry")
    if execution_record.kernel_name != pilot.notebook_plan.execution_policy.kernel_name:
        raise ExternalOutputError("P5 execution kernel does not match the plan")
    if execution_record.timeout_seconds != pilot.notebook_plan.execution_policy.timeout_seconds:
        raise ExternalOutputError("P5 execution timeout does not match the plan")
    source_errors = audit_code_cells(source_notebook)
    executed_errors = audit_code_cells(executed_notebook)
    if source_errors or executed_errors:
        raise ExternalOutputError(
            "P5 forbidden code-cell operation: " + "; ".join((*source_errors, *executed_errors))
        )
    _validate_executed_outputs(source_notebook, executed_notebook)
    if _stdout_lines(executed_notebook) != _expected_summary(expected_projection):
        raise ExternalOutputError("P5 executed summary output does not match records")
    if projection.conclusion.status is not pilot.dossier.conclusion.status:
        raise ExternalOutputError("P5 notebook conclusion differs from the dossier")
    expected_report = _report(
        pilot,
        expected_projection,
        expected_rendered,
        _replace_execution_hashes(execution_record),
        index,
    )
    if (bundle / "qualification-report.md").read_bytes() != expected_report.encode("utf-8"):
        raise ExternalOutputError("P5 qualification report does not match trusted rendering")

    if reexecute:
        with tempfile.TemporaryDirectory(prefix="math-p5-verify-") as directory:
            workdir = Path(directory)
            (workdir / DATA_FILE).write_bytes(data_bytes)
            try:
                reexecuted = execute_notebook(
                    pilot.notebook_plan.execution_policy,
                    source_bytes,
                    workdir,
                    data_filename=DATA_FILE,
                )
            except NotebookExecutionError as exc:
                raise ExternalOutputError(f"P5 notebook re-execution failed: {exc}") from exc
        if reexecuted.canonical_sha256 != index.canonical_executed_sha256:
            raise ExternalOutputError("P5 re-execution changed canonical output")
        if _stdout_lines(reexecuted.notebook) != _stdout_lines(executed_notebook):
            raise ExternalOutputError("P5 re-execution changed summary output")
    return index


def build_external_bundle(
    repo_root: Path,
    plan_path: Path,
    output_dir: Path,
    *,
    clean: bool = False,
    clock=datetime.now,
) -> ExternalBuild:
    repo_root = repo_root.resolve()
    try:
        pilot = load_validated_external_pilot(repo_root, plan_path)
    except ExternalQualificationError as exc:
        raise ExternalOutputError(str(exc)) from exc
    projection = build_external_projection(pilot)
    rendered = render_external_notebook(pilot.notebook_plan, projection)
    second = render_external_notebook(pilot.notebook_plan, projection)
    if rendered.source_bytes != second.source_bytes:
        raise ExternalOutputError("P5 notebook rendering is not deterministic")
    with tempfile.TemporaryDirectory(prefix="math-p5-exec-") as directory:
        workdir = Path(directory)
        (workdir / DATA_FILE).write_bytes(rendered.data_bytes)
        try:
            execution = execute_notebook(
                pilot.notebook_plan.execution_policy,
                rendered.source_bytes,
                workdir,
                data_filename=DATA_FILE,
            )
        except NotebookExecutionError as exc:
            raise ExternalOutputError(str(exc)) from exc
    index = write_external_bundle(
        repo_root,
        plan_path,
        output_dir,
        pilot,
        projection,
        rendered,
        execution,
        clean=clean,
        clock=clock,
    )
    verify_external_bundle(
        repo_root,
        output_dir,
        plan_path=plan_path,
        reexecute=False,
    )
    return ExternalBuild(
        pilot=pilot,
        projection=projection,
        rendered=rendered,
        execution=execution,
        index=index,
    )
