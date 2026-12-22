"""Trusted adapter boundary for declarative mathematical cases.

An adapter is executable code registered by Math. A case manifest may select an
adapter ID, but it may never supply code, commands, import paths, environment
settings, executable paths, or arbitrary options.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol, runtime_checkable

from pydantic import field_validator, model_validator

from math_engine.models import (
    Claim,
    EvidenceResult,
    FormalizationBinding,
    FrozenModel,
    ToolCapability,
)
from math_engine.validation_profiles import (
    MAX_EXTERNAL_TIMEOUT_SECONDS,
    DependencyFamily,
    ValidationCheck,
    ValidationPurpose,
)

ADAPTER_ID_RE = re.compile(r"^[a-z][a-z0-9-]*(?:\.[a-z0-9-]+)+$")


def is_adapter_id(value: str) -> bool:
    return isinstance(value, str) and bool(ADAPTER_ID_RE.fullmatch(value))


class AdapterDescriptor(FrozenModel):
    """Declarative, immutable description of one trusted operation."""

    adapter_id: str
    system: str
    dependency_family: DependencyFamily
    supported_purposes: tuple[ValidationPurpose, ...] = ()
    supported_claim_ids: tuple[str, ...] = ()
    probe_key: str
    produces_evidence: bool = True
    description: str

    @field_validator("adapter_id")
    @classmethod
    def _adapter_id(cls, value: str) -> str:
        if not is_adapter_id(value):
            raise ValueError(
                "adapter_id must be a lowercase dotted identifier such as "
                "'sympy.lorentz-physical.v1'"
            )
        return value

    @field_validator("system", "probe_key", "description")
    @classmethod
    def _non_empty(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("adapter descriptor fields must be non-empty")
        return value

    @field_validator("supported_purposes", "supported_claim_ids")
    @classmethod
    def _unique(cls, value: tuple):
        if len(value) != len(set(value)):
            raise ValueError("adapter descriptor lists must be unique")
        return value

    @model_validator(mode="after")
    def _evidence_boundary(self) -> AdapterDescriptor:
        if self.produces_evidence:
            if not self.supported_purposes:
                raise ValueError("evidence adapters must declare a validation purpose")
            if not self.supported_claim_ids:
                raise ValueError("evidence adapters must declare supported claims")
        elif self.supported_purposes or self.supported_claim_ids:
            raise ValueError(
                "probe-only adapters cannot declare evidence purposes or claims"
            )
        return self

    def summary(self) -> dict[str, object]:
        return {
            "adapter_id": self.adapter_id,
            "system": self.system,
            "dependency_family": self.dependency_family.value,
            "supported_purposes": [
                purpose.value for purpose in self.supported_purposes
            ],
            "supported_claim_ids": list(self.supported_claim_ids),
            "probe_key": self.probe_key,
            "produces_evidence": self.produces_evidence,
            "description": self.description,
        }


@dataclass(frozen=True)
class AdapterRequest:
    """Validated inputs supplied to a trusted adapter operation."""

    repo_root: Path
    claim: Claim
    check: ValidationCheck
    formalization_binding: FormalizationBinding | None
    capability: ToolCapability
    timeout_seconds: int

    def __post_init__(self) -> None:
        if (
            isinstance(self.timeout_seconds, bool)
            or not isinstance(self.timeout_seconds, int)
            or self.timeout_seconds <= 0
            or self.timeout_seconds > MAX_EXTERNAL_TIMEOUT_SECONDS
        ):
            raise ValueError(
                "adapter timeout must be a positive integer no greater than "
                f"{MAX_EXTERNAL_TIMEOUT_SECONDS}"
            )


@runtime_checkable
class Adapter(Protocol):
    descriptor: AdapterDescriptor

    def probe(self) -> ToolCapability:
        """Return one honest capability record for this dependency family."""

    def execute(self, request: AdapterRequest) -> EvidenceResult:
        """Execute the trusted operation and return one evidence record."""


class AdapterError(RuntimeError):
    """Raised when adapter registration, probing, or execution is invalid."""
