"""Strict declarative notebook plans for MATH-VAL01-P4."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Literal

from pydantic import Field, field_validator, model_validator

from math_engine.canonical import (
    content_hash,
    derived_id,
    is_sha256,
    resolve_repo_path,
    safe_relative_path,
)
from math_engine.dossier_plans import DossierPlan, load_dossier_plan
from math_engine.manuscript_references import (
    ManuscriptReferenceError,
    load_manuscript_reference,
    validate_manuscript_reference,
)
from math_engine.models import FrozenModel

MAX_NOTEBOOK_TIMEOUT_SECONDS = 300


class NotebookPlanError(ValueError):
    """Raised when a notebook plan cannot be loaded or validated."""


class NotebookExecutionPolicy(FrozenModel):
    """The complete execution policy for an engine-owned notebook."""

    kernel_name: Literal["python3"] = "python3"
    timeout_seconds: int = 120
    allow_errors: Literal[False] = False
    network: Literal[False] = False
    shell: Literal[False] = False
    retries: Literal[0] = 0

    @field_validator("timeout_seconds")
    @classmethod
    def _timeout(cls, value: int) -> int:
        if isinstance(value, bool) or value <= 0 or value > MAX_NOTEBOOK_TIMEOUT_SECONDS:
            raise ValueError(
                "timeout_seconds must be between 1 and "
                f"{MAX_NOTEBOOK_TIMEOUT_SECONDS}"
            )
        return value


class NotebookPlan(FrozenModel):
    """A strict selection of engine-owned notebook sections.

    The plan contains no Python source, cells, commands, imports, environment
    variables, templates, network locations, preselected conclusions, or
    preselected evidence. Unknown fields fail closed.
    """

    schema_version: Literal["math-notebook-plan-v1"] = "math-notebook-plan-v1"
    plan_id: str = ""
    investigation_id: str
    dossier_plan_path: str
    expected_dossier_plan_id: str
    expected_dossier_plan_content_hash: str
    title: str
    subtitle: str
    case_order: tuple[str, ...]
    manuscript_reference_path: str | None = None
    expected_manuscript_reference_id: str | None = None
    expected_manuscript_reference_content_hash: str | None = None
    template_version: Literal["math-notebook-template-v1"] = (
        "math-notebook-template-v1"
    )
    section_policy: Literal["math-notebook-sections-v1"] = (
        "math-notebook-sections-v1"
    )
    output_filename: str = "math01-investigation.ipynb"
    execution_policy: NotebookExecutionPolicy = Field(
        default_factory=NotebookExecutionPolicy
    )
    limitations: tuple[str, ...] = ()
    provenance: tuple[str, ...] = ()

    @field_validator(
        "investigation_id",
        "expected_dossier_plan_id",
        "title",
        "subtitle",
    )
    @classmethod
    def _non_empty(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("notebook plan fields must be non-empty")
        return value

    @field_validator("dossier_plan_path")
    @classmethod
    def _safe_path(cls, value: str) -> str:
        return safe_relative_path(value)

    @field_validator("manuscript_reference_path")
    @classmethod
    def _safe_reference_path(cls, value: str | None) -> str | None:
        return safe_relative_path(value) if value is not None else None

    @field_validator(
        "expected_manuscript_reference_content_hash",
    )
    @classmethod
    def _optional_reference_hash(cls, value: str | None) -> str | None:
        if value is not None and not is_sha256(value):
            raise ValueError(
                "expected_manuscript_reference_content_hash must be lowercase SHA-256"
            )
        return value

    @model_validator(mode="after")
    def _reference_pins(self) -> NotebookPlan:
        values = (
            self.manuscript_reference_path,
            self.expected_manuscript_reference_id,
            self.expected_manuscript_reference_content_hash,
        )
        if any(value is not None for value in values) and not all(
            value is not None for value in values
        ):
            raise ValueError(
                "manuscript reference path, ID and content hash must be set together"
            )
        return self

    @field_validator("expected_dossier_plan_content_hash")
    @classmethod
    def _plan_hash(cls, value: str) -> str:
        if not is_sha256(value):
            raise ValueError(
                "expected_dossier_plan_content_hash must be lowercase SHA-256"
            )
        return value

    @field_validator("output_filename")
    @classmethod
    def _filename(cls, value: str) -> str:
        if (
            not value
            or "/" in value
            or "\\" in value
            or value in {".", ".."}
            or not value.endswith(".ipynb")
            or value.startswith(".")
        ):
            raise ValueError("output_filename must be a bare .ipynb filename")
        return value

    @field_validator("case_order")
    @classmethod
    def _case_order(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if not value or any(not item.strip() for item in value):
            raise ValueError("case_order must contain non-empty case IDs")
        if len(value) != len(set(value)):
            raise ValueError("case_order must not contain duplicates")
        return value

    @field_validator("limitations", "provenance")
    @classmethod
    def _text_list(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if any(not item.strip() for item in value):
            raise ValueError("notebook plan text lists must be non-empty strings")
        if len(value) != len(set(value)):
            raise ValueError("notebook plan text lists must not contain duplicates")
        return value

    def semantic_payload(self) -> dict[str, object]:
        return self.model_dump(mode="json", exclude={"plan_id"})

    @property
    def semantic_id(self) -> str:
        return derived_id("notebook-plan", self.semantic_payload())

    @property
    def content_hash(self) -> str:
        return content_hash(self)

    @model_validator(mode="after")
    def _derived_id(self) -> NotebookPlan:
        expected = self.semantic_id
        if self.plan_id and self.plan_id != expected:
            raise ValueError("plan_id does not match semantic identity")
        object.__setattr__(self, "plan_id", expected)
        return self

    def summary(self) -> dict[str, object]:
        summary = {
            "plan_id": self.plan_id,
            "investigation_id": self.investigation_id,
            "cases": len(self.case_order),
            "template_version": self.template_version,
            "section_policy": self.section_policy,
            "output_filename": self.output_filename,
            "content_hash": self.content_hash,
        }
        if self.expected_manuscript_reference_id is not None:
            summary["manuscript_reference_id"] = (
                self.expected_manuscript_reference_id
            )
        return summary


def load_notebook_plan(path: Path) -> NotebookPlan:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise NotebookPlanError(f"cannot load notebook plan {path}: {exc}") from exc
    try:
        return NotebookPlan.model_validate(payload)
    except ValueError as exc:
        raise NotebookPlanError(f"notebook plan failed validation: {exc}") from exc


def build_notebook_plan(**data: object) -> NotebookPlan:
    payload = dict(data)
    payload["plan_id"] = ""
    return NotebookPlan.model_validate(payload)


def load_validated_plan(repo_root: Path, plan_path: Path) -> NotebookPlan:
    """Load a plan inside the repository and check its stable P3 plan pins."""

    root = repo_root.resolve()
    path = plan_path if plan_path.is_absolute() else root / plan_path
    path = path.resolve()
    if path == root or root not in path.parents:
        raise NotebookPlanError("notebook plan must be inside the repository")
    plan = load_notebook_plan(path)
    try:
        dossier_plan_path = resolve_repo_path(root, plan.dossier_plan_path)
        dossier_plan: DossierPlan = load_dossier_plan(dossier_plan_path)
    except (OSError, ValueError) as exc:
        raise NotebookPlanError(f"cannot load the committed P3 dossier plan: {exc}") from exc
    if plan.expected_dossier_plan_id != dossier_plan.plan_id:
        raise NotebookPlanError(
            "notebook plan does not pin the committed P3 dossier plan ID"
        )
    if plan.expected_dossier_plan_content_hash != dossier_plan.content_hash:
        raise NotebookPlanError(
            "notebook plan does not pin the committed P3 dossier plan content hash"
        )
    if plan.investigation_id != dossier_plan.investigation_id:
        raise NotebookPlanError(
            "notebook investigation does not match the P3 dossier plan"
        )
    if plan.case_order != dossier_plan.dossier_order:
        raise NotebookPlanError(
            "notebook case order does not match the committed P3 dossier plan"
        )
    if plan.manuscript_reference_path is not None:
        try:
            reference_path = resolve_repo_path(root, plan.manuscript_reference_path)
            reference = load_manuscript_reference(reference_path)
            validate_manuscript_reference(root, reference)
        except (OSError, ValueError, ManuscriptReferenceError) as exc:
            raise NotebookPlanError(
                f"cannot validate the committed manuscript reference: {exc}"
            ) from exc
        if plan.expected_manuscript_reference_id != reference.reference_id:
            raise NotebookPlanError(
                "notebook plan does not pin the committed manuscript reference ID"
            )
        if (
            plan.expected_manuscript_reference_content_hash
            != reference.content_hash
        ):
            raise NotebookPlanError(
                "notebook plan does not pin the committed manuscript reference "
                "content hash"
            )
        if reference.p3_plan_id != dossier_plan.plan_id:
            raise NotebookPlanError(
                "manuscript reference does not bind the committed P3 plan ID"
            )
        if reference.p3_plan_content_hash != dossier_plan.content_hash:
            raise NotebookPlanError(
                "manuscript reference does not bind the committed P3 plan "
                "content hash"
            )
    return plan
