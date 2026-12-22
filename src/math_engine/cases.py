"""Strict, immutable declarative case manifests.

A manifest selects registered adapters and predeclares checks. It contains no
commands, import paths, executable paths, source code, or arbitrary options.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Literal

from pydantic import field_validator, model_validator

from math_engine.adapters.protocol import is_adapter_id
from math_engine.canonical import (
    content_hash,
    derived_id,
    is_sha256,
    safe_relative_path,
)
from math_engine.models import FrozenModel
from math_engine.validation_profiles import ValidationCheck


class CaseManifestError(ValueError):
    """Raised when a manifest cannot be loaded or validated."""


class CapabilityProbe(FrozenModel):
    """A declared probe that may add a capability record but never evidence."""

    adapter_id: str
    probe_key: str
    system: str
    description: str = ""

    @field_validator("adapter_id")
    @classmethod
    def _adapter_id(cls, value: str) -> str:
        if not is_adapter_id(value):
            raise ValueError("capability probe adapter_id is malformed")
        return value

    @field_validator("probe_key", "system")
    @classmethod
    def _non_empty(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("capability probe fields must be non-empty")
        return value


class CaseCheckBinding(FrozenModel):
    """One declared check and the trusted adapter expected to execute it."""

    adapter_id: str
    check: ValidationCheck

    @field_validator("adapter_id")
    @classmethod
    def _adapter_id(cls, value: str) -> str:
        if not is_adapter_id(value):
            raise ValueError("check binding adapter_id is malformed")
        return value


class CaseClaim(FrozenModel):
    """One pinned claim and its declarative checks."""

    case_id: str
    claim_path: str
    expected_claim_id: str
    expected_claim_version: str
    expected_claim_fingerprint: str
    checks: tuple[CaseCheckBinding, ...]

    @field_validator("case_id", "expected_claim_id", "expected_claim_version")
    @classmethod
    def _non_empty(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("case fields must be non-empty")
        return value

    @field_validator("claim_path")
    @classmethod
    def _safe_path(cls, value: str) -> str:
        return safe_relative_path(value)

    @field_validator("expected_claim_fingerprint")
    @classmethod
    def _fingerprint(cls, value: str) -> str:
        if not is_sha256(value):
            raise ValueError("expected_claim_fingerprint must be lowercase SHA-256")
        return value


class CaseManifest(FrozenModel):
    """Versioned declarative plan for one investigation."""

    schema_version: Literal["math-case-manifest-v1"] = "math-case-manifest-v1"
    manifest_id: str
    investigation_id: str
    claims: tuple[CaseClaim, ...]
    execution_order: tuple[str, ...]
    capability_probes: tuple[CapabilityProbe, ...] = ()
    binding_audit: Literal["declared_metadata_only", "none"] = (
        "declared_metadata_only"
    )
    limitations: tuple[str, ...] = ()
    provenance: tuple[str, ...] = ()

    @field_validator("investigation_id")
    @classmethod
    def _investigation_id(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("investigation_id must be non-empty")
        return value

    @field_validator("execution_order")
    @classmethod
    def _execution_order(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if not value or any(not item.strip() for item in value):
            raise ValueError("execution_order must contain non-empty check IDs")
        if len(value) != len(set(value)):
            raise ValueError("execution_order check IDs must be unique")
        return value

    def semantic_payload(self) -> dict[str, object]:
        return self.model_dump(mode="json", exclude={"manifest_id"})

    @property
    def semantic_id(self) -> str:
        return derived_id("case-manifest", self.semantic_payload())

    @property
    def content_hash(self) -> str:
        return content_hash(self)

    @model_validator(mode="after")
    def _validate_manifest(self) -> CaseManifest:
        expected = self.semantic_id
        if self.manifest_id and self.manifest_id != expected:
            raise ValueError("manifest_id does not match semantic identity")
        object.__setattr__(self, "manifest_id", expected)
        if not self.claims:
            raise ValueError("case manifest needs at least one claim case")

        case_ids = [case.case_id for case in self.claims]
        if len(case_ids) != len(set(case_ids)):
            raise ValueError("case IDs must be unique")
        claim_keys = [
            (case.expected_claim_id, case.expected_claim_version)
            for case in self.claims
        ]
        if len(claim_keys) != len(set(claim_keys)):
            raise ValueError("claim cases must not repeat a claim version")

        check_ids = [
            binding.check.check_id
            for case in self.claims
            for binding in case.checks
        ]
        if len(check_ids) != len(set(check_ids)):
            raise ValueError("check IDs must be unique across the manifest")
        if not check_ids:
            raise ValueError("case manifest needs at least one evidence check")
        if set(self.execution_order) != set(check_ids):
            raise ValueError(
                "execution_order must list every manifest check exactly once"
            )

        probe_adapter_ids = [probe.adapter_id for probe in self.capability_probes]
        if len(probe_adapter_ids) != len(set(probe_adapter_ids)):
            raise ValueError("capability probe adapter IDs must be unique")
        probe_keys = [probe.probe_key for probe in self.capability_probes]
        if len(probe_keys) != len(set(probe_keys)):
            raise ValueError("capability probe keys must be unique")
        return self

    def summary(self) -> dict[str, object]:
        return {
            "manifest_id": self.manifest_id,
            "investigation_id": self.investigation_id,
            "claims": len(self.claims),
            "checks": sum(len(case.checks) for case in self.claims),
            "execution_order": len(self.execution_order),
            "capability_probes": len(self.capability_probes),
            "binding_audit": self.binding_audit,
        }


def load_case_manifest(path: Path) -> CaseManifest:
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise CaseManifestError(f"cannot read case manifest {path}: {exc}") from exc
    try:
        payload = json.loads(text)
    except json.JSONDecodeError as exc:
        raise CaseManifestError(f"case manifest is not valid JSON: {exc}") from exc
    try:
        return CaseManifest.model_validate(payload)
    except ValueError as exc:
        raise CaseManifestError(f"case manifest failed validation: {exc}") from exc


def build_case_manifest(**data: object) -> CaseManifest:
    payload = dict(data)
    payload["manifest_id"] = ""
    return CaseManifest.model_validate(payload)
