"""Validation dossiers and deterministic bounded conclusions."""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Literal

from pydantic import field_validator, model_validator

from math_engine.canonical import (
    content_hash,
    derived_id,
    is_sha256,
    safe_relative_path,
    verify_artifact,
)
from math_engine.communication import (
    ClaimRole,
    CommunicationStanding,
    InterpretationStanding,
    TheoremCommunication,
)
from math_engine.correspondence import CorrespondenceAudit, CorrespondenceStatus
from math_engine.models import (
    EvidenceStatus,
    ExecutionStatus,
    FrozenModel,
    QualificationReport,
)
from math_engine.validation_profiles import (
    CheckSystem,
    ExpectedOutcome,
    ValidationProfile,
    ValidationPurpose,
)

_CHECK_SUCCESS_STATUSES = {
    EvidenceStatus.FORMALLY_VERIFIED,
    EvidenceStatus.COMPUTATION_VERIFIED_WITHIN_DOMAIN,
    EvidenceStatus.REFUTED_BY_VALID_COUNTEREXAMPLE,
}


class CoverageOutcome(StrEnum):
    SATISFIED = "satisfied"
    FAILED = "failed"
    NOT_RUN = "not_run"
    NOT_APPLICABLE = "not_applicable"


class ConclusionStatus(StrEnum):
    CONFLICTING_EVIDENCE = "conflicting_evidence"
    REFUTED_BY_VALID_COUNTEREXAMPLE = "refuted_by_valid_counterexample"
    CORRESPONDENCE_FAILURE = "correspondence_failure"
    INCOMPLETE = "incomplete"
    SOURCE_CLAIM_QUALIFIED = "source_claim_qualified"
    FORMAL_STATEMENT_VERIFIED = "formal_statement_verified"
    COMPUTATION_VERIFIED_WITHIN_DOMAIN = "computation_verified_within_domain"
    NOT_EVALUATED = "not_evaluated"


class ArtifactRole(StrEnum):
    SOURCE = "source"
    FORMAL = "formal"
    EVIDENCE = "evidence"
    REPORT = "report"
    LOG = "log"
    OTHER = "other"


class VerificationMode(StrEnum):
    RAW = "raw"
    LF_NORMALIZED = "lf_normalized"


class ArtifactRef(FrozenModel):
    schema_version: Literal["math-artifact-ref-v1"] = "math-artifact-ref-v1"
    artifact_ref_id: str
    path: str
    sha256: str
    role: ArtifactRole
    media_type: str
    verification_mode: VerificationMode = VerificationMode.RAW
    description: str | None = None
    limitations: tuple[str, ...] = ()

    @field_validator("path")
    @classmethod
    def _safe_path(cls, value: str) -> str:
        return safe_relative_path(value)

    @field_validator("sha256")
    @classmethod
    def _hash(cls, value: str) -> str:
        if not is_sha256(value):
            raise ValueError("artifact sha256 must be lowercase SHA-256")
        return value

    @field_validator("media_type")
    @classmethod
    def _media_type(cls, value: str) -> str:
        if not re.fullmatch(r"[a-z0-9.+-]+/[a-z0-9.+-]+", value):
            raise ValueError("media_type must be an IANA-style lowercase type")
        return value

    def semantic_payload(self) -> dict[str, object]:
        return self.model_dump(mode="json", exclude={"artifact_ref_id"})

    @property
    def semantic_id(self) -> str:
        return derived_id("artifact", self.semantic_payload())

    @model_validator(mode="after")
    def _derived_id(self) -> ArtifactRef:
        expected = self.semantic_id
        if self.artifact_ref_id and self.artifact_ref_id != expected:
            raise ValueError("artifact_ref_id does not match semantic identity")
        object.__setattr__(self, "artifact_ref_id", expected)
        return self


class CheckCoverage(FrozenModel):
    schema_version: Literal["math-check-coverage-v1"] = "math-check-coverage-v1"
    check_id: str
    result_ids: tuple[str, ...] = ()
    audit_ids: tuple[str, ...] = ()
    outcome: CoverageOutcome
    notes: str = ""

    @field_validator("check_id")
    @classmethod
    def _check_id(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("coverage check_id must be non-empty")
        return value

    @model_validator(mode="after")
    def _non_empty_when_satisfied(self) -> CheckCoverage:
        if self.outcome is CoverageOutcome.SATISFIED and not (
            self.result_ids or self.audit_ids
        ):
            raise ValueError("satisfied coverage needs a result or audit")
        return self


class BoundedConclusion(FrozenModel):
    schema_version: Literal["math-bounded-conclusion-v1"] = (
        "math-bounded-conclusion-v1"
    )
    conclusion_id: str
    communication_id: str
    claim_fingerprint: str
    status: ConclusionStatus
    supporting_result_ids: tuple[str, ...] = ()
    supporting_audit_ids: tuple[str, ...] = ()
    required_check_ids: tuple[str, ...] = ()
    unresolved_obligations: tuple[str, ...] = ()
    limitations: tuple[str, ...] = ()
    prohibited_inferences: tuple[str, ...] = ()

    @field_validator("claim_fingerprint")
    @classmethod
    def _fingerprint(cls, value: str) -> str:
        if not is_sha256(value):
            raise ValueError("claim_fingerprint must be lowercase SHA-256")
        return value

    def semantic_payload(self) -> dict[str, object]:
        return self.model_dump(mode="json", exclude={"conclusion_id"})

    @property
    def semantic_id(self) -> str:
        return derived_id("conclusion", self.semantic_payload())

    @model_validator(mode="after")
    def _derived_id(self) -> BoundedConclusion:
        expected = self.semantic_id
        if self.conclusion_id and self.conclusion_id != expected:
            raise ValueError("conclusion_id does not match semantic identity")
        object.__setattr__(self, "conclusion_id", expected)
        return self


@dataclass(frozen=True)
class ConclusionComputation:
    status: ConclusionStatus
    supporting_result_ids: tuple[str, ...]
    supporting_audit_ids: tuple[str, ...]
    required_check_ids: tuple[str, ...]


class ValidationDossier(FrozenModel):
    schema_version: Literal["math-validation-dossier-v1"] = (
        "math-validation-dossier-v1"
    )
    dossier_id: str
    communication: TheoremCommunication
    profile: ValidationProfile
    report: QualificationReport
    correspondence_audits: tuple[CorrespondenceAudit, ...]
    check_coverage: tuple[CheckCoverage, ...]
    comparator_result_ids: tuple[str, ...] = ()
    artifact_refs: tuple[ArtifactRef, ...]
    conclusion: BoundedConclusion
    limitations: tuple[str, ...] = ()
    provenance: tuple[str, ...] = ()

    def semantic_payload(self) -> dict[str, object]:
        return self.model_dump(mode="json", exclude={"dossier_id"})

    @property
    def semantic_id(self) -> str:
        return derived_id("dossier", self.semantic_payload())

    @property
    def content_hash(self) -> str:
        return content_hash(self)

    def verify_local_artifacts(self, repo_root: Path) -> None:
        for artifact in self.artifact_refs:
            verify_artifact(
                repo_root,
                artifact.path,
                artifact.sha256,
                normalize_lf=artifact.verification_mode is VerificationMode.LF_NORMALIZED,
            )

    @model_validator(mode="after")
    def _validate_dossier(self) -> ValidationDossier:
        expected = self.semantic_id
        if self.dossier_id and self.dossier_id != expected:
            raise ValueError("dossier_id does not match semantic identity")
        object.__setattr__(self, "dossier_id", expected)
        self._validate_cross_records()
        computed = self._compute_conclusion()
        if self.conclusion.communication_id != self.communication.communication_id:
            raise ValueError("conclusion communication mismatch")
        if self.conclusion.claim_fingerprint != self.communication.claim_fingerprint:
            raise ValueError("conclusion claim fingerprint mismatch")
        if self.conclusion.status is not computed.status:
            raise ValueError("conclusion status does not match deterministic policy")
        if self.conclusion.supporting_result_ids != computed.supporting_result_ids:
            raise ValueError("conclusion supporting results do not match policy")
        if self.conclusion.supporting_audit_ids != computed.supporting_audit_ids:
            raise ValueError("conclusion supporting audits do not match policy")
        if tuple(sorted(self.conclusion.required_check_ids)) != computed.required_check_ids:
            raise ValueError("conclusion required checks do not match profile")
        return self

    def _validate_cross_records(self) -> None:
        if self.profile.communication_id != self.communication.communication_id:
            raise ValueError("profile communication mismatch")
        if self.profile.claim_fingerprint != self.communication.claim_fingerprint:
            raise ValueError("profile claim fingerprint mismatch")

        report_claim = next(
            (
                claim
                for claim in self.report.claims
                if claim.claim_id == self.communication.claim.claim_id
                and claim.version == self.communication.claim.version
            ),
            None,
        )
        if report_claim is None:
            raise ValueError("report does not contain the communication claim")
        if report_claim.fingerprint != self.communication.claim.fingerprint:
            raise ValueError("report claim content does not match communication claim")

        results = {item.result_id: item for item in self.report.results}
        if len(results) != len(self.report.results):
            raise ValueError("duplicate result IDs in report")
        for result in self.report.results:
            if (
                result.claim_id != self.communication.claim.claim_id
                or result.claim_version != self.communication.claim.version
                or result.claim_fingerprint != self.communication.claim_fingerprint
            ):
                raise ValueError("report result references a different claim")

        audits = {item.audit_id: item for item in self.correspondence_audits}
        if len(audits) != len(self.correspondence_audits):
            raise ValueError("duplicate correspondence audit IDs")
        span_ids = {span.span_id for span in self.communication.source_spans}
        span_hashes = {
            span.span_id: artifact.content_sha256
            for span in self.communication.source_spans
            for artifact in self.communication.source_artifacts
            if artifact.artifact_id == span.artifact_id
        }
        binding_ids = {
            binding.binding_id for binding in self.communication.claim.formalizations
        }
        for audit in self.correspondence_audits:
            if audit.communication_id != self.communication.communication_id:
                raise ValueError("correspondence audit communication mismatch")
            if audit.claim_fingerprint != self.communication.claim_fingerprint:
                raise ValueError("correspondence audit claim mismatch")
            for check in audit.checks:
                if (
                    check.formalization_binding_id is not None
                    and check.formalization_binding_id not in binding_ids
                ):
                    raise ValueError("audit references an unknown formalization")
                if not set(check.source_span_ids) <= span_ids:
                    raise ValueError("audit references an unknown source span")
                for span_id in check.source_span_ids:
                    if (
                        span_id in span_hashes
                        and check.source_hashes.get(span_id) != span_hashes[span_id]
                    ):
                        raise ValueError("audit source hash does not match the span")
            if audit.reviewer_attestation is not None:
                attestation = audit.reviewer_attestation
                if attestation.formalization_binding_id not in binding_ids:
                    raise ValueError("attestation references an unknown formalization")
                if not any(
                    check.formalization_binding_id
                    == attestation.formalization_binding_id
                    for check in audit.checks
                ):
                    raise ValueError(
                        "attestation binding does not match a correspondence check"
                    )
                checked_spans = {
                    span_id
                    for check in audit.checks
                    for span_id in check.source_span_ids
                }
                if not set(attestation.source_span_ids) <= checked_spans:
                    raise ValueError(
                        "attestation references a span outside the audit checks"
                    )
                if not set(attestation.source_span_ids) <= span_ids:
                    raise ValueError("attestation references an unknown source span")
                for span_id in attestation.source_span_ids:
                    if attestation.source_hashes.get(span_id) != span_hashes.get(
                        span_id
                    ):
                        raise ValueError(
                            "attestation source hash does not match the span"
                        )

        checks = {item.check_id: item for item in self.profile.checks}
        coverage = {item.check_id: item for item in self.check_coverage}
        if len(coverage) != len(self.check_coverage):
            raise ValueError("duplicate check coverage")
        if set(checks) != set(coverage):
            raise ValueError("every profile check needs exactly one coverage record")

        covered_results: dict[str, str] = {}
        covered_audits: dict[str, str] = {}
        comparator_ids = list(self.comparator_result_ids)
        if len(comparator_ids) != len(set(comparator_ids)):
            raise ValueError("comparator result IDs must be unique")
        for check_id, item in coverage.items():
            check = checks[check_id]
            if item.outcome is CoverageOutcome.SATISFIED:
                if check.purpose is ValidationPurpose.CORRESPONDENCE:
                    if not item.audit_ids:
                        raise ValueError(
                            "satisfied correspondence coverage needs an audit"
                        )
                elif not item.result_ids:
                    raise ValueError(
                        "satisfied evidence coverage needs a result"
                    )
            for result_id in item.result_ids:
                if result_id not in results:
                    raise ValueError("coverage references an unknown result")
                if result_id in covered_results:
                    raise ValueError("result is covered by more than one check")
                covered_results[result_id] = check_id
                result = results[result_id]
                if check.system.value != "any" and result.system != check.system.value:
                    raise ValueError("result system does not match its check")
                if (
                    check.formalization_binding_id is not None
                    and check.formalization_binding_id
                    not in {
                        binding.binding_id
                        for binding in self.communication.claim.formalizations
                    }
                ):
                    raise ValueError("check references an unknown formalization")
                if check.formalization_binding_id is not None and check.system not in {
                    CheckSystem.ANY,
                    CheckSystem.SOURCE,
                    CheckSystem.REVIEWER,
                } and check.purpose is not ValidationPurpose.NEGATIVE_CONTROL:
                    binding = next(
                        item
                        for item in self.communication.claim.formalizations
                        if item.binding_id == check.formalization_binding_id
                    )
                    if binding.system != check.system.value:
                        raise ValueError(
                            "check system does not match its formalization binding"
                        )
                if check.purpose is ValidationPurpose.COMPARATOR:
                    if result_id not in comparator_ids:
                        raise ValueError(
                            "comparator result is not explicitly classified"
                        )
                elif result_id in comparator_ids:
                    raise ValueError("non-comparator result is classified as comparator")
                if (
                    result.status
                    in {
                        EvidenceStatus.FORMALLY_VERIFIED,
                        EvidenceStatus.COMPUTATION_VERIFIED_WITHIN_DOMAIN,
                    }
                    and check.purpose
                    in {
                        ValidationPurpose.NEGATIVE_CONTROL,
                        ValidationPurpose.COMPARATOR,
                    }
                ):
                    raise ValueError(
                        "positive primary evidence cannot be hidden as a control"
                    )
                if (
                    check.expected_statuses
                    and result.status not in check.expected_statuses
                ):
                    raise ValueError(
                        f"result status does not match check {check_id!r} expectation"
                    )
                if (
                    check.expected_outcome is ExpectedOutcome.SUCCESS
                    and result.status not in _CHECK_SUCCESS_STATUSES
                ):
                    raise ValueError(
                        f"check {check_id!r} expected success but the result is not successful"
                    )
                if (
                    check.expected_outcome is ExpectedOutcome.FAILURE
                    and result.status in _CHECK_SUCCESS_STATUSES
                ):
                    raise ValueError(
                        f"check {check_id!r} expected failure but the result succeeded"
                    )
                if (
                    check.expected_outcome is ExpectedOutcome.NOT_INSTALLED
                    and result.execution_status is not ExecutionStatus.NOT_INSTALLED
                ):
                    raise ValueError(
                        f"check {check_id!r} expected an unavailable tool"
                    )
            for audit_id in item.audit_ids:
                if audit_id not in audits:
                    raise ValueError("coverage references an unknown audit")
                if audit_id in covered_audits:
                    raise ValueError("audit is covered by more than one check")
                covered_audits[audit_id] = check_id
                if check.purpose is not ValidationPurpose.CORRESPONDENCE:
                    raise ValueError("audit coverage must use a correspondence check")

        if set(covered_results) != set(results):
            raise ValueError("every report result must belong to exactly one check")
        if set(covered_audits) != set(audits):
            raise ValueError("every correspondence audit must belong to a check")
        comparator_from_checks = {
            result_id
            for result_id, check_id in covered_results.items()
            if checks[check_id].purpose is ValidationPurpose.COMPARATOR
        }
        if set(comparator_ids) != comparator_from_checks:
            raise ValueError(
                "comparator_result_ids must match comparator-check results"
            )

        for artifact in self.artifact_refs:
            if artifact.sha256 and not is_sha256(artifact.sha256):
                raise ValueError("invalid artifact hash")
        source_paths = {item.snapshot_path for item in self.communication.source_artifacts}
        formal_paths = {
            binding.artifact_path
            for binding in self.communication.claim.formalizations
        }
        referenced = {item.path for item in self.artifact_refs}
        refs_by_path = {item.path: item for item in self.artifact_refs}
        if len(refs_by_path) != len(self.artifact_refs):
            raise ValueError("artifact reference paths must be unique")
        if not source_paths <= referenced:
            raise ValueError("source artifacts need local artifact references")
        if not formal_paths <= referenced:
            raise ValueError("formalization artifacts need local references")
        for source in self.communication.source_artifacts:
            ref = refs_by_path[source.snapshot_path]
            if ref.sha256 != source.content_sha256:
                raise ValueError("source artifact hash does not match its local reference")
        for result in self.report.results:
            missing = set(result.artifact_paths) - referenced
            if missing:
                raise ValueError(
                    f"result {result.result_id} references undeclared artifacts"
                )

    def _compute_conclusion(self) -> ConclusionComputation:
        return compute_conclusion(
            self.communication,
            self.profile,
            self.report,
            self.correspondence_audits,
            self.check_coverage,
        )


def compute_conclusion(
    communication: TheoremCommunication,
    profile: ValidationProfile,
    report: QualificationReport,
    correspondence_audits: tuple[CorrespondenceAudit, ...],
    check_coverage: tuple[CheckCoverage, ...],
) -> ConclusionComputation:
    """Compute the P1 bounded conclusion from validated records."""

    checks = {item.check_id: item for item in profile.checks}
    coverage = {item.check_id: item for item in check_coverage}
    results = {item.result_id: item for item in report.results}

    satisfied_check_ids = {
        check_id
        for check_id, item in coverage.items()
        if item.outcome is CoverageOutcome.SATISFIED
    }
    primary_result_ids = tuple(
        sorted(
            result_id
            for check_id, item in coverage.items()
            if check_id in satisfied_check_ids
            and checks[check_id].is_primary
            for result_id in item.result_ids
        )
    )
    kernel_ids = tuple(
        sorted(
            result_id
            for result_id in primary_result_ids
            if results[result_id].status is EvidenceStatus.FORMALLY_VERIFIED
        )
    )
    counterexample_ids = tuple(
        sorted(
            result_id
            for result_id in primary_result_ids
            if results[result_id].status
            is EvidenceStatus.REFUTED_BY_VALID_COUNTEREXAMPLE
            and results[result_id].counterexample is not None
        )
    )
    computation_ids = tuple(
        sorted(
            result_id
            for result_id in primary_result_ids
            if results[result_id].status
            is EvidenceStatus.COMPUTATION_VERIFIED_WITHIN_DOMAIN
        )
    )

    if kernel_ids and counterexample_ids:
        return ConclusionComputation(
            ConclusionStatus.CONFLICTING_EVIDENCE,
            tuple(sorted({*kernel_ids, *counterexample_ids})),
            (),
            tuple(sorted(profile.required_check_ids)),
        )
    if counterexample_ids:
        return ConclusionComputation(
            ConclusionStatus.REFUTED_BY_VALID_COUNTEREXAMPLE,
            counterexample_ids,
            (),
            tuple(sorted(profile.required_check_ids)),
        )

    correspondence_failure = any(
        audit.status
        in {
            CorrespondenceStatus.MISMATCH,
            CorrespondenceStatus.DISPUTED,
        }
        for audit in correspondence_audits
    )
    if correspondence_failure:
        return ConclusionComputation(
            ConclusionStatus.CORRESPONDENCE_FAILURE,
            tuple(sorted({*kernel_ids, *computation_ids})),
            tuple(
                sorted(
                    audit.audit_id
                    for audit in correspondence_audits
                    if audit.status
                    in {
                        CorrespondenceStatus.MISMATCH,
                        CorrespondenceStatus.DISPUTED,
                    }
                )
            ),
            tuple(sorted(profile.required_check_ids)),
        )

    required_failed = any(
        coverage[check_id].outcome
        not in {CoverageOutcome.SATISFIED, CoverageOutcome.NOT_APPLICABLE}
        for check_id in profile.required_check_ids
    )
    negative_failed = any(
        checks[check_id].purpose is ValidationPurpose.NEGATIVE_CONTROL
        and item.outcome
        not in {CoverageOutcome.SATISFIED, CoverageOutcome.NOT_APPLICABLE}
        for check_id, item in coverage.items()
    )
    if required_failed or negative_failed:
        return ConclusionComputation(
            ConclusionStatus.INCOMPLETE,
            (),
            (),
            tuple(sorted(profile.required_check_ids)),
        )

    satisfied_audit_ids = {
        audit_id
        for check_id, item in coverage.items()
        if check_id in satisfied_check_ids
        for audit_id in item.audit_ids
    }
    aligned_audits = [
        audit
        for audit in correspondence_audits
        if audit.status is CorrespondenceStatus.ALIGNED
        and audit.audit_id in satisfied_audit_ids
    ]
    positive_ids = {*kernel_ids, *computation_ids}
    selected = (
        next(
            (
                item
                for item in communication.interpretations
                if item.interpretation_id
                == communication.selected_interpretation_id
            ),
            None,
        )
        if communication.selected_interpretation_id
        else None
    )
    source_hashes = {
        span.span_id: artifact.content_sha256
        for span in communication.source_spans
        for artifact in communication.source_artifacts
        if artifact.artifact_id == span.artifact_id
    }
    audit_covers_sources = {
        audit.audit_id
        for audit in aligned_audits
        if all(
            any(
                span_id in check.source_hashes
                and check.source_hashes[span_id] == source_hashes[span_id]
                for check in audit.checks
            )
            for span_id in source_hashes
        )
    }
    positive_bindings: set[str] = set()
    for check_id, item in coverage.items():
        check = checks[check_id]
        if not check.is_primary or not check.formalization_binding_id:
            continue
        if any(result_id in positive_ids for result_id in item.result_ids):
            positive_bindings.add(check.formalization_binding_id)
    qualifying_audits = tuple(
        sorted(
            audit.audit_id
            for audit in aligned_audits
            if audit.audit_id in audit_covers_sources
            and any(
                check.formalization_binding_id in positive_bindings
                for check in audit.checks
            )
        )
    )
    unresolved_interpretation = any(
        item.standing is InterpretationStanding.UNRESOLVED
        for item in communication.interpretations
    )
    if (
        communication.claim_role is ClaimRole.SOURCE_CLAIM
        and communication.standing is CommunicationStanding.CONTRACTED
        and selected is not None
        and not unresolved_interpretation
        and positive_ids
        and qualifying_audits
    ):
        return ConclusionComputation(
            ConclusionStatus.SOURCE_CLAIM_QUALIFIED,
            tuple(sorted(positive_ids)),
            qualifying_audits,
            tuple(sorted(profile.required_check_ids)),
        )

    if kernel_ids:
        return ConclusionComputation(
            ConclusionStatus.FORMAL_STATEMENT_VERIFIED,
            kernel_ids,
            (),
            tuple(sorted(profile.required_check_ids)),
        )
    if computation_ids:
        return ConclusionComputation(
            ConclusionStatus.COMPUTATION_VERIFIED_WITHIN_DOMAIN,
            computation_ids,
            (),
            tuple(sorted(profile.required_check_ids)),
        )
    if report.results or correspondence_audits or any(
        item.outcome in {CoverageOutcome.SATISFIED, CoverageOutcome.FAILED}
        for item in check_coverage
    ):
        return ConclusionComputation(
            ConclusionStatus.INCOMPLETE,
            (),
            (),
            tuple(sorted(profile.required_check_ids)),
        )
    return ConclusionComputation(
        ConclusionStatus.NOT_EVALUATED,
        (),
        (),
        tuple(sorted(profile.required_check_ids)),
    )


def build_artifact_ref(**data: object) -> ArtifactRef:
    payload = dict(data)
    payload["artifact_ref_id"] = ""
    return ArtifactRef.model_validate(payload)


def build_bounded_conclusion(**data: object) -> BoundedConclusion:
    payload = dict(data)
    payload["conclusion_id"] = ""
    return BoundedConclusion.model_validate(payload)


def build_dossier(**data: object) -> ValidationDossier:
    payload = dict(data)
    payload["dossier_id"] = ""
    return ValidationDossier.model_validate(payload)
