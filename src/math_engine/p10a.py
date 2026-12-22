"""Strict contracts for MATH-VAL01-P10-A checked translation certificates.

P10-A compares an abstract shared commutative-ring schema, not the concrete Lean
and Rocq real-number models. The contracts keep the specification, generated
interpretation, kernel acceptance, local equivalence, mapping laws, relation
mapping, and certificate classification separate.
"""

from __future__ import annotations

from enum import StrEnum
from typing import Literal

from pydantic import Field, field_validator, model_validator

from math_engine.canonical import content_hash, derived_id, is_sha256, safe_relative_path
from math_engine.models import FrozenModel


class P10AError(ValueError):
    """Raised when a P10-A plan, record, or bundle cannot be qualified safely."""


P10A_RELATION_LAWS = (
    "eq_refl",
    "eq_sym",
    "eq_trans",
    "eq_congruent_add",
    "eq_congruent_mul",
    "eq_congruent_sub",
    "eq_congruent_neg",
)
P10A_RING_LAWS = (
    "add_assoc",
    "add_comm",
    "add_zero",
    "add_neg",
    "mul_assoc",
    "mul_comm",
    "mul_one",
    "mul_zero",
    "distrib",
    "sub_def",
)


class P10AClassification(StrEnum):
    SPECIFICATION_AVAILABLE = "specification_available"
    INTERPRETATION_GENERATED = "interpretation_generated"
    INTERPRETATION_STRUCTURALLY_VALIDATED = "interpretation_structurally_validated"
    KERNEL_CHECKED_INTERPRETATION = "kernel_checked_interpretation"
    MAPPING_LAWS_CHECKED = "mapping_laws_checked"
    CHECKED_TRANSLATION_CERTIFICATE = "checked_translation_certificate"
    EQUIVALENT_UNDER_MAPPING = "equivalent_under_mapping"
    ONE_WAY_IMPLICATION = "one_way_implication"
    STRUCTURALLY_CONSISTENT = "structurally_consistent"
    CERTIFICATE_REJECTED = "certificate_rejected"
    INCONCLUSIVE = "inconclusive"
    NOT_EVALUATED = "not_evaluated"


class P10AStatus(StrEnum):
    PASSED = "passed"
    FAILED = "failed"
    INCONCLUSIVE = "inconclusive"
    NOT_EVALUATED = "not_evaluated"


class P10AKernelStanding(StrEnum):
    ACCEPTED = "accepted"
    REJECTED = "rejected"
    NOT_RUN = "not_run"


class P10ALayer(StrEnum):
    SOURCE_PROVENANCE = "source_provenance"
    STRUCTURAL_IR = "structural_ir"
    MAPPING_LAW = "mapping_law"
    ASSUMPTION_AUDIT = "assumption_audit"
    KERNEL_REJECTION = "kernel_rejection"
    INTENDED_CLAIM_BINDING = "intended_claim_binding"
    CERTIFICATE_RECONSTRUCTION = "certificate_reconstruction"


class P10ATerm(FrozenModel):
    kind: Literal["var", "num", "op", "rel"]
    name: str | None = None
    value: int | None = None
    op: str | None = None
    args: tuple[P10ATerm, ...] = ()
    left: P10ATerm | None = None
    right: P10ATerm | None = None

    @model_validator(mode="after")
    def _shape(self) -> P10ATerm:
        if self.kind == "var":
            if not self.name or self.value is not None or self.op or self.args:
                raise ValueError("var terms need exactly a name")
        elif self.kind == "num":
            if self.value is None or self.value < 0 or self.name or self.op or self.args:
                raise ValueError("num terms need a non-negative value")
        elif self.kind == "op":
            if not self.name or self.value is not None or self.op or self.left or self.right:
                raise ValueError("op terms need a name and arguments")
        else:
            if self.op != "eq" or self.left is None or self.right is None:
                raise ValueError("rel terms are eq(left, right)")
            if self.name or self.value is not None or self.args:
                raise ValueError("rel terms must not carry name, value, or args")
        return self

    def variables(self) -> frozenset[str]:
        if self.kind == "var":
            return frozenset({str(self.name)})
        if self.kind == "num":
            return frozenset()
        if self.kind == "op":
            return frozenset().union(*(item.variables() for item in self.args))
        assert self.left is not None and self.right is not None
        return self.left.variables() | self.right.variables()

    def operations(self) -> tuple[tuple[str, int], ...]:
        if self.kind != "op":
            if self.kind == "rel":
                assert self.left is not None and self.right is not None
                return self.left.operations() + self.right.operations()
            return ()
        return (
            (str(self.name), len(self.args)),
            *(item for arg in self.args for item in arg.operations()),
        )

    def display(self) -> str:
        if self.kind == "var":
            return str(self.name)
        if self.kind == "num":
            return str(self.value)
        if self.kind == "op":
            return f"({self.name} {' '.join(item.display() for item in self.args)})"
        assert self.left is not None and self.right is not None
        return f"(eq {self.left.display()} {self.right.display()})"

    def render_lean(self, ops: str = "ops") -> str:
        if self.kind == "var":
            return str(self.name)
        if self.kind == "num":
            return str(self.value)
        if self.kind == "op":
            if not self.args:
                return f"{ops}.{self.name}"
            return f"{ops}.{self.name} " + " ".join(
                f"({item.render_lean(ops)})" for item in self.args
            )
        assert self.left is not None and self.right is not None
        return f"{ops}.eq ({self.left.render_lean(ops)}) ({self.right.render_lean(ops)})"

    def render_rocq(self, ops: str = "ops") -> str:
        if self.kind == "var":
            return str(self.name)
        if self.kind == "num":
            return str(self.value)
        if self.kind == "op":
            if not self.args:
                return f"p10a_{self.name} {ops}"
            return f"p10a_{self.name} {ops} " + " ".join(
                f"({item.render_rocq(ops)})" for item in self.args
            )
        assert self.left is not None and self.right is not None
        return (
            f"p10a_ring_eq {ops} ({self.left.render_rocq(ops)}) "
            f"({self.right.render_rocq(ops)})"
        )


class P10AOperation(FrozenModel):
    name: str
    arity: int = Field(ge=0, le=2)

    @field_validator("name")
    @classmethod
    def _name(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("operation names must be non-empty")
        return value


class P10ABinder(FrozenModel):
    name: str
    sort: str
    role: str

    @field_validator("name", "sort", "role")
    @classmethod
    def _non_empty(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("binder fields must be non-empty")
        return value


class P10ARelation(FrozenModel):
    slot: Literal["eq"]
    kind: Literal["abstract_equality"]
    lean_interpretation: str
    rocq_interpretation: str
    mapping_status: Literal["mapped_not_identified"]
    required_laws: tuple[str, ...]
    note: str

    @field_validator("lean_interpretation", "rocq_interpretation", "note")
    @classmethod
    def _non_empty(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("relation mapping fields must be non-empty")
        return value

    @field_validator("required_laws")
    @classmethod
    def _laws(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if value != P10A_RELATION_LAWS:
            raise ValueError(
                "relation laws must be the frozen equivalence/congruence set"
            )
        return value


class P10ATheory(FrozenModel):
    name: Literal["commutative_ring"]
    laws: tuple[str, ...]

    @field_validator("laws")
    @classmethod
    def _laws(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if value != P10A_RING_LAWS:
            raise ValueError(
                "commutative-ring laws must be exactly the frozen ten-law contract "
                "in canonical order"
            )
        return value


class P10ASharedSpec(FrozenModel):
    schema_version: Literal["math-p10a-shared-spec-v1"] = "math-p10a-shared-spec-v1"
    spec_id: str = ""
    claim_id: str
    claim_version: str
    protocol_version: str
    title: str
    human_statement: str
    carrier: dict[str, str]
    binders: tuple[P10ABinder, ...]
    operations: tuple[P10AOperation, ...]
    relation: P10ARelation
    theory: P10ATheory
    premise: P10ATerm
    conclusion: P10ATerm
    quantifier_structure: Literal["universal"]
    normalization_rules: tuple[str, ...]
    expected_theorem_strength: str
    excluded_interpretations: tuple[str, ...]
    source_references: tuple[str, ...]
    provenance: tuple[str, ...]
    limitations: tuple[str, ...]

    @field_validator(
        "claim_id",
        "claim_version",
        "protocol_version",
        "title",
        "human_statement",
        "expected_theorem_strength",
    )
    @classmethod
    def _non_empty(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("shared-spec identity fields must be non-empty")
        return value

    @field_validator(
        "normalization_rules",
        "excluded_interpretations",
        "source_references",
        "provenance",
        "limitations",
    )
    @classmethod
    def _text_lists(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if not value or any(not item.strip() for item in value):
            raise ValueError("shared-spec text lists must be non-empty")
        if len(value) != len(set(value)):
            raise ValueError("shared-spec text lists must be unique")
        return value

    @model_validator(mode="after")
    def _closure(self) -> P10ASharedSpec:
        expected = self.semantic_id
        if self.spec_id and self.spec_id != expected:
            raise ValueError("spec_id does not match semantic identity")
        object.__setattr__(self, "spec_id", expected)
        if [item.name for item in self.binders] != ["t", "x", "v", "gamma"]:
            raise ValueError("shared schema binders must be t, x, v, gamma in order")
        if [item.role for item in self.binders] != [
            "time_coordinate",
            "space_coordinate",
            "velocity_parameter",
            "gamma_parameter",
        ]:
            raise ValueError("shared schema binder roles changed")
        if len({item.name for item in self.operations}) != len(self.operations):
            raise ValueError("operation names must be unique")
        op_arities = {item.name: item.arity for item in self.operations}
        if set(op_arities) != {"zero", "one", "add", "mul", "sub", "neg"}:
            raise ValueError("operation signature is incomplete")
        variables = self.premise.variables() | self.conclusion.variables()
        if variables != {item.name for item in self.binders}:
            raise ValueError(f"term variables do not match binders: {sorted(variables)}")
        for term in (self.premise, self.conclusion):
            for name, arity in term.operations():
                if op_arities.get(name) != arity:
                    raise ValueError(f"unsupported operation or arity: {name}/{arity}")
        if self.premise.kind != "rel" or self.conclusion.kind != "rel":
            raise ValueError("premise and conclusion must be relations")
        return self

    def semantic_payload(self) -> dict[str, object]:
        return self.model_dump(mode="json", exclude={"spec_id"})

    @property
    def semantic_id(self) -> str:
        return derived_id("p10a-shared-spec", self.semantic_payload())

    @property
    def content_hash(self) -> str:
        return content_hash(self)

    def display(self) -> str:
        return f"(forall ({' '.join(item.name for item in self.binders)}) " \
               f"(=> {self.premise.display()} {self.conclusion.display()}))"

    def lean_canonical_source(self) -> str:
        operations = "\n".join(
            f"  {item.name} : "
            f"{'F' if item.arity == 0 else 'F → F' if item.arity == 1 else 'F → F → F'}"
            for item in self.operations
        ) + "\n  eq : F → F → Prop"
        return f'''import Mathlib

/-!
# P10-A generated canonical shared-ring module

Generated deterministically from the frozen P10-A shared specification.
Do not edit by hand; run `scripts/generate_math_val01_p10a_fixtures.py --write`.

- spec: `{self.spec_id}`
- content hash: `{self.content_hash}`
- relation laws: `{", ".join(self.relation.required_laws)}`
- display: `{self.display()}`
-/

namespace P10A

/-- Shared explicit operation and relation signature. -/
structure Ops (F : Type*) where
{operations}

/-- Interpret the explicit signature by native commutative-ring operations. -/
def opsOfCommRing (F : Type*) [CommRing F] : Ops F where
  zero := 0
  one := 1
  add := (· + ·)
  mul := (· * ·)
  sub := (· - ·)
  neg := Neg.neg
  eq := (· = ·)

/-- The frozen canonical proposition. -/
def canonicalProp {{F : Type*}} (ops : Ops F) (t x v gamma : F) : Prop :=
  {self.premise.render_lean()} ->
  {self.conclusion.render_lean()}

end P10A
'''

    def rocq_canonical_source(self) -> str:
        fields = "\n".join(
            f"  p10a_{item.name} : "
            f"{'A' if item.arity == 0 else 'A -> A' if item.arity == 1 else 'A -> A -> A'};"
            for item in self.operations
        ) + "\n  p10a_ring_eq : A -> A -> Prop;"
        arguments = "\n".join(
            f"Arguments p10a_{item.name} {{A}} "
            + " ".join("_" for _ in range(item.arity + 1))
            + "."
            for item in self.operations
        ) + "\nArguments p10a_ring_eq {A} _ _ _."
        return f'''From Stdlib Require Import Cring.

(** P10-A generated canonical shared-ring module.

    Generated deterministically from the frozen P10-A shared specification.
    Do not edit by hand; run `scripts/generate_math_val01_p10a_fixtures.py --write`.

    - spec: `{self.spec_id}`
    - content hash: `{self.content_hash}`
    - relation laws: `{", ".join(self.relation.required_laws)}`
    - display: `{self.display()}` *)

Record p10a_ops (A : Type) := {{
{fields}
}}.

{arguments}

Section P10ACanonicalSection.
Context {{A : Type}} `{{Rr : Ring A}}.

Definition p10a_ops_of_ring : p10a_ops A :=
  {{| p10a_zero := 0;
     p10a_one := 1;
     p10a_add := add;
     p10a_mul := mul;
     p10a_sub := sub;
     p10a_neg := opp;
     p10a_ring_eq := ring_eq |}}.

Definition p10a_canonical_prop (ops : p10a_ops A) (t x v gamma : A) : Prop :=
  {self.premise.render_rocq()} ->
  {self.conclusion.render_rocq()}.

End P10ACanonicalSection.
'''


class P10AInterpretation(FrozenModel):
    system: Literal["lean4", "rocq"]
    spec_id: str
    spec_content_hash: str
    carrier: str
    relation_interpretation: str
    theory: str
    declaration_names: dict[str, str]
    source_paths: tuple[str, ...]
    source_hashes: tuple[str, ...]
    kernel_accepted: bool
    kernel_return_code: int
    kernel_signature: str
    canonical_holds_signature: str
    canonical_iff_signature: str
    law_witness_signatures: dict[str, str]
    relation_witness_signatures: dict[str, str]
    declaration_type_asts: dict[str, str]
    declaration_type_ids: dict[str, str]
    expected_type_ids: dict[str, str]
    declaration_axioms: dict[str, tuple[str, ...]]
    expected_declaration_axioms: dict[str, tuple[str, ...]]
    normalization_checked: bool
    axioms: tuple[str, ...]
    expected_axioms: tuple[str, ...]
    status: P10AStatus
    unresolved_differences: tuple[str, ...] = ()

    @field_validator("spec_id", "spec_content_hash", "carrier", "relation_interpretation", "theory")
    @classmethod
    def _non_empty(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("interpretation fields must be non-empty")
        return value

    @field_validator("spec_content_hash")
    @classmethod
    def _hash(cls, value: str) -> str:
        if not is_sha256(value):
            raise ValueError("spec_content_hash must be lowercase SHA-256")
        return value

    @field_validator("source_paths")
    @classmethod
    def _paths(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        for item in value:
            safe_relative_path(item)
        return value

    @field_validator("source_hashes")
    @classmethod
    def _hashes(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        for item in value:
            if not is_sha256(item):
                raise ValueError("source_hashes must be lowercase SHA-256")
        return value

    @field_validator("axioms", "expected_axioms")
    @classmethod
    def _axioms(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if value != tuple(sorted(value)) or len(value) != len(set(value)):
            raise ValueError("axioms must be sorted and unique")
        return value

    @model_validator(mode="after")
    def _closure(self) -> P10AInterpretation:
        if self.kernel_accepted and self.kernel_return_code != 0:
            raise ValueError("kernel acceptance requires return code zero")
        if self.status is P10AStatus.PASSED and not self.kernel_accepted:
            raise ValueError("a passed interpretation must be kernel accepted")
        if self.status is P10AStatus.PASSED and self.axioms != self.expected_axioms:
            raise ValueError("a passed interpretation must match its axiom baseline")
        if self.status is P10AStatus.PASSED:
            if set(self.law_witness_signatures) != set(P10A_RING_LAWS):
                raise ValueError("a passed interpretation must check every ring law")
            if set(self.relation_witness_signatures) != set(P10A_RELATION_LAWS):
                raise ValueError(
                    "a passed interpretation must check every relation law"
                )
            if set(self.declaration_type_ids) != set(self.expected_type_ids):
                raise ValueError("a passed interpretation must pin every declaration type")
            if any(
                self.declaration_type_ids[key] != self.expected_type_ids[key]
                for key in self.expected_type_ids
            ):
                raise ValueError("a passed interpretation has a non-frozen declaration type")
            if set(self.declaration_axioms) != set(self.expected_declaration_axioms):
                raise ValueError("a passed interpretation must inventory every declaration")
            if any(
                self.declaration_axioms[key] != self.expected_declaration_axioms[key]
                for key in self.expected_declaration_axioms
            ):
                raise ValueError("a passed interpretation has an unapproved dependency")
            if not self.normalization_checked:
                raise ValueError("a passed interpretation must check normalization")
        return self

    def semantic_payload(self) -> dict[str, object]:
        return self.model_dump(mode="json")

    @property
    def interpretation_id(self) -> str:
        return derived_id("p10a-interpretation", self.semantic_payload())


class P10AObligation(FrozenModel):
    obligation_id: str
    description: str
    status: P10AStatus
    evidence: str
    layer: P10ALayer
    limitations: tuple[str, ...] = ()


class P10AMappingRecord(FrozenModel):
    mapping_id: str = ""
    spec_id: str
    operation_mapping: tuple[tuple[str, str], ...]
    relation_mapping: tuple[str, str]
    relation_status: Literal["mapped_not_identified"]
    relation_laws: tuple[str, ...]
    commutativity: Literal["required_and_checked"]
    normalization: Literal["explicit_repeated_multiplication"]
    status: P10AStatus
    limitations: tuple[str, ...]

    @field_validator("relation_laws")
    @classmethod
    def _relation_laws(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if value != P10A_RELATION_LAWS:
            raise ValueError("mapping must record every relation law")
        return value

    @model_validator(mode="after")
    def _closure(self) -> P10AMappingRecord:
        expected = self.semantic_id
        if self.mapping_id and self.mapping_id != expected:
            raise ValueError("mapping_id does not match semantic identity")
        object.__setattr__(self, "mapping_id", expected)
        return self

    def semantic_payload(self) -> dict[str, object]:
        return self.model_dump(mode="json", exclude={"mapping_id"})

    @property
    def semantic_id(self) -> str:
        return derived_id("p10a-mapping", self.semantic_payload())

    @property
    def content_hash(self) -> str:
        return content_hash(self)


class P10ACertificate(FrozenModel):
    certificate_id: str = ""
    spec_id: str
    spec_content_hash: str
    lean: P10AInterpretation
    rocq: P10AInterpretation
    mapping: P10AMappingRecord
    obligations: tuple[P10AObligation, ...]
    classification: P10AClassification
    checked_translation_certificate: bool
    relation_mapping_status: Literal["mapped_not_identified"]
    concrete_real_model_equivalence: Literal["not_established"]
    same_formal_statement: Literal[False] = False
    formally_equivalent: Literal[False] = False
    unresolved_obligations: tuple[str, ...]
    limitations: tuple[str, ...]

    @model_validator(mode="after")
    def _closure(self) -> P10ACertificate:
        expected = self.semantic_id
        if self.certificate_id and self.certificate_id != expected:
            raise ValueError("certificate_id does not match semantic identity")
        object.__setattr__(self, "certificate_id", expected)
        statuses = {item.obligation_id: item.status for item in self.obligations}
        required = {
            "spec_available",
            "interpretation_generated",
            "interpretation_structurally_validated",
            "kernel_checked_interpretation",
            "local_equivalence_checked",
            "normalization_checked",
            "operation_mapping_checked",
            "mapping_laws_checked",
            "relation_mapping_recorded",
            "relation_laws_checked",
            "intended_claim_bound",
            "negative_controls_detected",
        }
        if set(statuses) != required:
            raise ValueError("certificate obligations are incomplete")
        passed = all(item is P10AStatus.PASSED for item in statuses.values())
        if self.checked_translation_certificate != passed:
            raise ValueError("certificate flag does not match obligation statuses")
        if self.classification is P10AClassification.EQUIVALENT_UNDER_MAPPING and not passed:
            raise ValueError("equivalent_under_mapping requires every obligation")
        if (
            self.classification is P10AClassification.EQUIVALENT_UNDER_MAPPING
            and self.relation_mapping_status != "mapped_not_identified"
        ):
            raise ValueError("relation mapping must remain mapped_not_identified")
        if self.classification is not P10AClassification.EQUIVALENT_UNDER_MAPPING and passed:
            raise ValueError("a fully checked certificate must be equivalent_under_mapping")
        return self

    def semantic_payload(self) -> dict[str, object]:
        return self.model_dump(mode="json", exclude={"certificate_id"})

    @property
    def semantic_id(self) -> str:
        return derived_id("p10a-certificate", self.semantic_payload())

    @property
    def content_hash(self) -> str:
        return content_hash(self)


class P10AControl(FrozenModel):
    control_id: str
    mutation_class: str
    expected_layer: P10ALayer
    detected: bool
    observed_layer: P10ALayer
    lean_standing: P10AKernelStanding
    rocq_standing: P10AKernelStanding
    lean_detected: bool | None = None
    rocq_detected: bool | None = None
    data_detected: bool | None = None
    detail: str
    limitations: tuple[str, ...] = ()

    @model_validator(mode="after")
    def _closure(self) -> P10AControl:
        if self.lean_standing is P10AKernelStanding.NOT_RUN:
            if self.lean_detected is not None:
                raise ValueError("not-run Lean control cannot carry a detection")
        elif self.lean_detected is None:
            raise ValueError("executed Lean control needs a detection")
        if self.rocq_standing is P10AKernelStanding.NOT_RUN:
            if self.rocq_detected is not None:
                raise ValueError("not-run Rocq control cannot carry a detection")
        elif self.rocq_detected is None:
            raise ValueError("executed Rocq control needs a detection")
        present = [
            value
            for value in (self.lean_detected, self.rocq_detected)
            if value is not None
        ]
        if self.data_detected is not None:
            expected = self.data_detected
        else:
            expected = bool(present) and all(present)
        if self.detected != expected:
            raise ValueError("aggregate detection does not match per-system evidence")
        return self


class P10ACorpus(FrozenModel):
    schema_version: Literal["math-p10a-corpus-v1"] = "math-p10a-corpus-v1"
    corpus_id: str = ""
    spec_id: str
    protocol_version: str
    positive_case: P10APositiveCase
    controls: tuple[P10AControlSpec, ...]
    mapping_rules: tuple[str, ...]
    limitations: tuple[str, ...]

    @model_validator(mode="after")
    def _closure(self) -> P10ACorpus:
        expected = self.semantic_id
        if self.corpus_id and self.corpus_id != expected:
            raise ValueError("corpus_id does not match semantic identity")
        object.__setattr__(self, "corpus_id", expected)
        if len({item.control_id for item in self.controls}) != len(self.controls):
            raise ValueError("control IDs must be unique")
        return self

    def semantic_payload(self) -> dict[str, object]:
        return self.model_dump(mode="json", exclude={"corpus_id"})

    @property
    def semantic_id(self) -> str:
        return derived_id("p10a-corpus", self.semantic_payload())

    @property
    def content_hash(self) -> str:
        return content_hash(self)


class P10AValidationVector(FrozenModel):
    schema_version: Literal["math-p10a-validation-vector-v1"] = (
        "math-p10a-validation-vector-v1"
    )
    vector_id: str = ""
    spec_id: str
    lean_interpretation_id: str
    rocq_interpretation_id: str
    lean_kernel_standing: P10AStatus
    rocq_kernel_standing: P10AStatus
    lean_assumption_inventory: tuple[str, ...]
    rocq_assumption_inventory: tuple[str, ...]
    equality_relation_mapping: Literal["mapped_not_identified"]
    relation_law_standing: P10AStatus
    operation_mapping_standing: P10AStatus
    ring_law_standing: P10AStatus
    normalization_standing: P10AStatus
    intended_claim_binding: P10AStatus
    negative_control_standing: P10AStatus
    checked_certificate_standing: P10AStatus
    cross_kernel_classification: P10AClassification
    concrete_real_model_equivalence: Literal["not_established"]
    engineering_qualification: P10AStatus
    local_reproduction_standing: P10AStatus
    hosted_qualification_standing: Literal["not_run_billing_pause"]
    prohibited_conclusions: tuple[str, ...]
    unresolved_obligations: tuple[str, ...]
    limitations: tuple[str, ...]

    @model_validator(mode="after")
    def _closure(self) -> P10AValidationVector:
        expected = self.semantic_id
        if self.vector_id and self.vector_id != expected:
            raise ValueError("vector_id does not match semantic identity")
        object.__setattr__(self, "vector_id", expected)
        if self.hosted_qualification_standing != "not_run_billing_pause":
            raise ValueError("hosted qualification must remain not_run_billing_pause")
        if self.concrete_real_model_equivalence != "not_established":
            raise ValueError("P10-A does not establish concrete real-model equivalence")
        if (
            self.cross_kernel_classification
            is P10AClassification.EQUIVALENT_UNDER_MAPPING
            and self.checked_certificate_standing is not P10AStatus.PASSED
        ):
            raise ValueError("equivalent_under_mapping requires a passed certificate")
        return self

    def semantic_payload(self) -> dict[str, object]:
        return self.model_dump(mode="json", exclude={"vector_id"})

    @property
    def semantic_id(self) -> str:
        return derived_id("p10a-validation-vector", self.semantic_payload())

    @property
    def content_hash(self) -> str:
        return content_hash(self)


class P10AObservedToolchain(FrozenModel):
    lean_version: str
    lake_version: str
    mathlib_version: str
    mathlib_rev: str
    rocq_version: str
    python_version: str

    @field_validator(
        "lean_version",
        "lake_version",
        "mathlib_version",
        "mathlib_rev",
        "rocq_version",
        "python_version",
    )
    @classmethod
    def _non_empty(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("observed toolchain fields must be non-empty")
        return value


class P10ASourceRecord(FrozenModel):
    source_id: str
    system: Literal["lean4", "rocq", "shared"]
    path: str
    sha256: str
    role: Literal[
        "spec",
        "generated",
        "certificate",
        "mutation",
        "audit",
        "build_config",
        "generator",
        "reconstruction",
    ]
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
            raise ValueError("source hash must be lowercase SHA-256")
        return value


class P10ACommand(FrozenModel):
    command_id: str
    system: Literal["lean4", "rocq"]
    executable: str
    command_display: str
    return_code: int
    status: Literal["succeeded", "failed"]
    stdout_sha256: str
    stderr_sha256: str
    duration_seconds: float

    @field_validator("stdout_sha256", "stderr_sha256")
    @classmethod
    def _hash(cls, value: str) -> str:
        if not is_sha256(value):
            raise ValueError("command log hash must be lowercase SHA-256")
        return value


class P10ASourceManifest(FrozenModel):
    schema_version: Literal["math-p10a-source-manifest-v1"] = (
        "math-p10a-source-manifest-v1"
    )
    manifest_id: str = ""
    plan_id: str
    files: tuple[P10ASourceRecord, ...]
    commands: tuple[P10ACommand, ...]
    toolchain: P10AToolPins
    observed_toolchain: P10AObservedToolchain
    generator_sha256: str
    reconstruction_sha256: dict[str, str]
    limitations: tuple[str, ...] = ()

    @field_validator("generator_sha256")
    @classmethod
    def _generator_hash(cls, value: str) -> str:
        if not is_sha256(value):
            raise ValueError("generator hash must be lowercase SHA-256")
        return value

    @field_validator("reconstruction_sha256")
    @classmethod
    def _reconstruction_hashes(cls, value: dict[str, str]) -> dict[str, str]:
        if not value:
            raise ValueError("source manifest needs reconstruction hashes")
        for key, digest in value.items():
            if not key.strip() or not is_sha256(digest):
                raise ValueError("invalid reconstruction hash")
        return value

    @model_validator(mode="after")
    def _closure(self) -> P10ASourceManifest:
        expected = self.semantic_id
        if self.manifest_id and self.manifest_id != expected:
            raise ValueError("manifest_id does not match semantic identity")
        object.__setattr__(self, "manifest_id", expected)
        if len({item.source_id for item in self.files}) != len(self.files):
            raise ValueError("source manifest IDs must be unique")
        if len({item.command_id for item in self.commands}) != len(self.commands):
            raise ValueError("command IDs must be unique")
        observed = self.observed_toolchain
        declared = self.toolchain
        if (
            observed.lean_version != declared.lean_version
            or observed.lake_version != declared.lake_version
            or observed.mathlib_version != declared.mathlib_version
            or observed.mathlib_rev != declared.mathlib_rev
            or observed.rocq_version != declared.rocq_version
            or not observed.python_version.startswith(declared.python_version)
        ):
            raise ValueError("observed toolchain does not match the frozen pins")
        return self

    def semantic_payload(self) -> dict[str, object]:
        payload = self.model_dump(mode="json", exclude={"manifest_id", "commands"})
        payload["files"] = [
            {key: value for key, value in item.items() if key != "size_bytes"}
            for item in payload["files"]
        ]
        return payload

    @property
    def semantic_id(self) -> str:
        return derived_id("p10a-source-manifest", self.semantic_payload())

    @property
    def content_hash(self) -> str:
        return content_hash(self)


class P10AExecutionRecord(FrozenModel):
    schema_version: Literal["math-p10a-execution-record-v1"] = (
        "math-p10a-execution-record-v1"
    )
    execution_id: str = ""
    manifest_id: str
    lean_audit_stdout_sha256: str
    rocq_audit_stdout_sha256: str
    lean_mutation_stdout_sha256: str
    rocq_mutation_stdout_sha256: str
    kernel_execution_counts: dict[str, int]
    command_return_codes: dict[str, int]
    limitations: tuple[str, ...] = ()

    @field_validator(
        "lean_audit_stdout_sha256",
        "rocq_audit_stdout_sha256",
        "lean_mutation_stdout_sha256",
        "rocq_mutation_stdout_sha256",
    )
    @classmethod
    def _hash(cls, value: str) -> str:
        if not is_sha256(value):
            raise ValueError("execution log hash must be lowercase SHA-256")
        return value

    @field_validator("command_return_codes")
    @classmethod
    def _return_codes(cls, value: dict[str, int]) -> dict[str, int]:
        if not value or any(not key.strip() for key in value):
            raise ValueError("command return codes must be non-empty")
        return value

    @model_validator(mode="after")
    def _closure(self) -> P10AExecutionRecord:
        expected = self.semantic_id
        if self.execution_id and self.execution_id != expected:
            raise ValueError("execution_id does not match semantic identity")
        object.__setattr__(self, "execution_id", expected)
        return self

    def semantic_payload(self) -> dict[str, object]:
        return self.model_dump(mode="json", exclude={"execution_id"})

    @property
    def semantic_id(self) -> str:
        return derived_id("p10a-execution", self.semantic_payload())

    @property
    def content_hash(self) -> str:
        return content_hash(self)


class P10AQualificationIndex(FrozenModel):
    schema_version: Literal["math-p10a-qualification-index-v1"] = (
        "math-p10a-qualification-index-v1"
    )
    index_id: str = ""
    classification: Literal["checked-translation-certificate-qualification"] = (
        "checked-translation-certificate-qualification"
    )
    plan_id: str
    plan_content_hash: str
    spec_id: str
    spec_content_hash: str
    corpus_id: str
    corpus_content_hash: str
    source_manifest_id: str
    execution_id: str
    certificate_id: str
    vector_id: str
    controls_id: str
    notebook_data_sha256: str
    source_notebook_sha256: str
    executed_notebook_sha256: str
    canonical_executed_sha256: str
    execution_record_id: str
    toolchain_id: str
    generator_source_sha256: str
    reconstruction_source_hashes: dict[str, str]
    owner_files: int
    protected_artifacts: dict[str, str]
    local_only: Literal[True] = True
    hosted_qualification: Literal["not_run_billing_pause"] = "not_run_billing_pause"
    limitations: tuple[str, ...]

    @field_validator(
        "notebook_data_sha256",
        "source_notebook_sha256",
        "executed_notebook_sha256",
        "canonical_executed_sha256",
        "generator_source_sha256",
    )
    @classmethod
    def _hash(cls, value: str) -> str:
        if not is_sha256(value):
            raise ValueError("index hashes must be lowercase SHA-256")
        return value

    @field_validator("reconstruction_source_hashes")
    @classmethod
    def _reconstruction_hashes(cls, value: dict[str, str]) -> dict[str, str]:
        if not value:
            raise ValueError("index needs reconstruction source hashes")
        for key, digest in value.items():
            if not key.strip() or not is_sha256(digest):
                raise ValueError("invalid reconstruction source hash")
        return value

    @model_validator(mode="after")
    def _closure(self) -> P10AQualificationIndex:
        expected = self.semantic_id
        if self.index_id and self.index_id != expected:
            raise ValueError("index_id does not match semantic identity")
        object.__setattr__(self, "index_id", expected)
        return self

    def semantic_payload(self) -> dict[str, object]:
        return self.model_dump(mode="json", exclude={"index_id"})

    @property
    def semantic_id(self) -> str:
        return derived_id("p10a-qualification-index", self.semantic_payload())

    @property
    def content_hash(self) -> str:
        return content_hash(self)


class P10ABundleOwner(FrozenModel):
    schema_version: Literal["math-p10a-bundle-owner-v1"] = "math-p10a-bundle-owner-v1"
    owned_files: tuple[str, ...]
    classification: Literal["P10-A checked translation certificate bundle"] = (
        "P10-A checked translation certificate bundle"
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
        if "p10a-bundle-owner.json" in value:
            raise ValueError("owner manifest must be self-excluding")
        return value


class P10APositiveCase(FrozenModel):
    case_id: str
    lean_declaration: str
    rocq_declaration: str
    expected_classification: P10AClassification
    description: str

    @model_validator(mode="after")
    def _closure(self) -> P10APositiveCase:
        if self.expected_classification is not P10AClassification.EQUIVALENT_UNDER_MAPPING:
            raise ValueError("the P10-A positive case must expect equivalent_under_mapping")
        return self


class P10AControlSpec(FrozenModel):
    control_id: str
    mutation_class: str
    expected_layer: P10ALayer
    expected_reason: str
    description: str
    lean_declaration: str | None = None
    rocq_declaration: str | None = None
    kernel_expected: Literal["accepted", "rejected", "not_run"] = "not_run"
    scored: bool = True

    @model_validator(mode="after")
    def _closure(self) -> P10AControlSpec:
        if (
            self.scored
            and not (self.lean_declaration or self.rocq_declaration)
            and self.expected_layer
            not in {
                P10ALayer.STRUCTURAL_IR,
                P10ALayer.MAPPING_LAW,
                P10ALayer.SOURCE_PROVENANCE,
                P10ALayer.INTENDED_CLAIM_BINDING,
                P10ALayer.KERNEL_REJECTION,
            }
        ):
            raise ValueError("this scored control needs a declaration")
        if self.expected_layer is P10ALayer.KERNEL_REJECTION:
            if self.kernel_expected != "rejected":
                raise ValueError("kernel-rejection controls must expect rejection")
        elif self.lean_declaration or self.rocq_declaration:
            if self.kernel_expected == "not_run":
                raise ValueError("controls with declarations must expect a kernel run")
        elif self.kernel_expected != "not_run":
            raise ValueError("controls without declarations must be not_run")
        return self


class P10ASourcePin(FrozenModel):
    source_id: str
    system: Literal["lean4", "rocq", "shared"]
    path: str
    sha256: str
    role: Literal[
        "spec",
        "generated",
        "certificate",
        "mutation",
        "audit",
        "build_config",
        "generator",
        "reconstruction",
    ]
    module: str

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

    @field_validator("source_id", "module")
    @classmethod
    def _non_empty(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("source pin fields must be non-empty")
        return value


class P10AProtectedArtifact(FrozenModel):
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


class P10AToolPins(FrozenModel):
    lean_version: str
    lake_version: str
    mathlib_version: str
    mathlib_rev: str
    rocq_version: str
    python_version: str

    @field_validator(
        "lean_version",
        "lake_version",
        "mathlib_version",
        "mathlib_rev",
        "rocq_version",
        "python_version",
    )
    @classmethod
    def _non_empty(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("toolchain pins must be non-empty")
        return value


class P10ANotebookSpec(FrozenModel):
    output_filename: str
    title: str
    timeout_seconds: int = 180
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

    @field_validator("timeout_seconds")
    @classmethod
    def _timeout(cls, value: int) -> int:
        if isinstance(value, bool) or not 1 <= value <= 600:
            raise ValueError("notebook timeout must be between 1 and 600 seconds")
        return value


class P10APlan(FrozenModel):
    schema_version: Literal["math-p10a-correspondence-plan-v1"] = (
        "math-p10a-correspondence-plan-v1"
    )
    plan_id: str = ""
    investigation_id: str
    title: str
    spec_path: str
    spec_sha256: str
    corpus_path: str
    corpus_sha256: str
    toolchain: P10AToolPins
    sources: tuple[P10ASourcePin, ...]
    protected_artifacts: tuple[P10AProtectedArtifact, ...]
    notebook: P10ANotebookSpec
    limitations: tuple[str, ...]

    @field_validator("spec_path", "corpus_path")
    @classmethod
    def _path(cls, value: str) -> str:
        return safe_relative_path(value)

    @field_validator("spec_sha256", "corpus_sha256")
    @classmethod
    def _hash(cls, value: str) -> str:
        if not is_sha256(value):
            raise ValueError("plan input hashes must be lowercase SHA-256")
        return value

    @model_validator(mode="after")
    def _closure(self) -> P10APlan:
        expected = self.semantic_id
        if self.plan_id and self.plan_id != expected:
            raise ValueError("plan_id does not match semantic identity")
        object.__setattr__(self, "plan_id", expected)
        if len({item.source_id for item in self.sources}) != len(self.sources):
            raise ValueError("source IDs must be unique")
        if not any(item.role == "generated" for item in self.sources):
            raise ValueError("plan needs generated sources")
        if not any(item.role == "certificate" for item in self.sources):
            raise ValueError("plan needs certificate sources")
        if not any(item.role == "generator" for item in self.sources):
            raise ValueError("plan needs the generator source")
        if not any(item.role == "reconstruction" for item in self.sources):
            raise ValueError("plan needs reconstruction sources")
        if not self.protected_artifacts:
            raise ValueError("plan needs protected historical artifacts")
        return self

    def semantic_payload(self) -> dict[str, object]:
        return self.model_dump(mode="json", exclude={"plan_id"})

    @property
    def semantic_id(self) -> str:
        return derived_id("p10a-plan", self.semantic_payload())

    @property
    def content_hash(self) -> str:
        return content_hash(self)

    def source(self, source_id: str) -> P10ASourcePin:
        for item in self.sources:
            if item.source_id == source_id:
                return item
        raise P10AError(f"unknown source {source_id}")


def load_model(path, model, label: str):
    try:
        return model.model_validate_json(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise P10AError(f"cannot load {label} {path}: {exc}") from exc


__all__ = [
    "P10ABundleOwner",
    "P10ACertificate",
    "P10AClassification",
    "P10ACommand",
    "P10AControl",
    "P10AControlSpec",
    "P10ACorpus",
    "P10AError",
    "P10AExecutionRecord",
    "P10AInterpretation",
    "P10AKernelStanding",
    "P10ALayer",
    "P10AMappingRecord",
    "P10ANotebookSpec",
    "P10AObligation",
    "P10AObservedToolchain",
    "P10AOperation",
    "P10APlan",
    "P10APositiveCase",
    "P10AProtectedArtifact",
    "P10AQualificationIndex",
    "P10ASharedSpec",
    "P10ASourceManifest",
    "P10ASourcePin",
    "P10ASourceRecord",
    "P10AStatus",
    "P10ATerm",
    "P10AToolPins",
    "P10AValidationVector",
    "load_model",
]
