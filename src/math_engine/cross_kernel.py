"""Strict contracts for the P9 cross-kernel proof-correspondence engine.

The contracts keep six layers separate:

1. source availability and hashes;
2. parsing and kernel acceptance;
3. explicit and kernel-level assumptions;
4. statement structure and definition mapping;
5. correspondence classification;
6. historical and scientific interpretation.

No layer silently upgrades another. In particular, a checked kernel proof is
not a statement-correspondence proof, and a structural match is not a formal
cross-kernel equivalence proof.
"""

from __future__ import annotations

from enum import StrEnum
from typing import Literal

from pydantic import Field, field_validator, model_validator

from math_engine.canonical import content_hash, derived_id, is_sha256, safe_relative_path
from math_engine.models import FrozenModel


class P9Error(ValueError):
    """Raised when a P9 plan, record, or bundle cannot be qualified safely."""


class P9System(StrEnum):
    LEAN4 = "lean4"
    ROCQ = "rocq"


class P9CaseKind(StrEnum):
    POSITIVE = "positive"
    NEGATIVE = "negative"
    COVERAGE = "coverage"


class P9Classification(StrEnum):
    SAME_FORMAL_STATEMENT = "same_formal_statement"
    EQUIVALENT_UNDER_MAPPING = "equivalent_under_mapping"
    ONE_WAY_IMPLICATION = "one_way_implication"
    STRUCTURALLY_CONSISTENT = "structurally_consistent"
    INFORMAL_CORRESPONDENCE_ONLY = "informal_correspondence_only"
    MISMATCH_DETECTED = "mismatch_detected"
    INCONCLUSIVE = "inconclusive"
    NOT_EVALUATED = "not_evaluated"


class P9Arm(StrEnum):
    A_IDENTIFIER = "A_identifier"
    B_PRETTY_PRINT = "B_pretty_print"
    C_STRUCTURE = "C_structure"
    D_ASSUMPTIONS = "D_assumptions"
    E_FORMAL_EQUIVALENCE = "E_formal_equivalence"


class P9ArmOutcome(StrEnum):
    CORRESPONDENCE_AFFIRMED = "correspondence_affirmed"
    MISMATCH_DETECTED = "mismatch_detected"
    INCONCLUSIVE = "inconclusive"
    NOT_EVALUATED = "not_evaluated"


class P9MappingStatus(StrEnum):
    SAME_STRUCTURAL_ROLE = "same_structural_role"
    MAPPED_NOT_PROVED_EQUIVALENT = "mapped_not_proved_equivalent"
    UNRESOLVED = "unresolved"
    MISMATCH = "mismatch"


class P9MappingOverallStatus(StrEnum):
    COMPLETE = "complete"
    COMPLETE_WITH_UNPROVED_MODEL_EQUIVALENCE = (
        "complete_with_unproved_model_equivalence"
    )
    INCOMPLETE = "incomplete"
    MISMATCH = "mismatch"


class P9ParseStatus(StrEnum):
    PARSED = "parsed"
    UNSUPPORTED = "unsupported"


class P9KernelStanding(StrEnum):
    ACCEPTED = "accepted"
    REJECTED = "rejected"
    NOT_EVALUATED = "not_evaluated"


class P9AssumptionStatus(StrEnum):
    MATCHED = "matched"
    MISMATCH = "mismatch"
    INCONCLUSIVE = "inconclusive"


class P9CrossKernelStanding(StrEnum):
    NOT_ESTABLISHED = "not_established"
    INFORMAL_ONLY = "informal_only"
    STRUCTURALLY_CONSISTENT = "structurally_consistent"
    EQUIVALENT_UNDER_MAPPING = "equivalent_under_mapping"
    FORMALLY_EQUIVALENT = "formally_equivalent"


class P9EvidenceLevel(StrEnum):
    SOURCE = "1_source_available"
    PARSE = "2_parsed_and_elaborated"
    KERNEL = "3_kernel_accepted"
    ASSUMPTIONS = "4_assumption_inventory"
    STRUCTURE = "5_statement_structure"
    DEFINITIONS = "6_definition_correspondence"
    IMPLICATION = "7_established_implication"
    INFORMAL = "8_informal_interpretation"
    HISTORICAL = "9_historical_correspondence"


class P9BinderSpec(FrozenModel):
    name: str
    domain: str

    @field_validator("name", "domain")
    @classmethod
    def _non_empty(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("claim binders must be non-empty")
        return value


class P9HypothesisSpec(FrozenModel):
    hypothesis_id: str
    statement: str
    kind: Literal[
        "explicit_hypothesis",
        "typeclass_assumption",
        "kernel_axiom",
        "definition",
        "convention",
    ]
    note: str = ""


class P9ClaimSpec(FrozenModel):
    schema_version: Literal["math-p9-claim-spec-v1"] = "math-p9-claim-spec-v1"
    claim_spec_id: str = ""
    claim_id: str
    version: str
    human_statement: str
    domain: str
    binders: tuple[P9BinderSpec, ...]
    quantifier_structure: Literal["universal", "existential", "mixed"]
    hypotheses: tuple[P9HypothesisSpec, ...]
    conclusion: str
    required_definitions: tuple[str, ...]
    intended_theorem_strength: str
    units: str
    conventions: tuple[str, ...]
    source_reference: str
    provenance: tuple[str, ...]
    expected_edge_cases: tuple[str, ...]
    limitations: tuple[str, ...]
    lean_axiom_baseline: tuple[str, ...]
    rocq_axiom_baseline: tuple[str, ...]

    @field_validator(
        "claim_id",
        "version",
        "human_statement",
        "domain",
        "conclusion",
        "intended_theorem_strength",
        "units",
        "source_reference",
    )
    @classmethod
    def _non_empty(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("claim specification fields must be non-empty")
        return value

    @field_validator(
        "required_definitions",
        "conventions",
        "provenance",
        "expected_edge_cases",
        "limitations",
    )
    @classmethod
    def _unique_text(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if any(not item.strip() for item in value):
            raise ValueError("claim specification text entries must be non-empty")
        if len(value) != len(set(value)):
            raise ValueError("claim specification text entries must be unique")
        return value

    @field_validator("lean_axiom_baseline", "rocq_axiom_baseline")
    @classmethod
    def _axioms(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if not value:
            raise ValueError("claim specification needs an explicit axiom baseline")
        if value != tuple(sorted(value)) or len(value) != len(set(value)):
            raise ValueError("axiom baselines must be sorted and unique")
        return value

    @model_validator(mode="after")
    def _closure(self) -> P9ClaimSpec:
        expected = self.semantic_id
        if self.claim_spec_id and self.claim_spec_id != expected:
            raise ValueError("claim_spec_id does not match semantic identity")
        object.__setattr__(self, "claim_spec_id", expected)
        if not self.binders:
            raise ValueError("claim specification needs binders")
        if len({item.name for item in self.binders}) != len(self.binders):
            raise ValueError("claim binder names must be unique")
        if not self.hypotheses:
            raise ValueError("claim specification needs at least one hypothesis record")
        ids = [item.hypothesis_id for item in self.hypotheses]
        if len(ids) != len(set(ids)):
            raise ValueError("claim hypothesis IDs must be unique")
        if not self.required_definitions:
            raise ValueError("claim specification needs required definitions")
        return self

    def semantic_payload(self) -> dict[str, object]:
        return self.model_dump(mode="json", exclude={"claim_spec_id"})

    @property
    def semantic_id(self) -> str:
        return derived_id("p9-claim-spec", self.semantic_payload())

    @property
    def content_hash(self) -> str:
        return content_hash(self)


class P9MappingItem(FrozenModel):
    mapping_id: str
    concept: str
    lean_definition: str
    rocq_definition: str
    kind: Literal["domain", "operation", "definition", "convention"]
    status: P9MappingStatus
    rationale: str
    formal_evidence: tuple[str, ...] = ()
    unresolved_differences: tuple[str, ...] = ()

    @field_validator(
        "mapping_id",
        "concept",
        "lean_definition",
        "rocq_definition",
        "rationale",
    )
    @classmethod
    def _non_empty(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("mapping fields must be non-empty")
        return value

    @field_validator("formal_evidence", "unresolved_differences")
    @classmethod
    def _unique(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if any(not item.strip() for item in value):
            raise ValueError("mapping text entries must be non-empty")
        if len(value) != len(set(value)):
            raise ValueError("mapping text entries must be unique")
        return value

    @model_validator(mode="after")
    def _status_closure(self) -> P9MappingItem:
        if (
            self.status is P9MappingStatus.MAPPED_NOT_PROVED_EQUIVALENT
            and not self.unresolved_differences
        ):
            raise ValueError(
                "an unproved mapping must state its unresolved differences"
            )
        if self.status is P9MappingStatus.MISMATCH and not self.unresolved_differences:
            raise ValueError("a mismatched mapping must state the discrepancy")
        if (
            self.status is P9MappingStatus.SAME_STRUCTURAL_ROLE
            and self.formal_evidence
        ):
            raise ValueError(
                "same_structural_role is not a formal equivalence claim"
            )
        return self


class P9CaseSpec(FrozenModel):
    case_id: str
    kind: P9CaseKind
    description: str
    lean_declaration_id: str
    rocq_declaration_id: str
    mutation_class: str | None = None
    expected_classification: P9Classification
    expected_reason_codes: tuple[str, ...] = ()
    required_mapping_ids: tuple[str, ...]
    scored: bool

    @field_validator("case_id", "description", "lean_declaration_id", "rocq_declaration_id")
    @classmethod
    def _non_empty(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("case fields must be non-empty")
        return value

    @field_validator("expected_reason_codes", "required_mapping_ids")
    @classmethod
    def _unique(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if any(not item.strip() for item in value):
            raise ValueError("case text entries must be non-empty")
        if len(value) != len(set(value)):
            raise ValueError("case text entries must be unique")
        return value

    @model_validator(mode="after")
    def _kind_closure(self) -> P9CaseSpec:
        if not self.required_mapping_ids:
            raise ValueError("every case must name its required definition mappings")
        if self.kind is P9CaseKind.POSITIVE:
            if self.expected_classification is not P9Classification.STRUCTURALLY_CONSISTENT:
                raise ValueError("positive cases must expect structurally_consistent")
            if not self.scored:
                raise ValueError("positive cases must be scored")
            if self.mutation_class is not None:
                raise ValueError("positive cases must not declare a mutation class")
            if self.expected_reason_codes:
                raise ValueError("positive cases must not expect mismatch reasons")
        elif self.kind is P9CaseKind.NEGATIVE:
            if self.expected_classification is not P9Classification.MISMATCH_DETECTED:
                raise ValueError("negative cases must expect mismatch_detected")
            if not self.scored:
                raise ValueError("negative cases must be scored")
            if not self.mutation_class:
                raise ValueError("negative cases must declare a mutation class")
            if not self.expected_reason_codes:
                raise ValueError("negative cases must expect concrete reasons")
        else:
            if self.expected_classification is not P9Classification.INCONCLUSIVE:
                raise ValueError("coverage cases must expect inconclusive")
            if self.scored:
                raise ValueError("coverage cases must not be scored")
        return self


class P9ScoringRules(FrozenModel):
    pretty_print_threshold: float = Field(ge=0.0, le=1.0)
    identifier_rule: Literal["exact_normalized_tokens"] = "exact_normalized_tokens"
    structural_rule: Literal["alpha_normalized_restricted_ir"] = (
        "alpha_normalized_restricted_ir"
    )
    assumption_rule: Literal["baseline_and_explicit_hypothesis_closure"] = (
        "baseline_and_explicit_hypothesis_closure"
    )
    formal_equivalence_rule: Literal["certificate_required"] = "certificate_required"
    require_all_negative_controls_detected: Literal[True] = True
    require_no_positive_false_rejection: Literal[True] = True


class P9Corpus(FrozenModel):
    schema_version: Literal["math-p9-correspondence-corpus-v1"] = (
        "math-p9-correspondence-corpus-v1"
    )
    corpus_id: str = ""
    protocol_version: str
    claim_id: str
    frozen_before_qualification: Literal[True] = True
    cases: tuple[P9CaseSpec, ...]
    mappings: tuple[P9MappingItem, ...]
    scoring_rules: P9ScoringRules
    exclusions: tuple[str, ...]
    limitations: tuple[str, ...]

    @field_validator("protocol_version", "claim_id")
    @classmethod
    def _non_empty(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("corpus identity fields must be non-empty")
        return value

    @field_validator("exclusions", "limitations")
    @classmethod
    def _unique(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if not value or any(not item.strip() for item in value):
            raise ValueError("corpus exclusions and limitations must be non-empty")
        if len(value) != len(set(value)):
            raise ValueError("corpus exclusions and limitations must be unique")
        return value

    @model_validator(mode="after")
    def _closure(self) -> P9Corpus:
        expected = self.semantic_id
        if self.corpus_id and self.corpus_id != expected:
            raise ValueError("corpus_id does not match semantic identity")
        object.__setattr__(self, "corpus_id", expected)
        case_ids = [case.case_id for case in self.cases]
        if len(case_ids) != len(set(case_ids)):
            raise ValueError("corpus case IDs must be unique")
        mapping_ids = [item.mapping_id for item in self.mappings]
        if len(mapping_ids) != len(set(mapping_ids)):
            raise ValueError("corpus mapping IDs must be unique")
        known_mappings = set(mapping_ids)
        for case in self.cases:
            missing = set(case.required_mapping_ids) - known_mappings
            if missing:
                raise ValueError(
                    f"case {case.case_id} names unknown mappings: {sorted(missing)}"
                )
        if not any(case.kind is P9CaseKind.POSITIVE for case in self.cases):
            raise ValueError("corpus needs at least one positive case")
        if not any(case.kind is P9CaseKind.NEGATIVE for case in self.cases):
            raise ValueError("corpus needs at least one negative case")
        return self

    def semantic_payload(self) -> dict[str, object]:
        return self.model_dump(mode="json", exclude={"corpus_id"})

    @property
    def semantic_id(self) -> str:
        return derived_id("p9-corpus", self.semantic_payload())

    @property
    def content_hash(self) -> str:
        return content_hash(self)


class P9SourcePin(FrozenModel):
    source_id: str
    system: P9System
    path: str
    sha256: str
    role: Literal["declaration_source", "audit_driver", "build_config"]
    module: str
    note: str = ""

    @field_validator("source_id", "module")
    @classmethod
    def _non_empty(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("source pin identity fields must be non-empty")
        return value

    @field_validator("path")
    @classmethod
    def _path(cls, value: str) -> str:
        return safe_relative_path(value)

    @field_validator("sha256")
    @classmethod
    def _hash(cls, value: str) -> str:
        if not is_sha256(value):
            raise ValueError("source pin hash must be lowercase SHA-256")
        return value


class P9DeclarationSpec(FrozenModel):
    declaration_id: str
    system: P9System
    name: str
    short_name: str
    source_id: str
    audit_source_id: str
    module: str
    expected_axioms: tuple[str, ...]
    claim_role: Literal["intended", "mutant", "coverage"]
    description: str

    @field_validator(
        "declaration_id",
        "name",
        "short_name",
        "source_id",
        "audit_source_id",
        "module",
        "description",
    )
    @classmethod
    def _non_empty(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("declaration fields must be non-empty")
        return value

    @field_validator("expected_axioms")
    @classmethod
    def _axioms(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if value != tuple(sorted(value)) or len(value) != len(set(value)):
            raise ValueError("declaration axiom baselines must be sorted and unique")
        return value


class P9ToolPins(FrozenModel):
    lean_version: str
    lake_version: str
    rocq_version: str
    python_version: str

    @field_validator("lean_version", "lake_version", "rocq_version", "python_version")
    @classmethod
    def _non_empty(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("toolchain pins must be non-empty")
        return value


class P9NotebookSpec(FrozenModel):
    output_filename: str
    title: str
    timeout_seconds: int = 120
    kernel_name: Literal["python3"] = "python3"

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
            raise ValueError("notebook output_filename must be a plain .ipynb name")
        return value

    @field_validator("title")
    @classmethod
    def _title(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("notebook title must be non-empty")
        return value

    @field_validator("timeout_seconds")
    @classmethod
    def _timeout(cls, value: int) -> int:
        if isinstance(value, bool) or not 1 <= value <= 600:
            raise ValueError("notebook timeout must be between 1 and 600 seconds")
        return value


class P9ProtectedArtifact(FrozenModel):
    path: str
    sha256: str
    note: str

    @field_validator("path")
    @classmethod
    def _path(cls, value: str) -> str:
        return safe_relative_path(value)

    @field_validator("sha256")
    @classmethod
    def _hash(cls, value: str) -> str:
        if not is_sha256(value):
            raise ValueError("protected artifact hash must be lowercase SHA-256")
        return value

    @field_validator("note")
    @classmethod
    def _note(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("protected artifact note must be non-empty")
        return value


class P9Plan(FrozenModel):
    schema_version: Literal["math-p9-correspondence-plan-v1"] = (
        "math-p9-correspondence-plan-v1"
    )
    plan_id: str = ""
    investigation_id: str
    title: str
    claim_spec_path: str
    claim_spec_sha256: str
    corpus_path: str
    corpus_sha256: str
    toolchain: P9ToolPins
    sources: tuple[P9SourcePin, ...]
    declarations: tuple[P9DeclarationSpec, ...]
    build_lean_modules: tuple[str, ...]
    build_rocq_modules: tuple[str, ...]
    protected_artifacts: tuple[P9ProtectedArtifact, ...]
    notebook: P9NotebookSpec
    limitations: tuple[str, ...]

    @field_validator(
        "investigation_id",
        "title",
    )
    @classmethod
    def _non_empty(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("plan identity fields must be non-empty")
        return value

    @field_validator("claim_spec_path", "corpus_path")
    @classmethod
    def _path(cls, value: str) -> str:
        return safe_relative_path(value)

    @field_validator("claim_spec_sha256", "corpus_sha256")
    @classmethod
    def _hash(cls, value: str) -> str:
        if not is_sha256(value):
            raise ValueError("plan input hashes must be lowercase SHA-256")
        return value

    @field_validator("limitations")
    @classmethod
    def _limitations(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if not value or any(not item.strip() for item in value):
            raise ValueError("plan limitations must be non-empty")
        if len(value) != len(set(value)):
            raise ValueError("plan limitations must be unique")
        return value

    @model_validator(mode="after")
    def _closure(self) -> P9Plan:
        expected = self.semantic_id
        if self.plan_id and self.plan_id != expected:
            raise ValueError("plan_id does not match semantic identity")
        object.__setattr__(self, "plan_id", expected)
        source_ids = [item.source_id for item in self.sources]
        if len(source_ids) != len(set(source_ids)):
            raise ValueError("plan source IDs must be unique")
        source_by_id = {item.source_id: item for item in self.sources}
        declaration_ids = [item.declaration_id for item in self.declarations]
        if len(declaration_ids) != len(set(declaration_ids)):
            raise ValueError("plan declaration IDs must be unique")
        for declaration in self.declarations:
            source = source_by_id.get(declaration.source_id)
            audit = source_by_id.get(declaration.audit_source_id)
            if source is None or audit is None:
                raise ValueError(
                    f"declaration {declaration.declaration_id} has an unknown source"
                )
            if source.system is not declaration.system:
                raise ValueError("declaration source system mismatch")
            if audit.system is not declaration.system:
                raise ValueError("declaration audit source system mismatch")
            if source.module != declaration.module:
                raise ValueError("declaration module does not match its source pin")
        if not self.build_lean_modules:
            raise ValueError("plan needs Lean build modules")
        if not self.build_rocq_modules:
            raise ValueError("plan needs Rocq build modules")
        if not self.protected_artifacts:
            raise ValueError("plan needs protected historical artifacts")
        return self

    def semantic_payload(self) -> dict[str, object]:
        return self.model_dump(mode="json", exclude={"plan_id"})

    @property
    def semantic_id(self) -> str:
        return derived_id("p9-plan", self.semantic_payload())

    @property
    def content_hash(self) -> str:
        return content_hash(self)

    def source(self, source_id: str) -> P9SourcePin:
        for item in self.sources:
            if item.source_id == source_id:
                return item
        raise P9Error(f"unknown source {source_id}")


class P9KernelCommand(FrozenModel):
    command_id: str
    system: P9System
    executable: str
    command_display: str
    return_code: int
    status: Literal["succeeded", "failed"]
    stdout_sha256: str
    stderr_sha256: str
    duration_seconds: float

    @field_validator("command_id", "executable", "command_display")
    @classmethod
    def _non_empty(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("kernel command fields must be non-empty")
        return value

    @field_validator("stdout_sha256", "stderr_sha256")
    @classmethod
    def _hash(cls, value: str) -> str:
        if not is_sha256(value):
            raise ValueError("kernel log hashes must be lowercase SHA-256")
        return value

    @field_validator("duration_seconds")
    @classmethod
    def _duration(cls, value: float) -> float:
        if value < 0:
            raise ValueError("kernel duration cannot be negative")
        return value


class P9SourceRecord(FrozenModel):
    source_id: str
    system: P9System
    path: str
    sha256: str
    role: Literal["declaration_source", "audit_driver", "build_config"]
    module: str
    size_bytes: int

    @field_validator("path")
    @classmethod
    def _path(cls, value: str) -> str:
        return safe_relative_path(value)

    @field_validator("sha256")
    @classmethod
    def _hash(cls, value: str) -> str:
        if not is_sha256(value):
            raise ValueError("source record hash must be lowercase SHA-256")
        return value

    @field_validator("size_bytes")
    @classmethod
    def _size(cls, value: int) -> int:
        if isinstance(value, bool) or value < 0:
            raise ValueError("source size must be non-negative")
        return value


class P9SourceManifest(FrozenModel):
    schema_version: Literal["math-p9-source-manifest-v1"] = (
        "math-p9-source-manifest-v1"
    )
    manifest_id: str = ""
    plan_id: str
    files: tuple[P9SourceRecord, ...]
    toolchain: P9ToolPins
    kernel_commands: tuple[P9KernelCommand, ...]
    limitations: tuple[str, ...] = ()

    @field_validator("manifest_id")
    @classmethod
    def _id(cls, value: str) -> str:
        return value

    @model_validator(mode="after")
    def _closure(self) -> P9SourceManifest:
        expected = self.semantic_id
        if self.manifest_id and self.manifest_id != expected:
            raise ValueError("manifest_id does not match semantic identity")
        object.__setattr__(self, "manifest_id", expected)
        ids = [item.source_id for item in self.files]
        if len(ids) != len(set(ids)):
            raise ValueError("source manifest IDs must be unique")
        command_ids = [item.command_id for item in self.kernel_commands]
        if len(command_ids) != len(set(command_ids)):
            raise ValueError("kernel command IDs must be unique")
        return self

    def semantic_payload(self) -> dict[str, object]:
        # Command logs and cache-dependent command counts are environment
        # details. They are covered by the manifest content hash, not by its
        # semantic identity.
        return self.model_dump(
            mode="json",
            exclude={"manifest_id", "kernel_commands"},
        )

    @property
    def semantic_id(self) -> str:
        return derived_id("p9-source-manifest", self.semantic_payload())

    @property
    def content_hash(self) -> str:
        return content_hash(self)


class P9ExtractionRecord(FrozenModel):
    schema_version: Literal["math-p9-extraction-record-v1"] = (
        "math-p9-extraction-record-v1"
    )
    extraction_id: str = ""
    manifest_id: str
    declaration_record_ids: tuple[str, ...]
    lean_audit_stdout_sha256: str
    rocq_audit_stdout_sha256: str
    limitations: tuple[str, ...] = ()

    @field_validator("lean_audit_stdout_sha256", "rocq_audit_stdout_sha256")
    @classmethod
    def _hash(cls, value: str) -> str:
        if not is_sha256(value):
            raise ValueError("audit log hashes must be lowercase SHA-256")
        return value

    @model_validator(mode="after")
    def _closure(self) -> P9ExtractionRecord:
        expected = self.semantic_id
        if self.extraction_id and self.extraction_id != expected:
            raise ValueError("extraction_id does not match semantic identity")
        object.__setattr__(self, "extraction_id", expected)
        if self.declaration_record_ids != tuple(
            sorted(self.declaration_record_ids)
        ):
            raise ValueError("extraction declaration IDs must be sorted")
        if len(self.declaration_record_ids) != len(set(self.declaration_record_ids)):
            raise ValueError("extraction declaration IDs must be unique")
        return self

    def semantic_payload(self) -> dict[str, object]:
        return self.model_dump(mode="json", exclude={"extraction_id"})

    @property
    def semantic_id(self) -> str:
        return derived_id("p9-extraction", self.semantic_payload())

    @property
    def content_hash(self) -> str:
        return content_hash(self)


class P9DeclarationRecord(FrozenModel):
    schema_version: Literal["math-p9-declaration-record-v1"] = (
        "math-p9-declaration-record-v1"
    )
    record_id: str = ""
    declaration_id: str
    system: P9System
    name: str
    short_name: str
    source_id: str
    source_path: str
    source_sha256: str
    module: str
    kernel_signature: str
    kernel_accepted: bool
    kernel_return_code: int
    axioms: tuple[str, ...]
    expected_axioms: tuple[str, ...]
    axiom_status: Literal["verified", "failed"]
    statement_ir: dict[str, object] | None
    parse_status: P9ParseStatus
    parse_error: str | None = None
    tool_version: str
    command_id: str
    limitations: tuple[str, ...] = ()

    @field_validator("declaration_id", "name", "short_name", "module", "tool_version")
    @classmethod
    def _non_empty(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("declaration record identity fields must be non-empty")
        return value

    @field_validator("source_path")
    @classmethod
    def _path(cls, value: str) -> str:
        return safe_relative_path(value)

    @field_validator("source_sha256")
    @classmethod
    def _hash(cls, value: str) -> str:
        if not is_sha256(value):
            raise ValueError("declaration source hash must be lowercase SHA-256")
        return value

    @field_validator("axioms", "expected_axioms")
    @classmethod
    def _axioms(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if value != tuple(sorted(value)) or len(value) != len(set(value)):
            raise ValueError("declaration axioms must be sorted and unique")
        return value

    @model_validator(mode="after")
    def _closure(self) -> P9DeclarationRecord:
        expected = self.semantic_id
        if self.record_id and self.record_id != expected:
            raise ValueError("record_id does not match semantic identity")
        object.__setattr__(self, "record_id", expected)
        if self.axiom_status == "verified" and self.axioms != self.expected_axioms:
            raise ValueError("verified axiom status requires the pinned baseline")
        if self.axiom_status == "failed" and self.axioms == self.expected_axioms:
            raise ValueError("failed axiom status requires a baseline difference")
        if self.kernel_accepted and self.kernel_return_code != 0:
            raise ValueError("accepted kernel standing requires return code zero")
        if self.parse_status is P9ParseStatus.PARSED and self.statement_ir is None:
            raise ValueError("parsed declarations need a statement IR")
        if self.parse_status is P9ParseStatus.UNSUPPORTED and self.statement_ir is not None:
            raise ValueError("unsupported declarations must not carry a statement IR")
        if self.parse_status is P9ParseStatus.UNSUPPORTED and not self.parse_error:
            raise ValueError("unsupported declarations must state the parse error")
        return self

    def semantic_payload(self) -> dict[str, object]:
        return self.model_dump(mode="json", exclude={"record_id"})

    @property
    def semantic_id(self) -> str:
        return derived_id("p9-declaration", self.semantic_payload())

    @property
    def content_hash(self) -> str:
        return content_hash(self)


class P9DefinitionMapRecord(FrozenModel):
    schema_version: Literal["math-p9-definition-map-v1"] = (
        "math-p9-definition-map-v1"
    )
    map_id: str = ""
    claim_id: str
    corpus_id: str
    items: tuple[P9MappingItem, ...]
    overall_status: P9MappingOverallStatus
    limitations: tuple[str, ...]

    @model_validator(mode="after")
    def _closure(self) -> P9DefinitionMapRecord:
        expected = self.semantic_id
        if self.map_id and self.map_id != expected:
            raise ValueError("map_id does not match semantic identity")
        object.__setattr__(self, "map_id", expected)
        statuses = {item.status for item in self.items}
        if P9MappingStatus.MISMATCH in statuses:
            expected_status = P9MappingOverallStatus.MISMATCH
        elif P9MappingStatus.UNRESOLVED in statuses:
            expected_status = P9MappingOverallStatus.INCOMPLETE
        elif P9MappingStatus.MAPPED_NOT_PROVED_EQUIVALENT in statuses:
            expected_status = (
                P9MappingOverallStatus.COMPLETE_WITH_UNPROVED_MODEL_EQUIVALENCE
            )
        else:
            expected_status = P9MappingOverallStatus.COMPLETE
        if self.overall_status is not expected_status:
            raise ValueError("definition map status does not match item precedence")
        if (
            expected_status
            is P9MappingOverallStatus.COMPLETE_WITH_UNPROVED_MODEL_EQUIVALENCE
            and not self.limitations
        ):
            raise ValueError("unproved definition mappings need a limitation record")
        return self

    def semantic_payload(self) -> dict[str, object]:
        return self.model_dump(mode="json", exclude={"map_id"})

    @property
    def semantic_id(self) -> str:
        return derived_id("p9-definition-map", self.semantic_payload())

    @property
    def content_hash(self) -> str:
        return content_hash(self)


class P9SystemAssumptions(FrozenModel):
    system: P9System
    declaration_id: str
    explicit_hypotheses: tuple[str, ...]
    kernel_axioms: tuple[str, ...]
    baseline_axioms: tuple[str, ...]
    unexpected_axioms: tuple[str, ...]
    typeclass_assumptions: tuple[str, ...] = ()
    placeholders: tuple[str, ...] = ()
    external_oracles: tuple[str, ...] = ()
    status: P9AssumptionStatus

    @model_validator(mode="after")
    def _closure(self) -> P9SystemAssumptions:
        if self.unexpected_axioms != tuple(
            sorted(set(self.kernel_axioms) - set(self.baseline_axioms))
        ):
            raise ValueError("unexpected axioms must be the baseline difference")
        if (
            self.status is P9AssumptionStatus.MATCHED
            and (self.unexpected_axioms or self.placeholders or self.external_oracles)
        ):
            raise ValueError(
                "matched assumptions cannot contain unexpected dependencies"
            )
        return self


class P9AssumptionComparison(FrozenModel):
    schema_version: Literal["math-p9-assumption-comparison-v1"] = (
        "math-p9-assumption-comparison-v1"
    )
    comparison_id: str = ""
    case_id: str
    lean: P9SystemAssumptions
    rocq: P9SystemAssumptions
    explicit_hypotheses_match: bool
    baseline_match: bool
    system_difference_notes: tuple[str, ...]
    unresolved_mapping_ids: tuple[str, ...]
    overall_status: P9AssumptionStatus
    limitations: tuple[str, ...] = ()

    @model_validator(mode="after")
    def _closure(self) -> P9AssumptionComparison:
        expected = self.semantic_id
        if self.comparison_id and self.comparison_id != expected:
            raise ValueError("comparison_id does not match semantic identity")
        object.__setattr__(self, "comparison_id", expected)
        expected_status = (
            P9AssumptionStatus.MISMATCH
            if (
                not self.explicit_hypotheses_match
                or not self.baseline_match
                or self.lean.status is P9AssumptionStatus.MISMATCH
                or self.rocq.status is P9AssumptionStatus.MISMATCH
            )
            else P9AssumptionStatus.INCONCLUSIVE
            if (
                self.lean.status is P9AssumptionStatus.INCONCLUSIVE
                or self.rocq.status is P9AssumptionStatus.INCONCLUSIVE
            )
            else P9AssumptionStatus.MATCHED
        )
        if self.overall_status is not expected_status:
            raise ValueError("assumption comparison status does not match its parts")
        return self

    def semantic_payload(self) -> dict[str, object]:
        return self.model_dump(mode="json", exclude={"comparison_id"})

    @property
    def semantic_id(self) -> str:
        return derived_id("p9-assumptions", self.semantic_payload())

    @property
    def content_hash(self) -> str:
        return content_hash(self)


class P9ArmResult(FrozenModel):
    arm: P9Arm
    outcome: P9ArmOutcome
    score: float | None = None
    reasons: tuple[str, ...] = ()
    details: str

    @field_validator("details")
    @classmethod
    def _details(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("arm results must explain their outcome")
        return value

    @model_validator(mode="after")
    def _closure(self) -> P9ArmResult:
        if self.outcome is P9ArmOutcome.MISMATCH_DETECTED and not self.reasons:
            raise ValueError("mismatch detection needs at least one reason code")
        if (
            self.arm is P9Arm.E_FORMAL_EQUIVALENCE
            and self.outcome is P9ArmOutcome.CORRESPONDENCE_AFFIRMED
        ):
            raise ValueError("arm E cannot affirm without a certificate")
        return self


class P9CaseResult(FrozenModel):
    schema_version: Literal["math-p9-case-result-v1"] = "math-p9-case-result-v1"
    result_id: str = ""
    case_id: str
    kind: P9CaseKind
    lean_declaration_id: str
    rocq_declaration_id: str
    lean_kernel_accepted: bool
    rocq_kernel_accepted: bool
    lean_axioms: tuple[str, ...]
    rocq_axioms: tuple[str, ...]
    classification: P9Classification
    evidence_level: P9EvidenceLevel
    reason_codes: tuple[str, ...]
    unresolved_obligations: tuple[str, ...]
    formal_equivalence: Literal["not_established", "established", "not_evaluated"]
    equivalence_certificate_id: str | None = None
    assumption_comparison_id: str
    required_mapping_ids: tuple[str, ...]
    arm_results: tuple[P9ArmResult, ...]
    expected_classification: P9Classification
    expectation_met: bool
    limitations: tuple[str, ...] = ()

    @model_validator(mode="after")
    def _closure(self) -> P9CaseResult:
        expected = self.semantic_id
        if self.result_id and self.result_id != expected:
            raise ValueError("result_id does not match semantic identity")
        object.__setattr__(self, "result_id", expected)
        if self.expectation_met != (
            self.classification is self.expected_classification
        ):
            raise ValueError("expectation_met does not match the classification")
        arms = [item.arm for item in self.arm_results]
        if len(arms) != len(set(arms)):
            raise ValueError("case arm results must be unique")
        if set(arms) != set(P9Arm):
            raise ValueError("case must record all five comparison arms")
        if self.classification is P9Classification.SAME_FORMAL_STATEMENT and (
            self.formal_equivalence != "established"
            or not self.equivalence_certificate_id
        ):
            raise ValueError(
                "same_formal_statement requires a checked equivalence certificate"
            )
        if self.classification is P9Classification.EQUIVALENT_UNDER_MAPPING and (
            self.formal_equivalence != "established"
            or not self.equivalence_certificate_id
        ):
            raise ValueError(
                "equivalent_under_mapping requires a checked mapping certificate"
            )
        if (
            self.classification is P9Classification.STRUCTURALLY_CONSISTENT
            and self.formal_equivalence == "established"
        ):
            raise ValueError(
                "structural consistency must not claim formal equivalence"
            )
        if self.classification is P9Classification.MISMATCH_DETECTED and not self.reason_codes:
            raise ValueError("mismatch_detected requires concrete reason codes")
        if (
            self.classification is P9Classification.INCONCLUSIVE
            and not self.unresolved_obligations
            and not self.reason_codes
        ):
            raise ValueError("inconclusive results need an open obligation")
        return self

    def semantic_payload(self) -> dict[str, object]:
        return self.model_dump(mode="json", exclude={"result_id"})

    @property
    def semantic_id(self) -> str:
        return derived_id("p9-case-result", self.semantic_payload())

    @property
    def content_hash(self) -> str:
        return content_hash(self)


class P9ComparisonRecord(FrozenModel):
    schema_version: Literal["math-p9-comparison-record-v1"] = (
        "math-p9-comparison-record-v1"
    )
    comparison_id: str = ""
    claim_id: str
    corpus_id: str
    case_results: tuple[P9CaseResult, ...]
    semantic_equivalence: Literal["not_established"] = "not_established"
    limitations: tuple[str, ...] = ()

    @model_validator(mode="after")
    def _closure(self) -> P9ComparisonRecord:
        expected = self.semantic_id
        if self.comparison_id and self.comparison_id != expected:
            raise ValueError("comparison_id does not match semantic identity")
        object.__setattr__(self, "comparison_id", expected)
        ids = [item.case_id for item in self.case_results]
        if len(ids) != len(set(ids)):
            raise ValueError("comparison case IDs must be unique")
        if not self.case_results:
            raise ValueError("comparison needs case results")
        return self

    def semantic_payload(self) -> dict[str, object]:
        return self.model_dump(mode="json", exclude={"comparison_id"})

    @property
    def semantic_id(self) -> str:
        return derived_id("p9-comparison", self.semantic_payload())

    @property
    def content_hash(self) -> str:
        return content_hash(self)


class P9ArmMetrics(FrozenModel):
    arm: P9Arm
    true_mismatch_detection: int
    false_acceptance: int
    false_rejection: int
    inconclusive: int
    coverage: int
    total_scored: int
    runtime_ms: int
    reproducible: bool

    @field_validator(
        "true_mismatch_detection",
        "false_acceptance",
        "false_rejection",
        "inconclusive",
        "coverage",
        "total_scored",
        "runtime_ms",
    )
    @classmethod
    def _non_negative(cls, value: int) -> int:
        if isinstance(value, bool) or value < 0:
            raise ValueError("arm metrics must be non-negative integers")
        return value

    @model_validator(mode="after")
    def _closure(self) -> P9ArmMetrics:
        if self.true_mismatch_detection + self.false_acceptance > self.total_scored:
            raise ValueError("negative-case metrics exceed the scored total")
        return self


class P9ArmEvaluation(FrozenModel):
    schema_version: Literal["math-p9-arm-evaluation-v1"] = "math-p9-arm-evaluation-v1"
    evaluation_id: str = ""
    corpus_id: str
    metrics: tuple[P9ArmMetrics, ...]
    false_acceptance_case_ids: tuple[str, ...]
    detected_case_ids: tuple[str, ...]
    reproducible: bool
    limitations: tuple[str, ...] = ()

    @model_validator(mode="after")
    def _closure(self) -> P9ArmEvaluation:
        expected = self.semantic_id
        if self.evaluation_id and self.evaluation_id != expected:
            raise ValueError("evaluation_id does not match semantic identity")
        object.__setattr__(self, "evaluation_id", expected)
        arms = [item.arm for item in self.metrics]
        if set(arms) != set(P9Arm) or len(arms) != len(set(arms)):
            raise ValueError("arm evaluation must record each arm exactly once")
        return self

    def semantic_payload(self) -> dict[str, object]:
        return self.model_dump(
            mode="json",
            exclude={
                "evaluation_id",
                "metrics",
            },
        ) | {
            "metrics": [
                item.model_dump(mode="json", exclude={"runtime_ms"})
                for item in self.metrics
            ]
        }

    @property
    def semantic_id(self) -> str:
        return derived_id("p9-arm-evaluation", self.semantic_payload())

    @property
    def content_hash(self) -> str:
        return content_hash(self)


class P9NegativeControlRecord(FrozenModel):
    schema_version: Literal["math-p9-negative-controls-v1"] = (
        "math-p9-negative-controls-v1"
    )
    record_id: str = ""
    corpus_id: str
    negative_case_ids: tuple[str, ...]
    kernel_accepted_pair_ids: tuple[str, ...]
    detected_case_ids: tuple[str, ...]
    undetected_case_ids: tuple[str, ...]
    status: Literal["detected", "not_detected"]
    limitations: tuple[str, ...]

    @model_validator(mode="after")
    def _closure(self) -> P9NegativeControlRecord:
        expected = self.semantic_id
        if self.record_id and self.record_id != expected:
            raise ValueError("record_id does not match semantic identity")
        object.__setattr__(self, "record_id", expected)
        if set(self.detected_case_ids) | set(self.undetected_case_ids) != set(
            self.negative_case_ids
        ):
            raise ValueError("negative-control coverage does not match the corpus")
        if set(self.detected_case_ids) & set(self.undetected_case_ids):
            raise ValueError("negative-control partitions must be disjoint")
        expected_status = "detected" if not self.undetected_case_ids else "not_detected"
        if self.status != expected_status:
            raise ValueError("negative-control status does not match detection")
        if self.status == "detected":
            required = set(self.negative_case_ids) & set(self.kernel_accepted_pair_ids)
            if set(self.detected_case_ids) != required:
                raise ValueError(
                    "every kernel-accepted negative control must be detected"
                )
        return self

    def semantic_payload(self) -> dict[str, object]:
        return self.model_dump(mode="json", exclude={"record_id"})

    @property
    def semantic_id(self) -> str:
        return derived_id("p9-negative-controls", self.semantic_payload())

    @property
    def content_hash(self) -> str:
        return content_hash(self)


class P9ValidationVector(FrozenModel):
    schema_version: Literal["math-p9-validation-vector-v1"] = (
        "math-p9-validation-vector-v1"
    )
    vector_id: str = ""
    claim_id: str
    claim_spec_id: str
    corpus_id: str
    lean_statement_identity: str
    rocq_statement_identity: str
    lean_kernel_acceptance: P9KernelStanding
    rocq_kernel_acceptance: P9KernelStanding
    lean_assumption_inventory: tuple[str, ...]
    rocq_assumption_inventory: tuple[str, ...]
    definition_mapping_status: P9MappingOverallStatus
    statement_structure_status: Literal["matched", "mismatch", "inconclusive"]
    formal_equivalence_status: Literal["not_established", "established", "not_evaluated"]
    negative_control_detection: Literal["detected", "not_detected", "not_evaluated"]
    source_provenance: Literal["verified", "partial", "not_evaluated"]
    cross_kernel_correspondence: P9CrossKernelStanding
    historical_correspondence: Literal["not_evaluated", "qualified", "established"]
    engineering_qualification: Literal["passed", "failed"]
    kernel_qualification: Literal["passed", "failed", "not_evaluated"]
    statement_qualification: Literal["passed", "partial", "failed", "not_evaluated"]
    correspondence_qualification: Literal[
        "structurally_consistent_not_formally_equivalent",
        "equivalent_under_mapping",
        "formally_equivalent",
        "not_evaluated",
    ]
    scientific_interpretation: str
    prohibited_conclusions: tuple[str, ...]
    limitations: tuple[str, ...]

    @model_validator(mode="after")
    def _closure(self) -> P9ValidationVector:
        expected = self.semantic_id
        if self.vector_id and self.vector_id != expected:
            raise ValueError("vector_id does not match semantic identity")
        object.__setattr__(self, "vector_id", expected)
        if self.formal_equivalence_status == "established":
            raise ValueError(
                "P9 did not establish formal cross-kernel equivalence; a certificate "
                "artifact is required before this field can be established"
            )
        if self.cross_kernel_correspondence is P9CrossKernelStanding.FORMALLY_EQUIVALENT:
            raise ValueError("formal cross-kernel equivalence is not established")
        if self.historical_correspondence != "not_evaluated":
            raise ValueError("P9 does not qualify historical correspondence")
        if self.correspondence_qualification == "formally_equivalent":
            raise ValueError("formal equivalence requires a certificate")
        if self.negative_control_detection == "detected" and not self.limitations:
            raise ValueError("a detected negative control still needs limitations")
        return self

    def semantic_payload(self) -> dict[str, object]:
        return self.model_dump(mode="json", exclude={"vector_id"})

    @property
    def semantic_id(self) -> str:
        return derived_id("p9-validation-vector", self.semantic_payload())

    @property
    def content_hash(self) -> str:
        return content_hash(self)


class P9CellCounts(FrozenModel):
    total: int
    markdown: int
    code: int


class P9CellRef(FrozenModel):
    cell_id: str
    cell_type: Literal["markdown", "code"]
    role: str


class P9QualificationIndex(FrozenModel):
    schema_version: Literal["math-p9-qualification-index-v1"] = (
        "math-p9-qualification-index-v1"
    )
    index_id: str = ""
    classification: Literal["cross-kernel-proof-correspondence-qualification"] = (
        "cross-kernel-proof-correspondence-qualification"
    )
    plan_id: str
    plan_content_hash: str
    claim_spec_id: str
    claim_spec_content_hash: str
    corpus_id: str
    corpus_content_hash: str
    source_manifest_id: str
    source_manifest_content_hash: str
    extraction_id: str
    extraction_content_hash: str
    declaration_record_ids: tuple[str, ...]
    definition_map_id: str
    definition_map_content_hash: str
    assumption_comparison_ids: tuple[str, ...]
    comparison_id: str
    comparison_content_hash: str
    arm_evaluation_id: str
    arm_evaluation_content_hash: str
    negative_control_id: str
    negative_control_content_hash: str
    vector_id: str
    vector_content_hash: str
    notebook_data_sha256: str
    source_notebook_sha256: str
    executed_notebook_sha256: str
    canonical_executed_sha256: str
    execution_record_id: str
    execution_record_content_hash: str
    cell_counts: P9CellCounts
    cells: tuple[P9CellRef, ...]
    kernel_execution_counts: dict[str, int]
    protected_artifact_hashes: dict[str, str]
    limitations: tuple[str, ...]

    @field_validator(
        "source_manifest_content_hash",
        "extraction_content_hash",
        "definition_map_content_hash",
        "comparison_content_hash",
        "arm_evaluation_content_hash",
        "negative_control_content_hash",
        "vector_content_hash",
        "notebook_data_sha256",
        "source_notebook_sha256",
        "executed_notebook_sha256",
        "canonical_executed_sha256",
        "execution_record_content_hash",
    )
    @classmethod
    def _hash(cls, value: str) -> str:
        if not is_sha256(value):
            raise ValueError("index hashes must be lowercase SHA-256")
        return value

    @field_validator("protected_artifact_hashes")
    @classmethod
    def _protected(cls, value: dict[str, str]) -> dict[str, str]:
        for item in value.values():
            if not is_sha256(item):
                raise ValueError("protected artifact hashes must be SHA-256")
        return value

    @field_validator("kernel_execution_counts")
    @classmethod
    def _counts(cls, value: dict[str, int]) -> dict[str, int]:
        for item in value.values():
            if isinstance(item, bool) or item < 0:
                raise ValueError("kernel execution counts must be non-negative")
        return value

    @model_validator(mode="after")
    def _closure(self) -> P9QualificationIndex:
        expected = self.semantic_id
        if self.index_id and self.index_id != expected:
            raise ValueError("index_id does not match semantic identity")
        object.__setattr__(self, "index_id", expected)
        return self

    def semantic_payload(self) -> dict[str, object]:
        # Full content hashes for the source manifest, arm runtime, and
        # execution environment are retained for tamper evidence but excluded
        # from the semantic index identity because they contain machine-local
        # durations, paths, or environment details.
        return self.model_dump(
            mode="json",
            exclude={
                "index_id",
                "kernel_execution_counts",
                "source_manifest_content_hash",
                "arm_evaluation_content_hash",
                "execution_record_content_hash",
            },
        )

    @property
    def semantic_id(self) -> str:
        return derived_id("p9-qualification-index", self.semantic_payload())

    @property
    def content_hash(self) -> str:
        return content_hash(self)


class P9BundleOwner(FrozenModel):
    schema_version: Literal["math-p9-bundle-owner-v1"] = "math-p9-bundle-owner-v1"
    owned_files: tuple[str, ...]
    classification: Literal["P9 cross-kernel correspondence bundle"] = (
        "P9 cross-kernel correspondence bundle"
    )

    @field_validator("owned_files")
    @classmethod
    def _files(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if not value or any(not item.strip() for item in value):
            raise ValueError("owner manifest needs files")
        if value != tuple(sorted(value)):
            raise ValueError("owner files must be sorted")
        if len(value) != len(set(value)):
            raise ValueError("owner files must be unique")
        for item in value:
            safe_relative_path(item)
        if "p9-bundle-owner.json" in value:
            raise ValueError("owner manifest must be self-excluding")
        return value


def load_model(path, model, label: str):
    try:
        return model.model_validate_json(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise P9Error(f"cannot load {label} {path}: {exc}") from exc


__all__ = [
    "P9Arm",
    "P9ArmEvaluation",
    "P9ArmMetrics",
    "P9ArmOutcome",
    "P9ArmResult",
    "P9AssumptionComparison",
    "P9AssumptionStatus",
    "P9BinderSpec",
    "P9BundleOwner",
    "P9CaseKind",
    "P9CaseResult",
    "P9CaseSpec",
    "P9CellCounts",
    "P9CellRef",
    "P9ClaimSpec",
    "P9Classification",
    "P9ComparisonRecord",
    "P9Corpus",
    "P9CrossKernelStanding",
    "P9DeclarationRecord",
    "P9DeclarationSpec",
    "P9DefinitionMapRecord",
    "P9Error",
    "P9EvidenceLevel",
    "P9ExtractionRecord",
    "P9HypothesisSpec",
    "P9KernelCommand",
    "P9KernelStanding",
    "P9MappingItem",
    "P9MappingOverallStatus",
    "P9MappingStatus",
    "P9NegativeControlRecord",
    "P9NotebookSpec",
    "P9ParseStatus",
    "P9Plan",
    "P9ProtectedArtifact",
    "P9QualificationIndex",
    "P9ScoringRules",
    "P9SourceManifest",
    "P9SourcePin",
    "P9SourceRecord",
    "P9System",
    "P9SystemAssumptions",
    "P9ToolPins",
    "P9ValidationVector",
    "load_model",
]
