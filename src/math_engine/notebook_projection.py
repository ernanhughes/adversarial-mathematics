"""Reader-safe P4 projection over a verified P3 dossier bundle."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Literal

from pydantic import field_validator, model_validator

from math_engine.canonical import (
    content_hash,
    derived_id,
    is_sha256,
    resolve_repo_path,
    safe_relative_path,
)
from math_engine.communication import (
    ClaimNormalization,
    ClaimRole,
    CommunicationStanding,
    InterpretationCandidate,
    TheoremCommunication,
)
from math_engine.correspondence import CorrespondenceAudit
from math_engine.dossier_plans import DossierPlan
from math_engine.dossier_reporting import DossierIndex, verify_dossier_bundle
from math_engine.dossiers import (
    ArtifactRef,
    BoundedConclusion,
    CheckCoverage,
    ValidationDossier,
)
from math_engine.manuscript_references import (
    ManuscriptReference,
    load_manuscript_reference,
    validate_manuscript_reference,
    validate_manuscript_reference_against_projection,
)
from math_engine.models import (
    Claim,
    Counterexample,
    EvidenceResult,
    EvidenceStatus,
    ExecutionMode,
    ExecutionStatus,
    FrozenModel,
    QualificationReport,
)
from math_engine.notebook_plans import NotebookPlan
from math_engine.source_artifacts import SourceSpan
from math_engine.validation_profiles import ValidationCheck, ValidationProfile

P3_R1_PHRASE = "No proof-kernel execution occurred in this environment."


class NotebookProjectionError(ValueError):
    """Raised when P3 input cannot be projected safely."""


class ProjectedSourceArtifact(FrozenModel):
    artifact_id: str
    title: str
    source_type: str
    version: str | None = None
    authors: tuple[str, ...] = ()
    canonical_url: str | None = None
    locator: str
    snapshot_path: str
    media_type: str
    content_sha256: str
    license: str | None = None
    redistribution: str
    limitations: tuple[str, ...] = ()
    provenance: tuple[str, ...] = ()

    @field_validator("artifact_id", "title", "locator", "media_type")
    @classmethod
    def _non_empty(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("projected source artifact fields must be non-empty")
        return value

    @field_validator("snapshot_path")
    @classmethod
    def _safe_path(cls, value: str) -> str:
        return safe_relative_path(value)

    @field_validator("content_sha256")
    @classmethod
    def _hash(cls, value: str) -> str:
        if not is_sha256(value):
            raise ValueError("source artifact hash must be lowercase SHA-256")
        return value


class ProjectedEvidence(FrozenModel):
    result_id: str
    claim_id: str
    claim_version: str
    claim_fingerprint: str
    result_content_hash: str
    system: str
    status: EvidenceStatus
    execution_status: ExecutionStatus
    execution_mode: ExecutionMode
    tool_version: str | None = None
    summary: str
    encoded_domain: str
    assumption_ids: tuple[str, ...]
    source_sha256: str | None = None
    counterexample: Counterexample | None = None
    limitations: tuple[str, ...] = ()
    unresolved_obligations: tuple[str, ...] = ()
    artifact_paths: tuple[str, ...] = ()

    @field_validator("result_id", "claim_id", "system", "summary", "encoded_domain")
    @classmethod
    def _non_empty(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("projected evidence fields must be non-empty")
        return value

    @field_validator("claim_fingerprint", "result_content_hash")
    @classmethod
    def _hash(cls, value: str) -> str:
        if not is_sha256(value):
            raise ValueError("projected evidence hashes must be lowercase SHA-256")
        return value

    @field_validator("source_sha256")
    @classmethod
    def _optional_hash(cls, value: str | None) -> str | None:
        if value is not None and not is_sha256(value):
            raise ValueError("source_sha256 must be lowercase SHA-256")
        return value


class VerifiedP3Bundle:
    """A fully verified P3 bundle loaded without importing mathematical adapters."""

    def __init__(
        self,
        *,
        root: Path,
        repo_root: Path,
        index: DossierIndex,
        plan: DossierPlan,
        dossiers: dict[str, ValidationDossier],
        communications: dict[str, TheoremCommunication],
        profiles: dict[str, ValidationProfile],
        claim_reports: dict[str, QualificationReport],
    ) -> None:
        self.root = root
        self.repo_root = repo_root
        self.index = index
        self.plan = plan
        self.dossiers = dossiers
        self.communications = communications
        self.profiles = profiles
        self.claim_reports = claim_reports

    def __repr__(self) -> str:  # pragma: no cover - diagnostics only
        return f"VerifiedP3Bundle(index={self.index.index_id!r})"


class ProjectedCase(FrozenModel):
    case_id: str
    dossier_id: str
    dossier_content_hash: str
    dossier_path: str
    communication_id: str
    communication_path: str
    profile_id: str
    profile_path: str
    claim_report_path: str
    claim_role: ClaimRole
    communication_standing: CommunicationStanding
    claim: Claim
    source_artifacts: tuple[ProjectedSourceArtifact, ...]
    source_spans: tuple[SourceSpan, ...]
    selected_interpretation: InterpretationCandidate | None = None
    normalizations: tuple[ClaimNormalization, ...] = ()
    claim_limitations: tuple[str, ...] = ()
    claim_unresolved_obligations: tuple[str, ...] = ()
    communication_limitations: tuple[str, ...] = ()
    communication_unresolved_obligations: tuple[str, ...] = ()
    profile_limitations: tuple[str, ...] = ()
    checks: tuple[ValidationCheck, ...]
    coverage: tuple[CheckCoverage, ...]
    evidence: tuple[ProjectedEvidence, ...]
    correspondence_audits: tuple[CorrespondenceAudit, ...]
    conclusion: BoundedConclusion
    comparator_result_ids: tuple[str, ...] = ()
    limitations: tuple[str, ...] = ()
    artifact_refs: tuple[ArtifactRef, ...]

    @field_validator(
        "case_id",
        "dossier_id",
        "communication_id",
        "profile_id",
    )
    @classmethod
    def _non_empty(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("projected case fields must be non-empty")
        return value

    @field_validator(
        "dossier_path",
        "communication_path",
        "profile_path",
        "claim_report_path",
    )
    @classmethod
    def _safe_path(cls, value: str) -> str:
        return safe_relative_path(value)

    @field_validator("dossier_content_hash")
    @classmethod
    def _hash(cls, value: str) -> str:
        if not is_sha256(value):
            raise ValueError("dossier content hash must be lowercase SHA-256")
        return value

    @model_validator(mode="after")
    def _validate_case(self) -> ProjectedCase:
        if len(self.checks) != len(self.coverage):
            raise ValueError("projected checks and coverage must align")
        if {item.check_id for item in self.checks} != {
            item.check_id for item in self.coverage
        }:
            raise ValueError("projected coverage check IDs do not match the profile")
        if self.conclusion.claim_fingerprint != self.claim.fingerprint:
            raise ValueError("projected conclusion does not bind the claim fingerprint")
        if self.conclusion.communication_id != self.communication_id:
            raise ValueError("projected conclusion does not bind the communication")
        result_ids = [item.result_id for item in self.evidence]
        if len(result_ids) != len(set(result_ids)):
            raise ValueError("projected evidence result IDs must be unique")
        result_id_set = set(result_ids)
        audit_ids = [audit.audit_id for audit in self.correspondence_audits]
        if len(audit_ids) != len(set(audit_ids)):
            raise ValueError("projected correspondence audit IDs must be unique")
        audit_id_set = set(audit_ids)
        for item in self.coverage:
            unknown_results = set(item.result_ids) - result_id_set
            unknown_audits = set(item.audit_ids) - audit_id_set
            if unknown_results or unknown_audits:
                raise ValueError("coverage references an unknown projected record")
        if not set(self.comparator_result_ids) <= result_id_set:
            raise ValueError("comparator IDs must resolve to projected evidence")
        if not set(self.conclusion.supporting_result_ids) <= result_id_set:
            raise ValueError("supporting result IDs must resolve to projected evidence")
        if not set(self.conclusion.supporting_audit_ids) <= audit_id_set:
            raise ValueError("supporting audit IDs must resolve to projected audits")
        check_id_set = {item.check_id for item in self.checks}
        if not set(self.conclusion.required_check_ids) <= check_id_set:
            raise ValueError("required check IDs must resolve to the profile")
        for result in self.evidence:
            if result.claim_fingerprint != self.claim.fingerprint:
                raise ValueError("projected evidence binds a different claim")
        artifact_paths = {item.path for item in self.artifact_refs}
        for artifact in self.source_artifacts:
            if artifact.snapshot_path not in artifact_paths:
                raise ValueError("source artifact lacks a projected artifact reference")
        for span in self.source_spans:
            if span.artifact_id not in {
                artifact.artifact_id for artifact in self.source_artifacts
            }:
                raise ValueError("source span references an unknown source artifact")
        return self


class NotebookProjection(FrozenModel):
    schema_version: Literal["math-notebook-projection-v1"] = (
        "math-notebook-projection-v1"
    )
    projection_id: str = ""
    classification: Literal["reader-facing-projection-not-new-evidence"] = (
        "reader-facing-projection-not-new-evidence"
    )
    generator_version: Literal["math-notebook-generator-v1"] = (
        "math-notebook-generator-v1"
    )
    plan_id: str
    investigation_id: str
    p3_plan_id: str
    p3_plan_content_hash: str
    p3_index_id: str
    p3_index_content_hash: str
    p3_index_limitations: tuple[str, ...] = ()
    p2_manifest_id: str
    p2_execution_map_id: str
    p2_report_sha256: str
    cases: tuple[ProjectedCase, ...]
    manuscript_reference: ManuscriptReference | None = None
    limitations: tuple[str, ...] = ()
    provenance: tuple[str, ...] = ()

    @field_validator(
        "plan_id",
        "investigation_id",
        "p3_plan_id",
        "p3_index_id",
        "p2_manifest_id",
        "p2_execution_map_id",
    )
    @classmethod
    def _non_empty(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("notebook projection identity fields must be non-empty")
        return value

    @field_validator(
        "p3_plan_content_hash",
        "p3_index_content_hash",
        "p2_report_sha256",
    )
    @classmethod
    def _hash(cls, value: str) -> str:
        if not is_sha256(value):
            raise ValueError("notebook projection hashes must be lowercase SHA-256")
        return value

    def semantic_payload(self) -> dict[str, object]:
        return self.model_dump(mode="json", exclude={"projection_id"})

    @property
    def semantic_id(self) -> str:
        return derived_id("notebook-projection", self.semantic_payload())

    @property
    def content_hash(self) -> str:
        return content_hash(self)

    @model_validator(mode="after")
    def _derived_id(self) -> NotebookProjection:
        expected = self.semantic_id
        if self.projection_id and self.projection_id != expected:
            raise ValueError("projection_id does not match semantic identity")
        object.__setattr__(self, "projection_id", expected)
        if not self.cases:
            raise ValueError("notebook projection needs at least one case")
        case_ids = [case.case_id for case in self.cases]
        if len(case_ids) != len(set(case_ids)):
            raise ValueError("projected case IDs must be unique")
        return self


def _project_artifact(artifact) -> ProjectedSourceArtifact:
    return ProjectedSourceArtifact(
        artifact_id=artifact.artifact_id,
        title=artifact.title,
        source_type=artifact.source_type,
        version=artifact.version,
        authors=artifact.authors,
        canonical_url=artifact.canonical_url,
        locator=artifact.locator,
        snapshot_path=artifact.snapshot_path,
        media_type=artifact.media_type,
        content_sha256=artifact.content_sha256,
        license=artifact.license,
        redistribution=artifact.redistribution,
        limitations=artifact.limitations,
        provenance=artifact.provenance,
    )


def _project_evidence(result: EvidenceResult) -> ProjectedEvidence:
    source_sha256 = result.inputs.get("source_sha256")
    return ProjectedEvidence(
        result_id=result.result_id,
        claim_id=result.claim_id,
        claim_version=result.claim_version,
        claim_fingerprint=result.claim_fingerprint,
        result_content_hash=content_hash(result),
        system=result.system,
        status=result.status,
        execution_status=result.execution_status,
        execution_mode=result.execution_mode,
        tool_version=result.tool_version,
        summary=result.summary,
        encoded_domain=result.encoded_domain,
        assumption_ids=result.assumption_ids,
        source_sha256=str(source_sha256) if source_sha256 else None,
        counterexample=result.counterexample,
        limitations=result.limitations,
        unresolved_obligations=result.unresolved_obligations,
        artifact_paths=result.artifact_paths,
    )


def _json_names(directory: Path, suffix: str) -> tuple[str, ...]:
    if not directory.is_dir():
        return ()
    return tuple(sorted(path.name.removesuffix(suffix) for path in directory.glob(f"*{suffix}")))


def load_verified_p3_bundle(repo_root: Path, bundle_dir: Path) -> VerifiedP3Bundle:
    """Verify and load a complete P3 bundle without importing adapters."""

    try:
        index = verify_dossier_bundle(repo_root, bundle_dir)
    except (OSError, ValueError) as exc:
        raise NotebookProjectionError(f"P3 bundle verification failed: {exc}") from exc
    root = bundle_dir if bundle_dir.is_absolute() else repo_root / bundle_dir
    root = root.resolve()
    try:
        plan = DossierPlan.model_validate_json(
            (root / "plan.snapshot.json").read_text(encoding="utf-8")
        )
    except (OSError, ValueError) as exc:
        raise NotebookProjectionError(f"cannot load the P3 plan snapshot: {exc}") from exc
    if plan.plan_id != index.plan_id or plan.content_hash != index.plan_content_hash:
        raise NotebookProjectionError("P3 plan snapshot does not match the index")
    case_ids = tuple(entry.case_id for entry in index.entries)
    if case_ids != plan.dossier_order:
        raise NotebookProjectionError("P3 index case order does not match the plan")

    expected_dossiers = tuple(sorted(case_ids))
    if _json_names(root / "dossiers", ".dossier.json") != expected_dossiers:
        raise NotebookProjectionError("P3 dossier file set is not exact")
    if _json_names(root / "communications", ".json") != expected_dossiers:
        raise NotebookProjectionError("P3 communication file set is not exact")
    if _json_names(root / "profiles", ".json") != expected_dossiers:
        raise NotebookProjectionError("P3 profile file set is not exact")
    if _json_names(root / "claim-reports", ".report.json") != expected_dossiers:
        raise NotebookProjectionError("P3 claim-report file set is not exact")

    dossiers: dict[str, ValidationDossier] = {}
    communications: dict[str, TheoremCommunication] = {}
    profiles: dict[str, ValidationProfile] = {}
    reports: dict[str, QualificationReport] = {}
    expected_audit_files: set[str] = set()
    for entry in index.entries:
        case_id = entry.case_id
        try:
            dossier = ValidationDossier.model_validate_json(
                (root / "dossiers" / f"{case_id}.dossier.json").read_text(
                    encoding="utf-8"
                )
            )
            communication = TheoremCommunication.model_validate_json(
                (root / "communications" / f"{case_id}.json").read_text(
                    encoding="utf-8"
                )
            )
            profile = ValidationProfile.model_validate_json(
                (root / "profiles" / f"{case_id}.json").read_text(encoding="utf-8")
            )
            report = QualificationReport.model_validate_json(
                (root / "claim-reports" / f"{case_id}.report.json").read_text(
                    encoding="utf-8"
                )
            )
        except (OSError, ValueError) as exc:
            raise NotebookProjectionError(
                f"{case_id}: cannot load a P3 dossier record: {exc}"
            ) from exc
        if dossier.dossier_id != entry.dossier_id:
            raise NotebookProjectionError(f"{case_id}: dossier ID mismatch")
        if dossier.content_hash != entry.dossier_content_hash:
            raise NotebookProjectionError(f"{case_id}: dossier hash mismatch")
        if dossier.communication != communication:
            raise NotebookProjectionError(f"{case_id}: communication snapshot mismatch")
        if dossier.profile != profile:
            raise NotebookProjectionError(f"{case_id}: profile snapshot mismatch")
        if dossier.report != report:
            raise NotebookProjectionError(f"{case_id}: claim report snapshot mismatch")
        if dossier.conclusion.status is not entry.conclusion_status:
            raise NotebookProjectionError(f"{case_id}: conclusion status mismatch")
        if dossier.conclusion.unresolved_obligations != entry.unresolved_obligations:
            raise NotebookProjectionError(
                f"{case_id}: unresolved obligations mismatch"
            )
        if len(report.claims) != 1:
            raise NotebookProjectionError(
                f"{case_id}: claim report must contain exactly one claim"
            )
        if report.claims[0].fingerprint != communication.claim.fingerprint:
            raise NotebookProjectionError(f"{case_id}: report claim fingerprint mismatch")
        for audit in dossier.correspondence_audits:
            expected_audit_files.add(f"{case_id}__{audit.checks[0].check_id}.json")
        dossiers[case_id] = dossier
        communications[case_id] = communication
        profiles[case_id] = profile
        reports[case_id] = report

    audit_directory = root / "correspondence-audits"
    actual_audits = (
        {path.name for path in audit_directory.glob("*.json")}
        if audit_directory.is_dir()
        else set()
    )
    if actual_audits != expected_audit_files:
        raise NotebookProjectionError("P3 correspondence-audit file set is not exact")

    return VerifiedP3Bundle(
        root=root,
        repo_root=repo_root.resolve(),
        index=index,
        plan=plan,
        dossiers=dossiers,
        communications=communications,
        profiles=profiles,
        claim_reports=reports,
    )


def build_projection(plan: NotebookPlan, bundle: VerifiedP3Bundle) -> NotebookProjection:
    """Project the verified P3 dossiers without recomputing any conclusion."""

    if plan.expected_dossier_plan_id != bundle.plan.plan_id:
        raise NotebookProjectionError("notebook plan does not pin the P3 dossier plan")
    if plan.expected_dossier_plan_content_hash != bundle.plan.content_hash:
        raise NotebookProjectionError(
            "notebook plan does not pin the P3 dossier plan content hash"
        )
    if plan.investigation_id != bundle.plan.investigation_id:
        raise NotebookProjectionError("notebook investigation does not match P3")
    if plan.case_order != bundle.plan.dossier_order:
        raise NotebookProjectionError("notebook case order does not match the P3 plan")
    index_case_ids = tuple(entry.case_id for entry in bundle.index.entries)
    if list(plan.case_order) != list(index_case_ids):
        raise NotebookProjectionError("notebook case order does not match the P3 index")

    cases: list[ProjectedCase] = []
    for case_id in plan.case_order:
        dossier = bundle.dossiers[case_id]
        communication = bundle.communications[case_id]
        profile = bundle.profiles[case_id]
        report = bundle.claim_reports[case_id]
        claim = communication.claim
        selected = next(
            (
                interpretation
                for interpretation in communication.interpretations
                if interpretation.interpretation_id
                == communication.selected_interpretation_id
            ),
            None,
        )
        cases.append(
            ProjectedCase(
                case_id=case_id,
                dossier_id=dossier.dossier_id,
                dossier_content_hash=dossier.content_hash,
                dossier_path=f"dossiers/{case_id}.dossier.json",
                communication_id=communication.communication_id,
                communication_path=f"communications/{case_id}.json",
                profile_id=profile.profile_id,
                profile_path=f"profiles/{case_id}.json",
                claim_report_path=f"claim-reports/{case_id}.report.json",
                claim_role=communication.claim_role,
                communication_standing=communication.standing,
                claim=claim,
                source_artifacts=tuple(
                    _project_artifact(artifact)
                    for artifact in communication.source_artifacts
                ),
                source_spans=communication.source_spans,
                selected_interpretation=selected,
                normalizations=communication.claim_normalizations,
                claim_limitations=claim.limitations,
                claim_unresolved_obligations=claim.unresolved_obligations,
                communication_limitations=communication.limitations,
                communication_unresolved_obligations=(
                    communication.unresolved_obligations
                ),
                profile_limitations=profile.limitations,
                checks=profile.checks,
                coverage=dossier.check_coverage,
                evidence=tuple(
                    _project_evidence(result) for result in report.results
                ),
                correspondence_audits=dossier.correspondence_audits,
                conclusion=dossier.conclusion,
                comparator_result_ids=dossier.comparator_result_ids,
                limitations=dossier.limitations,
                artifact_refs=dossier.artifact_refs,
            )
        )
    manuscript_reference = None
    if plan.manuscript_reference_path is not None:
        reference_path = resolve_repo_path(
            bundle.repo_root, plan.manuscript_reference_path
        )
        manuscript_reference = load_manuscript_reference(reference_path)
        validate_manuscript_reference(bundle.repo_root, manuscript_reference)
        validate_manuscript_reference_against_projection(
            manuscript_reference,
            p3_plan_id=bundle.plan.plan_id,
            p3_plan_content_hash=bundle.plan.content_hash,
            cases=cases,
        )
        if (
            plan.expected_manuscript_reference_id
            != manuscript_reference.reference_id
        ):
            raise NotebookProjectionError(
                "notebook plan does not pin the manuscript reference ID"
            )
        if (
            plan.expected_manuscript_reference_content_hash
            != manuscript_reference.content_hash
        ):
            raise NotebookProjectionError(
                "notebook plan does not pin the manuscript reference content hash"
            )
    return NotebookProjection(
        projection_id="",
        plan_id=plan.plan_id,
        investigation_id=plan.investigation_id,
        p3_plan_id=bundle.plan.plan_id,
        p3_plan_content_hash=bundle.plan.content_hash,
        p3_index_id=bundle.index.index_id,
        p3_index_content_hash=bundle.index.content_hash,
        p3_index_limitations=bundle.index.limitations,
        p2_manifest_id=bundle.index.p2_manifest_id,
        p2_execution_map_id=bundle.index.p2_execution_map_id,
        p2_report_sha256=bundle.index.p2_report_sha256,
        cases=tuple(cases),
        manuscript_reference=manuscript_reference,
        limitations=plan.limitations,
        provenance=(
            *plan.provenance,
            f"p3-plan:{bundle.plan.plan_id}",
            f"p3-index:{bundle.index.index_id}",
            "projection:reader-facing-not-new-evidence",
        ),
    )


def projection_bytes(projection: NotebookProjection) -> bytes:
    return (
        json.dumps(
            projection.model_dump(mode="json"),
            indent=2,
            sort_keys=True,
            ensure_ascii=False,
        )
        + "\n"
    ).encode("utf-8")


def p3_r1_scoping_violations(projection: NotebookProjection) -> tuple[str, ...]:
    """Return every place the P3-R1 phrase escapes an unavailable result record.

    The phrase is allowed only inside evidence records for tools whose recorded
    execution status is ``not_installed``. It is never allowed in a global
    limitation, a bounded conclusion, a case-wide summary, or a global notebook
    summary. On a hosted P3 bundle only the unavailable Isabelle result contains
    it; a local bundle with no Rocq also records it under the unavailable Rocq
    result, and P4 preserves that result-scoped limitation rather than hiding it.
    """

    violations: list[str] = []

    def inspect(label: str, value: str, *, allowed: bool = False) -> None:
        if P3_R1_PHRASE in value and not allowed:
            violations.append(label)

    for index, text in enumerate(projection.limitations):
        inspect(f"projection.limitations[{index}]", text)
    for index, text in enumerate(projection.p3_index_limitations):
        inspect(f"projection.p3_index_limitations[{index}]", text)
    for index, text in enumerate(projection.provenance):
        inspect(f"projection.provenance[{index}]", text)

    for case in projection.cases:
        vectors = {
            "case.limitations": case.limitations,
            "case.claim_limitations": case.claim_limitations,
            "case.claim_unresolved_obligations": case.claim_unresolved_obligations,
            "case.communication_limitations": case.communication_limitations,
            "case.communication_unresolved_obligations": (
                case.communication_unresolved_obligations
            ),
            "case.profile_limitations": case.profile_limitations,
            "case.conclusion.limitations": case.conclusion.limitations,
            "case.conclusion.unresolved_obligations": (
                case.conclusion.unresolved_obligations
            ),
            "case.conclusion.prohibited_inferences": (
                case.conclusion.prohibited_inferences
            ),
        }
        for label, values in vectors.items():
            for index, text in enumerate(values):
                inspect(f"{case.case_id}:{label}[{index}]", text)
        for artifact in case.source_artifacts:
            for index, text in enumerate(artifact.limitations):
                inspect(
                    f"{case.case_id}:source_artifact.limitations[{index}]", text
                )
        for span in case.source_spans:
            for index, text in enumerate(span.limitations):
                inspect(f"{case.case_id}:source_span.limitations[{index}]", text)
        if case.selected_interpretation is not None:
            for index, text in enumerate(
                case.selected_interpretation.unresolved_obligations
            ):
                inspect(
                    f"{case.case_id}:interpretation.unresolved_obligations[{index}]",
                    text,
                )
        for normalization in case.normalizations:
            inspect(
                f"{case.case_id}:normalization.explanation", normalization.explanation
            )
        for check in case.checks:
            for index, text in enumerate(check.limitations):
                inspect(f"{case.case_id}:check.limitations[{index}]", text)
        for coverage in case.coverage:
            inspect(f"{case.case_id}:coverage.notes", coverage.notes)
        for audit in case.correspondence_audits:
            for index, text in enumerate(audit.limitations):
                inspect(f"{case.case_id}:audit.limitations[{index}]", text)
            for index, text in enumerate(audit.unresolved_obligations):
                inspect(f"{case.case_id}:audit.unresolved_obligations[{index}]", text)
            for check in audit.checks:
                inspect(f"{case.case_id}:audit.check.details", check.details)
                for index, text in enumerate(check.limitations):
                    inspect(
                        f"{case.case_id}:audit.check.limitations[{index}]", text
                    )
        for result in case.evidence:
            unavailable = result.execution_status is ExecutionStatus.NOT_INSTALLED
            inspect(
                f"{case.case_id}:{result.result_id}:summary",
                result.summary,
                allowed=unavailable,
            )
            inspect(
                f"{case.case_id}:{result.result_id}:encoded_domain",
                result.encoded_domain,
            )
            for index, text in enumerate(result.limitations):
                inspect(
                    f"{case.case_id}:{result.result_id}:limitations[{index}]",
                    text,
                    allowed=unavailable,
                )
            for index, text in enumerate(result.unresolved_obligations):
                inspect(
                    f"{case.case_id}:{result.result_id}:unresolved_obligations[{index}]",
                    text,
                )
    return tuple(violations)
