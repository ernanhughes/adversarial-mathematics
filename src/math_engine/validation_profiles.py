"""Predeclared validation profiles and check classifications."""

from __future__ import annotations

from enum import StrEnum
from typing import Literal

from pydantic import field_validator, model_validator

from math_engine.canonical import derived_id, is_sha256
from math_engine.models import EvidenceStatus, FrozenModel


class ValidationPurpose(StrEnum):
    PROOF = "proof"
    COMPUTATION = "computation"
    COUNTEREXAMPLE = "counterexample"
    CORRESPONDENCE = "correspondence"
    NEGATIVE_CONTROL = "negative_control"
    COMPARATOR = "comparator"


class CheckClassification(StrEnum):
    REQUIRED = "required"
    ADVISORY = "advisory"


class CheckApplicability(StrEnum):
    ALWAYS = "always"
    WHEN_SYSTEM_AVAILABLE = "when_system_available"
    MANUAL = "manual"


class DependencyFamily(StrEnum):
    LEAN_KERNEL = "lean_kernel"
    ROCQ_KERNEL = "rocq_kernel"
    ISABELLE_KERNEL = "isabelle_kernel"
    SYMPY = "sympy"
    Z3 = "z3"
    SOURCE_CORRESPONDENCE = "source_correspondence"
    REVIEWER_ATTESTATION = "reviewer_attestation"
    OTHER = "other"


class CheckSystem(StrEnum):
    LEAN4 = "lean4"
    ROCQ = "rocq"
    ISABELLE = "isabelle"
    SYMPY = "sympy"
    Z3 = "z3"
    SOURCE = "source"
    REVIEWER = "reviewer"
    ANY = "any"


class ExpectedOutcome(StrEnum):
    SUCCESS = "success"
    FAILURE = "failure"
    NOT_INSTALLED = "not_installed"
    ANY = "any"


DEFAULT_EXTERNAL_TIMEOUT_SECONDS = 120
MAX_EXTERNAL_TIMEOUT_SECONDS = 600


_POSITIVE_STATUSES = {
    EvidenceStatus.FORMALLY_VERIFIED,
    EvidenceStatus.COMPUTATION_VERIFIED_WITHIN_DOMAIN,
}


class ValidationCheck(FrozenModel):
    schema_version: Literal["math-validation-check-v1"] = "math-validation-check-v1"
    check_id: str
    purpose: ValidationPurpose
    classification: CheckClassification
    applicability: CheckApplicability = CheckApplicability.ALWAYS
    dependency_family: DependencyFamily
    system: CheckSystem
    expected_outcome: ExpectedOutcome
    expected_statuses: tuple[EvidenceStatus, ...] = ()
    formalization_binding_id: str | None = None
    timeout_seconds: int | None = None
    limitations: tuple[str, ...] = ()

    @field_validator("check_id")
    @classmethod
    def _check_id(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("check_id must be non-empty")
        return value

    @field_validator("timeout_seconds", mode="before")
    @classmethod
    def _timeout_type(cls, value):
        if value is None:
            return None
        if isinstance(value, bool) or not isinstance(value, int):
            raise ValueError("timeout_seconds must be a positive integer or null")
        return value

    @property
    def is_primary(self) -> bool:
        return self.purpose in {
            ValidationPurpose.PROOF,
            ValidationPurpose.COMPUTATION,
            ValidationPurpose.COUNTEREXAMPLE,
        }

    @model_validator(mode="after")
    def _negative_control_policy(self) -> ValidationCheck:
        if self.timeout_seconds is not None and self.timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be positive")
        if (
            self.timeout_seconds is not None
            and self.timeout_seconds > MAX_EXTERNAL_TIMEOUT_SECONDS
        ):
            raise ValueError(
                f"timeout_seconds may not exceed {MAX_EXTERNAL_TIMEOUT_SECONDS}"
            )
        if self.purpose is ValidationPurpose.NEGATIVE_CONTROL:
            forbidden = _POSITIVE_STATUSES.intersection(self.expected_statuses)
            if forbidden:
                raise ValueError(
                    "negative controls cannot predeclare positive-success statuses"
                )
        return self


class ValidationProfile(FrozenModel):
    schema_version: Literal["math-validation-profile-v1"] = (
        "math-validation-profile-v1"
    )
    profile_id: str
    communication_id: str
    claim_fingerprint: str
    checks: tuple[ValidationCheck, ...]
    required_check_ids: tuple[str, ...]
    advisory_check_ids: tuple[str, ...]
    limitations: tuple[str, ...] = ()
    provenance: tuple[str, ...] = ()

    @field_validator("communication_id")
    @classmethod
    def _communication_id(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("profile communication_id must be non-empty")
        return value

    @field_validator("claim_fingerprint")
    @classmethod
    def _fingerprint(cls, value: str) -> str:
        if not is_sha256(value):
            raise ValueError("claim_fingerprint must be lowercase SHA-256")
        return value

    def semantic_payload(self) -> dict[str, object]:
        return self.model_dump(mode="json", exclude={"profile_id"})

    @property
    def semantic_id(self) -> str:
        return derived_id("profile", self.semantic_payload())

    @model_validator(mode="after")
    def _validate_checks(self) -> ValidationProfile:
        expected = self.semantic_id
        if self.profile_id and self.profile_id != expected:
            raise ValueError("profile_id does not match semantic identity")
        object.__setattr__(self, "profile_id", expected)
        check_ids = [check.check_id for check in self.checks]
        if len(check_ids) != len(set(check_ids)):
            raise ValueError("validation check IDs must be unique")
        if len(self.required_check_ids) != len(set(self.required_check_ids)):
            raise ValueError("required check IDs must be unique")
        if len(self.advisory_check_ids) != len(set(self.advisory_check_ids)):
            raise ValueError("advisory check IDs must be unique")
        required = set(self.required_check_ids)
        advisory = set(self.advisory_check_ids)
        if required & advisory:
            raise ValueError("required and advisory checks must be disjoint")
        if required | advisory != set(check_ids):
            raise ValueError("every check must be exactly required or advisory")
        for check in self.checks:
            if check.classification is CheckClassification.REQUIRED:
                if check.check_id not in required:
                    raise ValueError("required check missing from required_check_ids")
            elif check.check_id not in advisory:
                raise ValueError("advisory check missing from advisory_check_ids")
        return self


def build_profile(**data: object) -> ValidationProfile:
    payload = dict(data)
    payload["profile_id"] = ""
    return ValidationProfile.model_validate(payload)
