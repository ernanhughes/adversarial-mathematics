"""Correspondence audits and reviewer attestations."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Literal

from pydantic import Field, field_validator, model_validator

from math_engine.canonical import derived_id, is_sha256
from math_engine.models import FrozenModel


class CorrespondenceStatus(StrEnum):
    ALIGNED = "aligned"
    MISMATCH = "mismatch"
    DISPUTED = "disputed"
    UNRESOLVED = "unresolved"
    SEMANTIC_EQUIVALENCE_NOT_ESTABLISHED = "semantic_equivalence_not_established"


class CorrespondenceMethod(StrEnum):
    STRUCTURAL = "structural"
    STATEMENT_ALIGNMENT = "statement_alignment"
    REVIEWER_ATTESTATION = "reviewer_attestation"
    MIXED = "mixed"


class CorrespondenceCheck(FrozenModel):
    schema_version: Literal["math-correspondence-check-v1"] = (
        "math-correspondence-check-v1"
    )
    check_id: str
    method: CorrespondenceMethod
    status: CorrespondenceStatus
    communication_id: str
    claim_fingerprint: str
    formalization_binding_id: str | None = None
    source_span_ids: tuple[str, ...] = ()
    source_hashes: dict[str, str] = Field(default_factory=dict)
    details: str
    limitations: tuple[str, ...] = ()

    @field_validator("check_id", "details")
    @classmethod
    def _non_empty(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("correspondence check fields must be non-empty")
        return value

    @field_validator("claim_fingerprint")
    @classmethod
    def _fingerprint(cls, value: str) -> str:
        if not is_sha256(value):
            raise ValueError("claim_fingerprint must be lowercase SHA-256")
        return value

    @field_validator("source_hashes")
    @classmethod
    def _hashes(cls, value: dict[str, str]) -> dict[str, str]:
        for item in value.values():
            if not is_sha256(item):
                raise ValueError("source hashes must be lowercase SHA-256")
        return value

    @model_validator(mode="after")
    def _source_closure(self) -> CorrespondenceCheck:
        if self.method in {
            CorrespondenceMethod.STRUCTURAL,
            CorrespondenceMethod.STATEMENT_ALIGNMENT,
            CorrespondenceMethod.REVIEWER_ATTESTATION,
            CorrespondenceMethod.MIXED,
        }:
            if not self.source_span_ids:
                raise ValueError("correspondence needs exact source spans")
            if set(self.source_hashes) != set(self.source_span_ids):
                raise ValueError("source hashes must cover every source span")
            if not self.formalization_binding_id:
                raise ValueError("correspondence needs a formalization binding")
        return self


class ReviewerAttestation(FrozenModel):
    schema_version: Literal["math-reviewer-attestation-v1"] = (
        "math-reviewer-attestation-v1"
    )
    attestation_id: str
    reviewer: str
    reviewer_role: str
    statement: str
    communication_id: str
    claim_fingerprint: str
    formalization_binding_id: str
    source_span_ids: tuple[str, ...]
    source_hashes: dict[str, str]
    attested_at: datetime
    signature: str

    @field_validator("reviewer", "reviewer_role", "statement", "signature")
    @classmethod
    def _non_empty(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("reviewer attestation fields must be non-empty")
        return value

    @field_validator("claim_fingerprint")
    @classmethod
    def _fingerprint(cls, value: str) -> str:
        if not is_sha256(value):
            raise ValueError("claim_fingerprint must be lowercase SHA-256")
        return value

    @field_validator("source_hashes")
    @classmethod
    def _hashes(cls, value: dict[str, str]) -> dict[str, str]:
        for item in value.values():
            if not is_sha256(item):
                raise ValueError("source hashes must be lowercase SHA-256")
        return value

    def semantic_payload(self) -> dict[str, object]:
        return self.model_dump(mode="json", exclude={"attestation_id"})

    @property
    def semantic_id(self) -> str:
        return derived_id("attestation", self.semantic_payload())

    @model_validator(mode="after")
    def _derived_id(self) -> ReviewerAttestation:
        expected = self.semantic_id
        if self.attestation_id and self.attestation_id != expected:
            raise ValueError("attestation_id does not match semantic identity")
        object.__setattr__(self, "attestation_id", expected)
        if not self.source_span_ids:
            raise ValueError("reviewer attestation needs at least one source span")
        if set(self.source_hashes) != set(self.source_span_ids):
            raise ValueError("attestation hashes must cover every source span")
        return self


_STATUS_PRECEDENCE = (
    CorrespondenceStatus.MISMATCH,
    CorrespondenceStatus.DISPUTED,
    CorrespondenceStatus.UNRESOLVED,
    CorrespondenceStatus.SEMANTIC_EQUIVALENCE_NOT_ESTABLISHED,
    CorrespondenceStatus.ALIGNED,
)


class CorrespondenceAudit(FrozenModel):
    schema_version: Literal["math-correspondence-audit-v1"] = (
        "math-correspondence-audit-v1"
    )
    audit_id: str
    communication_id: str
    claim_fingerprint: str
    method: CorrespondenceMethod
    status: CorrespondenceStatus
    checks: tuple[CorrespondenceCheck, ...]
    reviewer_attestation: ReviewerAttestation | None = None
    semantic_equivalence: Literal["not_established"] = "not_established"
    limitations: tuple[str, ...] = ()
    unresolved_obligations: tuple[str, ...] = ()

    @field_validator("claim_fingerprint")
    @classmethod
    def _fingerprint(cls, value: str) -> str:
        if not is_sha256(value):
            raise ValueError("claim_fingerprint must be lowercase SHA-256")
        return value

    def semantic_payload(self) -> dict[str, object]:
        return self.model_dump(mode="json", exclude={"audit_id"})

    @property
    def semantic_id(self) -> str:
        return derived_id("correspondence", self.semantic_payload())

    @model_validator(mode="after")
    def _validate_audit(self) -> CorrespondenceAudit:
        expected = self.semantic_id
        if self.audit_id and self.audit_id != expected:
            raise ValueError("audit_id does not match semantic identity")
        object.__setattr__(self, "audit_id", expected)
        check_ids = [check.check_id for check in self.checks]
        if len(check_ids) != len(set(check_ids)):
            raise ValueError("correspondence check IDs must be unique")
        if not self.checks:
            raise ValueError("correspondence audit needs at least one check")
        for check in self.checks:
            if check.communication_id != self.communication_id:
                raise ValueError("correspondence check communication mismatch")
            if check.claim_fingerprint != self.claim_fingerprint:
                raise ValueError("correspondence check claim mismatch")

        statuses = {check.status for check in self.checks}
        expected_status = next(
            (status for status in _STATUS_PRECEDENCE if status in statuses),
            CorrespondenceStatus.ALIGNED,
        )
        if self.status is not expected_status:
            raise ValueError(
                "correspondence audit status does not match check precedence"
            )

        if self.reviewer_attestation is not None:
            attestation = self.reviewer_attestation
            if attestation.communication_id != self.communication_id:
                raise ValueError("reviewer attestation communication mismatch")
            if attestation.claim_fingerprint != self.claim_fingerprint:
                raise ValueError("reviewer attestation claim mismatch")
        if (
            self.method
            in {
                CorrespondenceMethod.REVIEWER_ATTESTATION,
                CorrespondenceMethod.MIXED,
            }
            and self.status is CorrespondenceStatus.ALIGNED
            and self.reviewer_attestation is None
        ):
            raise ValueError(
                "aligned reviewer correspondence requires a complete attestation"
            )
        return self


def build_reviewer_attestation(**data: object) -> ReviewerAttestation:
    payload = dict(data)
    payload["attestation_id"] = ""
    return ReviewerAttestation.model_validate(payload)


def build_correspondence_audit(**data: object) -> CorrespondenceAudit:
    payload = dict(data)
    payload["audit_id"] = ""
    return CorrespondenceAudit.model_validate(payload)
