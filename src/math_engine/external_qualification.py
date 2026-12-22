"""P5 validation, dossier assembly, and dependency construction."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from math_engine.canonical import (
    resolve_repo_path,
    sha256_bytes,
    sha256_text,
)
from math_engine.communication import TheoremCommunication
from math_engine.dossiers import (
    ArtifactRole,
    ConclusionStatus,
    ValidationDossier,
    VerificationMode,
    build_artifact_ref,
    build_bounded_conclusion,
)
from math_engine.external_sources import (
    DependencyGraph,
    ExternalNotebookPlan,
    ExternalPilotPlan,
    ExternalSourceError,
    ExternalSourceRecord,
    ExternalSourceSpan,
    FormalizationScope,
    IntegrityStatus,
    InvalidationProjection,
    RepairPlan,
    ReviewDimension,
    ReviewOutcome,
    ReviewRecords,
    RevisionKind,
    RevisionLedger,
    SourceIntegrityDimensions,
    SourceProcessingStatus,
    StatementCorrespondenceStanding,
    build_dependency_graph,
    compute_invalidation,
    load_external_notebook_plan,
    load_external_pilot_plan,
    load_model,
)
from math_engine.models import (
    Claim,
    QualificationReport,
    assess_claim,
)
from math_engine.validation_profiles import ValidationProfile

ALLOWED_SOURCE_MEDIA_TYPES = frozenset(
    {"image/png", "application/pdf", "text/plain", "text/markdown", "text/x-tex"}
)


class ExternalQualificationError(ValueError):
    """Raised when P5 records cannot be qualified or cross-checked."""


@dataclass(frozen=True)
class VerifiedExternalPilot:
    root: Path
    plan: ExternalPilotPlan
    notebook_plan: ExternalNotebookPlan
    source: ExternalSourceRecord
    span: ExternalSourceSpan
    claim: Claim
    communication: TheoremCommunication
    profile: ValidationProfile
    formalization_scope: FormalizationScope
    review_records: ReviewRecords
    revision_ledger: RevisionLedger
    repair_plan: RepairPlan
    dossier: ValidationDossier
    dependency_graph: DependencyGraph
    invalidation: InvalidationProjection
    source_processing_status: SourceProcessingStatus
    integrity: SourceIntegrityDimensions
    artifact_bytes: dict[str, bytes]


def _safe_read(repo_root: Path, relative: str, label: str) -> bytes:
    try:
        path = resolve_repo_path(repo_root, relative)
    except ValueError as exc:
        raise ExternalQualificationError(f"{label} path is unsafe: {exc}") from exc
    if not path.is_file():
        raise ExternalQualificationError(f"{label} is missing: {relative}")
    return path.read_bytes()


def _load_record(repo_root: Path, relative: str, model, label: str):
    path = resolve_repo_path(repo_root, relative)
    if not path.is_file():
        raise ExternalQualificationError(f"{label} is missing: {relative}")
    return load_model(path, model, label)


def _check_source_files(
    repo_root: Path, source: ExternalSourceRecord, span: ExternalSourceSpan
) -> tuple[bytes, bytes, bytes, str]:
    if source.artifact.media_type not in ALLOWED_SOURCE_MEDIA_TYPES:
        raise ExternalQualificationError(
            f"source media type {source.artifact.media_type!r} is not allowlisted"
        )
    page_capture = _safe_read(repo_root, source.artifact.snapshot_path, "page capture")
    if len(page_capture) != source.capture.byte_length:
        raise ExternalQualificationError("page capture byte length does not match capture")
    if sha256_bytes(page_capture) != source.capture.page_capture_sha256:
        raise ExternalQualificationError("page capture hash does not match capture")
    if sha256_bytes(page_capture) != source.artifact.content_sha256:
        raise ExternalQualificationError("page capture hash does not match source artifact")
    transcription_bytes = _safe_read(
        repo_root, source.transcription.transcription_path, "transcription"
    )
    if len(transcription_bytes) != source.transcription.transcription_byte_length:
        raise ExternalQualificationError("transcription byte length mismatch")
    if sha256_bytes(transcription_bytes) != source.transcription.transcription_sha256:
        raise ExternalQualificationError("transcription hash mismatch")
    rights_bytes = _safe_read(repo_root, source.upstream.rights_notice_path, "rights notice")
    if sha256_bytes(rights_bytes) != source.upstream.rights_notice_sha256:
        raise ExternalQualificationError("rights notice hash mismatch")
    normalized_bytes = _safe_read(
        repo_root, source.normalized.normalized_text_path, "normalized source"
    )
    normalized_text = normalized_bytes.decode("utf-8")
    if "\r" in normalized_text:
        raise ExternalQualificationError("normalized source must use LF line endings")
    if sha256_text(normalized_text, normalize_lf=True) != (source.normalized.normalized_sha256):
        raise ExternalQualificationError("normalized source hash mismatch")
    if span.span.artifact_id != source.artifact.artifact_id:
        raise ExternalQualificationError("source span binds a different source artifact")
    if span.source_manifest_id != source.source_manifest_id:
        raise ExternalQualificationError("source span binds a different source manifest")
    if span.lineage_id != source.lineage.lineage_id:
        raise ExternalQualificationError("source span binds a different lineage")
    if span.parent_file_sha256 != source.upstream.file_sha256:
        raise ExternalQualificationError("span parent hash does not match upstream")
    if span.page_capture_sha256 != source.capture.page_capture_sha256:
        raise ExternalQualificationError("span page hash does not match capture")
    if span.transcription_sha256 != source.transcription.transcription_sha256:
        raise ExternalQualificationError("span transcription hash mismatch")
    if span.normalized_sha256 != source.normalized.normalized_sha256:
        raise ExternalQualificationError("span normalized hash does not match source")
    if span.span.text_sha256 != source.normalized.normalized_sha256:
        raise ExternalQualificationError("span text hash does not match normalized source")
    if span.page != source.upstream.printed_page:
        raise ExternalQualificationError("span printed page does not match upstream")
    if span.pdf_page_index != source.upstream.page_index:
        raise ExternalQualificationError("span PDF page index does not match upstream")
    if normalized_text[span.start_offset : span.end_offset] != span.span.text:
        raise ExternalQualificationError("span offsets do not resolve to the exact text")
    if span.ocr_standing is not source.transcription.ocr_standing:
        raise ExternalQualificationError("span OCR standing does not match transcription")
    if span.translation_standing != source.transcription.translation_standing:
        raise ExternalQualificationError("span translation standing does not match transcription")
    if span.normalization_policy != source.normalized.normalization_policy:
        raise ExternalQualificationError("span normalization policy does not match source")
    if (
        source.upstream.revision.kind is RevisionKind.MUTABLE_UNVERSIONED_CAPTURE
        and source.fidelity.upstream_source_fidelity is IntegrityStatus.VERIFIED
    ):
        raise ExternalQualificationError(
            "mutable unversioned capture cannot establish upstream fidelity"
        )
    return page_capture, transcription_bytes, normalized_bytes, normalized_text


def _check_review_records(
    reviews: ReviewRecords,
    source: ExternalSourceRecord,
    span: ExternalSourceSpan,
    claim: Claim,
    scope: FormalizationScope,
) -> None:
    for review in reviews.reviews:
        if review.source_manifest_id != source.source_manifest_id:
            raise ExternalQualificationError("review binds a different source manifest")
        if review.parent_file_sha256 != source.upstream.file_sha256:
            raise ExternalQualificationError("review parent hash mismatch")
        if review.page_capture_sha256 != source.capture.page_capture_sha256:
            raise ExternalQualificationError("review page capture hash mismatch")
        if review.transcription_sha256 != source.transcription.transcription_sha256:
            raise ExternalQualificationError("review transcription hash mismatch")
        if review.normalized_sha256 != source.normalized.normalized_sha256:
            raise ExternalQualificationError("review normalized hash mismatch")
        if review.span_ids != (span.external_span_id,):
            raise ExternalQualificationError("review does not bind the exact external span")
        if review.claim_fingerprint != claim.fingerprint:
            raise ExternalQualificationError("review binds a different claim fingerprint")
        if review.formalization_scope_id not in {None, scope.formalization_scope_id}:
            raise ExternalQualificationError("review binds a different formalization scope")
        if review.outcome in {ReviewOutcome.PASSED, ReviewOutcome.QUALIFIED}:
            if review.reviewer_type.value == "none":
                raise ExternalQualificationError("passed review has no reviewer type")
            if review.automation_assistance.value == "full" and (
                "automat" not in " ".join(review.limitations).lower()
            ):
                raise ExternalQualificationError(
                    "fully automated review lacks an automation limitation"
                )
        if (
            review.dimension is ReviewDimension.SOURCE_INTEGRITY
            and review.outcome in {ReviewOutcome.PASSED, ReviewOutcome.QUALIFIED}
            and source.fidelity.upstream_source_fidelity is IntegrityStatus.NOT_EVALUATED
        ):
            limitations = " ".join(review.limitations).lower()
            if "upstream" not in limitations and "fidelity" not in limitations:
                raise ExternalQualificationError(
                    "source-integrity review must state that upstream fidelity was not evaluated"
                )
        if (
            review.dimension is ReviewDimension.STATEMENT_CORRESPONDENCE
            and source.fidelity.statement_correspondence
            is StatementCorrespondenceStanding.PROJECT_AUTHORED_INTERPRETATION
            and review.outcome in {ReviewOutcome.PASSED, ReviewOutcome.QUALIFIED}
        ):
            raise ExternalQualificationError(
                "project-authored interpretation cannot qualify statement correspondence"
            )


def _media_type(relative: str) -> str:
    if relative.endswith(".png"):
        return "image/png"
    if relative.endswith(".pdf"):
        return "application/pdf"
    if relative.endswith(".md"):
        return "text/markdown"
    if relative.endswith(".txt"):
        return "text/plain"
    return "application/json"


def build_external_dossier(
    *,
    pilot_plan: ExternalPilotPlan,
    source: ExternalSourceRecord,
    span: ExternalSourceSpan,
    claim: Claim,
    communication: TheoremCommunication,
    profile: ValidationProfile,
    formalization_scope: FormalizationScope,
    review_records: ReviewRecords,
    revision_ledger: RevisionLedger,
    repair_plan: RepairPlan,
    notebook_plan: ExternalNotebookPlan,
    artifact_bytes: dict[str, bytes],
) -> ValidationDossier:
    """Build the P5 dossier from exact records, never from a handwritten conclusion."""

    report = QualificationReport(
        investigation_id=pilot_plan.investigation_id,
        generated_at=datetime(2026, 10, 26, tzinfo=UTC),
        claims=(claim,),
        results=(),
        assessments=(assess_claim(claim, []),),
        capabilities=(),
        equivalence_findings=(),
        environment={"pilot": pilot_plan.pilot_id, "p5": "no-mathematical-execution"},
        limitations=(
            "No mathematical evidence result exists for this external-source pilot.",
            "Source integrity and text anchoring are not mathematical proof.",
        ),
    )
    conclusion = build_bounded_conclusion(
        communication_id=communication.communication_id,
        claim_fingerprint=claim.fingerprint,
        status=ConclusionStatus.NOT_EVALUATED.value,
        supporting_result_ids=(),
        supporting_audit_ids=(),
        required_check_ids=(),
        unresolved_obligations=(
            *claim.unresolved_obligations,
            "No mathematical evidence was executed in P5.",
            "No independent human review or peer review is recorded.",
            "Upstream source fidelity is not evaluated because the complete "
            "parent scan is not committed or replayed in CI.",
            "The manual transcription has not been independently compared with the page capture.",
            "Statement correspondence is a project-authored interpretation; "
            "semantic equivalence is not established.",
        ),
        limitations=(
            "Source anchoring is not mathematical validity.",
            "Capture and transcription integrity apply only to the committed page-level records.",
            "The source is a published English translation excerpt, not the Greek original.",
            "No proof, computation, or solver result exists for this claim in P5.",
        ),
        prohibited_inferences=(
            "Source integrity does not establish mathematical truth.",
            "Capture integrity does not establish upstream source fidelity.",
            "Transcription integrity does not establish transcription-to-capture fidelity.",
            "A source quotation is not a proof.",
            "A project-authored interpretation does not establish statement "
            "correspondence or semantic equivalence.",
            "No peer review or author approval is implied.",
            "No empirical adequacy is established.",
            "No formal proof or cross-kernel equivalence is established.",
        ),
    )
    specs = (
        (source.artifact.snapshot_path, ArtifactRole.SOURCE, "Public-domain page capture"),
        (source.transcription.transcription_path, ArtifactRole.SOURCE, "Manual transcription"),
        (source.normalized.normalized_text_path, ArtifactRole.SOURCE, "Normalized source text"),
        (source.upstream.rights_notice_path, ArtifactRole.SOURCE, "Rights assessment notice"),
        (pilot_plan.source_manifest_path, ArtifactRole.EVIDENCE, "External source manifest"),
        (pilot_plan.source_span_path, ArtifactRole.EVIDENCE, "External source span"),
        (pilot_plan.claim_path, ArtifactRole.OTHER, "Reconstructed source claim"),
        (pilot_plan.communication_path, ArtifactRole.OTHER, "Theorem communication"),
        (pilot_plan.profile_path, ArtifactRole.OTHER, "Validation profile"),
        (pilot_plan.formalization_scope_path, ArtifactRole.EVIDENCE, "Formalization scope"),
        (pilot_plan.review_records_path, ArtifactRole.EVIDENCE, "Review records"),
        (pilot_plan.revision_ledger_path, ArtifactRole.EVIDENCE, "Revision ledger"),
        (pilot_plan.repair_plan_path, ArtifactRole.EVIDENCE, "Repair plan"),
        (pilot_plan.notebook_plan_path, ArtifactRole.OTHER, "External notebook plan"),
    )
    refs = []
    for relative, role, description in specs:
        data = artifact_bytes.get(relative)
        if data is None:
            raise ExternalQualificationError(f"missing artifact bytes for {relative}")
        refs.append(
            build_artifact_ref(
                path=relative,
                sha256=sha256_bytes(data),
                role=role,
                media_type=_media_type(relative),
                verification_mode=VerificationMode.RAW,
                description=description,
                limitations=(),
            )
        )
    return ValidationDossier(
        dossier_id="",
        communication=communication,
        profile=profile,
        report=report,
        correspondence_audits=(),
        check_coverage=(),
        comparator_result_ids=(),
        artifact_refs=tuple(refs),
        conclusion=conclusion,
        limitations=(
            "Capture, transcription, normalized-text, and span integrity were verified locally.",
            "Upstream source fidelity is not evaluated; the parent scan is not committed.",
            "No mathematical evidence was executed; the bounded conclusion is not_evaluated.",
            "The source is a public-domain English translation, not the Greek original.",
            "Statement correspondence is project-authored and not evaluated.",
        ),
        provenance=(
            f"pilot:{pilot_plan.pilot_id}",
            "source:page_scan_span_anchored",
            "integrity:local_capture_and_transcription",
            "upstream_fidelity:not_evaluated",
            "statement_correspondence:project_authored_interpretation",
            "evidence:none",
            "review:recorded-only",
        ),
    )


def _artifact_bytes(
    repo_root: Path,
    plan: ExternalPilotPlan,
    source: ExternalSourceRecord,
    span: ExternalSourceSpan,
    claim: Claim,
    communication: TheoremCommunication,
    profile: ValidationProfile,
    scope: FormalizationScope,
    reviews: ReviewRecords,
    ledger: RevisionLedger,
    repairs: RepairPlan,
    notebook_plan: ExternalNotebookPlan,
) -> dict[str, bytes]:
    records = (
        plan.source_manifest_path,
        plan.source_span_path,
        plan.claim_path,
        plan.communication_path,
        plan.profile_path,
        plan.formalization_scope_path,
        plan.review_records_path,
        plan.revision_ledger_path,
        plan.repair_plan_path,
        plan.notebook_plan_path,
        source.artifact.snapshot_path,
        source.transcription.transcription_path,
        source.normalized.normalized_text_path,
        source.upstream.rights_notice_path,
    )
    return {relative: _safe_read(repo_root, relative, relative) for relative in records}


def load_validated_external_pilot(repo_root: Path, plan_path: Path) -> VerifiedExternalPilot:
    repo_root = repo_root.resolve()
    path = plan_path if plan_path.is_absolute() else repo_root / plan_path
    path = path.resolve()
    if path == repo_root or repo_root not in path.parents:
        raise ExternalQualificationError("external pilot plan must be inside the repository")
    plan = load_external_pilot_plan(path)
    source = _load_record(
        repo_root, plan.source_manifest_path, ExternalSourceRecord, "source manifest"
    )
    span = _load_record(repo_root, plan.source_span_path, ExternalSourceSpan, "source span")
    claim = _load_record(repo_root, plan.claim_path, Claim, "source claim")
    communication = _load_record(
        repo_root, plan.communication_path, TheoremCommunication, "theorem communication"
    )
    profile = _load_record(repo_root, plan.profile_path, ValidationProfile, "validation profile")
    scope = _load_record(
        repo_root,
        plan.formalization_scope_path,
        FormalizationScope,
        "formalization scope",
    )
    reviews = _load_record(repo_root, plan.review_records_path, ReviewRecords, "review records")
    ledger = _load_record(repo_root, plan.revision_ledger_path, RevisionLedger, "revision ledger")
    repairs = _load_record(repo_root, plan.repair_plan_path, RepairPlan, "repair plan")
    notebook_plan = load_external_notebook_plan(
        resolve_repo_path(repo_root, plan.notebook_plan_path)
    )

    if source.source_manifest_id != plan.expected_source_manifest_id:
        raise ExternalQualificationError("source manifest ID does not match the plan")
    if source.upstream.file_sha256 != plan.expected_parent_file_sha256:
        raise ExternalQualificationError("parent file hash does not match the plan")
    if source.capture.page_capture_sha256 != plan.expected_page_capture_sha256:
        raise ExternalQualificationError("page capture hash does not match the plan")
    if source.transcription.transcription_sha256 != plan.expected_transcription_sha256:
        raise ExternalQualificationError("transcription hash does not match the plan")
    if source.fidelity.statement_correspondence is not plan.expected_statement_correspondence:
        raise ExternalQualificationError(
            "statement correspondence standing does not match the plan"
        )
    if source.fidelity.semantic_equivalence != plan.expected_semantic_equivalence:
        raise ExternalQualificationError("semantic-equivalence standing does not match the plan")
    if span.external_span_id != plan.expected_external_span_id:
        raise ExternalQualificationError("external span ID does not match the plan")
    if (
        claim.claim_id != plan.expected_claim_id
        or claim.version != plan.expected_claim_version
        or claim.fingerprint != plan.expected_claim_fingerprint
    ):
        raise ExternalQualificationError("source claim does not match the plan")
    if communication.communication_id != plan.expected_communication_id:
        raise ExternalQualificationError("communication ID does not match the plan")
    if profile.profile_id != plan.expected_profile_id:
        raise ExternalQualificationError("profile ID does not match the plan")
    if scope.formalization_scope_id != plan.expected_formalization_scope_id:
        raise ExternalQualificationError("formalization scope ID does not match the plan")
    if reviews.review_set_id != plan.expected_review_set_id:
        raise ExternalQualificationError("review set ID does not match the plan")
    if ledger.ledger_id != plan.expected_revision_ledger_id:
        raise ExternalQualificationError("revision ledger ID does not match the plan")
    if repairs.repair_plan_id != plan.expected_repair_plan_id:
        raise ExternalQualificationError("repair plan ID does not match the plan")
    if notebook_plan.notebook_plan_id != plan.expected_notebook_plan_id:
        raise ExternalQualificationError("notebook plan ID does not match the plan")
    if notebook_plan.investigation_id != plan.investigation_id:
        raise ExternalQualificationError("notebook investigation does not match the plan")
    if notebook_plan.pilot_id != plan.pilot_id:
        raise ExternalQualificationError("notebook pilot does not match the plan")

    if communication.claim_fingerprint != claim.fingerprint:
        raise ExternalQualificationError("communication does not bind the source claim")
    if communication.claim.claim_id != claim.claim_id or communication.claim.version != (
        claim.version
    ):
        raise ExternalQualificationError("communication contains a different claim")
    if profile.communication_id != communication.communication_id:
        raise ExternalQualificationError("profile does not bind the communication")
    if profile.claim_fingerprint != claim.fingerprint:
        raise ExternalQualificationError("profile does not bind the claim")
    if (
        scope.source_manifest_id != source.source_manifest_id
        or scope.source_span_id != span.external_span_id
        or scope.external_claim_id != claim.claim_id
        or scope.claim_fingerprint != claim.fingerprint
    ):
        raise ExternalQualificationError("formalization scope bindings are inconsistent")
    if not ledger.is_active:
        raise ExternalQualificationError(
            "external source is withdrawn or superseded; a restoration event is required"
        )
    review_ids = {review.review_id for review in reviews.reviews}
    for event in ledger.events:
        unknown = set(event.review_ids) - review_ids
        if unknown:
            raise ExternalQualificationError(
                f"revision event references unknown reviews: {sorted(unknown)}"
            )
    for proposal in repairs.proposals:
        try:
            proposal.validate_against(claim)
        except ExternalSourceError as exc:
            raise ExternalQualificationError(str(exc)) from exc

    _page_capture, _transcription, _normalized_bytes, _normalized_text = _check_source_files(
        repo_root, source, span
    )
    _check_review_records(reviews, source, span, claim, scope)

    artifact_bytes = _artifact_bytes(
        repo_root,
        plan,
        source,
        span,
        claim,
        communication,
        profile,
        scope,
        reviews,
        ledger,
        repairs,
        notebook_plan,
    )
    dossier = build_external_dossier(
        pilot_plan=plan,
        source=source,
        span=span,
        claim=claim,
        communication=communication,
        profile=profile,
        formalization_scope=scope,
        review_records=reviews,
        revision_ledger=ledger,
        repair_plan=repairs,
        notebook_plan=notebook_plan,
        artifact_bytes=artifact_bytes,
    )
    graph = build_dependency_graph(
        source=source,
        span=span,
        selected_interpretation=next(
            (
                item
                for item in communication.interpretations
                if item.interpretation_id == communication.selected_interpretation_id
            ),
            None,
        ),
        claim=claim,
        formalization_scope=scope,
        review_records=reviews,
        revision_ledger=ledger,
        repair_plan=repairs,
        dossier=dossier,
        notebook_id=notebook_plan.notebook_plan_id,
    )
    invalidation = compute_invalidation(graph, ())
    return VerifiedExternalPilot(
        root=repo_root,
        plan=plan,
        notebook_plan=notebook_plan,
        source=source,
        span=span,
        claim=claim,
        communication=communication,
        profile=profile,
        formalization_scope=scope,
        review_records=reviews,
        revision_ledger=ledger,
        repair_plan=repairs,
        dossier=dossier,
        dependency_graph=graph,
        invalidation=invalidation,
        source_processing_status=SourceProcessingStatus.SPAN_ANCHORED,
        integrity=source.fidelity,
        artifact_bytes=artifact_bytes,
    )
