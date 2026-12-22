"""P6 contracts for external theorem reconstruction and qualification."""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Literal

from pydantic import Field, field_validator, model_validator

from math_engine.canonical import (
    content_hash,
    derived_id,
    is_sha256,
    safe_relative_path,
)
from math_engine.communication import CommunicationStanding, TheoremCommunication
from math_engine.dossiers import ConclusionStatus
from math_engine.external_sources import (
    IntegrityStatus,
    StatementCorrespondenceStanding,
)
from math_engine.models import EvidenceStatus, ExecutionStatus, FrozenModel, Quantifier
from math_engine.notebook_plans import NotebookExecutionPolicy

FIXED_P6_TIME = "2026-10-26T00:00:00Z"
REQUIRED_MAPPING_CONCEPTS = frozenset(
    {
        "right-angled triangle",
        "two sides containing the right angle",
        "side subtending the right angle",
        "square on a segment",
        "equality of square areas",
    }
)
REQUIRED_OBLIGATION_TERMS = (
    "synthetic",
    "cartesian",
    "square-on-segment",
    "degenerate",
    "diagram",
    "greek",
    "cross-kernel",
)


class ReconstructionError(ValueError):
    """Raised when P6 records cannot be qualified safely."""


class ReconstructionMappingRule(FrozenModel):
    historical_concept: str
    modern_representation: str
    translation_rule: str
    exercised: bool
    limitations: tuple[str, ...] = ()

    @field_validator("historical_concept", "modern_representation", "translation_rule")
    @classmethod
    def _non_empty(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("mapping rule fields must be non-empty")
        return value


class ReconstructionScope(FrozenModel):
    historical_domain: str
    modern_domain: str
    historical_structures: tuple[str, ...]
    modern_structures: tuple[str, ...]
    quantifiers: tuple[Quantifier, ...]
    assumptions: tuple[str, ...]
    side_conditions: tuple[str, ...]
    definitions: dict[str, str]
    units: str
    conventions: tuple[str, ...] = ()

    @field_validator(
        "historical_domain",
        "modern_domain",
        "units",
    )
    @classmethod
    def _non_empty(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("reconstruction scope fields must be non-empty")
        return value

    @field_validator(
        "historical_structures",
        "modern_structures",
        "assumptions",
        "side_conditions",
    )
    @classmethod
    def _unique_tuple(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if not value or any(not item.strip() for item in value):
            raise ValueError("reconstruction scope lists must be non-empty strings")
        if len(value) != len(set(value)):
            raise ValueError("reconstruction scope lists must be unique")
        return value

    @model_validator(mode="after")
    def _definitions(self) -> ReconstructionScope:
        if not self.definitions or any(
            not key.strip() or not value.strip() for key, value in self.definitions.items()
        ):
            raise ValueError("reconstruction scope needs definitions")
        return self


class ReconstructionSourceReference(FrozenModel):
    """Exact immutable P5 source identities used as P6 input."""

    schema_version: Literal["math-p6-source-reference-v1"] = "math-p6-source-reference-v1"
    source_reference_id: str = ""
    source_manifest_id: str
    source_manifest_path: str
    source_manifest_sha256: str
    source_span_id: str
    source_span_path: str
    source_span_sha256: str
    historical_claim_id: str
    historical_claim_version: str
    historical_claim_fingerprint: str
    historical_claim_path: str
    historical_claim_sha256: str
    p5_pilot_plan_id: str
    p5_pilot_plan_path: str
    p5_pilot_plan_sha256: str
    p5_dossier_id: str
    p5_dossier_path: str
    p5_dossier_sha256: str
    parent_file_sha256: str
    page_capture_sha256: str
    transcription_sha256: str
    normalized_sha256: str
    upstream_source_fidelity: IntegrityStatus
    statement_correspondence: StatementCorrespondenceStanding
    semantic_equivalence: Literal["not_established"] = "not_established"
    mathematical_conclusion: ConclusionStatus
    limitations: tuple[str, ...] = ()
    provenance: tuple[str, ...] = ()

    @field_validator(
        "source_manifest_id",
        "source_span_id",
        "historical_claim_id",
        "historical_claim_version",
        "p5_pilot_plan_id",
        "p5_dossier_id",
    )
    @classmethod
    def _non_empty(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("source reference identity fields must be non-empty")
        return value

    @field_validator(
        "source_manifest_path",
        "source_span_path",
        "historical_claim_path",
        "p5_pilot_plan_path",
        "p5_dossier_path",
    )
    @classmethod
    def _path(cls, value: str) -> str:
        return safe_relative_path(value)

    @field_validator(
        "source_manifest_sha256",
        "source_span_sha256",
        "historical_claim_fingerprint",
        "historical_claim_sha256",
        "p5_pilot_plan_sha256",
        "p5_dossier_sha256",
        "parent_file_sha256",
        "page_capture_sha256",
        "transcription_sha256",
        "normalized_sha256",
    )
    @classmethod
    def _hash(cls, value: str) -> str:
        if not is_sha256(value):
            raise ValueError("source reference hashes must be lowercase SHA-256")
        return value

    @model_validator(mode="after")
    def _closure(self) -> ReconstructionSourceReference:
        if self.upstream_source_fidelity is not IntegrityStatus.NOT_EVALUATED:
            raise ValueError("P5 upstream source fidelity must remain not_evaluated in P6")
        if self.statement_correspondence is not (
            StatementCorrespondenceStanding.PROJECT_AUTHORED_INTERPRETATION
        ):
            raise ValueError("P5 statement correspondence must remain project-authored in P6")
        if self.mathematical_conclusion is not ConclusionStatus.NOT_EVALUATED:
            raise ValueError("P5 historical conclusion must remain not_evaluated")
        expected = self.semantic_id
        if self.source_reference_id and self.source_reference_id != expected:
            raise ValueError("source_reference_id does not match semantic identity")
        object.__setattr__(self, "source_reference_id", expected)
        return self

    def semantic_payload(self) -> dict[str, object]:
        return self.model_dump(mode="json", exclude={"source_reference_id"})

    @property
    def semantic_id(self) -> str:
        return derived_id("p6-source-reference", self.semantic_payload())

    @property
    def content_hash(self) -> str:
        return content_hash(self)


class ReconstructionContract(FrozenModel):
    """Project-authored mapping from the P5 historical claim to a modern claim."""

    schema_version: Literal["math-p6-reconstruction-v1"] = "math-p6-reconstruction-v1"
    reconstruction_id: str = ""
    source_reference_id: str
    historical_claim_id: str
    historical_claim_version: str
    historical_claim_fingerprint: str
    modern_claim_id: str
    modern_claim_version: str
    modern_claim_fingerprint: str
    classification: Literal["project_authored_modern_reconstruction"] = (
        "project_authored_modern_reconstruction"
    )
    scope: ReconstructionScope
    mapping_rules: tuple[ReconstructionMappingRule, ...]
    translation_rules: tuple[str, ...]
    excluded_source_features: tuple[str, ...]
    known_differences: tuple[str, ...]
    unresolved_equivalence_obligations: tuple[str, ...]
    correspondence_standing: Literal["project_authored_interpretation"] = (
        "project_authored_interpretation"
    )
    semantic_equivalence: Literal["not_established"] = "not_established"
    limitations: tuple[str, ...] = ()
    provenance: tuple[str, ...] = ()

    @field_validator(
        "source_reference_id",
        "historical_claim_id",
        "historical_claim_version",
        "modern_claim_id",
        "modern_claim_version",
    )
    @classmethod
    def _non_empty(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("reconstruction identity fields must be non-empty")
        return value

    @field_validator(
        "historical_claim_fingerprint",
        "modern_claim_fingerprint",
    )
    @classmethod
    def _hash(cls, value: str) -> str:
        if not is_sha256(value):
            raise ValueError("reconstruction claim fingerprints must be SHA-256")
        return value

    @field_validator(
        "translation_rules",
        "excluded_source_features",
        "known_differences",
        "unresolved_equivalence_obligations",
    )
    @classmethod
    def _unique_text(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if not value or any(not item.strip() for item in value):
            raise ValueError("reconstruction text lists must be non-empty")
        if len(value) != len(set(value)):
            raise ValueError("reconstruction text lists must be unique")
        return value

    @model_validator(mode="after")
    def _closure(self) -> ReconstructionContract:
        concepts = {rule.historical_concept for rule in self.mapping_rules}
        missing = REQUIRED_MAPPING_CONCEPTS - concepts
        if missing:
            raise ValueError(f"reconstruction mapping is missing concepts: {sorted(missing)}")
        if len(concepts) != len(self.mapping_rules):
            raise ValueError("reconstruction mapping concepts must be unique")
        obligations = " ".join(self.unresolved_equivalence_obligations).lower()
        missing_terms = [term for term in REQUIRED_OBLIGATION_TERMS if term not in obligations]
        if missing_terms:
            raise ValueError(f"reconstruction obligations omit required terms: {missing_terms}")
        expected = self.semantic_id
        if self.reconstruction_id and self.reconstruction_id != expected:
            raise ValueError("reconstruction_id does not match semantic identity")
        object.__setattr__(self, "reconstruction_id", expected)
        return self

    def semantic_payload(self) -> dict[str, object]:
        return self.model_dump(mode="json", exclude={"reconstruction_id"})

    @property
    def semantic_id(self) -> str:
        return derived_id("p6-reconstruction", self.semantic_payload())

    @property
    def content_hash(self) -> str:
        return content_hash(self)


class FormalAuditBinding(FrozenModel):
    system: Literal["lean4", "rocq"]
    proof_source_path: str
    proof_source_sha256: str
    theorem: str
    proposition: str
    expected_axioms: tuple[str, ...]
    axiom_baseline: Literal["pinned", "not_evaluated"] = "pinned"
    limitations: tuple[str, ...] = ()

    @field_validator("proof_source_path")
    @classmethod
    def _path(cls, value: str) -> str:
        return safe_relative_path(value)

    @field_validator("proof_source_sha256")
    @classmethod
    def _hash(cls, value: str) -> str:
        if not is_sha256(value):
            raise ValueError("formal audit source hash must be lowercase SHA-256")
        return value

    @field_validator("theorem", "proposition")
    @classmethod
    def _non_empty(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("formal audit theorem fields must be non-empty")
        return value

    @field_validator("expected_axioms")
    @classmethod
    def _axioms(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if len(value) != len(set(value)) or value != tuple(sorted(value)):
            raise ValueError("expected axioms must be unique and sorted")
        return value


class ReconstructionPlan(FrozenModel):
    schema_version: Literal["math-p6-reconstruction-plan-v1"] = "math-p6-reconstruction-plan-v1"
    plan_id: str = ""
    investigation_id: str
    pilot_id: str
    source_reference_path: str
    expected_source_reference_id: str
    reconstruction_contract_path: str
    expected_reconstruction_id: str
    historical_claim_path: str
    expected_historical_claim_id: str
    expected_historical_claim_version: str
    expected_historical_claim_fingerprint: str
    modern_claim_path: str
    expected_modern_claim_id: str
    expected_modern_claim_version: str
    expected_modern_claim_fingerprint: str
    false_claim_path: str
    expected_false_claim_id: str
    expected_false_claim_version: str
    expected_false_claim_fingerprint: str
    case_manifest_path: str
    expected_case_manifest_id: str
    dossier_plan_path: str
    expected_dossier_plan_id: str
    notebook_plan_path: str
    expected_notebook_plan_id: str
    formal_audits: tuple[FormalAuditBinding, ...]
    required_formal_systems: tuple[Literal["lean4", "rocq"], ...] = ("lean4", "rocq")
    limitations: tuple[str, ...] = ()
    provenance: tuple[str, ...] = ()

    @field_validator(
        "investigation_id",
        "pilot_id",
        "expected_source_reference_id",
        "expected_reconstruction_id",
        "expected_historical_claim_id",
        "expected_historical_claim_version",
        "expected_historical_claim_fingerprint",
        "expected_modern_claim_id",
        "expected_modern_claim_version",
        "expected_modern_claim_fingerprint",
        "expected_false_claim_id",
        "expected_false_claim_version",
        "expected_false_claim_fingerprint",
        "expected_case_manifest_id",
        "expected_dossier_plan_id",
        "expected_notebook_plan_id",
    )
    @classmethod
    def _non_empty(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("reconstruction plan identity fields must be non-empty")
        return value

    @field_validator(
        "source_reference_path",
        "reconstruction_contract_path",
        "historical_claim_path",
        "modern_claim_path",
        "false_claim_path",
        "case_manifest_path",
        "dossier_plan_path",
        "notebook_plan_path",
    )
    @classmethod
    def _path(cls, value: str) -> str:
        return safe_relative_path(value)

    @field_validator(
        "expected_historical_claim_fingerprint",
        "expected_modern_claim_fingerprint",
        "expected_false_claim_fingerprint",
    )
    @classmethod
    def _hash(cls, value: str) -> str:
        if not is_sha256(value):
            raise ValueError("expected claim fingerprints must be SHA-256")
        return value

    @model_validator(mode="after")
    def _closure(self) -> ReconstructionPlan:
        expected = self.semantic_id
        if self.plan_id and self.plan_id != expected:
            raise ValueError("plan_id does not match semantic identity")
        object.__setattr__(self, "plan_id", expected)
        paths = (
            self.source_reference_path,
            self.reconstruction_contract_path,
            self.historical_claim_path,
            self.modern_claim_path,
            self.false_claim_path,
            self.case_manifest_path,
            self.dossier_plan_path,
            self.notebook_plan_path,
        )
        if len(paths) != len(set(paths)):
            raise ValueError("reconstruction plan paths must be unique")
        systems = [binding.system for binding in self.formal_audits]
        if len(systems) != len(set(systems)):
            raise ValueError("formal audit systems must be unique")
        if set(self.required_formal_systems) - set(systems):
            raise ValueError("required formal systems lack audit bindings")
        return self

    def semantic_payload(self) -> dict[str, object]:
        return self.model_dump(mode="json", exclude={"plan_id"})

    @property
    def semantic_id(self) -> str:
        return derived_id("p6-reconstruction-plan", self.semantic_payload())

    @property
    def content_hash(self) -> str:
        return content_hash(self)


class ReconstructionNotebookPlan(FrozenModel):
    schema_version: Literal["math-p6-notebook-plan-v1"] = "math-p6-notebook-plan-v1"
    notebook_plan_id: str = ""
    investigation_id: str
    title: str
    subtitle: str
    output_filename: str = "math-val01-p6.ipynb"
    execution_policy: NotebookExecutionPolicy = Field(default_factory=NotebookExecutionPolicy)
    limitations: tuple[str, ...] = ()
    provenance: tuple[str, ...] = ()

    @field_validator("investigation_id", "title", "subtitle")
    @classmethod
    def _non_empty(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("P6 notebook plan fields must be non-empty")
        return value

    @field_validator("output_filename")
    @classmethod
    def _filename(cls, value: str) -> str:
        if (
            not value
            or "/" in value
            or "\\" in value
            or value.startswith(".")
            or not value.endswith(".ipynb")
        ):
            raise ValueError("P6 notebook output must be a bare .ipynb filename")
        return value

    @model_validator(mode="after")
    def _id(self) -> ReconstructionNotebookPlan:
        expected = self.semantic_id
        if self.notebook_plan_id and self.notebook_plan_id != expected:
            raise ValueError("notebook_plan_id does not match semantic identity")
        object.__setattr__(self, "notebook_plan_id", expected)
        return self

    def semantic_payload(self) -> dict[str, object]:
        return self.model_dump(mode="json", exclude={"notebook_plan_id"})

    @property
    def semantic_id(self) -> str:
        return derived_id("p6-notebook-plan", self.semantic_payload())

    @property
    def content_hash(self) -> str:
        return content_hash(self)


class KernelSystemAudit(FrozenModel):
    system: Literal["lean4", "rocq"]
    proof_source_path: str
    proof_source_sha256: str
    theorem: str
    proposition: str
    result_id: str
    execution_status: ExecutionStatus
    evidence_status: EvidenceStatus
    returncode: int
    duration_seconds: float
    command: tuple[str, ...]
    kernel_type: str
    source_header: str
    axioms: tuple[str, ...]
    expected_axioms: tuple[str, ...]
    axiom_status: Literal["verified", "failed", "not_evaluated"]
    status: Literal["structurally_aligned", "mismatch", "unresolved"]
    details: tuple[str, ...] = ()
    limitations: tuple[str, ...] = ()

    @field_validator("proof_source_path")
    @classmethod
    def _path(cls, value: str) -> str:
        return safe_relative_path(value)

    @field_validator("proof_source_sha256")
    @classmethod
    def _hash(cls, value: str) -> str:
        if not is_sha256(value):
            raise ValueError("kernel audit source hash must be SHA-256")
        return value

    @field_validator("kernel_type", "source_header")
    @classmethod
    def _non_empty(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("kernel audit statement outputs must be non-empty")
        return value


class KernelStatementAudit(FrozenModel):
    schema_version: Literal["math-p6-kernel-statement-audit-v1"] = (
        "math-p6-kernel-statement-audit-v1"
    )
    audit_id: str = ""
    claim_fingerprint: str
    systems: tuple[KernelSystemAudit, ...]
    status: Literal["structurally_aligned", "partial", "mismatch", "unresolved"]
    semantic_equivalence: Literal["not_established"] = "not_established"
    limitations: tuple[str, ...] = ()
    provenance: tuple[str, ...] = ()

    @field_validator("claim_fingerprint")
    @classmethod
    def _hash(cls, value: str) -> str:
        if not is_sha256(value):
            raise ValueError("kernel audit claim fingerprint must be SHA-256")
        return value

    @model_validator(mode="after")
    def _closure(self) -> KernelStatementAudit:
        systems = [item.system for item in self.systems]
        if len(systems) != len(set(systems)):
            raise ValueError("kernel audit systems must be unique")
        statuses = {item.status for item in self.systems}
        expected = (
            "mismatch"
            if "mismatch" in statuses
            else "unresolved"
            if statuses == {"unresolved"}
            else "partial"
            if "unresolved" in statuses
            else "structurally_aligned"
        )
        if self.status != expected:
            raise ValueError("kernel audit status does not match system precedence")
        expected_id = self.semantic_id
        if self.audit_id and self.audit_id != expected_id:
            raise ValueError("audit_id does not match semantic identity")
        object.__setattr__(self, "audit_id", expected_id)
        return self

    def semantic_payload(self) -> dict[str, object]:
        return self.model_dump(mode="json", exclude={"audit_id"})

    @property
    def semantic_id(self) -> str:
        return derived_id("p6-kernel-statement-audit", self.semantic_payload())

    @property
    def content_hash(self) -> str:
        return content_hash(self)


class KernelDependencyRecord(FrozenModel):
    system: Literal["lean4", "rocq"]
    theorem: str
    proof_source_sha256: str
    axioms: tuple[str, ...]
    expected_axioms: tuple[str, ...]
    status: Literal["verified", "failed", "not_evaluated"]


class KernelDependencies(FrozenModel):
    schema_version: Literal["math-p6-kernel-dependencies-v1"] = "math-p6-kernel-dependencies-v1"
    dependencies_id: str = ""
    claim_fingerprint: str
    systems: tuple[KernelDependencyRecord, ...]
    limitations: tuple[str, ...] = ()

    @field_validator("claim_fingerprint")
    @classmethod
    def _hash(cls, value: str) -> str:
        if not is_sha256(value):
            raise ValueError("kernel dependency claim fingerprint must be SHA-256")
        return value

    @model_validator(mode="after")
    def _id(self) -> KernelDependencies:
        systems = [item.system for item in self.systems]
        if len(systems) != len(set(systems)):
            raise ValueError("kernel dependency systems must be unique")
        expected = self.semantic_id
        if self.dependencies_id and self.dependencies_id != expected:
            raise ValueError("dependencies_id does not match semantic identity")
        object.__setattr__(self, "dependencies_id", expected)
        return self

    def semantic_payload(self) -> dict[str, object]:
        return self.model_dump(mode="json", exclude={"dependencies_id"})

    @property
    def semantic_id(self) -> str:
        return derived_id("p6-kernel-dependencies", self.semantic_payload())

    @property
    def content_hash(self) -> str:
        return content_hash(self)


def normalize_source_text(path: Path) -> str:
    text = path.read_text(encoding="utf-8")
    return text.replace("\r\n", "\n").replace("\r", "\n")


def normalized_sha256(path: Path) -> str:
    return hashlib.sha256(normalize_source_text(path).encode("utf-8")).hexdigest()


def load_model(path: Path, model, label: str):
    try:
        return model.model_validate_json(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ReconstructionError(f"cannot load {label} {path}: {exc}") from exc


def load_reconstruction_plan(path: Path) -> ReconstructionPlan:
    try:
        return ReconstructionPlan.model_validate_json(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ReconstructionError(f"cannot load reconstruction plan {path}: {exc}") from exc


def load_reconstruction_notebook_plan(path: Path) -> ReconstructionNotebookPlan:
    try:
        return ReconstructionNotebookPlan.model_validate_json(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ReconstructionError(
            f"cannot load reconstruction notebook plan {path}: {exc}"
        ) from exc


def load_case_manifest_and_dossier_plan(repo_root: Path, plan: ReconstructionPlan):
    from math_engine.cases import load_case_manifest
    from math_engine.dossier_plans import load_dossier_plan

    manifest = load_case_manifest(repo_root / plan.case_manifest_path)
    dossier_plan = load_dossier_plan(repo_root / plan.dossier_plan_path)
    return manifest, dossier_plan


def load_communication(path: Path) -> TheoremCommunication:
    return load_model(path, TheoremCommunication, "communication")


__all__ = [
    "CommunicationStanding",
    "FormalAuditBinding",
    "KernelDependencies",
    "KernelDependencyRecord",
    "KernelStatementAudit",
    "KernelSystemAudit",
    "ReconstructionContract",
    "ReconstructionError",
    "ReconstructionMappingRule",
    "ReconstructionNotebookPlan",
    "ReconstructionPlan",
    "ReconstructionScope",
    "ReconstructionSourceReference",
    "load_case_manifest_and_dossier_plan",
    "load_communication",
    "load_model",
    "load_reconstruction_notebook_plan",
    "load_reconstruction_plan",
    "normalize_source_text",
    "normalized_sha256",
]
