"""Stage 03A deterministic static publication projection.

The publication is a presentation layer over the Stage 02 manuscript reference
and a verified P3/P4 notebook bundle. It validates source identities and renders
static HTML/CSS. It never executes Lean, Rocq, SymPy, Z3, notebook code cells or
mathematical adapters.
"""

# ruff: noqa: E501, RUF001

from __future__ import annotations

import html
import json
import os
import re
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from pydantic import Field, ValidationError, field_validator, model_validator

from math_engine.canonical import (
    canonical_json,
    content_hash,
    derived_id,
    is_sha256,
    resolve_repo_path,
    safe_relative_path,
    sha256_bytes,
    sha256_file,
    sha256_text,
)
from math_engine.dossier_reporting import DossierIndex
from math_engine.manuscript_references import (
    ManuscriptReference,
    ManuscriptReferenceError,
    load_manuscript_reference,
    validate_manuscript_reference,
)
from math_engine.models import (
    Claim,
    EvidenceStatus,
    ExecutionMode,
    ExecutionStatus,
    FrozenModel,
)
from math_engine.notebook_plans import NotebookPlan, load_validated_plan
from math_engine.notebook_projection import NotebookProjection
from math_engine.notebook_reporting import NotebookIndex, verify_notebook_bundle

RENDERER_VERSION = "chapter20-explorer-v1"
SCHEMA_VERSION = "math-publication-plan-v1"
BOUNDARIES_SCHEMA_VERSION = "math-publication-boundaries-v1"
MODEL_SCHEMA_VERSION = "math-publication-model-v1"
MANIFEST_SCHEMA_VERSION = "math-publication-manifest-v1"
PUBLICATION_ID = "math-evidence-explorer-chapter-20-algebraic-1.0.0"
STYLESHEET_OUTPUT = "assets/explorer.css"
INDEX_OUTPUT = "index.html"
DATA_OUTPUT = "publication-data.json"
MANIFEST_OUTPUT = "publication-manifest.json"

_FORBIDDEN_OUTPUT_DIRS = (
    ".git",
    "artifacts",
    "book",
    "docs",
    "experiments",
    "formal",
    "resources",
    "schemas",
    "scripts",
    "src",
    "tests",
)
_ABSOLUTE_PATH_PATTERNS = (
    re.compile(r"(?i)(?:^|[\s\"'(=])(?:[a-z]:[\\/])"),
    re.compile(r"\\\\[^\\\s]+\\"),
    re.compile(r"(?i)\bfile://"),
    re.compile(r"(?i)(?:^|[\s\"'(=])/(?:home|users|tmp|var|opt|private)(?:/|$)"),
    re.compile(r"(?i)\bappdata\b"),
)
_SECRET_PATTERNS = (
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}\b"),
    re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}\b"),
    re.compile(r"\bsk-[A-Za-z0-9]{16,}\b"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    re.compile(
        r"(?i)\b(?:password|passwd|secret|token|api[_-]?key)\s*[:=]\s*\S+"
    ),
    re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}\b"),
)
_UNSAFE_URL_PATTERN = re.compile(r"(?i)\b(?:javascript|vbscript|data):")
_BIDI_CONTROL_PATTERN = re.compile(r"[\u202a-\u202e\u2066-\u2069]")


class PublicationError(ValueError):
    """Raised when a publication cannot be built or verified safely."""


def _validation_summary(exc: ValidationError) -> str:
    details = []
    for item in exc.errors(include_input=False):
        location = ".".join(str(part) for part in item.get("loc", ()))
        message = item.get("msg", "invalid value")
        details.append(f"{location}: {message}" if location else str(message))
    return "; ".join(details) or "invalid value"


def _normalize_text(value: object) -> str:
    text = str(value).replace("\r\n", "\n").replace("\r", "\n")
    return "".join(
        character
        if character in "\n\t" or ord(character) >= 32
        else "\ufffd"
        for character in text.replace("\x00", "\ufffd")
    )


def _texts(value: tuple[str, ...], label: str, *, allow_empty: bool = False) -> tuple[str, ...]:
    if not allow_empty and not value:
        raise ValueError(f"{label} must be non-empty")
    if any(not item.strip() for item in value):
        raise ValueError(f"{label} entries must be non-empty")
    if len(value) != len(set(value)):
        raise ValueError(f"{label} entries must be unique")
    return value


def _safe_path(value: str) -> str:
    return safe_relative_path(value)


def _sha256(value: str) -> str:
    if not is_sha256(value):
        raise ValueError("value must be a lowercase SHA-256")
    return value


class FormalPin(FrozenModel):
    system: Literal["lean4", "rocq"]
    declaration: str
    source_path: str
    source_sha256: str
    statement_sha256: str

    @field_validator("declaration")
    @classmethod
    def _declaration(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("formal declaration pin must be non-empty")
        return value

    @field_validator("source_path")
    @classmethod
    def _path(cls, value: str) -> str:
        return _safe_path(value)

    @field_validator("source_sha256", "statement_sha256")
    @classmethod
    def _hash(cls, value: str) -> str:
        return _sha256(value)


class EvidencePin(FrozenModel):
    result_id: str
    system: str
    status: EvidenceStatus
    execution_status: ExecutionStatus
    execution_mode: ExecutionMode
    claim_version: str

    @field_validator("result_id", "system", "claim_version")
    @classmethod
    def _non_empty(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("evidence pin fields must be non-empty")
        return value


class DerivationNote(FrozenModel):
    label: str
    note: str

    @field_validator("label", "note")
    @classmethod
    def _non_empty(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("derivation notes must be non-empty")
        return value


class AssumptionNote(FrozenModel):
    assumption_id: str
    note: str

    @field_validator("assumption_id", "note")
    @classmethod
    def _non_empty(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("assumption notes must be non-empty")
        return value


class DependencyDescription(FrozenModel):
    system: Literal["lean4", "rocq"]
    name: str
    description: str

    @field_validator("name", "description")
    @classmethod
    def _non_empty(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("dependency descriptions must be non-empty")
        return value


class EvidenceRole(FrozenModel):
    system: str
    display_name: str
    role: str

    @field_validator("system", "display_name", "role")
    @classmethod
    def _non_empty(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("evidence role fields must be non-empty")
        return value


class CellCountPin(FrozenModel):
    code: int = Field(ge=0)
    markdown: int = Field(ge=0)
    total: int = Field(ge=1)

    @model_validator(mode="after")
    def _sum(self) -> CellCountPin:
        if self.code + self.markdown != self.total:
            raise ValueError("publication cell counts must sum to the total")
        return self


class PublicationAsset(FrozenModel):
    source_path: str
    output_path: str
    sha256: str
    media_type: Literal["text/css"] = "text/css"

    @field_validator("source_path", "output_path")
    @classmethod
    def _paths(cls, value: str) -> str:
        return _safe_path(value)

    @field_validator("sha256")
    @classmethod
    def _hash(cls, value: str) -> str:
        return _sha256(value)


class PublicationPlan(FrozenModel):
    """A strict, self-identifying release configuration for one chapter."""

    schema_version: Literal[SCHEMA_VERSION] = SCHEMA_VERSION
    publication_id: Literal[PUBLICATION_ID] = PUBLICATION_ID
    plan_id: str = ""
    chapter: Literal[20] = 20
    title: str
    subtitle: str
    claim_question: str
    proposition_lead: str
    introduction: tuple[str, ...]
    mathematics_intro: str
    formalization_intro: str
    assumptions_intro: str
    evidence_intro: str
    limitations_intro: str
    manuscript_reference_path: str
    expected_manuscript_reference_id: str
    expected_manuscript_reference_content_hash: str
    expected_claim_id: Literal["lorentz-interval-invariance-1d-algebraic"] = (
        "lorentz-interval-invariance-1d-algebraic"
    )
    expected_claim_version: Literal["1.0.0"] = "1.0.0"
    expected_claim_fingerprint: str
    expected_derivation_id: Literal["chapter20-algebraic-derivation-v1"] = (
        "chapter20-algebraic-derivation-v1"
    )
    expected_derivation_sha256: str
    expected_p3_case_id: Literal["lorentz-algebraic-1.0.0"] = (
        "lorentz-algebraic-1.0.0"
    )
    expected_p3_conclusion_status: Literal["source_claim_qualified"] = (
        "source_claim_qualified"
    )
    expected_p3_conclusion_id: str
    expected_supporting_result_ids: tuple[str, ...]
    expected_p3_dossier_id: str
    expected_p3_dossier_content_hash: str
    expected_p3_index_id: str
    expected_p3_index_content_hash: str
    expected_p3_plan_id: str
    expected_p3_plan_content_hash: str
    p3_bundle_path: str
    notebook_plan_path: str
    p4_bundle_path: str
    expected_p4_plan_id: str
    expected_p4_plan_content_hash: str
    expected_p4_index_id: str
    expected_p4_index_content_hash: str
    expected_projection_id: str
    expected_projection_content_hash: str
    expected_source_notebook_sha256: str
    expected_executed_notebook_sha256: str
    expected_canonical_executed_sha256: str
    expected_notebook_data_sha256: str
    expected_execution_record_id: str
    expected_execution_record_sha256: str
    expected_p2_manifest_id: str
    expected_p2_execution_map_id: str
    expected_p2_report_sha256: str
    expected_cell_counts: CellCountPin
    formal_dependencies_path: str
    expected_formal_dependencies_sha256: str
    expected_formal: tuple[FormalPin, ...]
    expected_lean_axioms: tuple[str, ...]
    expected_rocq_axioms: tuple[str, ...]
    evidence_roles: tuple[EvidenceRole, ...]
    expected_evidence: tuple[EvidencePin, ...]
    dependency_descriptions: tuple[DependencyDescription, ...]
    assumption_notes: tuple[AssumptionNote, ...]
    derivation_notes: tuple[DerivationNote, ...]
    boundaries_path: str
    expected_boundaries_id: str
    expected_boundaries_content_hash: str
    reader_limitations: tuple[str, ...]
    assets: tuple[PublicationAsset, ...]
    reproduction_commit: str
    reproduction_record_path: str
    expected_reproduction_record_sha256: str
    evidence_freshness: Literal["recorded_not_reexecuted"] = (
        "recorded_not_reexecuted"
    )
    source_verification: Literal["content_hashes_not_timestamps"] = (
        "content_hashes_not_timestamps"
    )
    exporter_mode: Literal["static_projection_no_mathematical_execution"] = (
        "static_projection_no_mathematical_execution"
    )

    @field_validator(
        "title",
        "subtitle",
        "claim_question",
        "proposition_lead",
        "mathematics_intro",
        "formalization_intro",
        "assumptions_intro",
        "evidence_intro",
        "limitations_intro",
        "expected_manuscript_reference_id",
        "expected_p3_conclusion_id",
        "expected_p3_dossier_id",
        "expected_p3_index_id",
        "expected_p3_plan_id",
        "expected_p4_plan_id",
        "expected_p4_index_id",
        "expected_projection_id",
        "expected_execution_record_id",
        "expected_p2_manifest_id",
        "expected_p2_execution_map_id",
        "expected_boundaries_id",
        "reproduction_commit",
    )
    @classmethod
    def _non_empty(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("publication plan fields must be non-empty")
        return value

    @field_validator(
        "manuscript_reference_path",
        "p3_bundle_path",
        "notebook_plan_path",
        "p4_bundle_path",
        "formal_dependencies_path",
        "boundaries_path",
        "reproduction_record_path",
    )
    @classmethod
    def _path(cls, value: str) -> str:
        return _safe_path(value)

    @field_validator(
        "expected_manuscript_reference_content_hash",
        "expected_claim_fingerprint",
        "expected_derivation_sha256",
        "expected_p3_dossier_content_hash",
        "expected_p3_index_content_hash",
        "expected_p3_plan_content_hash",
        "expected_p4_plan_content_hash",
        "expected_p4_index_content_hash",
        "expected_projection_content_hash",
        "expected_source_notebook_sha256",
        "expected_executed_notebook_sha256",
        "expected_canonical_executed_sha256",
        "expected_notebook_data_sha256",
        "expected_execution_record_sha256",
        "expected_p2_report_sha256",
        "expected_formal_dependencies_sha256",
        "expected_boundaries_content_hash",
        "expected_reproduction_record_sha256",
    )
    @classmethod
    def _hash(cls, value: str) -> str:
        return _sha256(value)

    @field_validator("introduction", "reader_limitations")
    @classmethod
    def _text_list(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        return _texts(value, "publication plan text lists")

    @field_validator("expected_supporting_result_ids")
    @classmethod
    def _supporting(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        return _texts(value, "expected_supporting_result_ids")

    @field_validator("expected_lean_axioms", "expected_rocq_axioms")
    @classmethod
    def _axioms(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        items = _texts(value, "axiom inventories")
        if tuple(sorted(items)) != items:
            raise ValueError("axiom inventories must be sorted")
        return items

    @model_validator(mode="after")
    def _cross_fields(self) -> PublicationPlan:
        systems = [item.system for item in self.expected_formal]
        if len(systems) != len(set(systems)) or set(systems) != {"lean4", "rocq"}:
            raise ValueError("publication plan needs exactly one Lean and one Rocq pin")
        role_systems = [item.system for item in self.evidence_roles]
        if len(role_systems) != len(set(role_systems)):
            raise ValueError("evidence role systems must be unique")
        evidence_ids = [item.result_id for item in self.expected_evidence]
        if len(evidence_ids) != len(set(evidence_ids)):
            raise ValueError("expected evidence result IDs must be unique")
        evidence_systems = [item.system for item in self.expected_evidence]
        if len(evidence_systems) != len(set(evidence_systems)):
            raise ValueError("expected evidence systems must be unique")
        if set(role_systems) != set(evidence_systems):
            raise ValueError("evidence roles must cover the expected evidence records")
        note_labels = [item.label for item in self.derivation_notes]
        if len(note_labels) != len(set(note_labels)):
            raise ValueError("derivation note labels must be unique")
        assumption_ids = [item.assumption_id for item in self.assumption_notes]
        if len(assumption_ids) != len(set(assumption_ids)):
            raise ValueError("assumption notes must be unique")
        dependency_keys = [
            (item.system, item.name) for item in self.dependency_descriptions
        ]
        if len(dependency_keys) != len(set(dependency_keys)):
            raise ValueError("dependency descriptions must be unique")
        expected_dependencies = {
            ("lean4", name) for name in self.expected_lean_axioms
        } | {("rocq", name) for name in self.expected_rocq_axioms}
        if set(dependency_keys) != expected_dependencies:
            raise ValueError(
                "dependency descriptions must cover exactly the expected axioms"
            )
        assets = [item.output_path for item in self.assets]
        if len(assets) != len(set(assets)):
            raise ValueError("publication asset output paths must be unique")
        if self.assets and not any(
            item.output_path == STYLESHEET_OUTPUT for item in self.assets
        ):
            raise ValueError("publication plan needs the chapter stylesheet")
        expected = self.semantic_id
        if self.plan_id and self.plan_id != expected:
            raise ValueError("plan_id does not match semantic identity")
        object.__setattr__(self, "plan_id", expected)
        return self

    def semantic_payload(self) -> dict[str, object]:
        return self.model_dump(mode="json", exclude={"plan_id"})

    @property
    def semantic_id(self) -> str:
        return derived_id("publication-plan", self.semantic_payload())

    @property
    def content_hash(self) -> str:
        return content_hash(self)


class P9Boundary(FrozenModel):
    classification: Literal["structurally_consistent"]
    formal_equivalence: Literal["not_established"]
    qualification: Literal["hosted"]
    scope: Literal["structural_comparison"]
    statement: str

    @field_validator("statement")
    @classmethod
    def _non_empty(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("P9 boundary statement must be non-empty")
        return value


class P10ABoundary(FrozenModel):
    classification: Literal["equivalent_under_mapping"]
    scope: Literal["abstract_commutative_ring_schema"]
    qualification: Literal["local_only"]
    concrete_real_model_equivalence: Literal["not_established"]
    statement: str

    @field_validator("statement")
    @classmethod
    def _non_empty(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("P10-A boundary statement must be non-empty")
        return value


class P10BBoundary(FrozenModel):
    classification: Literal["concrete_theorem_correspondence_under_mapping"]
    targets: tuple[str, str]
    qualification: Literal["local_only"]
    model_equivalence: Literal["not_established"]
    p10a_specialization: Literal["not_established"]
    statement: str

    @field_validator("targets")
    @classmethod
    def _targets(cls, value: tuple[str, str]) -> tuple[str, str]:
        expected = (
            "lorentz-gamma-relation-1d@1.1.0",
            "lorentz-interval-invariance-1d-physical@1.1.0",
        )
        if tuple(value) != expected:
            raise ValueError("P10-B targets must be the designated 1.1.0 claims")
        return value

    @field_validator("statement")
    @classmethod
    def _non_empty(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("P10-B boundary statement must be non-empty")
        return value


class PublicationBoundaries(FrozenModel):
    schema_version: Literal[BOUNDARIES_SCHEMA_VERSION] = BOUNDARIES_SCHEMA_VERSION
    boundary_id: str = ""
    p9: P9Boundary
    p10a: P10ABoundary
    p10b: P10BBoundary
    real_model_equivalence: Literal["not_established"]
    physical_validation: Literal["outside_scope"]
    human_review: Literal["pending"]
    p4_classification: Literal["reader-facing-projection-not-new-evidence"] = (
        "reader-facing-projection-not-new-evidence"
    )

    @model_validator(mode="after")
    def _derived_id(self) -> PublicationBoundaries:
        expected = self.semantic_id
        if self.boundary_id and self.boundary_id != expected:
            raise ValueError("boundary_id does not match semantic identity")
        object.__setattr__(self, "boundary_id", expected)
        return self

    def semantic_payload(self) -> dict[str, object]:
        return self.model_dump(mode="json", exclude={"boundary_id"})

    @property
    def semantic_id(self) -> str:
        return derived_id("publication-boundaries", self.semantic_payload())

    @property
    def content_hash(self) -> str:
        return content_hash(self)


class PublicationSourceCitation(FrozenModel):
    title: str
    source_type: str
    version: str | None = None
    url: str
    locator: str | None = None
    limitations: tuple[str, ...] = ()


class PublicationAssumption(FrozenModel):
    assumption_id: str
    statement: str
    canonical_formulation: str
    role: str
    note: str


class PublicationDependencyInventory(FrozenModel):
    system: str
    display_name: str
    declaration: str
    axioms: tuple[str, ...]
    descriptions: tuple[str, ...]
    source_path: str
    source_sha256: str
    toolchain: str


class PublicationFormal(FrozenModel):
    system: str
    display_name: str
    declaration: str
    statement: str
    source_path: str
    source_sha256: str
    toolchain: str
    line_start: int = Field(ge=1)
    line_end: int = Field(ge=1)
    source_excerpt: str
    recorded_status: str
    execution_status: str
    result_id: str
    tool_version: str | None = None
    dependencies: tuple[str, ...]


class PublicationEvidence(FrozenModel):
    system: str
    display_name: str
    role: str
    status: str
    execution_status: str
    execution_mode: str
    tool_version: str | None = None
    result_id: str
    summary: str
    encoded_domain: str
    limitations: tuple[str, ...] = ()
    unresolved_obligations: tuple[str, ...] = ()


class PublicationDerivationStep(FrozenModel):
    label: str
    text: str
    note: str


class PublicationClaim(FrozenModel):
    claim_id: str
    claim_version: str
    claim_fingerprint: str
    human_statement: str
    canonical_formulation: str
    domain: str
    claim_path: str
    sources: tuple[PublicationSourceCitation, ...]


class PublicationDerivation(FrozenModel):
    derivation_id: str
    derivation_sha256: str
    derivation_text: str
    source_path: str
    source_sha256: str
    steps: tuple[PublicationDerivationStep, ...]


class PublicationConclusion(FrozenModel):
    status: str
    conclusion_id: str
    supporting_result_ids: tuple[str, ...]
    limitations: tuple[str, ...]
    unresolved_obligations: tuple[str, ...]
    prohibited_inferences: tuple[str, ...]


class PublicationProvenance(FrozenModel):
    claim_path: str
    derivation_source_path: str
    p2_manifest_id: str
    p2_execution_map_id: str
    p2_report_sha256: str
    p3_plan_id: str
    p3_plan_content_hash: str
    p3_dossier_id: str
    p3_dossier_content_hash: str
    p3_index_id: str
    p3_index_content_hash: str
    p4_plan_id: str
    p4_plan_content_hash: str
    p4_index_id: str
    p4_index_content_hash: str
    p4_projection_id: str
    p4_projection_content_hash: str
    source_notebook_sha256: str
    executed_notebook_sha256: str
    canonical_executed_sha256: str
    notebook_data_sha256: str
    execution_record_id: str
    execution_record_sha256: str
    cell_counts: CellCountPin
    formal_dependencies_sha256: str
    boundaries_id: str
    boundaries_content_hash: str
    reproduction_commit: str
    reproduction_record_path: str
    reproduction_record_sha256: str
    toolchains: tuple[str, ...]


class PublicationFreshness(FrozenModel):
    status: Literal["matched"] = "matched"
    method: Literal["content_hashes_not_timestamps"] = (
        "content_hashes_not_timestamps"
    )
    mathematical_execution: Literal["not_performed_by_exporter"] = (
        "not_performed_by_exporter"
    )
    evidence_mode: Literal["recorded_not_reexecuted"] = "recorded_not_reexecuted"
    statement: str = (
        "Every pinned source identity matched at export time. This is a content "
        "identity check, not a fresh mathematical execution."
    )


class PublicationModel(FrozenModel):
    schema_version: Literal[MODEL_SCHEMA_VERSION] = MODEL_SCHEMA_VERSION
    model_id: str = ""
    publication_id: str
    publication_plan_id: str
    plan_content_hash: str
    renderer_version: Literal[RENDERER_VERSION] = RENDERER_VERSION
    chapter: int
    title: str
    subtitle: str
    claim_question: str
    proposition_lead: str
    introduction: tuple[str, ...]
    mathematics_intro: str
    formalization_intro: str
    assumptions_intro: str
    evidence_intro: str
    limitations_intro: str
    claim: PublicationClaim
    derivation: PublicationDerivation
    assumptions: tuple[PublicationAssumption, ...]
    formal: tuple[PublicationFormal, ...]
    evidence: tuple[PublicationEvidence, ...]
    dependency_descriptions: tuple[DependencyDescription, ...]
    conclusion: PublicationConclusion
    boundaries: PublicationBoundaries
    provenance: PublicationProvenance
    freshness: PublicationFreshness
    reader_limitations: tuple[str, ...]

    @model_validator(mode="after")
    def _derived_id(self) -> PublicationModel:
        expected = self.semantic_id
        if self.model_id and self.model_id != expected:
            raise ValueError("model_id does not match semantic identity")
        object.__setattr__(self, "model_id", expected)
        return self

    def semantic_payload(self) -> dict[str, object]:
        return self.model_dump(mode="json", exclude={"model_id"})

    @property
    def semantic_id(self) -> str:
        return derived_id("publication-model", self.semantic_payload())

    @property
    def content_hash(self) -> str:
        return content_hash(self)


class PublicationFile(FrozenModel):
    path: str
    sha256: str
    media_type: str
    role: Literal["page", "stylesheet", "data"]

    @field_validator("path")
    @classmethod
    def _path(cls, value: str) -> str:
        return _safe_path(value)

    @field_validator("sha256")
    @classmethod
    def _hash(cls, value: str) -> str:
        return _sha256(value)


class PublicationManifestSource(FrozenModel):
    manuscript_reference_id: str
    manuscript_reference_content_hash: str
    claim_id: str
    claim_version: str
    claim_fingerprint: str
    derivation_id: str
    derivation_sha256: str
    p2_manifest_id: str
    p2_execution_map_id: str
    p2_report_sha256: str
    p3_plan_id: str
    p3_plan_content_hash: str
    p3_dossier_id: str
    p3_dossier_content_hash: str
    p3_index_id: str
    p3_index_content_hash: str
    p4_plan_id: str
    p4_plan_content_hash: str
    p4_index_id: str
    p4_index_content_hash: str
    projection_id: str
    projection_content_hash: str
    formal_dependencies_sha256: str
    boundaries_id: str
    boundaries_content_hash: str
    reproduction_record_sha256: str


class PublicationManifest(FrozenModel):
    schema_version: Literal[MANIFEST_SCHEMA_VERSION] = MANIFEST_SCHEMA_VERSION
    manifest_id: str = ""
    publication_id: str
    plan_id: str
    plan_content_hash: str
    model_id: str
    model_content_hash: str
    renderer_version: Literal[RENDERER_VERSION] = RENDERER_VERSION
    chapter: Literal[20] = 20
    source: PublicationManifestSource
    files: tuple[PublicationFile, ...]
    freshness: PublicationFreshness
    output_format: Literal["static-html-css"] = "static-html-css"
    mathematical_execution: Literal["not_performed"] = "not_performed"
    notebook_execution: Literal["not_performed"] = "not_performed"
    asset_policy: Literal["local_only_no_remote_requests"] = (
        "local_only_no_remote_requests"
    )
    script_policy: Literal["no_client_side_script"] = "no_client_side_script"

    @model_validator(mode="after")
    def _derived_id(self) -> PublicationManifest:
        paths = [item.path for item in self.files]
        if len(paths) != len(set(paths)):
            raise ValueError("publication manifest file paths must be unique")
        expected = self.semantic_id
        if self.manifest_id and self.manifest_id != expected:
            raise ValueError("manifest_id does not match semantic identity")
        object.__setattr__(self, "manifest_id", expected)
        return self

    def semantic_payload(self) -> dict[str, object]:
        return self.model_dump(mode="json", exclude={"manifest_id"})

    @property
    def semantic_id(self) -> str:
        return derived_id("publication-manifest", self.semantic_payload())


@dataclass(frozen=True)
class FormalDependencies:
    raw_sha256: str
    lean_axioms: tuple[str, ...]
    rocq_axioms: tuple[str, ...]
    bootstrap_toolchains: tuple[str, ...]
    source_sha256: dict[str, str]


@dataclass(frozen=True)
class LoadedPublication:
    plan: PublicationPlan
    boundaries: PublicationBoundaries
    reference: ManuscriptReference
    claim: Claim
    p3_index: DossierIndex
    p4_plan: NotebookPlan
    p4_index: NotebookIndex
    projection: NotebookProjection
    case: object
    dependencies: FormalDependencies
    model: PublicationModel


@dataclass(frozen=True)
class PublicationBuildResult:
    output: Path
    loaded: LoadedPublication
    index_bytes: bytes
    stylesheet_bytes: bytes
    data_bytes: bytes
    manifest: PublicationManifest


def _load_json(path: Path, label: str) -> object:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise PublicationError(f"cannot load {label}") from exc


def load_publication_plan(path: Path) -> PublicationPlan:
    payload = _load_json(path, "publication plan")
    try:
        return PublicationPlan.model_validate(payload)
    except ValidationError as exc:
        raise PublicationError(
            f"publication plan failed validation: {_validation_summary(exc)}"
        ) from exc


def load_publication_boundaries(path: Path) -> PublicationBoundaries:
    payload = _load_json(path, "publication boundaries")
    try:
        return PublicationBoundaries.model_validate(payload)
    except ValidationError as exc:
        raise PublicationError(
            f"publication boundaries failed validation: {_validation_summary(exc)}"
        ) from exc


def seal_publication_plan(plan: PublicationPlan) -> PublicationPlan:
    payload = plan.model_dump(mode="json")
    payload["plan_id"] = ""
    return PublicationPlan.model_validate(payload)


def seal_publication_boundaries(
    boundaries: PublicationBoundaries,
) -> PublicationBoundaries:
    payload = boundaries.model_dump(mode="json")
    payload["boundary_id"] = ""
    return PublicationBoundaries.model_validate(payload)


def _json_bytes(value: object) -> bytes:
    payload = value.model_dump(mode="json") if hasattr(value, "model_dump") else value
    return (
        json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False) + "\n"
    ).encode("utf-8")


def _resolve_file(repo_root: Path, relative: str, label: str) -> Path:
    try:
        path = resolve_repo_path(repo_root, relative)
    except ValueError as exc:
        raise PublicationError(f"{label} path is invalid: {exc}") from exc
    if not path.is_file():
        raise PublicationError(f"{label} is missing")
    return path


def _bundle_inventory(root: Path) -> set[str]:
    """Return a bundle's regular files and reject links or special files."""

    files: set[str] = set()
    for current, directories, names in os.walk(root, followlinks=False):
        current_path = Path(current)
        for name in directories:
            candidate = current_path / name
            if candidate.is_symlink():
                raise PublicationError("evidence bundle contains a symbolic link")
        for name in names:
            candidate = current_path / name
            if candidate.is_symlink() or not candidate.is_file():
                raise PublicationError("evidence bundle contains a non-regular file")
            files.add(candidate.relative_to(root).as_posix())
    return files


def _owned_bundle_files(root: Path, owner_path: Path, schema: str) -> set[str]:
    payload = _load_json(owner_path, "evidence bundle owner manifest")
    if not isinstance(payload, dict) or payload.get("schema_version") != schema:
        raise PublicationError("evidence bundle owner manifest schema is not supported")
    owned = payload.get("owned_files")
    if not isinstance(owned, list) or not owned or not all(
        isinstance(item, str) and item.strip() for item in owned
    ):
        raise PublicationError("evidence bundle owner manifest has an invalid file list")
    if len(owned) != len(set(owned)):
        raise PublicationError("evidence bundle owner manifest has duplicate files")
    expected = set(owned) | {owner_path.name}
    for relative in expected:
        safe = safe_relative_path(relative)
        candidate = (root / safe).resolve()
        if candidate != root and root not in candidate.parents:
            raise PublicationError("evidence bundle owner file escapes the bundle")
    actual = _bundle_inventory(root)
    if actual != expected:
        raise PublicationError("evidence bundle file inventory is not exact")
    return expected


def _verify_bundle_inventories(p3_root: Path, p4_root: Path) -> None:
    _owned_bundle_files(
        p3_root,
        p3_root / ".p3-bundle-owner.json",
        "math-dossier-bundle-owner-v1",
    )
    _owned_bundle_files(
        p4_root,
        p4_root / "p4-bundle-owner.json",
        "math-notebook-bundle-owner-v1",
    )
    if (p4_root / ".p4-bundle-owner.json").exists():
        raise PublicationError("legacy hidden P4 owner manifest is not permitted")


def assert_public_safe(value: object, location: str = "publication") -> None:
    """Public wrapper for the deterministic publication text sanitizer."""

    _assert_public_safe(value, location)


def _assert_matches(actual: object, expected: object, label: str) -> None:
    if actual != expected:
        raise PublicationError(f"{label} does not match the publication plan")


def _check_reference_pins(
    plan: PublicationPlan, reference: ManuscriptReference
) -> None:
    _assert_matches(reference.reference_id, plan.expected_manuscript_reference_id, "reference ID")
    _assert_matches(
        reference.content_hash,
        plan.expected_manuscript_reference_content_hash,
        "reference content hash",
    )
    _assert_matches(reference.chapter, plan.chapter, "chapter number")
    _assert_matches(reference.claim_id, plan.expected_claim_id, "claim ID")
    _assert_matches(reference.claim_version, plan.expected_claim_version, "claim version")
    _assert_matches(
        reference.claim_fingerprint, plan.expected_claim_fingerprint, "claim fingerprint"
    )
    _assert_matches(reference.derivation_id, plan.expected_derivation_id, "derivation ID")
    _assert_matches(
        reference.derivation_sha256,
        plan.expected_derivation_sha256,
        "derivation hash",
    )
    if reference.publication.display != "worked_proof":
        raise PublicationError("reference publication display is not worked_proof")
    if not (
        reference.publication.expose_assumptions
        and reference.publication.expose_dependencies
    ):
        raise PublicationError("reference publication policy does not expose assumptions")
    pins = {item.system: item for item in plan.expected_formal}
    formal = {item.system: item for item in reference.formal}
    _assert_matches(set(formal), set(pins), "formal systems")
    for system, pin in pins.items():
        item = formal[system]
        _assert_matches(item.declaration, pin.declaration, f"{system} declaration")
        _assert_matches(item.source_path, pin.source_path, f"{system} source path")
        _assert_matches(item.source_sha256, pin.source_sha256, f"{system} source hash")
        _assert_matches(
            sha256_text(item.statement),
            pin.statement_sha256,
            f"{system} statement hash",
        )


def _load_formal_dependencies(
    repo_root: Path, plan: PublicationPlan, reference: ManuscriptReference
) -> FormalDependencies:
    path = _resolve_file(
        repo_root, plan.formal_dependencies_path, "formal dependency inventory"
    )
    raw_hash = sha256_file(path)
    _assert_matches(
        raw_hash,
        plan.expected_formal_dependencies_sha256,
        "formal dependency inventory hash",
    )
    payload = _load_json(path, "formal dependency inventory")
    if not isinstance(payload, dict):
        raise PublicationError("formal dependency inventory is not an object")
    if payload.get("schema_version") != "math-formal-dependencies-v1":
        raise PublicationError("formal dependency inventory schema is not supported")
    if payload.get("status") != "passed" or payload.get("errors"):
        raise PublicationError("formal dependency inventory did not pass")
    lean = payload.get("lean")
    rocq = payload.get("rocq")
    if not isinstance(lean, dict) or lean.get("available") is not True:
        raise PublicationError("Lean dependency inventory is unavailable")
    if not isinstance(rocq, dict) or rocq.get("available") is not True:
        raise PublicationError("Rocq dependency inventory is unavailable")
    try:
        lean_axioms = tuple(
            sorted(lean["theorems"]["AdversarialMath.lorentzIntervalInvariantAlgebraic"])
        )
        rocq_axioms = tuple(
            sorted(rocq["theorems"]["lorentz_interval_invariant_algebraic"]["axioms"])
        )
        lean_expected = tuple(
            sorted(
                payload["expected_dependencies"]["lean"][
                    "lorentzIntervalInvariantAlgebraic"
                ]
            )
        )
        rocq_expected = tuple(
            sorted(
                payload["expected_dependencies"]["rocq"][
                    "lorentz_interval_invariant_algebraic"
                ]
            )
        )
        source_hashes = dict(payload["source_sha256"])
    except (KeyError, TypeError) as exc:
        raise PublicationError("formal dependency inventory is incomplete") from exc
    _assert_matches(lean_axioms, plan.expected_lean_axioms, "Lean axiom inventory")
    _assert_matches(rocq_axioms, plan.expected_rocq_axioms, "Rocq axiom inventory")
    _assert_matches(lean_axioms, lean_expected, "Lean expected dependency inventory")
    _assert_matches(rocq_axioms, rocq_expected, "Rocq expected dependency inventory")
    for formal in reference.formal:
        _assert_matches(
            source_hashes.get(formal.source_path),
            formal.source_sha256,
            f"{formal.system} dependency source hash",
        )
    toolchains = []
    for value in (lean.get("version"), rocq.get("version")):
        if isinstance(value, str) and value.strip() and value not in toolchains:
            toolchains.append(value)
    return FormalDependencies(
        raw_sha256=raw_hash,
        lean_axioms=lean_axioms,
        rocq_axioms=rocq_axioms,
        bootstrap_toolchains=tuple(toolchains),
        source_sha256={str(key): str(value) for key, value in source_hashes.items()},
    )


def _validate_lineage(
    repo_root: Path,
    plan: PublicationPlan,
    reference: ManuscriptReference,
) -> tuple[
    DossierIndex,
    NotebookPlan,
    NotebookIndex,
    NotebookProjection,
    object,
]:
    try:
        p4_index = verify_notebook_bundle(
            repo_root,
            Path(plan.p4_bundle_path),
            dossier_bundle=Path(plan.p3_bundle_path),
            plan_path=Path(plan.notebook_plan_path),
            reexecute=False,
        )
    except (OSError, ValueError) as exc:
        raise PublicationError(f"P3/P4 lineage verification failed: {exc}") from exc

    _assert_matches(p4_index.plan_id, plan.expected_p4_plan_id, "P4 plan ID")
    _assert_matches(
        p4_index.plan_content_hash,
        plan.expected_p4_plan_content_hash,
        "P4 plan content hash",
    )
    _assert_matches(p4_index.index_id, plan.expected_p4_index_id, "P4 index ID")
    _assert_matches(
        p4_index.content_hash,
        plan.expected_p4_index_content_hash,
        "P4 index content hash",
    )
    _assert_matches(
        p4_index.projection_id, plan.expected_projection_id, "P4 projection ID"
    )
    _assert_matches(
        p4_index.projection_content_hash,
        plan.expected_projection_content_hash,
        "P4 projection content hash",
    )
    _assert_matches(
        p4_index.source_notebook_sha256,
        plan.expected_source_notebook_sha256,
        "source notebook hash",
    )
    _assert_matches(
        p4_index.executed_notebook_sha256,
        plan.expected_executed_notebook_sha256,
        "executed notebook hash",
    )
    _assert_matches(
        p4_index.canonical_executed_sha256,
        plan.expected_canonical_executed_sha256,
        "canonical executed notebook hash",
    )
    _assert_matches(
        p4_index.notebook_data_sha256,
        plan.expected_notebook_data_sha256,
        "notebook data hash",
    )
    _assert_matches(
        p4_index.execution_record_id,
        plan.expected_execution_record_id,
        "execution record ID",
    )
    _assert_matches(
        p4_index.execution_record_sha256,
        plan.expected_execution_record_sha256,
        "execution record hash",
    )
    _assert_matches(
        p4_index.p2_manifest_id, plan.expected_p2_manifest_id, "P2 manifest ID"
    )
    _assert_matches(
        p4_index.p2_execution_map_id,
        plan.expected_p2_execution_map_id,
        "P2 execution map ID",
    )
    _assert_matches(
        p4_index.p2_report_sha256, plan.expected_p2_report_sha256, "P2 report hash"
    )
    _assert_matches(
        p4_index.cell_counts.model_dump(mode="json"),
        plan.expected_cell_counts.model_dump(mode="json"),
        "P4 cell counts",
    )
    _assert_matches(p4_index.execution_status, "succeeded", "P4 execution status")

    p4_plan = load_validated_plan(repo_root, Path(plan.notebook_plan_path))
    _assert_matches(p4_plan.plan_id, plan.expected_p4_plan_id, "committed P4 plan ID")
    _assert_matches(
        p4_plan.content_hash,
        plan.expected_p4_plan_content_hash,
        "committed P4 plan content hash",
    )
    _assert_matches(p4_plan.plan_id, p4_index.plan_id, "P4 plan/index identity")
    _assert_matches(
        p4_plan.content_hash, p4_index.plan_content_hash, "P4 plan/index hash"
    )

    p3_root = resolve_repo_path(repo_root, plan.p3_bundle_path)
    p4_root = resolve_repo_path(repo_root, plan.p4_bundle_path)
    _verify_bundle_inventories(p3_root, p4_root)
    try:
        p3_index = DossierIndex.model_validate_json(
            (p3_root / "dossier-index.json").read_text(encoding="utf-8")
        )
        projection = NotebookProjection.model_validate_json(
            (p4_root / "notebook-data.json").read_text(encoding="utf-8")
        )
    except (OSError, ValueError) as exc:
        raise PublicationError("cannot load verified P3/P4 data") from exc

    _assert_matches(p3_index.index_id, plan.expected_p3_index_id, "P3 index ID")
    _assert_matches(
        p3_index.content_hash,
        plan.expected_p3_index_content_hash,
        "P3 index content hash",
    )
    _assert_matches(p3_index.plan_id, plan.expected_p3_plan_id, "P3 plan ID")
    _assert_matches(
        p3_index.plan_content_hash,
        plan.expected_p3_plan_content_hash,
        "P3 plan content hash",
    )
    _assert_matches(
        p4_index.p3_index_id, p3_index.index_id, "P4/P3 index identity"
    )
    _assert_matches(
        p4_index.p3_index_content_hash,
        p3_index.content_hash,
        "P4/P3 index content hash",
    )
    _assert_matches(projection.projection_id, p4_index.projection_id, "projection/index ID")
    _assert_matches(
        projection.content_hash,
        p4_index.projection_content_hash,
        "projection/index content hash",
    )
    _assert_matches(projection.plan_id, p4_plan.plan_id, "projection/plan ID")
    _assert_matches(projection.p3_index_id, p3_index.index_id, "projection/P3 index ID")
    _assert_matches(
        projection.p3_index_content_hash,
        p3_index.content_hash,
        "projection/P3 index hash",
    )
    _assert_matches(projection.p3_plan_id, p3_index.plan_id, "projection/P3 plan ID")
    _assert_matches(
        projection.p3_plan_content_hash,
        p3_index.plan_content_hash,
        "projection/P3 plan hash",
    )
    _assert_matches(
        projection.manuscript_reference,
        reference,
        "projected manuscript reference",
    )
    if projection.classification != "reader-facing-projection-not-new-evidence":
        raise PublicationError("P4 projection classification changed")

    case = next(
        (item for item in projection.cases if item.case_id == plan.expected_p3_case_id),
        None,
    )
    if case is None:
        raise PublicationError("the pinned algebraic P3 case is absent")
    _assert_matches(
        case.claim.key,
        f"{plan.expected_claim_id}@{plan.expected_claim_version}",
        "case claim identity",
    )
    _assert_matches(
        case.claim.fingerprint, plan.expected_claim_fingerprint, "case claim fingerprint"
    )
    _assert_matches(
        tuple(item.assumption_id for item in case.claim.assumptions),
        tuple(reference.assumption_ids),
        "case assumption IDs",
    )
    _assert_matches(
        case.conclusion.status.value,
        plan.expected_p3_conclusion_status,
        "case conclusion status",
    )
    _assert_matches(
        case.conclusion.conclusion_id,
        plan.expected_p3_conclusion_id,
        "case conclusion ID",
    )
    _assert_matches(
        case.conclusion.supporting_result_ids,
        plan.expected_supporting_result_ids,
        "case supporting result IDs",
    )
    case_entry = next(
        (item for item in p3_index.entries if item.case_id == plan.expected_p3_case_id),
        None,
    )
    if case_entry is None:
        raise PublicationError("the algebraic case is absent from the P3 index")
    _assert_matches(
        case_entry.dossier_id, plan.expected_p3_dossier_id, "P3 dossier ID"
    )
    _assert_matches(
        case_entry.dossier_content_hash,
        plan.expected_p3_dossier_content_hash,
        "P3 dossier content hash",
    )
    _assert_matches(
        case_entry.conclusion_status.value,
        plan.expected_p3_conclusion_status,
        "P3 index conclusion status",
    )

    evidence_by_id = {item.result_id: item for item in case.evidence}
    expected_evidence = {item.result_id: item for item in plan.expected_evidence}
    _assert_matches(set(evidence_by_id), set(expected_evidence), "case evidence set")
    for result_id, pin in expected_evidence.items():
        item = evidence_by_id[result_id]
        _assert_matches(item.system, pin.system, f"{result_id} system")
        _assert_matches(item.status, pin.status, f"{result_id} status")
        _assert_matches(
            item.execution_status, pin.execution_status, f"{result_id} execution status"
        )
        _assert_matches(
            item.execution_mode, pin.execution_mode, f"{result_id} execution mode"
        )
        _assert_matches(
            item.claim_version, pin.claim_version, f"{result_id} claim version"
        )
    return p3_index, p4_plan, p4_index, projection, case


def _parse_derivation(reference: ManuscriptReference) -> tuple[tuple[str, str], ...]:
    lines = _normalize_text(reference.derivation_text).splitlines()
    if not lines or lines[0].strip() != reference.derivation_id:
        raise PublicationError("canonical derivation does not start with its ID")
    steps: list[tuple[str, str]] = []
    labels: set[str] = set()
    for line in lines[1:]:
        if not line.strip():
            continue
        if ": " not in line:
            raise PublicationError("canonical derivation line is malformed")
        label, text = line.split(": ", 1)
        if not re.fullmatch(r"(?:P|E)\d+|Conclusion", label):
            raise PublicationError("canonical derivation label is not recognized")
        if label in labels:
            raise PublicationError("canonical derivation labels must be unique")
        if not text.strip():
            raise PublicationError("canonical derivation step is empty")
        labels.add(label)
        steps.append((label, text))
    if not steps:
        raise PublicationError("canonical derivation has no steps")
    return tuple(steps)


def _source_excerpt(
    source_text: str, declaration: str, system: str
) -> tuple[int, int, str]:
    lines = _normalize_text(source_text).splitlines()
    short = declaration.rsplit(".", 1)[-1]
    prefix = "theorem" if system == "lean4" else "Theorem"
    matches = [
        index
        for index, line in enumerate(lines)
        if line.strip().startswith(f"{prefix} {short}")
    ]
    if len(matches) != 1:
        raise PublicationError(f"cannot locate the {system} declaration uniquely")
    start = matches[0]
    if system == "lean4":
        end = next(
            (
                index - 1
                for index in range(start + 1, len(lines))
                if lines[index].startswith("end ")
            ),
            len(lines) - 1,
        )
        while end > start and not lines[end].strip():
            end -= 1
    else:
        end = next(
            (
                index
                for index in range(start, len(lines))
                if lines[index].strip() == "Qed."
            ),
            -1,
        )
        if end < 0:
            raise PublicationError("cannot locate the Rocq proof terminator")
    return start + 1, end + 1, "\n".join(lines[start : end + 1])


def _assert_public_safe(value: object, location: str = "publication") -> None:
    if isinstance(value, dict):
        for key, item in value.items():
            _assert_public_safe(item, f"{location}.{key}")
        return
    if isinstance(value, (list, tuple)):
        for index, item in enumerate(value):
            _assert_public_safe(item, f"{location}[{index}]")
        return
    if not isinstance(value, str):
        return
    text = _normalize_text(value)
    if any(character not in "\n\t" and ord(character) < 32 for character in value):
        raise PublicationError(f"{location} contains a control character")
    if _BIDI_CONTROL_PATTERN.search(value):
        raise PublicationError(f"{location} contains a bidirectional control character")
    for pattern in _ABSOLUTE_PATH_PATTERNS:
        if pattern.search(text):
            raise PublicationError(f"{location} contains an absolute or private path")
    for pattern in _SECRET_PATTERNS:
        if pattern.search(text):
            raise PublicationError(f"{location} contains a credential-like value")
    if _UNSAFE_URL_PATTERN.search(text):
        raise PublicationError(f"{location} contains an unsafe URL scheme")


def _toolchains(
    reference: ManuscriptReference, case: object, dependencies: FormalDependencies
) -> tuple[str, ...]:
    values: list[str] = []
    for formal in reference.formal:
        if formal.toolchain not in values:
            values.append(formal.toolchain)
    for evidence in case.evidence:
        if evidence.tool_version and evidence.tool_version not in values:
            values.append(evidence.tool_version)
    for value in dependencies.bootstrap_toolchains:
        if value not in values:
            values.append(value)
    return tuple(values)


def load_publication(
    repo_root: Path, plan_path: Path
) -> LoadedPublication:
    root = repo_root.resolve()
    plan_file = plan_path if plan_path.is_absolute() else root / plan_path
    plan = load_publication_plan(plan_file)
    boundaries_file = _resolve_file(root, plan.boundaries_path, "publication boundaries")
    boundaries = load_publication_boundaries(boundaries_file)
    _assert_matches(
        boundaries.boundary_id,
        plan.expected_boundaries_id,
        "publication boundaries ID",
    )
    _assert_matches(
        boundaries.content_hash,
        plan.expected_boundaries_content_hash,
        "publication boundaries content hash",
    )

    reference_file = _resolve_file(
        root, plan.manuscript_reference_path, "manuscript reference"
    )
    try:
        reference = load_manuscript_reference(reference_file)
        validate_manuscript_reference(root, reference)
    except ManuscriptReferenceError as exc:
        raise PublicationError(str(exc)) from exc
    _check_reference_pins(plan, reference)

    reproduction_file = _resolve_file(
        root, plan.reproduction_record_path, "reproduction record"
    )
    _assert_matches(
        sha256_file(reproduction_file, normalize_lf=True),
        plan.expected_reproduction_record_sha256,
        "reproduction record hash",
    )

    dependencies = _load_formal_dependencies(root, plan, reference)
    p3_index, p4_plan, p4_index, projection, case = _validate_lineage(
        root, plan, reference
    )
    claim_path = resolve_repo_path(root, reference.claim_path)
    try:
        claim = Claim.model_validate_json(claim_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise PublicationError("cannot load the pinned claim") from exc
    _assert_matches(claim.key, f"{reference.claim_id}@{reference.claim_version}", "claim identity")

    steps = _parse_derivation(reference)
    note_by_label = {item.label: item.note for item in plan.derivation_notes}
    if set(note_by_label) != {label for label, _ in steps}:
        raise PublicationError("derivation notes do not match the canonical derivation")
    if [item.label for item in plan.derivation_notes] != [label for label, _ in steps]:
        raise PublicationError("derivation notes must follow the canonical step order")

    assumption_ids = tuple(item.assumption_id for item in claim.assumptions)
    if set(item.assumption_id for item in plan.assumption_notes) != set(assumption_ids):
        raise PublicationError("assumption notes do not match the claim assumptions")
    note_by_assumption = {item.assumption_id: item.note for item in plan.assumption_notes}

    role_by_system = {item.system: item for item in plan.evidence_roles}
    evidence_by_system = {item.system: item for item in case.evidence}
    if set(role_by_system) != set(evidence_by_system):
        raise PublicationError("evidence roles do not match the P3 evidence records")

    dependency_by_key = {
        (item.system, item.name): item.description
        for item in plan.dependency_descriptions
    }
    formal_by_system = {item.system: item for item in reference.formal}
    formal_models: list[PublicationFormal] = []
    for pin in plan.expected_formal:
        formal = formal_by_system[pin.system]
        evidence = evidence_by_system.get(pin.system)
        source_path = _resolve_file(
            root, formal.source_path, f"{pin.system} formal source"
        )
        start, end, excerpt = _source_excerpt(
            source_path.read_text(encoding="utf-8"),
            formal.declaration,
            pin.system,
        )
        normalized_statement = _normalize_text(formal.statement)
        if normalized_statement not in _normalize_text(excerpt):
            raise PublicationError(
                f"{pin.system} statement excerpt is not present in its pinned source"
            )
        axioms = (
            dependencies.lean_axioms
            if pin.system == "lean4"
            else dependencies.rocq_axioms
        )
        role = role_by_system[pin.system]
        formal_models.append(
            PublicationFormal(
                system=pin.system,
                display_name=role.display_name,
                declaration=formal.declaration,
                statement=formal.statement,
                source_path=formal.source_path,
                source_sha256=formal.source_sha256,
                toolchain=formal.toolchain,
                line_start=start,
                line_end=end,
                source_excerpt=excerpt,
                recorded_status=(
                    evidence.status.value
                    if evidence is not None
                    else "not_evaluated"
                ),
                execution_status=(
                    evidence.execution_status.value
                    if evidence is not None
                    else "not_run"
                ),
                result_id=(
                    evidence.result_id
                    if evidence is not None
                    else "no-recorded-result"
                ),
                tool_version=evidence.tool_version if evidence is not None else None,
                dependencies=axioms,
            )
        )

    evidence_models = []
    for role in plan.evidence_roles:
        evidence = evidence_by_system[role.system]
        evidence_models.append(
            PublicationEvidence(
                system=role.system,
                display_name=role.display_name,
                role=role.role,
                status=evidence.status.value,
                execution_status=evidence.execution_status.value,
                execution_mode=evidence.execution_mode.value,
                tool_version=evidence.tool_version,
                result_id=evidence.result_id,
                summary=evidence.summary,
                encoded_domain=evidence.encoded_domain,
                limitations=evidence.limitations,
                unresolved_obligations=evidence.unresolved_obligations,
            )
        )

    source_citations = tuple(
        PublicationSourceCitation(
            title=item.title,
            source_type=item.source_type,
            version=item.version,
            url=item.url,
            locator=item.locator,
            limitations=item.limitations,
        )
        for item in claim.sources
    )

    provenance = PublicationProvenance(
        claim_path=reference.claim_path,
        derivation_source_path=reference.derivation_source_path,
        p2_manifest_id=p4_index.p2_manifest_id,
        p2_execution_map_id=p4_index.p2_execution_map_id,
        p2_report_sha256=p4_index.p2_report_sha256,
        p3_plan_id=p3_index.plan_id,
        p3_plan_content_hash=p3_index.plan_content_hash,
        p3_dossier_id=next(
            item.dossier_id
            for item in p3_index.entries
            if item.case_id == plan.expected_p3_case_id
        ),
        p3_dossier_content_hash=next(
            item.dossier_content_hash
            for item in p3_index.entries
            if item.case_id == plan.expected_p3_case_id
        ),
        p3_index_id=p3_index.index_id,
        p3_index_content_hash=p3_index.content_hash,
        p4_plan_id=p4_plan.plan_id,
        p4_plan_content_hash=p4_plan.content_hash,
        p4_index_id=p4_index.index_id,
        p4_index_content_hash=p4_index.content_hash,
        p4_projection_id=projection.projection_id,
        p4_projection_content_hash=projection.content_hash,
        source_notebook_sha256=p4_index.source_notebook_sha256,
        executed_notebook_sha256=p4_index.executed_notebook_sha256,
        canonical_executed_sha256=p4_index.canonical_executed_sha256,
        notebook_data_sha256=p4_index.notebook_data_sha256,
        execution_record_id=p4_index.execution_record_id,
        execution_record_sha256=p4_index.execution_record_sha256,
        cell_counts=CellCountPin(
            code=p4_index.cell_counts.code,
            markdown=p4_index.cell_counts.markdown,
            total=p4_index.cell_counts.total,
        ),
        formal_dependencies_sha256=dependencies.raw_sha256,
        boundaries_id=boundaries.boundary_id,
        boundaries_content_hash=boundaries.content_hash,
        reproduction_commit=plan.reproduction_commit,
        reproduction_record_path=plan.reproduction_record_path,
        reproduction_record_sha256=plan.expected_reproduction_record_sha256,
        toolchains=_toolchains(reference, case, dependencies),
    )

    claim_model = PublicationClaim(
        claim_id=reference.claim_id,
        claim_version=reference.claim_version,
        claim_fingerprint=reference.claim_fingerprint,
        human_statement=claim.human_statement,
        canonical_formulation=claim.canonical_formulation,
        domain=claim.domain,
        claim_path=reference.claim_path,
        sources=source_citations,
    )
    derivation = PublicationDerivation(
        derivation_id=reference.derivation_id,
        derivation_sha256=reference.derivation_sha256,
        derivation_text=reference.derivation_text,
        source_path=reference.derivation_source_path,
        source_sha256=reference.derivation_source_sha256,
        steps=tuple(
            PublicationDerivationStep(
                label=label, text=text, note=note_by_label[label]
            )
            for label, text in steps
        ),
    )
    assumptions = tuple(
        PublicationAssumption(
            assumption_id=item.assumption_id,
            statement=item.statement,
            canonical_formulation=item.canonical_formulation,
            role=item.role.value,
            note=note_by_assumption[item.assumption_id],
        )
        for item in claim.assumptions
    )
    conclusion = PublicationConclusion(
        status=case.conclusion.status.value,
        conclusion_id=case.conclusion.conclusion_id,
        supporting_result_ids=case.conclusion.supporting_result_ids,
        limitations=case.conclusion.limitations,
        unresolved_obligations=case.conclusion.unresolved_obligations,
        prohibited_inferences=case.conclusion.prohibited_inferences,
    )

    model = PublicationModel(
        publication_id=plan.publication_id,
        publication_plan_id=plan.plan_id,
        plan_content_hash=plan.content_hash,
        chapter=plan.chapter,
        title=plan.title,
        subtitle=plan.subtitle,
        claim_question=plan.claim_question,
        proposition_lead=plan.proposition_lead,
        introduction=plan.introduction,
        mathematics_intro=plan.mathematics_intro,
        formalization_intro=plan.formalization_intro,
        assumptions_intro=plan.assumptions_intro,
        evidence_intro=plan.evidence_intro,
        limitations_intro=plan.limitations_intro,
        claim=claim_model,
        derivation=derivation,
        assumptions=assumptions,
        formal=tuple(formal_models),
        evidence=tuple(evidence_models),
        dependency_descriptions=plan.dependency_descriptions,
        conclusion=conclusion,
        boundaries=boundaries,
        provenance=provenance,
        freshness=PublicationFreshness(),
        reader_limitations=plan.reader_limitations,
    )
    _assert_public_safe(plan.model_dump(mode="json"), "publication-plan")
    _assert_public_safe(boundaries.model_dump(mode="json"), "publication-boundaries")
    _assert_public_safe(model.model_dump(mode="json"), "publication-model")

    # The dependency descriptions are editorial and are attached only after the
    # formal inventories are validated. They are deliberately not part of the
    # dependency inventory itself.
    if set(dependency_by_key) != {
        ("lean4", name) for name in dependencies.lean_axioms
    } | {("rocq", name) for name in dependencies.rocq_axioms}:
        raise PublicationError("dependency descriptions do not cover the inventories")

    return LoadedPublication(
        plan=plan,
        boundaries=boundaries,
        reference=reference,
        claim=claim,
        p3_index=p3_index,
        p4_plan=p4_plan,
        p4_index=p4_index,
        projection=projection,
        case=case,
        dependencies=dependencies,
        model=model,
    )


# ---------------------------------------------------------------------------
# Deterministic HTML rendering
# ---------------------------------------------------------------------------


def _e(value: object) -> str:
    return html.escape(_normalize_text(value), quote=True)


def _code(value: object) -> str:
    return f"<code>{_e(value)}</code>"


def _pre(value: object, class_name: str = "code-block") -> str:
    return (
        f'<pre class="{class_name}" tabindex="0"><code>{_e(value)}</code></pre>'
    )


def _paragraphs(values: tuple[str, ...] | list[str]) -> str:
    return "\n".join(f"<p>{_e(value)}</p>" for value in values)


def _status_class(value: str) -> str:
    return {
        "formally_verified": "verified",
        "computation_verified_within_stated_domain": "computed",
        "source_claim_qualified": "qualified",
        "structurally_consistent": "structural",
        "equivalent_under_mapping": "structural",
        "concrete_theorem_correspondence_under_mapping": "structural",
        "refuted_by_valid_counterexample": "negative",
        "not_established": "limit",
        "outside_scope": "limit",
        "pending": "limit",
        "not_evaluated": "neutral",
        "not_installed": "neutral",
        "not_performed": "neutral",
    }.get(value, "neutral")


def _status(value: str) -> str:
    return (
        f'<span class="status status--{_status_class(value)}">'
        f"{_e(value)}</span>"
    )


def _details(summary: str, body: str, *, open_by_default: bool = False) -> str:
    attribute = " open" if open_by_default else ""
    return (
        f'<details class="detail"{attribute}>'
        f"<summary>{_e(summary)}</summary>"
        f'<div class="detail-body">{body}</div>'
        "</details>"
    )


def _fact_list(items: list[tuple[str, str]]) -> str:
    parts = ['<dl class="facts">']
    for term, description in items:
        parts.append(f"<dt>{_e(term)}</dt><dd>{description}</dd>")
    parts.append("</dl>")
    return "".join(parts)


def _nav() -> str:
    links = (
        ("mathematics", "1", "Mathematics"),
        ("formalization", "2", "Formal proof"),
        ("assumptions", "3", "Assumptions"),
        ("evidence", "4", "Evidence"),
        ("limitations", "5", "Limitations"),
    )
    items = "".join(
        f'<li><a href="#{anchor}"><span class="nav-number">{number}</span>'
        f"{_e(label)}</a></li>"
        for anchor, number, label in links
    )
    return (
        '<nav class="chapter-nav" aria-label="Chapter sections">'
        f'<div class="wrap"><ol class="nav-list">{items}</ol></div>'
        "</nav>"
    )


def _equation(label: str, expression: str) -> str:
    return (
        f'<div class="equation" role="math" aria-label="{_e(label)}">'
        f'<span class="math">{expression}</span></div>'
    )


def _render_header(model: PublicationModel) -> str:
    return f"""
<header class="chapter-header" id="top">
  <div class="wrap">
    <p class="eyebrow">Math · Development edition · Chapter {model.chapter}</p>
    <h1>{_e(model.title)}</h1>
    <p class="subtitle">{_e(model.subtitle)}</p>
    <div class="lede">{_paragraphs(model.introduction)}</div>
    <p class="claim-line"><span class="meta-label">Claim</span> {_code(model.claim.claim_id + "@" + model.claim.claim_version)}</p>
    <p class="draft-line">Draft development edition. Human mathematical approval: {_status(model.boundaries.human_review)}. This page presents a formal algebraic claim; it does not claim empirical validation of special relativity.</p>
  </div>
</header>
"""


def _render_mathematics(model: PublicationModel) -> str:
    steps = []
    for step in model.derivation.steps:
        steps.append(
            '<li class="derivation-step">'
            f'<div class="step-line"><span class="step-label">{_e(step.label)}</span>'
            f'{_code(step.text)}</div>'
            f'<p class="step-note">{_e(step.note)}</p>'
            "</li>"
        )
    equations = (
        _equation(
            "gamma squared times one minus v squared equals one",
            "γ<sup>2</sup>(1 − v<sup>2</sup>) = 1",
        )
        + '<div class="equation-pair">'
        + _equation(
            "t prime equals gamma times the quantity t minus v x",
            "<var>t</var>′ = γ(<var>t</var> − <var>v</var><var>x</var>)",
        )
        + _equation(
            "x prime equals gamma times the quantity x minus v t",
            "<var>x</var>′ = γ(<var>x</var> − <var>v</var><var>t</var>)",
        )
        + "</div>"
        + _equation(
            "t prime squared minus x prime squared equals t squared minus x squared",
            "<var>t</var>′<sup>2</sup> − <var>x</var>′<sup>2</sup> = "
            "<var>t</var><sup>2</sup> − <var>x</var><sup>2</sup>",
        )
    )
    return f"""
<section id="mathematics" class="chapter-section" aria-labelledby="mathematics-heading">
  <div class="section-heading">
    <p class="section-number">01</p>
    <h2 id="mathematics-heading">Mathematics</h2>
  </div>
  <p class="section-lede">{_e(model.claim_question)}</p>
  <div class="proposition">
    <p class="proposition-label">Proposition</p>
    <p>{_e(model.proposition_lead)}</p>
    {equations}
  </div>
  <p>{_e(model.mathematics_intro)}</p>
  <h3>The canonical derivation</h3>
  <ol class="derivation">
    {''.join(steps)}
  </ol>
  <p class="display-note">The list above displays the pinned Stage 01 derivation. It is not a new computation, and the page does not check the algebra.</p>
  {_details("Exact pinned derivation text", _pre(model.derivation.derivation_text), open_by_default=False)}
  <p class="source-note">Derivation ID {_code(model.derivation.derivation_id)} · source {_code(model.derivation.source_path)} · SHA-256 {_code(model.derivation.derivation_sha256)}</p>
</section>
"""


def _render_formalization(model: PublicationModel) -> str:
    cards = []
    for formal in model.formal:
        dependency_items = "".join(
            f"<li>{_code(name)}</li>" for name in formal.dependencies
        )
        facts = _fact_list(
            [
                ("Source", _code(formal.source_path)),
                ("Source lines", _code(f"L{formal.line_start}–L{formal.line_end}")),
                ("Source SHA-256", _code(formal.source_sha256)),
                ("Toolchain", _e(formal.toolchain)),
                ("Recorded result", _code(formal.result_id)),
            ]
        )
        cards.append(
            f"""
<article class="formal-card" aria-labelledby="formal-{_e(formal.system)}">
  <header class="formal-header">
    <div><p class="card-kicker">Formal encoding</p><h3 id="formal-{_e(formal.system)}">{_e(formal.display_name)}</h3></div>
    <div class="status-stack">{_status(formal.recorded_status)}<span class="execution-note">execution: {_e(formal.execution_status)}</span></div>
  </header>
  <p class="declaration">{_code(formal.declaration)}</p>
  {facts}
  <h4>Exact theorem statement</h4>
  {_pre(formal.statement, "code-block statement-block")}
  {_details("View pinned source excerpt", _pre(formal.source_excerpt), open_by_default=False)}
  <h4>Recorded dependencies</h4>
  <ul class="dependency-list">{dependency_items}</ul>
  <p class="small-note">The dependency list is declaration-specific. It is not a list of physical hypotheses.</p>
</article>
"""
        )
    return f"""
<section id="formalization" class="chapter-section" aria-labelledby="formalization-heading">
  <div class="section-heading">
    <p class="section-number">02</p>
    <h2 id="formalization-heading">Formal proof</h2>
  </div>
  <p class="section-lede">{_e(model.formalization_intro)}</p>
  <div class="formal-grid">{''.join(cards)}</div>
  <p class="display-note">The statements above are copied from the pinned source excerpts. They are not AI-generated approximations. The source-line ranges are computed from the pinned files at export time.</p>
</section>
"""


def _render_assumptions(model: PublicationModel) -> str:
    assumption_cards = []
    for assumption in model.assumptions:
        assumption_cards.append(
            f"""
<article class="assumption-card">
  <p class="card-kicker">{_e(assumption.role)}</p>
  <h3>{_e(assumption.statement)}</h3>
  <p>{_e(assumption.note)}</p>
  <p class="fact-inline"><span class="meta-label">Canonical form</span> {_code(assumption.canonical_formulation)}</p>
</article>
"""
        )
    inventories = []
    for formal in model.formal:
        items = []
        for name in formal.dependencies:
            description = next(
                (
                    item.description
                    for item in model.dependency_descriptions
                    if item.system == formal.system and item.name == name
                ),
                None,
            )
            if description is None:
                # The model intentionally does not carry descriptions; the
                # renderer gets them from the validated publication plan.
                description = "Editorial description not supplied."
            items.append(
                f"<li>{_code(name)}<p>{_e(description)}</p></li>"
            )
        inventories.append(
            f"""
<article class="inventory-card">
  <h3>{_e(formal.display_name)} dependencies</h3>
  <p class="small-note">Declaration: {_code(formal.declaration)}</p>
  <ul class="axiom-list">{''.join(items)}</ul>
</article>
"""
        )
    return f"""
<section id="assumptions" class="chapter-section" aria-labelledby="assumptions-heading">
  <div class="section-heading">
    <p class="section-number">03</p>
    <h2 id="assumptions-heading">Assumptions and dependencies</h2>
  </div>
  <p class="section-lede">{_e(model.assumptions_intro)}</p>
  <div class="assumption-grid">{''.join(assumption_cards)}</div>
  <h3>Kernel dependency inventories</h3>
  <p>These are recorded per-declaration dependencies, not physical assumptions. An axiom inventory is not a list of hypotheses about nature.</p>
  <div class="inventory-grid">{''.join(inventories)}</div>
  <p class="display-note">The descriptions of individual axioms are editorial reading aids, not machine-verified propositions. The dependency names and source hashes are pinned evidence metadata.</p>
</section>
"""


def _render_evidence(model: PublicationModel) -> str:
    rows = []
    for evidence in model.evidence:
        rows.append(
            "<tr>"
            f"<th scope=\"row\">{_e(evidence.display_name)}</th>"
            f"<td>{_e(evidence.role)}</td>"
            f"<td>{_status(evidence.status)}</td>"
            f"<td>{_code(evidence.result_id)}</td>"
            f"<td>{_e(evidence.execution_status)}</td>"
            "</tr>"
        )
    evidence_details = []
    for evidence in model.evidence:
        facts = _fact_list(
            [
                ("Tool version", _e(evidence.tool_version or "not recorded")),
                ("Encoded domain", _e(evidence.encoded_domain)),
                ("Execution mode", _e(evidence.execution_mode)),
                ("Recorded summary", _e(evidence.summary)),
            ]
        )
        limitations = (
            "<ul>"
            + "".join(f"<li>{_e(item)}</li>" for item in evidence.limitations)
            + "</ul>"
            if evidence.limitations
            else "<p>No additional result-level limitation is recorded.</p>"
        )
        evidence_details.append(
            f"""
<article class="evidence-detail">
  <h3>{_e(evidence.display_name)} <span class="muted">({_e(evidence.system)})</span></h3>
  {facts}
  <h4>Recorded limitations</h4>
  {limitations}
</article>
"""
        )
    provenance = model.provenance
    provenance_facts = _fact_list(
        [
            ("Claim version", _code(model.claim.claim_id + "@" + model.claim.claim_version)),
            ("Claim fingerprint", _code(model.claim.claim_fingerprint)),
            ("Claim path", _code(provenance.claim_path)),
            ("Derivation", _code(model.derivation.derivation_id)),
            ("Derivation SHA-256", _code(model.derivation.derivation_sha256)),
            ("P2 manifest", _code(provenance.p2_manifest_id)),
            ("P2 execution map", _code(provenance.p2_execution_map_id)),
            ("P2 report SHA-256", _code(provenance.p2_report_sha256)),
            ("P3 plan", _code(provenance.p3_plan_id)),
            ("P3 plan content hash", _code(provenance.p3_plan_content_hash)),
            ("P3 dossier", _code(provenance.p3_dossier_id)),
            ("P3 dossier content hash", _code(provenance.p3_dossier_content_hash)),
            ("P3 index", _code(provenance.p3_index_id)),
            ("P3 index content hash", _code(provenance.p3_index_content_hash)),
            ("P4 plan", _code(provenance.p4_plan_id)),
            ("P4 plan content hash", _code(provenance.p4_plan_content_hash)),
            ("P4 index", _code(provenance.p4_index_id)),
            ("P4 index content hash", _code(provenance.p4_index_content_hash)),
            ("P4 projection", _code(provenance.p4_projection_id)),
            ("P4 projection content hash", _code(provenance.p4_projection_content_hash)),
            ("Source notebook SHA-256", _code(provenance.source_notebook_sha256)),
            ("Executed notebook SHA-256", _code(provenance.executed_notebook_sha256)),
            ("Canonical executed SHA-256", _code(provenance.canonical_executed_sha256)),
            ("Notebook data SHA-256", _code(provenance.notebook_data_sha256)),
            ("Execution record", _code(provenance.execution_record_id)),
            ("Execution record SHA-256", _code(provenance.execution_record_sha256)),
            ("Formal dependency inventory", _code(provenance.formal_dependencies_sha256)),
            ("Boundaries record", _code(provenance.boundaries_id)),
            ("Boundaries content hash", _code(provenance.boundaries_content_hash)),
            ("Reproduction commit", _code(provenance.reproduction_commit)),
            ("Reproduction record", _code(provenance.reproduction_record_path)),
            ("Reproduction record SHA-256", _code(provenance.reproduction_record_sha256)),
        ]
    )
    toolchains = "".join(f"<li>{_e(item)}</li>" for item in provenance.toolchains)
    source_citations = []
    for source in model.claim.sources:
        source_citations.append(
            f"""
<li>
  <strong>{_e(source.title)}</strong>
  <span class="muted">{_e(source.source_type)}</span>
  <p>{_code(source.url)}{(' · ' + _code(source.locator)) if source.locator else ''}</p>
  <p class="small-note">Version: {_e(source.version or "not recorded")}. The citation is recorded metadata; this page does not fetch the remote resource.</p>
</li>
"""
        )
    source_list = '<ul class="source-list">' + "".join(source_citations) + "</ul>"
    return f"""
<section id="evidence" class="chapter-section" aria-labelledby="evidence-heading">
  <div class="section-heading">
    <p class="section-number">04</p>
    <h2 id="evidence-heading">Evidence</h2>
  </div>
  <p class="section-lede">{_e(model.evidence_intro)}</p>
  <div class="table-wrap">
    <table>
      <caption>Recorded evidence records in the algebraic 1.0.0 P3 case</caption>
      <thead><tr><th scope="col">System</th><th scope="col">Role</th><th scope="col">Recorded status</th><th scope="col">Result</th><th scope="col">Execution</th></tr></thead>
      <tbody>{''.join(rows)}</tbody>
    </table>
  </div>
  <p class="table-note">Every status in this table is read from the verified P4 projection. No successful result is hardcoded in the page.</p>
  <div class="conclusion-card">
    <p class="card-kicker">Bounded P3 conclusion</p>
    <p>{_status(model.conclusion.status)}</p>
    <p class="small-note">Conclusion {_code(model.conclusion.conclusion_id)}</p>
    <p>Supporting results: {', '.join(_code(item) for item in model.conclusion.supporting_result_ids)}</p>
    <p class="small-note">The conclusion is P3's bounded classification of the recorded evidence. It is not a new proof and not a claim of semantic or model equivalence.</p>
  </div>
  <div class="evidence-details">{''.join(evidence_details)}</div>
  {_details("Provenance and identities", provenance_facts + '<h4>Recorded toolchains</h4><ul class="toolchain-list">' + toolchains + "</ul>", open_by_default=False)}
  {_details("Claim source citations", source_list, open_by_default=False)}
  <div class="freshness-card">
    <p class="card-kicker">Freshness</p>
    <p><strong>Source identities matched at export time.</strong></p>
    <p>{_e(model.freshness.statement)}</p>
    <ul>
      <li>Method: {_code(model.freshness.method)}. No modification time is used as provenance.</li>
      <li>Mathematical execution by this exporter: {_code(model.freshness.mathematical_execution)}.</li>
      <li>Evidence mode: {_code(model.freshness.evidence_mode)}.</li>
    </ul>
  </div>
</section>
"""


def _render_limitations(model: PublicationModel) -> str:
    boundaries = model.boundaries
    rows = [
        (
            "P9 cross-kernel correspondence",
            "Hosted structural comparison",
            boundaries.p9.classification,
            "Formal equivalence: not established.",
        ),
        (
            "P10-A abstract certificate",
            "Abstract commutative-ring schema; local only",
            boundaries.p10a.classification,
            "Not a concrete real-number result; concrete real-model equivalence: not established.",
        ),
        (
            "P10-B concrete correspondence",
            "Designated 1.1.0 gamma and physical targets; local only",
            boundaries.p10b.classification,
            "Model equivalence: not established; no P10-A specialization is claimed.",
        ),
        (
            "Real-model equivalence",
            "Lean/Mathlib versus Rocq/Stdlib real numbers",
            boundaries.real_model_equivalence,
            "No concrete real-model equivalence is established.",
        ),
        (
            "Physical validation",
            "Special relativity and empirical adequacy",
            boundaries.physical_validation,
            "Outside the scope of this algebraic proof.",
        ),
        (
            "Human mathematical approval",
            "Development edition review",
            boundaries.human_review,
            "No approval is implied by this page.",
        ),
    ]
    table_rows = "".join(
        "<tr>"
        f"<th scope=\"row\">{_e(name)}</th>"
        f"<td>{_e(scope)}</td>"
        f"<td>{_status(status)}</td>"
        f"<td>{_e(note)}</td>"
        "</tr>"
        for name, scope, status, note in rows
    )
    boundary_notes = "".join(
        f"<li><strong>{_e(label)}.</strong> {_e(text)}</li>"
        for label, text in (
            ("P9", boundaries.p9.statement),
            ("P10-A", boundaries.p10a.statement),
            ("P10-B", boundaries.p10b.statement),
        )
    )
    case_limits = "".join(
        f"<li>{_e(item)}</li>" for item in model.conclusion.limitations
    )
    obligations = "".join(
        f"<li>{_e(item)}</li>" for item in model.conclusion.unresolved_obligations
    )
    prohibited = "".join(
        f"<li>{_e(item)}</li>" for item in model.conclusion.prohibited_inferences
    )
    reader_limits = "".join(
        f"<li>{_e(item)}</li>" for item in model.reader_limitations
    )
    return f"""
<section id="limitations" class="chapter-section" aria-labelledby="limitations-heading">
  <div class="section-heading">
    <p class="section-number">05</p>
    <h2 id="limitations-heading">Limitations</h2>
  </div>
  <p class="section-lede">{_e(model.limitations_intro)}</p>
  <div class="table-wrap">
    <table>
      <caption>Scoped qualification boundaries</caption>
      <thead><tr><th scope="col">Record</th><th scope="col">Scope</th><th scope="col">Status</th><th scope="col">What it does not establish</th></tr></thead>
      <tbody>{table_rows}</tbody>
    </table>
  </div>
  <p class="table-note">These are separate records with different scopes. There is no single global verification indicator.</p>
  <div class="boundary-notes"><h3>Boundary statements</h3><ul>{boundary_notes}</ul></div>
  <div class="reader-limits"><h3>What this page does not establish</h3><ul>{reader_limits}</ul></div>
  {_details("Recorded P3 limitations, obligations and prohibited inferences", f"<h4>Limitations</h4><ul>{case_limits}</ul><h4>Unresolved obligations</h4><ul>{obligations}</ul><h4>Prohibited inferences</h4><ul>{prohibited}</ul>", open_by_default=True)}
</section>
"""


def render_publication_html(model: PublicationModel) -> bytes:
    document = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="referrer" content="no-referrer">
<meta name="description" content="A static, hash-pinned exploration of the algebraic Lorentz interval claim, its Lean 4 and Rocq declarations, assumptions, evidence and limitations.">
<meta name="generator" content="math-engine {RENDERER_VERSION}">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'self'; img-src 'self'; base-uri 'none'; form-action 'none'; script-src 'none'; object-src 'none'">
<title>{_e(model.title)} — Chapter {model.chapter}</title>
<link rel="stylesheet" href="{STYLESHEET_OUTPUT}">
</head>
<body>
<a class="skip-link" href="#mathematics">Skip to the mathematics</a>
{_render_header(model)}
{_nav()}
<main class="wrap">
{_render_mathematics(model)}
{_render_formalization(model)}
{_render_assumptions(model)}
{_render_evidence(model)}
{_render_limitations(model)}
</main>
<footer class="chapter-footer">
  <div class="wrap">
    <p><strong>Static evidence explorer.</strong> No client-side script, remote asset, notebook code cell or mathematical adapter is executed by this page.</p>
    <p>Publication {_code(model.publication_id)} · plan {_code(model.publication_plan_id)} · model {_code(model.model_id)} · renderer {_code(model.renderer_version)}</p>
    <p><a href="{MANIFEST_OUTPUT}">Publication manifest</a> · <a href="{DATA_OUTPUT}">Publication data</a> · <a href="#top">Back to top</a></p>
  </div>
</footer>
</body>
</html>
"""
    return document.encode("utf-8")


def _validate_stylesheet(data: bytes) -> None:
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise PublicationError("stylesheet is not UTF-8") from exc
    lowered = text.lower()
    if "@import" in lowered or "url(" in lowered:
        raise PublicationError("stylesheet must not import or fetch remote assets")
    if "http://" in lowered or "https://" in lowered or "javascript:" in lowered:
        raise PublicationError("stylesheet contains a remote or unsafe reference")
    if "\x00" in text:
        raise PublicationError("stylesheet contains a NUL character")


def _load_stylesheet(repo_root: Path, plan: PublicationPlan) -> tuple[bytes, str]:
    stylesheet_assets = [
        item for item in plan.assets if item.output_path == STYLESHEET_OUTPUT
    ]
    if len(stylesheet_assets) != 1:
        raise PublicationError("publication plan needs exactly one chapter stylesheet")
    asset = stylesheet_assets[0]
    path = _resolve_file(repo_root, asset.source_path, "publication stylesheet")
    data = path.read_bytes()
    _assert_matches(sha256_bytes(data), asset.sha256, "publication stylesheet hash")
    _validate_stylesheet(data)
    return data, asset.output_path


def _build_manifest(
    loaded: LoadedPublication,
    index_bytes: bytes,
    stylesheet_bytes: bytes,
    data_bytes: bytes,
) -> PublicationManifest:
    model = loaded.model
    files = (
        PublicationFile(
            path=INDEX_OUTPUT,
            sha256=sha256_bytes(index_bytes),
            media_type="text/html; charset=utf-8",
            role="page",
        ),
        PublicationFile(
            path=STYLESHEET_OUTPUT,
            sha256=sha256_bytes(stylesheet_bytes),
            media_type="text/css; charset=utf-8",
            role="stylesheet",
        ),
        PublicationFile(
            path=DATA_OUTPUT,
            sha256=sha256_bytes(data_bytes),
            media_type="application/json",
            role="data",
        ),
    )
    source = PublicationManifestSource(
        manuscript_reference_id=loaded.reference.reference_id,
        manuscript_reference_content_hash=loaded.reference.content_hash,
        claim_id=loaded.reference.claim_id,
        claim_version=loaded.reference.claim_version,
        claim_fingerprint=loaded.reference.claim_fingerprint,
        derivation_id=loaded.reference.derivation_id,
        derivation_sha256=loaded.reference.derivation_sha256,
        p2_manifest_id=loaded.p4_index.p2_manifest_id,
        p2_execution_map_id=loaded.p4_index.p2_execution_map_id,
        p2_report_sha256=loaded.p4_index.p2_report_sha256,
        p3_plan_id=loaded.p3_index.plan_id,
        p3_plan_content_hash=loaded.p3_index.plan_content_hash,
        p3_dossier_id=loaded.model.provenance.p3_dossier_id,
        p3_dossier_content_hash=loaded.model.provenance.p3_dossier_content_hash,
        p3_index_id=loaded.p3_index.index_id,
        p3_index_content_hash=loaded.p3_index.content_hash,
        p4_plan_id=loaded.p4_plan.plan_id,
        p4_plan_content_hash=loaded.p4_plan.content_hash,
        p4_index_id=loaded.p4_index.index_id,
        p4_index_content_hash=loaded.p4_index.content_hash,
        projection_id=loaded.projection.projection_id,
        projection_content_hash=loaded.projection.content_hash,
        formal_dependencies_sha256=loaded.dependencies.raw_sha256,
        boundaries_id=loaded.boundaries.boundary_id,
        boundaries_content_hash=loaded.boundaries.content_hash,
        reproduction_record_sha256=loaded.plan.expected_reproduction_record_sha256,
    )
    return PublicationManifest(
        publication_id=loaded.plan.publication_id,
        plan_id=loaded.plan.plan_id,
        plan_content_hash=loaded.plan.content_hash,
        model_id=model.model_id,
        model_content_hash=model.content_hash,
        source=source,
        files=files,
        freshness=model.freshness,
    )


def ensure_publication_output(
    repo_root: Path, output_dir: Path, *, clean: bool = False
) -> Path:
    root = repo_root.resolve()
    path = output_dir if output_dir.is_absolute() else root / output_dir
    path = path.resolve()
    if path == root or root not in path.parents:
        raise PublicationError(
            "publication output must be a dedicated repository subdirectory"
        )
    for protected in _FORBIDDEN_OUTPUT_DIRS:
        protected_path = (root / protected).resolve()
        if path == protected_path or protected_path in path.parents:
            raise PublicationError(
                f"publication output may not be written under {protected}"
            )
    for bundle in (".ci/math-val01-p2", ".ci/math-val01-p3", ".ci/math-val01-p4"):
        bundle_path = (root / bundle).resolve()
        if path == bundle_path or bundle_path in path.parents:
            raise PublicationError("publication output may not overwrite evidence bundles")
    if path.exists() and not path.is_dir():
        raise PublicationError("publication output exists and is not a directory")
    if path.exists() and any(path.iterdir()):
        if not clean:
            raise PublicationError("publication output is not empty; use --clean")
        if not (path / MANIFEST_OUTPUT).is_file():
            raise PublicationError(
                "refusing to clean an output directory without a publication manifest"
            )
        shutil.rmtree(path)
    path.mkdir(parents=True, exist_ok=True)
    return path


def _write_output(
    output: Path,
    loaded: LoadedPublication,
    index_bytes: bytes,
    stylesheet_bytes: bytes,
    data_bytes: bytes,
    manifest: PublicationManifest,
) -> None:
    (output / DATA_OUTPUT).write_bytes(data_bytes)
    (output / "assets").mkdir(parents=True, exist_ok=True)
    (output / STYLESHEET_OUTPUT).write_bytes(stylesheet_bytes)
    (output / INDEX_OUTPUT).write_bytes(index_bytes)
    (output / MANIFEST_OUTPUT).write_bytes(_json_bytes(manifest))


def _check_written_output(
    output: Path, manifest: PublicationManifest, expected: dict[str, bytes]
) -> None:
    if output.is_symlink():
        raise PublicationError("publication output may not be a symbolic link")
    expected_paths = {item.path for item in manifest.files}
    actual_paths: set[str] = set()
    for path in output.rglob("*"):
        if path.is_symlink():
            raise PublicationError("publication output contains a symbolic link")
        if path.is_dir():
            relative = path.relative_to(output).as_posix()
            if relative != "assets":
                raise PublicationError(
                    f"publication output contains an unexpected directory: {relative}"
                )
            continue
        if not path.is_file():
            raise PublicationError("publication output contains a non-regular file")
        actual_paths.add(path.relative_to(output).as_posix())
    if actual_paths != expected_paths | {MANIFEST_OUTPUT}:
        raise PublicationError("publication output file set is not exact")
    for item in manifest.files:
        path = output / item.path
        if path.is_symlink() or not path.is_file():
            raise PublicationError("publication output contains an invalid file")
        if sha256_bytes(path.read_bytes()) != item.sha256:
            raise PublicationError(f"publication output hash mismatch: {item.path}")
    for relative, data in expected.items():
        if (output / relative).read_bytes() != data:
            raise PublicationError(f"publication output drift: {relative}")
    if (output / MANIFEST_OUTPUT).read_bytes() != _json_bytes(manifest):
        raise PublicationError("publication manifest drift")


def build_publication(
    repo_root: Path,
    plan_path: Path,
    output: Path,
    *,
    clean: bool = False,
) -> PublicationBuildResult:
    loaded = load_publication(repo_root, plan_path)
    stylesheet_bytes, stylesheet_output = _load_stylesheet(repo_root, loaded.plan)
    if stylesheet_output != STYLESHEET_OUTPUT:
        raise PublicationError("publication stylesheet output path is not supported")
    data_bytes = _json_bytes(loaded.model)
    index_bytes = render_publication_html(loaded.model)
    manifest = _build_manifest(loaded, index_bytes, stylesheet_bytes, data_bytes)
    destination = ensure_publication_output(repo_root, output, clean=clean)
    _write_output(
        destination,
        loaded,
        index_bytes,
        stylesheet_bytes,
        data_bytes,
        manifest,
    )
    _check_written_output(
        destination,
        manifest,
        {
            INDEX_OUTPUT: index_bytes,
            STYLESHEET_OUTPUT: stylesheet_bytes,
            DATA_OUTPUT: data_bytes,
        },
    )
    return PublicationBuildResult(
        output=destination,
        loaded=loaded,
        index_bytes=index_bytes,
        stylesheet_bytes=stylesheet_bytes,
        data_bytes=data_bytes,
        manifest=manifest,
    )


def verify_publication(
    repo_root: Path, output_dir: Path, plan_path: Path
) -> PublicationManifest:
    root = repo_root.resolve()
    output = output_dir if output_dir.is_absolute() else root / output_dir
    if output.is_symlink():
        raise PublicationError("publication output may not be a symbolic link")
    output = output.resolve()
    if not output.is_dir():
        raise PublicationError("publication output does not exist")
    manifest_path = output / MANIFEST_OUTPUT
    if not manifest_path.is_file():
        raise PublicationError("publication manifest is missing")
    try:
        manifest = PublicationManifest.model_validate_json(
            manifest_path.read_text(encoding="utf-8")
        )
    except (OSError, ValueError) as exc:
        raise PublicationError("publication manifest failed validation") from exc

    loaded = load_publication(root, plan_path)
    stylesheet_bytes, _ = _load_stylesheet(root, loaded.plan)
    data_bytes = _json_bytes(loaded.model)
    index_bytes = render_publication_html(loaded.model)
    expected_manifest = _build_manifest(
        loaded, index_bytes, stylesheet_bytes, data_bytes
    )
    if canonical_json(manifest.model_dump(mode="json")) != canonical_json(
        expected_manifest.model_dump(mode="json")
    ):
        raise PublicationError("publication manifest does not match rebuilt sources")
    _check_written_output(
        output,
        expected_manifest,
        {
            INDEX_OUTPUT: index_bytes,
            STYLESHEET_OUTPUT: stylesheet_bytes,
            DATA_OUTPUT: data_bytes,
        },
    )
    return expected_manifest


def publication_summary(loaded: LoadedPublication) -> dict[str, object]:
    return {
        "publication_id": loaded.plan.publication_id,
        "plan_id": loaded.plan.plan_id,
        "publication_plan_content_hash": loaded.plan.content_hash,
        "model_id": loaded.model.model_id,
        "model_content_hash": loaded.model.content_hash,
        "claim": loaded.plan.expected_claim_id + "@" + loaded.plan.expected_claim_version,
        "claim_fingerprint": loaded.plan.expected_claim_fingerprint,
        "conclusion_status": loaded.case.conclusion.status.value,
        "p3_index_id": loaded.p3_index.index_id,
        "p4_index_id": loaded.p4_index.index_id,
        "projection_id": loaded.projection.projection_id,
        "freshness": loaded.model.freshness.status,
        "mathematical_execution": loaded.model.freshness.mathematical_execution,
        "notebook_execution": "not_performed",
    }
