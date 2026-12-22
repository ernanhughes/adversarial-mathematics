"""Strict contracts for MATH-VAL01-P10-B concrete real-number bridge.

P10-B investigates how far the checked abstract certificate from P10-A extends
to the concrete Lean/Mathlib real numbers and Rocq/Stdlib real numbers used by
the gamma bridge and physical Lorentz claim. It keeps separate:

- the frozen ordered-field and square-root contracts;
- per-kernel concrete instances of those contracts;
- the gamma-bridge and physical-composition correspondence;
- a model bridge, which is recorded as not established unless a genuinely
  checked certificate supports a stronger conclusion.
"""

from __future__ import annotations

from enum import StrEnum
from typing import Any, Literal

from pydantic import Field, field_validator, model_validator

from math_engine.canonical import content_hash, derived_id, is_sha256, safe_relative_path
from math_engine.models import FrozenModel


class P10BError(ValueError):
    """Raised when a P10-B plan, record, or bundle cannot be qualified safely."""


class P10BClassification(StrEnum):
    """Outcome labels for the P10-B concrete correspondence.

    ``concrete_theorem_correspondence_under_mapping`` means exactly: both
    kernels instantiate the frozen ordered-field fragment, the frozen sqrt
    contract, and the two correspondence laws on the concrete reals with
    exact types and dependency inventories; all 21 bodies map across kernels
    modulo the concrete carrier spelling; and the gamma/physical claims bind.
    It does NOT mean the models are the same, equivalent, or isomorphic:
    carriers and relations stay mapped-not-identified and model equivalence
    is recorded as not established.
    """

    COMMON_ORDERED_FIELD_FRAGMENT_INSTANTIATED = "common_ordered_field_fragment_instantiated"
    SQRT_CONTRACT_INSTANTIATED = "sqrt_contract_instantiated"
    GAMMA_BRIDGE_BOUND_TO_CONTRACT = "gamma_bridge_bound_to_contract"
    PHYSICAL_COMPOSITION_BOUND_TO_CONTRACT = "physical_composition_bound_to_contract"
    CONCRETE_THEOREM_CORRESPONDENCE_UNDER_MAPPING = (
        "concrete_theorem_correspondence_under_mapping"
    )
    SAME_AXIOM_PROFILE_ONLY = "same_axiom_profile_only"
    MODEL_ISOMORPHISM_ESTABLISHED = "model_isomorphism_established"
    MODEL_EQUIVALENCE_NOT_ESTABLISHED = "model_equivalence_not_established"
    ONE_WAY_IMPLICATION = "one_way_implication"
    INCONCLUSIVE = "inconclusive"
    NOT_EVALUATED = "not_evaluated"


class P10BStatus(StrEnum):
    PASSED = "passed"
    FAILED = "failed"
    INCONCLUSIVE = "inconclusive"
    NOT_EVALUATED = "not_evaluated"


P10B_ORDERED_FIELD_LAWS = (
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
    "abs_lt_equiv",
    "abs_nonneg",
    "one_sub_sq_pos",
    "div_mul_mul",
    "div_mul_cancel",
    "pow_two",
)

P10B_SQRT_LAWS = (
    "sqrt_nonneg",
    "sqrt_sq",
    "sqrt_ne_zero",
)

P10B_CONTRACT_LAWS = P10B_ORDERED_FIELD_LAWS + P10B_SQRT_LAWS + (
    "gamma_bridge_holds",
    "physical_holds",
)

# Frozen concrete carriers: exact contents, not just keys. Swapped or altered
# carrier values are schema-invalid.
P10B_LEAN_CARRIER = {
    "sort": "Real",
    "system": "lean4",
    "interpretation": "Lean/Mathlib classical real numbers (Real)",
}
P10B_ROCQ_CARRIER = {
    "sort": "R",
    "system": "rocq",
    "interpretation": "Rocq/Stdlib classical real numbers (R)",
}

# Frozen shared operations, in order. The typechecker enforces arities
# structurally (zero/one: 0; neg/sqrt/abs: 1; add/mul/sub/div/pow: 2).
P10B_OPERATIONS = (
    "zero",
    "one",
    "add",
    "mul",
    "sub",
    "neg",
    "div",
    "pow",
    "sqrt",
    "abs",
)

# Frozen relation slots in order, each with its kind and concrete
# interpretations. Native Lean `=` and Rocq Leibniz `=` are mapped, never
# identified; setoid `==` is rejected by the typechecker.
P10B_RELATIONS = (
    {
        "slot": "eq",
        "kind": "native_leibniz_equality",
        "lean_interpretation": "Lean native propositional equality on Real",
        "rocq_interpretation": "Rocq Leibniz equality on R",
        "mapping_status": "mapped_not_identified",
        "note": "Native equality is mapped across systems, not identified.",
    },
    {
        "slot": "lt",
        "kind": "strict_order",
        "lean_interpretation": "Lean strict order on Real",
        "rocq_interpretation": "Rocq strict order on R",
        "mapping_status": "mapped_not_identified",
        "note": "Strict order is mapped across systems, not identified.",
    },
    {
        "slot": "le",
        "kind": "non_strict_order",
        "lean_interpretation": "Lean non-strict order on Real",
        "rocq_interpretation": "Rocq non-strict order on R",
        "mapping_status": "mapped_not_identified",
        "note": "Non-strict order is mapped across systems, not identified.",
    },
)

# Frozen declaration contracts for the two correspondence targets.
P10B_GAMMA_BINDING = {
    "statement": "|v| < 1 and gamma = 1 / sqrt (1 - v^2) entail gamma^2 * (1 - v^2) = 1",
    "lean_declaration": "P10B.real_gamma_bridge_holds",
    "rocq_declaration": "p10b_real_gamma_bridge_holds",
    "binding": "bound_to_contract",
}
P10B_PHYSICAL_BINDING = {
    "statement": "the gamma bridge composes with the algebraic interval identity",
    "lean_declaration": "P10B.real_physical_holds",
    "rocq_declaration": "p10b_real_physical_holds",
    "binding": "bound_to_contract",
}

# Frozen operation and relation mappings. The reconstruction reads them from
# the spec; the obligations check the record against them and ground every
# mapped operation in the parsed kernel bodies.
P10B_OPERATION_MAPPING = (
    ("zero", "zero"),
    ("one", "one"),
    ("add", "add"),
    ("mul", "mul"),
    ("sub", "sub"),
    ("neg", "neg"),
    ("div", "div"),
    ("pow", "pow"),
    ("sqrt", "sqrt"),
    ("abs", "abs"),
)
P10B_RELATION_MAPPING = (
    "Lean native propositional equality",
    "Rocq Leibniz equality",
)

# Accepted P10-A reference identities as literal type pins. These aliases are
# the single source of truth: every field that references them is
# schema-invalid for any other value.
P10AAcceptedSpecId = Literal[
    "p10a-shared-spec-43ecebd2436edcfd73721766a67e8b85238cb4cfd47970aa109616a9248df22d"
]
P10AAcceptedCorpusId = Literal[
    "p10a-corpus-981506aa6b64d482b5157b6537d7ff4180e093491ba291f69758a1dd7da7d671"
]
P10AAcceptedPlanId = Literal[
    "p10a-plan-120b7045a2b70b95d36cbfdc65ca558a2ab266c060241a52e27d82a06d75ed4b"
]
P10AAcceptedMappingId = Literal[
    "p10a-mapping-784658744995b307bea43ee676f8adb4134efa26b8ca66c9f2f42a8c1ac34a6e"
]
P10AAcceptedCertificateId = Literal[
    "p10a-certificate-786b4b2864cb4c2b0c6eaca4a0899d6edc170de6207d39fd472ade95e22a2f16"
]
P10AAcceptedVectorId = Literal[
    "p10a-validation-vector-e5aae7b045ff2458663f9dae691067300787fdbf0927959baf4c01f4eb4d6517"
]
P10AAcceptedIndexId = Literal[
    "p10a-qualification-index-8f7b38b5e149cb6ec117a7c0803a948dd71603ec1ba8b765e46d718ed54a45be"
]
P10AAcceptedNotebookSha = Literal[
    "68151056a741181a5ca5f16696a9030d38769375dc40a3d269bd4733cedb4ed1"
]


class P10BLayer(StrEnum):
    SOURCE_PROVENANCE = "source_provenance"
    STRUCTURAL_IR = "structural_ir"
    MAPPING_LAW = "mapping_law"
    ASSUMPTION_AUDIT = "assumption_audit"
    KERNEL_REJECTION = "kernel_rejection"
    INTENDED_CLAIM_BINDING = "intended_claim_binding"
    CERTIFICATE_RECONSTRUCTION = "certificate_reconstruction"


class P10BKernelStanding(StrEnum):
    ACCEPTED = "accepted"
    REJECTED = "rejected"
    NOT_RUN = "not_run"


class P10BRelation(FrozenModel):
    slot: Literal["eq", "lt", "le"]
    kind: Literal["native_leibniz_equality", "strict_order", "non_strict_order"]
    lean_interpretation: str
    rocq_interpretation: str
    mapping_status: Literal["mapped_not_identified"]
    note: str

    @field_validator("lean_interpretation", "rocq_interpretation", "note")
    @classmethod
    def _non_empty(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("relation mapping fields must be non-empty")
        return value


class P10BTheory(FrozenModel):
    name: Literal["gamma_bridge_ordered_field_fragment", "gamma_bridge_sqrt"]
    laws: tuple[str, ...]
    excluded: tuple[str, ...]

    @field_validator("laws")
    @classmethod
    def _laws(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if len(value) != len(set(value)):
            raise ValueError("contract laws must be unique")
        return value

    @field_validator("excluded")
    @classmethod
    def _excluded(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if not value or any(not item.strip() for item in value):
            raise ValueError("excluded list must be non-empty")
        return value


class P10AAcceptedReference(FrozenModel):
    """Typed contract for the accepted P10-A identities.

    Every field is a pinned literal: any other value is schema-invalid and
    fails spec validation outright. The reconstruction additionally compares a
    fresh P10-A rebuild against these identities.
    """

    spec_id: P10AAcceptedSpecId
    corpus_id: P10AAcceptedCorpusId
    plan_id: P10AAcceptedPlanId
    mapping_id: P10AAcceptedMappingId
    certificate_id: P10AAcceptedCertificateId
    vector_id: P10AAcceptedVectorId
    index_id: P10AAcceptedIndexId
    canonical_notebook: P10AAcceptedNotebookSha


class P10BTargetBinding(FrozenModel):
    """Frozen declaration contract for one correspondence target."""

    statement: str
    lean_declaration: Literal[
        "P10B.real_gamma_bridge_holds", "P10B.real_physical_holds"
    ]
    rocq_declaration: Literal[
        "p10b_real_gamma_bridge_holds", "p10b_real_physical_holds"
    ]
    binding: Literal["bound_to_contract"]

    @field_validator("statement")
    @classmethod
    def _non_empty(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("target binding statement must be non-empty")
        return value


class P10BFrozenMapping(FrozenModel):
    """Frozen operation/relation mapping read from the spec.

    The reconstruction builds the mapping record from these frozen inputs;
    the obligations check the record against them and ground every mapped
    operation in the parsed kernel bodies.
    """

    operation_mapping: tuple[tuple[str, str], ...]
    relation_mapping: tuple[str, str]
    relation_status: Literal["mapped_not_identified"]
    relation_law_status: Literal["checked_in_both_kernels"]
    commutativity: Literal["required_and_checked"]
    normalization: Literal["explicit_repeated_multiplication"]
    model_bridge: Literal["not_established"]

    @model_validator(mode="after")
    def _closure(self) -> P10BFrozenMapping:
        if tuple(self.operation_mapping) != P10B_OPERATION_MAPPING:
            raise ValueError("operation mapping must be the frozen mapping")
        if tuple(self.relation_mapping) != P10B_RELATION_MAPPING:
            raise ValueError("relation mapping must be the frozen mapping")
        return self


class P10BSharedSpec(FrozenModel):
    schema_version: Literal["math-p10b-shared-contract-v1"] = (
        "math-p10b-shared-contract-v1"
    )
    spec_id: str = ""
    claim_id: str
    claim_version: str
    protocol_version: str
    title: str
    human_statement: str
    p10a_reference: P10AAcceptedReference
    carriers: dict[str, dict[str, str]]
    operations: tuple[str, ...]
    relations: tuple[P10BRelation, ...]
    ordered_field_fragment: P10BTheory
    sqrt_contract: P10BTheory
    gamma_bridge: P10BTargetBinding
    physical_composition: P10BTargetBinding
    frozen_mapping: P10BFrozenMapping
    model_bridge: dict[str, str]
    excluded_interpretations: tuple[str, ...]
    source_references: tuple[str, str]
    provenance: tuple[str, ...]
    limitations: tuple[str, ...]

    @field_validator(
        "claim_id",
        "claim_version",
        "protocol_version",
        "title",
        "human_statement",
    )
    @classmethod
    def _non_empty(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("shared-contract identity fields must be non-empty")
        return value

    @field_validator(
        "excluded_interpretations",
        "source_references",
        "provenance",
        "limitations",
    )
    @classmethod
    def _text_lists(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if not value or any(not item.strip() for item in value):
            raise ValueError("shared-contract text lists must be non-empty")
        if len(value) != len(set(value)):
            raise ValueError("shared-contract text lists must be unique")
        return value

    @model_validator(mode="after")
    def _closure(self) -> P10BSharedSpec:
        expected = self.semantic_id
        if self.spec_id and self.spec_id != expected:
            raise ValueError("spec_id does not match semantic identity")
        object.__setattr__(self, "spec_id", expected)
        if tuple(self.ordered_field_fragment.laws) != P10B_ORDERED_FIELD_LAWS:
            raise ValueError("ordered-field fragment must be the frozen law set")
        if tuple(self.sqrt_contract.laws) != P10B_SQRT_LAWS:
            raise ValueError("sqrt contract must be the frozen law set")
        if self.ordered_field_fragment.name != "gamma_bridge_ordered_field_fragment":
            raise ValueError("ordered-field fragment has the wrong name")
        if self.sqrt_contract.name != "gamma_bridge_sqrt":
            raise ValueError("sqrt contract has the wrong name")
        if self.model_bridge.get("status") != "model_equivalence_not_established":
            raise ValueError("P10-B must not claim model equivalence by default")
        if self.carriers != {"lean": P10B_LEAN_CARRIER, "rocq": P10B_ROCQ_CARRIER}:
            raise ValueError("carriers must be exactly the frozen carriers")
        if tuple(self.operations) != P10B_OPERATIONS:
            raise ValueError("operations must be exactly the frozen operations")
        if [item.model_dump(mode="json") for item in self.relations] != list(
            P10B_RELATIONS
        ):
            raise ValueError("relations must be exactly the frozen relations")
        if self.gamma_bridge.model_dump(mode="json") != P10B_GAMMA_BINDING:
            raise ValueError("gamma bridge must be the frozen declaration contract")
        if self.physical_composition.model_dump(mode="json") != P10B_PHYSICAL_BINDING:
            raise ValueError("physical composition must be the frozen declaration contract")
        return self

    def semantic_payload(self) -> dict[str, object]:
        return self.model_dump(mode="json", exclude={"spec_id"})

    @property
    def semantic_id(self) -> str:
        return derived_id("p10b-shared-contract", self.semantic_payload())

    @property
    def content_hash(self) -> str:
        return content_hash(self)


class P10BPositiveCase(FrozenModel):
    case_id: str
    lean_declaration: str
    rocq_declaration: str
    expected_classification: P10BClassification
    description: str

    @model_validator(mode="after")
    def _closure(self) -> P10BPositiveCase:
        if self.expected_classification not in {
            P10BClassification.CONCRETE_THEOREM_CORRESPONDENCE_UNDER_MAPPING,
            P10BClassification.GAMMA_BRIDGE_BOUND_TO_CONTRACT,
            P10BClassification.PHYSICAL_COMPOSITION_BOUND_TO_CONTRACT,
        }:
            raise ValueError("unexpected positive-case classification")
        return self


class P10BControlSpec(FrozenModel):
    control_id: str
    mutation_class: str
    expected_layer: P10BLayer
    expected_reason: str
    description: str
    contract_key: str | None = None
    lean_declaration: str | None = None
    rocq_declaration: str | None = None
    kernel_expected: Literal["accepted", "rejected", "not_run"] = "not_run"
    scored: bool = True

    @model_validator(mode="after")
    def _closure(self) -> P10BControlSpec:
        if self.contract_key is not None and self.contract_key not in P10B_CONTRACT_LAWS:
            raise ValueError("contract_key must be a frozen contract law")
        if self.expected_layer is P10BLayer.KERNEL_REJECTION:
            if self.kernel_expected != "rejected":
                raise ValueError("kernel-rejection controls must expect rejection")
        elif self.lean_declaration or self.rocq_declaration:
            if self.kernel_expected == "not_run":
                raise ValueError("controls with declarations must expect a kernel run")
            if self.expected_layer is P10BLayer.STRUCTURAL_IR and self.contract_key is None:
                raise ValueError("structural controls with declarations need a contract key")
            if self.expected_layer is P10BLayer.ASSUMPTION_AUDIT and self.contract_key is None:
                raise ValueError("assumption controls with declarations need a contract key")
        elif self.kernel_expected != "not_run":
            raise ValueError("controls without declarations must be not_run")
        elif self.contract_key is not None:
            raise ValueError("controls without declarations must not carry a contract key")
        if (
            self.scored
            and not (self.lean_declaration or self.rocq_declaration)
            and self.expected_layer
            not in {
                P10BLayer.STRUCTURAL_IR,
                P10BLayer.MAPPING_LAW,
                P10BLayer.SOURCE_PROVENANCE,
                P10BLayer.INTENDED_CLAIM_BINDING,
                P10BLayer.KERNEL_REJECTION,
            }
        ):
            raise ValueError("this scored control needs a declaration")
        return self


class P10BCorpus(FrozenModel):
    schema_version: Literal["math-p10b-corpus-v1"] = "math-p10b-corpus-v1"
    corpus_id: str = ""
    spec_id: str
    protocol_version: str
    positive_cases: tuple[P10BPositiveCase, ...]
    controls: tuple[P10BControlSpec, ...]
    mapping_rules: tuple[str, ...]
    limitations: tuple[str, ...]

    @model_validator(mode="after")
    def _closure(self) -> P10BCorpus:
        expected = self.semantic_id
        if self.corpus_id and self.corpus_id != expected:
            raise ValueError("corpus_id does not match semantic identity")
        object.__setattr__(self, "corpus_id", expected)
        if len({item.control_id for item in self.controls}) != len(self.controls):
            raise ValueError("control IDs must be unique")
        if len({item.case_id for item in self.positive_cases}) != len(
            self.positive_cases
        ):
            raise ValueError("positive case IDs must be unique")
        return self

    def semantic_payload(self) -> dict[str, object]:
        return self.model_dump(mode="json", exclude={"corpus_id"})

    @property
    def semantic_id(self) -> str:
        return derived_id("p10b-corpus", self.semantic_payload())

    @property
    def content_hash(self) -> str:
        return content_hash(self)


class P10BClaim(FrozenModel):
    """Frozen claim contract for one concrete correspondence target.

    The claim pins the human formulation (title, statement, quantifiers,
    assumptions, definitions) together with the formal fingerprints: the exact
    restricted-IR bodies and binder names the kernels must elaborate. The
    pipeline compares these fingerprints against the parsed kernel types, so
    the binding is by content, not by declaration-name occurrence.
    """

    schema_version: Literal["math-p10b-claim-v1"] = "math-p10b-claim-v1"
    claim_id: Literal[
        "lorentz-gamma-relation-1d", "lorentz-interval-invariance-1d-physical"
    ]
    version: Literal["1.1.0"]
    title: str
    human_statement: str
    binders: tuple[str, ...]
    carrier: str
    assumptions: tuple[str, ...]
    definitions: tuple[str, ...]
    formal_premises: tuple[Any, ...]
    formal_conclusion: Any
    lean_formal_body: Any
    rocq_formal_body: Any
    contract_key: Literal["gamma_bridge_holds", "physical_holds"]
    limitations: tuple[str, ...]

    @field_validator("title", "human_statement", "carrier")
    @classmethod
    def _non_empty(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("claim identity fields must be non-empty")
        return value

    @field_validator("binders", "assumptions", "definitions", "limitations")
    @classmethod
    def _text_lists(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if not value or any(not item.strip() for item in value):
            raise ValueError("claim text lists must be non-empty")
        return value

    @field_validator("formal_premises")
    @classmethod
    def _premises(cls, value: tuple[Any, ...]) -> tuple[Any, ...]:
        if not value:
            raise ValueError("claim premises must be non-empty")
        return value

    def semantic_payload(self) -> dict[str, object]:
        return self.model_dump(mode="json")

    @property
    def claim_hash(self) -> str:
        return content_hash(self)


class P10BInterpretation(FrozenModel):
    system: Literal["lean4", "rocq"]
    spec_id: str
    spec_content_hash: str
    carrier: str
    relation_interpretation: str
    theory: str
    declaration_names: dict[str, str]
    source_paths: tuple[str, str]
    source_hashes: tuple[str, str]
    kernel_accepted: bool
    kernel_return_code: int
    kernel_signature: str
    law_witness_signatures: dict[str, str]
    relation_names: dict[str, str] = Field(default_factory=dict)
    declaration_type_asts: dict[str, str]
    declaration_type_ids: dict[str, str]
    expected_type_ids: dict[str, str]
    declaration_axioms: dict[str, tuple[str, ...]]
    expected_declaration_axioms: dict[str, tuple[str, ...]]
    normalization_checked: bool
    axioms: tuple[str, ...]
    expected_axioms: tuple[str, ...]
    status: P10BStatus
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
    def _closure(self) -> P10BInterpretation:
        if self.kernel_accepted and self.kernel_return_code != 0:
            raise ValueError("kernel acceptance requires return code zero")
        if self.status is P10BStatus.PASSED and not self.kernel_accepted:
            raise ValueError("a passed interpretation must be kernel accepted")
        if self.status is P10BStatus.PASSED and self.axioms != self.expected_axioms:
            raise ValueError("a passed interpretation must match its axiom baseline")
        if self.status is P10BStatus.PASSED:
            if set(self.law_witness_signatures) != set(P10B_CONTRACT_LAWS):
                raise ValueError("a passed interpretation must check every contract law")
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
        return derived_id("p10b-interpretation", self.semantic_payload())


class P10BObligation(FrozenModel):
    obligation_id: str
    description: str
    status: P10BStatus
    evidence: str
    layer: P10BLayer
    limitations: tuple[str, ...] = ()


class P10BMappingRecord(FrozenModel):
    mapping_id: str = ""
    spec_id: str
    operation_mapping: tuple[
        tuple[Literal["zero"], Literal["zero"]],
        tuple[Literal["one"], Literal["one"]],
        tuple[Literal["add"], Literal["add"]],
        tuple[Literal["mul"], Literal["mul"]],
        tuple[Literal["sub"], Literal["sub"]],
        tuple[Literal["neg"], Literal["neg"]],
        tuple[Literal["div"], Literal["div"]],
        tuple[Literal["pow"], Literal["pow"]],
        tuple[Literal["sqrt"], Literal["sqrt"]],
        tuple[Literal["abs"], Literal["abs"]],
    ]
    relation_mapping: tuple[
        Literal["Lean native propositional equality"],
        Literal["Rocq Leibniz equality"],
    ]
    relation_status: Literal["mapped_not_identified"]
    relation_law_status: Literal["checked_in_both_kernels"]
    commutativity: Literal["required_and_checked"]
    normalization: Literal["explicit_repeated_multiplication"]
    model_bridge: Literal["not_established"]
    status: P10BStatus
    limitations: tuple[str, ...]

    @model_validator(mode="after")
    def _closure(self) -> P10BMappingRecord:
        expected = self.semantic_id
        if self.mapping_id and self.mapping_id != expected:
            raise ValueError("mapping_id does not match semantic identity")
        object.__setattr__(self, "mapping_id", expected)
        return self

    def semantic_payload(self) -> dict[str, object]:
        return self.model_dump(mode="json", exclude={"mapping_id"})

    @property
    def semantic_id(self) -> str:
        return derived_id("p10b-mapping", self.semantic_payload())

    @property
    def content_hash(self) -> str:
        return content_hash(self)


class P10BControl(FrozenModel):
    control_id: str
    mutation_class: str
    expected_layer: P10BLayer
    detected: bool
    observed_layer: P10BLayer
    lean_standing: P10BKernelStanding
    rocq_standing: P10BKernelStanding
    lean_detected: bool | None = None
    rocq_detected: bool | None = None
    data_detected: bool | None = None
    detail: str
    limitations: tuple[str, ...] = ()

    @model_validator(mode="after")
    def _closure(self) -> P10BControl:
        if self.lean_standing is P10BKernelStanding.NOT_RUN:
            if self.lean_detected is not None:
                raise ValueError("not-run Lean control cannot carry a detection")
        elif self.lean_detected is None:
            raise ValueError("executed Lean control needs a detection")
        if self.rocq_standing is P10BKernelStanding.NOT_RUN:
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


class P10BCertificate(FrozenModel):
    certificate_id: str = ""
    spec_id: str
    spec_content_hash: str
    lean: P10BInterpretation
    rocq: P10BInterpretation
    mapping: P10BMappingRecord
    obligations: tuple[P10BObligation, ...]
    classifications: tuple[P10BClassification, ...]
    checked_translation_certificate: bool
    relation_mapping_status: Literal["mapped_not_identified"]
    concrete_real_model_equivalence: Literal["not_established"]
    same_formal_statement: Literal[False] = False
    formally_equivalent: Literal[False] = False
    unresolved_obligations: tuple[str, ...]
    limitations: tuple[str, ...]

    @model_validator(mode="after")
    def _closure(self) -> P10BCertificate:
        expected = self.semantic_id
        if self.certificate_id and self.certificate_id != expected:
            raise ValueError("certificate_id does not match semantic identity")
        object.__setattr__(self, "certificate_id", expected)
        statuses = {item.obligation_id: item.status for item in self.obligations}
        required = {
            "feasibility_frozen",
            "ordered_field_fragment_checked",
            "sqrt_contract_checked",
            "concrete_instance_checked",
            "cross_kernel_correspondence_checked",
            "normalization_checked",
            "operation_mapping_checked",
            "mapping_laws_checked",
            "relation_laws_checked",
            "relation_mapping_recorded",
            "gamma_bridge_bound",
            "physical_composition_bound",
            "model_bridge_recorded",
            "intended_claim_bound",
            "negative_controls_detected",
        }
        if set(statuses) != required:
            raise ValueError("certificate obligations are incomplete")
        passed = all(item is P10BStatus.PASSED for item in statuses.values())
        if self.checked_translation_certificate != passed:
            raise ValueError("certificate flag does not match obligation statuses")
        concrete_correspondence = (
            P10BClassification.CONCRETE_THEOREM_CORRESPONDENCE_UNDER_MAPPING
            in self.classifications
        )
        if concrete_correspondence and not passed:
            raise ValueError("concrete correspondence requires every obligation")
        if P10BClassification.MODEL_ISOMORPHISM_ESTABLISHED in self.classifications:
            raise ValueError("P10-B must not claim a model isomorphism")
        if self.concrete_real_model_equivalence != "not_established":
            raise ValueError("P10-B does not establish concrete real-model equivalence")
        return self

    def semantic_payload(self) -> dict[str, object]:
        return self.model_dump(mode="json", exclude={"certificate_id"})

    @property
    def semantic_id(self) -> str:
        return derived_id("p10b-certificate", self.semantic_payload())

    @property
    def content_hash(self) -> str:
        return content_hash(self)


class P10BValidationVector(FrozenModel):
    schema_version: Literal["math-p10b-validation-vector-v1"] = (
        "math-p10b-validation-vector-v1"
    )
    vector_id: str = ""
    spec_id: str
    lean_interpretation_id: str
    rocq_interpretation_id: str
    lean_kernel_standing: P10BStatus
    rocq_kernel_standing: P10BStatus
    lean_assumption_inventory: tuple[str, ...]
    rocq_assumption_inventory: tuple[str, ...]
    equality_relation_mapping: Literal["mapped_not_identified"]
    relation_law_standing: P10BStatus
    operation_mapping_standing: P10BStatus
    ring_law_standing: P10BStatus
    normalization_standing: P10BStatus
    sqrt_contract_standing: P10BStatus
    gamma_bridge_standing: P10BStatus
    physical_composition_standing: P10BStatus
    intended_claim_binding: P10BStatus
    negative_control_standing: P10BStatus
    checked_certificate_standing: P10BStatus
    cross_kernel_classification: P10BClassification
    concrete_real_model_equivalence: Literal["not_established"]
    engineering_qualification: P10BStatus
    local_reproduction_standing: P10BStatus
    hosted_qualification_standing: Literal["not_run_billing_pause"]
    prohibited_conclusions: tuple[str, ...]
    unresolved_obligations: tuple[str, ...]
    limitations: tuple[str, ...]

    @model_validator(mode="after")
    def _closure(self) -> P10BValidationVector:
        expected = self.semantic_id
        if self.vector_id and self.vector_id != expected:
            raise ValueError("vector_id does not match semantic identity")
        object.__setattr__(self, "vector_id", expected)
        if self.hosted_qualification_standing != "not_run_billing_pause":
            raise ValueError("hosted qualification must remain not_run_billing_pause")
        if self.concrete_real_model_equivalence != "not_established":
            raise ValueError("P10-B does not establish concrete real-model equivalence")
        if (
            self.cross_kernel_classification
            is P10BClassification.CONCRETE_THEOREM_CORRESPONDENCE_UNDER_MAPPING
            and self.checked_certificate_standing is not P10BStatus.PASSED
        ):
            raise ValueError("concrete correspondence requires a passed certificate")
        return self

    def semantic_payload(self) -> dict[str, object]:
        return self.model_dump(mode="json", exclude={"vector_id"})

    @property
    def semantic_id(self) -> str:
        return derived_id("p10b-validation-vector", self.semantic_payload())

    @property
    def content_hash(self) -> str:
        return content_hash(self)


class P10BSourcePin(FrozenModel):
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
        "claim",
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


class P10BProtectedArtifact(FrozenModel):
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


class P10BToolPins(FrozenModel):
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


class P10BObservedToolchain(FrozenModel):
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


class P10BSourceRecord(FrozenModel):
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
        "claim",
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


class P10BCommand(FrozenModel):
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


class P10BSourceManifest(FrozenModel):
    schema_version: Literal["math-p10b-source-manifest-v1"] = (
        "math-p10b-source-manifest-v1"
    )
    manifest_id: str = ""
    plan_id: str
    files: tuple[P10BSourceRecord, ...]
    commands: tuple[P10BCommand, ...]
    toolchain: P10BToolPins
    observed_toolchain: P10BObservedToolchain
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
    def _closure(self) -> P10BSourceManifest:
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
        return derived_id("p10b-source-manifest", self.semantic_payload())

    @property
    def content_hash(self) -> str:
        return content_hash(self)


class P10BExecutionRecord(FrozenModel):
    schema_version: Literal["math-p10b-execution-record-v1"] = (
        "math-p10b-execution-record-v1"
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
    def _closure(self) -> P10BExecutionRecord:
        expected = self.semantic_id
        if self.execution_id and self.execution_id != expected:
            raise ValueError("execution_id does not match semantic identity")
        object.__setattr__(self, "execution_id", expected)
        return self

    def semantic_payload(self) -> dict[str, object]:
        return self.model_dump(mode="json", exclude={"execution_id"})

    @property
    def semantic_id(self) -> str:
        return derived_id("p10b-execution", self.semantic_payload())

    @property
    def content_hash(self) -> str:
        return content_hash(self)


class P10BNotebookSpec(FrozenModel):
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


class P10BPlan(FrozenModel):
    schema_version: Literal["math-p10b-correspondence-plan-v1"] = (
        "math-p10b-correspondence-plan-v1"
    )
    plan_id: str = ""
    investigation_id: str
    title: str
    spec_path: str
    spec_sha256: str
    corpus_path: str
    corpus_sha256: str
    toolchain: P10BToolPins
    sources: tuple[P10BSourcePin, ...]
    protected_artifacts: tuple[P10BProtectedArtifact, ...]
    notebook: P10BNotebookSpec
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
    def _closure(self) -> P10BPlan:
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
        return derived_id("p10b-plan", self.semantic_payload())

    @property
    def content_hash(self) -> str:
        return content_hash(self)

    def source(self, source_id: str) -> P10BSourcePin:
        for item in self.sources:
            if item.source_id == source_id:
                return item
        raise P10BError(f"unknown source {source_id}")


class P10BQualificationIndex(FrozenModel):
    schema_version: Literal["math-p10b-qualification-index-v1"] = (
        "math-p10b-qualification-index-v1"
    )
    index_id: str = ""
    classification: Literal["concrete-real-model-bridge-qualification"] = (
        "concrete-real-model-bridge-qualification"
    )
    plan_id: str
    plan_content_hash: str
    spec_id: str
    spec_content_hash: str
    corpus_id: str
    corpus_content_hash: str
    p10a_reference: dict[str, str]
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
    limitations: tuple[str, str]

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
    def _closure(self) -> P10BQualificationIndex:
        expected = self.semantic_id
        if self.index_id and self.index_id != expected:
            raise ValueError("index_id does not match semantic identity")
        object.__setattr__(self, "index_id", expected)
        return self

    def semantic_payload(self) -> dict[str, object]:
        return self.model_dump(mode="json", exclude={"index_id"})

    @property
    def semantic_id(self) -> str:
        return derived_id("p10b-qualification-index", self.semantic_payload())

    @property
    def content_hash(self) -> str:
        return content_hash(self)


class P10BBundleOwner(FrozenModel):
    schema_version: Literal["math-p10b-bundle-owner-v1"] = "math-p10b-bundle-owner-v1"
    owned_files: tuple[str, ...]
    classification: Literal["P10-B concrete real-model bridge bundle"] = (
        "P10-B concrete real-model bridge bundle"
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
        if "p10b-bundle-owner.json" in value:
            raise ValueError("owner manifest must be self-excluding")
        return value


def load_model(path, model, label: str):
    try:
        return model.model_validate_json(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise P10BError(f"cannot load {label} {path}: {exc}") from exc


__all__ = [
    "P10B_CONTRACT_LAWS",
    "P10B_GAMMA_BINDING",
    "P10B_LEAN_CARRIER",
    "P10B_OPERATIONS",
    "P10B_OPERATION_MAPPING",
    "P10B_ORDERED_FIELD_LAWS",
    "P10B_PHYSICAL_BINDING",
    "P10B_RELATIONS",
    "P10B_RELATION_MAPPING",
    "P10B_ROCQ_CARRIER",
    "P10B_SQRT_LAWS",
    "P10AAcceptedCertificateId",
    "P10AAcceptedCorpusId",
    "P10AAcceptedIndexId",
    "P10AAcceptedMappingId",
    "P10AAcceptedNotebookSha",
    "P10AAcceptedPlanId",
    "P10AAcceptedReference",
    "P10AAcceptedSpecId",
    "P10AAcceptedVectorId",
    "P10BBundleOwner",
    "P10BCertificate",
    "P10BClaim",
    "P10BClassification",
    "P10BCommand",
    "P10BControl",
    "P10BControlSpec",
    "P10BCorpus",
    "P10BError",
    "P10BExecutionRecord",
    "P10BFrozenMapping",
    "P10BInterpretation",
    "P10BKernelStanding",
    "P10BLayer",
    "P10BMappingRecord",
    "P10BNotebookSpec",
    "P10BObligation",
    "P10BObservedToolchain",
    "P10BPlan",
    "P10BPositiveCase",
    "P10BProtectedArtifact",
    "P10BQualificationIndex",
    "P10BSharedSpec",
    "P10BSourceManifest",
    "P10BSourcePin",
    "P10BSourceRecord",
    "P10BStatus",
    "P10BTargetBinding",
    "P10BToolPins",
    "P10BValidationVector",
    "load_model",
]
