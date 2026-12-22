"""Strict declarative plans for P3 validation dossiers."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Literal

from pydantic import field_validator, model_validator

from math_engine.canonical import (
    content_hash,
    derived_id,
    is_sha256,
    safe_relative_path,
)
from math_engine.models import FrozenModel


class DossierPlanError(ValueError):
    """Raised when a dossier plan cannot be loaded or validated."""


class CorrespondenceSpec(FrozenModel):
    """One deterministic structural correspondence check to execute."""

    check_id: str
    method: Literal["structural"] = "structural"
    formalization_binding_id: str
    source_span_ids: tuple[str, ...]
    translation_rules: tuple[str, ...]

    @field_validator(
        "check_id", "formalization_binding_id", "source_span_ids", "translation_rules"
    )
    @classmethod
    def _non_empty(cls, value):
        if isinstance(value, tuple):
            if not value or any(not item.strip() for item in value):
                raise ValueError("correspondence spec lists must be non-empty strings")
            if len(value) != len(set(value)):
                raise ValueError("correspondence spec lists must be unique")
            return value
        if not value.strip():
            raise ValueError("correspondence spec fields must be non-empty")
        return value


class DossierCase(FrozenModel):
    case_id: str
    claim_path: str
    expected_claim_id: str
    expected_claim_version: str
    expected_claim_fingerprint: str
    communication_path: str
    expected_communication_id: str
    profile_path: str
    expected_profile_id: str
    correspondence_specs: tuple[CorrespondenceSpec, ...] = ()

    @field_validator(
        "case_id", "expected_claim_id", "expected_claim_version"
    )
    @classmethod
    def _non_empty(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("dossier case fields must be non-empty")
        return value

    @field_validator("claim_path", "communication_path", "profile_path")
    @classmethod
    def _safe_path(cls, value: str) -> str:
        return safe_relative_path(value)

    @field_validator("expected_claim_fingerprint")
    @classmethod
    def _fingerprint(cls, value: str) -> str:
        if not is_sha256(value):
            raise ValueError("expected_claim_fingerprint must be lowercase SHA-256")
        return value

    @field_validator("expected_communication_id", "expected_profile_id")
    @classmethod
    def _derived_id(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("expected contract IDs must be non-empty")
        return value


class DossierPlan(FrozenModel):
    schema_version: Literal["math-dossier-plan-v1"] = "math-dossier-plan-v1"
    plan_id: str
    investigation_id: str
    case_manifest_path: str
    expected_case_manifest_id: str
    cases: tuple[DossierCase, ...]
    dossier_order: tuple[str, ...]
    limitations: tuple[str, ...] = ()
    provenance: tuple[str, ...] = ()

    @field_validator("investigation_id", "expected_case_manifest_id")
    @classmethod
    def _non_empty(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("plan identity fields must be non-empty")
        return value

    @field_validator("case_manifest_path")
    @classmethod
    def _safe_path(cls, value: str) -> str:
        return safe_relative_path(value)

    def semantic_payload(self) -> dict[str, object]:
        return self.model_dump(mode="json", exclude={"plan_id"})

    @property
    def semantic_id(self) -> str:
        return derived_id("dossier-plan", self.semantic_payload())

    @property
    def content_hash(self) -> str:
        return content_hash(self)

    @model_validator(mode="after")
    def _validate_plan(self) -> DossierPlan:
        expected = self.semantic_id
        if self.plan_id and self.plan_id != expected:
            raise ValueError("plan_id does not match semantic identity")
        object.__setattr__(self, "plan_id", expected)
        if not self.cases:
            raise ValueError("dossier plan needs at least one case")
        case_ids = [case.case_id for case in self.cases]
        if len(case_ids) != len(set(case_ids)):
            raise ValueError("dossier case IDs must be unique")
        if set(self.dossier_order) != set(case_ids):
            raise ValueError("dossier_order must list every case exactly once")
        if len(self.dossier_order) != len(case_ids):
            raise ValueError("dossier_order must list every case exactly once")
        spec_ids = [
            spec.check_id
            for case in self.cases
            for spec in case.correspondence_specs
        ]
        if len(spec_ids) != len(set(spec_ids)):
            raise ValueError("correspondence check IDs must be unique across the plan")
        return self

    def summary(self) -> dict[str, object]:
        return {
            "plan_id": self.plan_id,
            "investigation_id": self.investigation_id,
            "cases": len(self.cases),
            "dossier_order": len(self.dossier_order),
            "correspondence_checks": sum(
                len(case.correspondence_specs) for case in self.cases
            ),
        }


def load_dossier_plan(path: Path) -> DossierPlan:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise DossierPlanError(f"cannot load dossier plan {path}: {exc}") from exc
    try:
        return DossierPlan.model_validate(payload)
    except ValueError as exc:
        raise DossierPlanError(f"dossier plan failed validation: {exc}") from exc


def build_dossier_plan(**data: object) -> DossierPlan:
    payload = dict(data)
    payload["plan_id"] = ""
    return DossierPlan.model_validate(payload)
