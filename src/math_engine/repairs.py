"""Strict P7 contracts for counterexample-guided claim repair.

The repair layer operates on a project-authored refuted claim. It never edits
the original claim, never rewrites P6 evidence, and never records acceptance.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Literal

from pydantic import Field, field_validator, model_validator

from math_engine.canonical import (
    content_hash,
    derived_id,
    is_sha256,
    safe_relative_path,
)
from math_engine.dossiers import ConclusionStatus
from math_engine.models import Claim, FrozenModel
from math_engine.notebook_plans import NotebookExecutionPolicy
from math_engine.reconstruction import KernelDependencyRecord, KernelSystemAudit
from math_engine.statement_ast import (
    Num,
    Rel,
    StatementParseError,
    Theorem,
    canonical_dict,
    parse_signature,
)

TARGET_CLAIM_ID = "pythagorean-all-triangles-2d"
TARGET_CLAIM_VERSION = "1.0.0"
TARGET_CLAIM_FINGERPRINT = "4273e2c741ad646c0605e191fa11e044a77ed4c62ae82a3c3f9d083411d543d1"
MODERN_CLAIM_ID = "pythagorean-coordinate-2d"
MODERN_CLAIM_VERSION = "1.0.0"
MODERN_CLAIM_FINGERPRINT = "dc58408c99bf7ebb678ac98b3fb70761a273835a21cb424f62db3a4cfef1ac6b"
P6_MODERN_CLAIM_FINGERPRINT = MODERN_CLAIM_FINGERPRINT
HISTORICAL_CLAIM_ID = "euclid-elements-i47"
HISTORICAL_CLAIM_VERSION = "2.0.0"
HISTORICAL_CLAIM_FINGERPRINT = "fd0fb38ad870dee2f3e77a0cbcab20e48a8f8701687ea0caae9d56e8b2ca50d4"
CANDIDATE_A_KEY = "candidate-a-assumption"
CANDIDATE_B_KEY = "candidate-b-conclusion"
CANDIDATE_C_KEY = "candidate-c-vacuous"
CONTROL_KEY = "overfit-control"
CANDIDATE_KEYS = (CANDIDATE_A_KEY, CANDIDATE_B_KEY, CANDIDATE_C_KEY)
CANDIDATE_A_CLAIM_ID = MODERN_CLAIM_ID
CANDIDATE_A_CLAIM_VERSION = MODERN_CLAIM_VERSION
CANDIDATE_A_CLAIM_FINGERPRINT = MODERN_CLAIM_FINGERPRINT
CANDIDATE_B_CLAIM_ID = "squared-distance-decomposition-2d"
CANDIDATE_C_CLAIM_ID = "pythagorean-vacuous-premise-2d"
OVERFIT_CONTROL_CLAIM_ID = "pythagorean-dot-not-one-overfit-2d"
P6_INDEX_ID = (
    "p6-qualification-index-5f529257ec050bf14a92599f18bc04e0ee5b517e8c6038ff92a764654da837ef"
)
P6_CANONICAL_EXECUTED_SHA256 = "d406f9247dce55f500c7e990817b572b4133a83aa35ddb457b88083256aa9941"
P6_RECONSTRUCTION_ID = (
    "p6-reconstruction-ef6b9c230d0be249cb62d38c6970782f4ebae466bd57bcc155fb22ddce017a83"
)
P6_PLAN_ID = (
    "p6-reconstruction-plan-8ff255766300829a976b429a28d0aeb1261f6c4389eae6c0780f5232316f938d"
)
P6_KERNEL_AUDIT_ID = (
    "p6-kernel-statement-audit-e9752d14a548ccbb5bb84a4fa0e0179e850a22a9887ee3b1a839bf754a457355"
)
P6_MODERN_DOSSIER_ID = "dossier-3177ed8a258307c6c55e3efd7ea28d2a5d6317da39c5fe9f2a5fd21ae1b3d6be"
P6_TARGET_DOSSIER_ID = "dossier-37254722e9020ee91214a22d375795d4e9c478ef19f5008d7cfa6523c8eb5976"
P6_TARGET_CLAIM_PATH = (
    "experiments/external/euclid-i47/reconstruction/pythagorean-all-triangles.claim.json"
)
P6_MODERN_CLAIM_PATH = (
    "experiments/external/euclid-i47/reconstruction/pythagorean-coordinate.claim.json"
)
P6_PLAN_PATH = "experiments/external/euclid-i47/reconstruction/qualification-plan.json"
P6_HISTORICAL_CLAIM_PATH = "experiments/external/euclid-i47/source-claim.json"


class RepairContractError(ValueError):
    """Raised when a P7 repair record cannot be qualified safely."""


class RepairCounterexample(FrozenModel):
    assignment: dict[str, str]
    residual_convention: str
    dot: str
    residual: str
    validation: str
    limitations: tuple[str, ...] = ()

    @field_validator("assignment")
    @classmethod
    def _assignment(cls, value: dict[str, str]) -> dict[str, str]:
        expected = {"a_x", "a_y", "b_x", "b_y", "c_x", "c_y"}
        if set(value) != expected:
            raise ValueError("counterexample must assign exactly six coordinates")
        for item in value.values():
            if not item.strip():
                raise ValueError("counterexample coordinates must be non-empty")
        return dict(sorted(value.items()))

    @field_validator("residual_convention", "dot", "residual", "validation")
    @classmethod
    def _non_empty(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("counterexample fields must be non-empty")
        return value


class RepairTargetReference(FrozenModel):
    schema_version: Literal["math-p7-target-reference-v1"] = "math-p7-target-reference-v1"
    target_reference_id: str = ""
    target_claim: Claim
    target_claim_path: str
    target_claim_sha256: str
    target_claim_id: str
    target_claim_version: str
    target_claim_fingerprint: str
    target_dossier_id: str
    target_origin: Literal["project_authored_negative_control"] = (
        "project_authored_negative_control"
    )
    refutation_result_ids: tuple[str, ...]
    counterexample: RepairCounterexample
    p6_index_id: str
    p6_canonical_executed_sha256: str
    p6_reconstruction_id: str
    p6_plan_id: str
    p6_kernel_audit_id: str
    p6_modern_claim_id: str
    p6_modern_claim_fingerprint: str
    p6_modern_dossier_id: str
    source_ids: tuple[str, ...] = ()
    historical_claim_id: str = HISTORICAL_CLAIM_ID
    historical_claim_fingerprint: str = HISTORICAL_CLAIM_FINGERPRINT
    limitations: tuple[str, ...] = ()
    provenance: tuple[str, ...] = ()

    @field_validator("target_claim_path")
    @classmethod
    def _path(cls, value: str) -> str:
        return safe_relative_path(value)

    @field_validator(
        "target_claim_sha256",
        "target_claim_fingerprint",
        "p6_canonical_executed_sha256",
        "p6_modern_claim_fingerprint",
        "historical_claim_fingerprint",
    )
    @classmethod
    def _hash(cls, value: str) -> str:
        if not is_sha256(value):
            raise ValueError("target reference hashes must be lowercase SHA-256")
        return value

    @field_validator(
        "target_dossier_id",
        "p6_index_id",
        "p6_reconstruction_id",
        "p6_plan_id",
        "p6_kernel_audit_id",
        "p6_modern_claim_id",
        "p6_modern_dossier_id",
        "target_claim_id",
        "target_claim_version",
        "historical_claim_id",
    )
    @classmethod
    def _non_empty(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("target reference identity fields must be non-empty")
        return value

    @field_validator("refutation_result_ids")
    @classmethod
    def _result_ids(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if len(value) < 2 or len(value) != len(set(value)):
            raise ValueError("target reference needs unique refutation result IDs")
        return value

    @model_validator(mode="after")
    def _closure(self) -> RepairTargetReference:
        if self.target_claim.claim_id != self.target_claim_id:
            raise ValueError("target claim ID mismatch")
        if self.target_claim.version != self.target_claim_version:
            raise ValueError("target claim version mismatch")
        if self.target_claim.fingerprint != self.target_claim_fingerprint:
            raise ValueError("target claim fingerprint mismatch")
        if self.target_claim_fingerprint != TARGET_CLAIM_FINGERPRINT:
            raise ValueError("P7 must target the fixed P6 refuted claim")
        if self.target_claim_id != TARGET_CLAIM_ID or self.target_claim_version != (
            TARGET_CLAIM_VERSION
        ):
            raise ValueError("P7 target claim identity changed")
        if self.target_origin != "project_authored_negative_control":
            raise ValueError("P7 target must be a project-authored negative control")
        if self.target_dossier_id != P6_TARGET_DOSSIER_ID:
            raise ValueError("P6 target dossier changed")
        if self.p6_index_id != P6_INDEX_ID:
            raise ValueError("P6 index changed")
        if self.p6_canonical_executed_sha256 != P6_CANONICAL_EXECUTED_SHA256:
            raise ValueError("P6 canonical notebook hash changed")
        if self.p6_reconstruction_id != P6_RECONSTRUCTION_ID:
            raise ValueError("P6 reconstruction changed")
        if self.p6_plan_id != P6_PLAN_ID:
            raise ValueError("P6 plan changed")
        if self.p6_kernel_audit_id != P6_KERNEL_AUDIT_ID:
            raise ValueError("P6 kernel audit changed")
        if self.p6_modern_claim_id != MODERN_CLAIM_ID:
            raise ValueError("P6 modern claim ID changed")
        if self.p6_modern_claim_fingerprint != MODERN_CLAIM_FINGERPRINT:
            raise ValueError("P6 modern claim fingerprint changed")
        if self.p6_modern_dossier_id != P6_MODERN_DOSSIER_ID:
            raise ValueError("P6 modern dossier changed")
        if self.historical_claim_fingerprint != HISTORICAL_CLAIM_FINGERPRINT:
            raise ValueError("historical claim fingerprint changed")
        if self.counterexample.residual != "-2":
            raise ValueError("P6 seed counterexample residual must remain -2")
        expected = self.semantic_id
        if self.target_reference_id and self.target_reference_id != expected:
            raise ValueError("target_reference_id does not match semantic identity")
        object.__setattr__(self, "target_reference_id", expected)
        return self

    def semantic_payload(self) -> dict[str, object]:
        return self.model_dump(mode="json", exclude={"target_reference_id"})

    @property
    def semantic_id(self) -> str:
        return derived_id("p7-target-reference", self.semantic_payload())

    @property
    def content_hash(self) -> str:
        return content_hash(self)


def _expr_dict(expression) -> dict[str, object]:
    return canonical_dict(Theorem((), (), expression))["conclusion"]  # type: ignore[arg-type]


def _expr_key(expression) -> str:
    return json.dumps(_expr_dict(expression), sort_keys=True, separators=(",", ":"))


def _parse_claim(claim: Claim):
    try:
        return parse_signature(claim.canonical_formulation)
    except StatementParseError as exc:
        raise RepairContractError(
            f"claim {claim.claim_id}@{claim.version} is outside the restricted parser: {exc}"
        ) from exc


def _contains_zero_equals_one(hypotheses) -> bool:
    for item in hypotheses:
        if isinstance(item, Rel) and item.op == "=":
            left, right = item.left, item.right
            if (
                isinstance(left, Num)
                and isinstance(right, Num)
                and left.value == 0
                and right.value == 1
            ):
                return True
    return False


def _binder_key(binder) -> tuple[str, str]:
    return binder.name, binder.domain


class SemanticClaimDelta(FrozenModel):
    schema_version: Literal["math-p7-semantic-delta-v1"] = "math-p7-semantic-delta-v1"
    delta_id: str = ""
    before_fingerprint: str
    after_fingerprint: str
    repair_kind: Literal["assumption_narrowing", "conclusion_correction", "vacuous_premise"]
    statement_relationship: Literal["narrowed", "corrected_conclusion", "inconsistent_premise"]
    changed_binders: tuple[str, ...] = ()
    assumptions_added: tuple[str, ...] = ()
    assumptions_removed: tuple[str, ...] = ()
    assumptions_changed: tuple[str, ...] = ()
    conclusion_changed: bool
    domain_changed: bool
    definitions_changed: tuple[str, ...] = ()
    vacuous_premise: bool
    method: Literal["restricted_statement_parser_v1"] = "restricted_statement_parser_v1"
    limitations: tuple[str, ...] = ()

    @field_validator("before_fingerprint", "after_fingerprint")
    @classmethod
    def _hash(cls, value: str) -> str:
        if not is_sha256(value):
            raise ValueError("semantic delta fingerprints must be SHA-256")
        return value

    @model_validator(mode="after")
    def _closure(self) -> SemanticClaimDelta:
        if self.before_fingerprint == self.after_fingerprint:
            raise ValueError("a repair must change the exact claim fingerprint")
        if self.repair_kind == "assumption_narrowing":
            if self.conclusion_changed or self.domain_changed or self.vacuous_premise:
                raise ValueError("assumption narrowing must preserve the conclusion")
            if not self.assumptions_added:
                raise ValueError("assumption narrowing must add a hypothesis")
            if self.assumptions_removed or self.assumptions_changed:
                raise ValueError("assumption narrowing may not replace hypotheses")
            if self.statement_relationship != "narrowed":
                raise ValueError("assumption repair relationship mismatch")
        elif self.repair_kind == "conclusion_correction":
            if not self.conclusion_changed or self.domain_changed:
                raise ValueError("conclusion correction must preserve the domain")
            if self.assumptions_added or self.assumptions_removed or self.assumptions_changed:
                raise ValueError("conclusion correction may not change hypotheses")
            if self.vacuous_premise:
                raise ValueError("conclusion correction is not vacuous")
            if self.statement_relationship != "corrected_conclusion":
                raise ValueError("conclusion repair relationship mismatch")
        elif self.repair_kind == "vacuous_premise":
            if self.conclusion_changed or self.domain_changed:
                raise ValueError("vacuous repair must preserve the conclusion")
            if not self.vacuous_premise:
                raise ValueError("vacuous repair must add an inconsistent premise")
            if not self.assumptions_added:
                raise ValueError("vacuous repair must add a hypothesis")
            if self.assumptions_removed or self.assumptions_changed:
                raise ValueError("vacuous repair may not replace hypotheses")
            if self.statement_relationship != "inconsistent_premise":
                raise ValueError("vacuous repair relationship mismatch")
        expected = self.semantic_id
        if self.delta_id and self.delta_id != expected:
            raise ValueError("delta_id does not match semantic identity")
        object.__setattr__(self, "delta_id", expected)
        return self

    def semantic_payload(self) -> dict[str, object]:
        return self.model_dump(mode="json", exclude={"delta_id"})

    @property
    def semantic_id(self) -> str:
        return derived_id("p7-semantic-delta", self.semantic_payload())

    @property
    def content_hash(self) -> str:
        return content_hash(self)


def compute_semantic_delta(
    target: Claim,
    candidate: Claim,
    repair_kind: Literal["assumption_narrowing", "conclusion_correction", "vacuous_premise"],
) -> SemanticClaimDelta:
    if target.fingerprint == candidate.fingerprint:
        raise RepairContractError("a repair candidate must be a distinct claim")
    before = _parse_claim(target)
    after = _parse_claim(candidate)
    before_binders = tuple(_binder_key(item) for item in before.theorem.binders)
    after_binders = tuple(_binder_key(item) for item in after.theorem.binders)
    changed_binders = tuple(
        sorted(
            name
            for index, (old, new) in enumerate(zip(before_binders, after_binders, strict=False))
            if old != new
            for name in [old[0]]
        )
    )
    if len(before_binders) != len(after_binders):
        longer = after_binders if len(after_binders) > len(before_binders) else before_binders
        changed_binders = tuple(sorted({*changed_binders, *(item[0] for item in longer)}))
    before_hypotheses = {_expr_key(item) for item in before.theorem.hypotheses}
    after_hypotheses = {_expr_key(item) for item in after.theorem.hypotheses}
    added = tuple(sorted(after_hypotheses - before_hypotheses))
    removed = tuple(sorted(before_hypotheses - after_hypotheses))
    conclusion_before = json.dumps(
        _expr_dict(before.theorem.conclusion), sort_keys=True, separators=(",", ":")
    )
    conclusion_after = json.dumps(
        _expr_dict(after.theorem.conclusion), sort_keys=True, separators=(",", ":")
    )
    conclusion_changed = conclusion_before != conclusion_after
    domain_changed = changed_binders != () or target.domain != candidate.domain
    definitions_changed = tuple(
        sorted(
            {
                key
                for key in set(target.definitions) | set(candidate.definitions)
                if target.definitions.get(key) != candidate.definitions.get(key)
            }
        )
    )
    vacuous = _contains_zero_equals_one(after.theorem.hypotheses)
    if vacuous:
        relationship = "inconsistent_premise"
    elif conclusion_changed:
        relationship = "corrected_conclusion"
    else:
        relationship = "narrowed"
    return SemanticClaimDelta(
        delta_id="",
        before_fingerprint=target.fingerprint,
        after_fingerprint=candidate.fingerprint,
        repair_kind=repair_kind,
        statement_relationship=relationship,
        changed_binders=changed_binders,
        assumptions_added=added,
        assumptions_removed=removed,
        assumptions_changed=(),
        conclusion_changed=conclusion_changed,
        domain_changed=domain_changed,
        definitions_changed=definitions_changed,
        vacuous_premise=vacuous,
        limitations=(
            "The delta is computed by the restricted statement parser, not by "
            "a general logical equivalence checker.",
            "Metadata-level domain/definition differences are reported "
            "separately from parsed binders and hypotheses.",
        ),
    )


class ClaimRepairProposal(FrozenModel):
    schema_version: Literal["math-p7-repair-proposal-v1"] = "math-p7-repair-proposal-v1"
    proposal_id: str = ""
    candidate_key: Literal[
        "candidate-a-assumption",
        "candidate-b-conclusion",
        "candidate-c-vacuous",
    ]
    target_reference_id: str
    target_claim: Claim
    candidate_claim: Claim
    candidate_claim_id: str
    candidate_claim_version: str
    candidate_claim_fingerprint: str
    repair_kind: Literal["assumption_narrowing", "conclusion_correction", "vacuous_premise"]
    semantic_delta: SemanticClaimDelta
    defect_diagnosis: str
    repair_rationale: str
    evidence_obligations: tuple[str, ...]
    non_vacuity_obligations: tuple[str, ...]
    counterexample_obligations: tuple[str, ...]
    correspondence_obligations: tuple[str, ...]
    status: Literal["proposed"] = "proposed"
    project_acceptance: Literal["not_claimed"] = "not_claimed"
    author_acceptance: Literal["not_claimed"] = "not_claimed"
    publisher_acceptance: Literal["not_claimed"] = "not_claimed"
    limitations: tuple[str, ...] = ()
    provenance: tuple[str, ...] = ()

    @field_validator("candidate_claim_fingerprint")
    @classmethod
    def _hash(cls, value: str) -> str:
        if not is_sha256(value):
            raise ValueError("candidate claim fingerprint must be SHA-256")
        return value

    @field_validator("target_reference_id", "candidate_claim_id", "candidate_claim_version")
    @classmethod
    def _non_empty(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("proposal identity fields must be non-empty")
        return value

    @field_validator(
        "evidence_obligations",
        "non_vacuity_obligations",
        "counterexample_obligations",
        "correspondence_obligations",
        "defect_diagnosis",
        "repair_rationale",
    )
    @classmethod
    def _text(cls, value):
        if isinstance(value, tuple):
            if not value or any(not item.strip() for item in value):
                raise ValueError("proposal obligation lists must be non-empty")
            return value
        if not value.strip():
            raise ValueError("proposal text fields must be non-empty")
        return value

    @model_validator(mode="after")
    def _closure(self) -> ClaimRepairProposal:
        if self.target_claim.claim_id == self.candidate_claim.claim_id:
            raise ValueError("repair candidate must use a distinct claim identity")
        if self.candidate_claim.claim_id != self.candidate_claim_id:
            raise ValueError("candidate claim ID mismatch")
        if self.candidate_claim.version != self.candidate_claim_version:
            raise ValueError("candidate claim version mismatch")
        if self.candidate_claim.fingerprint != self.candidate_claim_fingerprint:
            raise ValueError("candidate claim fingerprint mismatch")
        expected = compute_semantic_delta(self.target_claim, self.candidate_claim, self.repair_kind)
        if expected != self.semantic_delta:
            raise ValueError("supplied semantic delta is not the computed delta")
        expected_id = self.semantic_id
        if self.proposal_id and self.proposal_id != expected_id:
            raise ValueError("proposal_id does not match semantic identity")
        object.__setattr__(self, "proposal_id", expected_id)
        return self

    def semantic_payload(self) -> dict[str, object]:
        return self.model_dump(mode="json", exclude={"proposal_id"})

    @property
    def semantic_id(self) -> str:
        return derived_id("p7-repair-proposal", self.semantic_payload())

    @property
    def content_hash(self) -> str:
        return content_hash(self)


class RepairKernelStatementAudit(FrozenModel):
    schema_version: Literal["math-p7-kernel-statement-audit-v1"] = (
        "math-p7-kernel-statement-audit-v1"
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
            raise ValueError("P7 audit claim fingerprint must be SHA-256")
        return value

    @model_validator(mode="after")
    def _closure(self) -> RepairKernelStatementAudit:
        systems = [item.system for item in self.systems]
        if len(systems) != len(set(systems)):
            raise ValueError("P7 audit systems must be unique")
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
            raise ValueError("P7 audit status does not match system precedence")
        expected_id = self.semantic_id
        if self.audit_id and self.audit_id != expected_id:
            raise ValueError("P7 audit_id does not match semantic identity")
        object.__setattr__(self, "audit_id", expected_id)
        return self

    def semantic_payload(self) -> dict[str, object]:
        return self.model_dump(mode="json", exclude={"audit_id"})

    @property
    def semantic_id(self) -> str:
        return derived_id("p7-kernel-statement-audit", self.semantic_payload())

    @property
    def content_hash(self) -> str:
        return content_hash(self)


class RepairKernelDependencies(FrozenModel):
    schema_version: Literal["math-p7-kernel-dependencies-v1"] = "math-p7-kernel-dependencies-v1"
    dependencies_id: str = ""
    claim_fingerprint: str
    systems: tuple[KernelDependencyRecord, ...]
    limitations: tuple[str, ...] = ()

    @field_validator("claim_fingerprint")
    @classmethod
    def _hash(cls, value: str) -> str:
        if not is_sha256(value):
            raise ValueError("P7 dependency fingerprint must be SHA-256")
        return value

    @model_validator(mode="after")
    def _id(self) -> RepairKernelDependencies:
        systems = [item.system for item in self.systems]
        if len(systems) != len(set(systems)):
            raise ValueError("P7 dependency systems must be unique")
        expected = self.semantic_id
        if self.dependencies_id and self.dependencies_id != expected:
            raise ValueError("P7 dependencies_id does not match semantic identity")
        object.__setattr__(self, "dependencies_id", expected)
        return self

    def semantic_payload(self) -> dict[str, object]:
        return self.model_dump(mode="json", exclude={"dependencies_id"})

    @property
    def semantic_id(self) -> str:
        return derived_id("p7-kernel-dependencies", self.semantic_payload())

    @property
    def content_hash(self) -> str:
        return content_hash(self)


class RepairP6Requirements(FrozenModel):
    p6_plan_path: str
    p6_index_id: str
    p6_canonical_executed_sha256: str
    p6_reconstruction_id: str
    p6_kernel_audit_id: str
    historical_claim_path: str
    historical_claim_fingerprint: str
    target_claim_path: str
    target_claim_fingerprint: str
    modern_claim_path: str
    modern_claim_fingerprint: str
    target_dossier_id: str
    modern_dossier_id: str

    @field_validator(
        "p6_plan_path",
        "historical_claim_path",
        "target_claim_path",
        "modern_claim_path",
    )
    @classmethod
    def _path(cls, value: str) -> str:
        return safe_relative_path(value)

    @field_validator(
        "p6_canonical_executed_sha256",
        "historical_claim_fingerprint",
        "target_claim_fingerprint",
        "modern_claim_fingerprint",
    )
    @classmethod
    def _hash(cls, value: str) -> str:
        if not is_sha256(value):
            raise ValueError("P6 requirement hashes must be SHA-256")
        return value

    @model_validator(mode="after")
    def _pins(self) -> RepairP6Requirements:
        if self.p6_index_id != P6_INDEX_ID:
            raise ValueError("P6 index pin changed")
        if self.p6_canonical_executed_sha256 != P6_CANONICAL_EXECUTED_SHA256:
            raise ValueError("P6 canonical notebook pin changed")
        if self.p6_reconstruction_id != P6_RECONSTRUCTION_ID:
            raise ValueError("P6 reconstruction pin changed")
        if self.p6_kernel_audit_id != P6_KERNEL_AUDIT_ID:
            raise ValueError("P6 kernel audit pin changed")
        if self.historical_claim_fingerprint != HISTORICAL_CLAIM_FINGERPRINT:
            raise ValueError("historical claim pin changed")
        if self.target_claim_fingerprint != TARGET_CLAIM_FINGERPRINT:
            raise ValueError("target claim pin changed")
        if self.modern_claim_fingerprint != MODERN_CLAIM_FINGERPRINT:
            raise ValueError("modern claim pin changed")
        if self.target_dossier_id != P6_TARGET_DOSSIER_ID:
            raise ValueError("target dossier pin changed")
        if self.modern_dossier_id != P6_MODERN_DOSSIER_ID:
            raise ValueError("modern dossier pin changed")
        return self


class RepairFormalAuditBinding(FrozenModel):
    candidate_key: Literal["candidate-b-conclusion", "candidate-c-vacuous"]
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
            raise ValueError("formal audit source hash must be SHA-256")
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


class RepairProposalBinding(FrozenModel):
    candidate_key: Literal[
        "candidate-a-assumption",
        "candidate-b-conclusion",
        "candidate-c-vacuous",
    ]
    proposal_path: str
    expected_proposal_id: str

    @field_validator("proposal_path")
    @classmethod
    def _path(cls, value: str) -> str:
        return safe_relative_path(value)

    @field_validator("expected_proposal_id")
    @classmethod
    def _non_empty(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("expected proposal ID must be non-empty")
        return value


class RepairPlan(FrozenModel):
    schema_version: Literal["math-p7-repair-plan-v1"] = "math-p7-repair-plan-v1"
    plan_id: str = ""
    investigation_id: str
    target_reference_path: str
    expected_target_reference_id: str
    proposal_bindings: tuple[RepairProposalBinding, ...]
    p6: RepairP6Requirements
    case_manifest_path: str
    expected_case_manifest_id: str
    dossier_plan_path: str
    expected_dossier_plan_id: str
    notebook_plan_path: str
    expected_notebook_plan_id: str
    formal_audits: tuple[RepairFormalAuditBinding, ...]
    required_candidate_keys: tuple[
        Literal[
            "candidate-a-assumption",
            "candidate-b-conclusion",
            "candidate-c-vacuous",
        ],
        ...,
    ] = CANDIDATE_KEYS
    limitations: tuple[str, ...] = ()
    provenance: tuple[str, ...] = ()

    @field_validator(
        "investigation_id",
        "expected_target_reference_id",
        "expected_case_manifest_id",
        "expected_dossier_plan_id",
        "expected_notebook_plan_id",
    )
    @classmethod
    def _non_empty(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("repair plan identity fields must be non-empty")
        return value

    @field_validator(
        "target_reference_path",
        "case_manifest_path",
        "dossier_plan_path",
        "notebook_plan_path",
    )
    @classmethod
    def _path(cls, value: str) -> str:
        return safe_relative_path(value)

    @model_validator(mode="after")
    def _closure(self) -> RepairPlan:
        keys = [item.candidate_key for item in self.proposal_bindings]
        if len(keys) != len(set(keys)):
            raise ValueError("proposal candidate keys must be unique")
        if set(keys) != set(CANDIDATE_KEYS):
            raise ValueError("repair plan must bind all three candidates")
        if set(self.required_candidate_keys) != set(CANDIDATE_KEYS):
            raise ValueError("repair plan must require all three candidates")
        paths = [item.proposal_path for item in self.proposal_bindings]
        if len(paths) != len(set(paths)):
            raise ValueError("proposal paths must be unique")
        systems = [(item.candidate_key, item.system) for item in self.formal_audits]
        if len(systems) != len(set(systems)):
            raise ValueError("formal audit bindings must be unique")
        expected = {
            (key, system)
            for key in ("candidate-b-conclusion", "candidate-c-vacuous")
            for system in ("lean4", "rocq")
        }
        if set(systems) != expected:
            raise ValueError("formal audits must bind Lean and Rocq for B and C")
        expected_id = self.semantic_id
        if self.plan_id and self.plan_id != expected_id:
            raise ValueError("plan_id does not match semantic identity")
        object.__setattr__(self, "plan_id", expected_id)
        return self

    def semantic_payload(self) -> dict[str, object]:
        return self.model_dump(mode="json", exclude={"plan_id"})

    @property
    def semantic_id(self) -> str:
        return derived_id("p7-repair-plan", self.semantic_payload())

    @property
    def content_hash(self) -> str:
        return content_hash(self)


class RepairNotebookPlan(FrozenModel):
    schema_version: Literal["math-p7-notebook-plan-v1"] = "math-p7-notebook-plan-v1"
    notebook_plan_id: str = ""
    investigation_id: str
    title: str
    subtitle: str
    output_filename: str = "math-val01-p7.ipynb"
    execution_policy: NotebookExecutionPolicy = Field(default_factory=NotebookExecutionPolicy)
    limitations: tuple[str, ...] = ()
    provenance: tuple[str, ...] = ()

    @field_validator("investigation_id", "title", "subtitle")
    @classmethod
    def _non_empty(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("P7 notebook plan fields must be non-empty")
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
            raise ValueError("P7 notebook output must be a bare .ipynb filename")
        return value

    @model_validator(mode="after")
    def _id(self) -> RepairNotebookPlan:
        expected = self.semantic_id
        if self.notebook_plan_id and self.notebook_plan_id != expected:
            raise ValueError("notebook_plan_id does not match semantic identity")
        object.__setattr__(self, "notebook_plan_id", expected)
        return self

    def semantic_payload(self) -> dict[str, object]:
        return self.model_dump(mode="json", exclude={"notebook_plan_id"})

    @property
    def semantic_id(self) -> str:
        return derived_id("p7-notebook-plan", self.semantic_payload())

    @property
    def content_hash(self) -> str:
        return content_hash(self)


PremiseStanding = Literal[
    "satisfiable", "unsatisfiable", "not_applicable", "unknown", "not_evaluated"
]
NonVacuityStanding = Literal["satisfied", "failed", "inconclusive", "not_evaluated"]
SeedDisposition = Literal[
    "excluded_by_valid_side_condition",
    "satisfies_corrected_identity",
    "excluded_vacuously",
    "not_evaluated",
]
RepairEligibility = Literal[
    "mathematically_qualified_candidate",
    "rejected_vacuous",
    "rejected_by_counterexample",
    "inconclusive",
    "not_evaluated",
]
FreshCounterexampleStatus = Literal["none_found", "refuted", "unknown", "not_run", "not_applicable"]


class RepairKernelDependenciesIndex(FrozenModel):
    schema_version: Literal["math-p7-kernel-dependencies-index-v1"] = (
        "math-p7-kernel-dependencies-index-v1"
    )
    dependencies_index_id: str = ""
    dependencies: tuple[RepairKernelDependencies, ...]

    @model_validator(mode="after")
    def _closure(self) -> RepairKernelDependenciesIndex:
        fingerprints = [item.claim_fingerprint for item in self.dependencies]
        if len(fingerprints) != len(set(fingerprints)):
            raise ValueError("dependency index claim fingerprints must be unique")
        expected = self.semantic_id
        if self.dependencies_index_id and self.dependencies_index_id != expected:
            raise ValueError("dependencies_index_id does not match semantic identity")
        object.__setattr__(self, "dependencies_index_id", expected)
        return self

    def semantic_payload(self) -> dict[str, object]:
        return self.model_dump(mode="json", exclude={"dependencies_index_id"})

    @property
    def semantic_id(self) -> str:
        return derived_id("p7-kernel-dependencies-index", self.semantic_payload())

    @property
    def content_hash(self) -> str:
        return content_hash(self)


class PremiseSatisfiability(FrozenModel):
    schema_version: Literal["math-p7-premise-satisfiability-v1"] = (
        "math-p7-premise-satisfiability-v1"
    )
    premise_id: str = ""
    candidate_key: Literal[
        "candidate-a-assumption",
        "candidate-b-conclusion",
        "candidate-c-vacuous",
    ]
    standing: PremiseStanding
    result_ids: tuple[str, ...] = ()
    witness: dict[str, str] = Field(default_factory=dict)
    limitations: tuple[str, ...] = ()
    provenance: tuple[str, ...] = ()

    @model_validator(mode="after")
    def _closure(self) -> PremiseSatisfiability:
        if self.standing == "satisfiable" and not self.witness:
            raise ValueError("satisfiable premise needs a witness")
        if self.standing == "unsatisfiable" and not self.result_ids:
            raise ValueError("unsatisfiable premise needs a result ID")
        if self.standing == "not_applicable" and (self.result_ids or self.witness):
            raise ValueError("not-applicable premise cannot carry evidence")
        expected = self.semantic_id
        if self.premise_id and self.premise_id != expected:
            raise ValueError("premise_id does not match semantic identity")
        object.__setattr__(self, "premise_id", expected)
        return self

    def semantic_payload(self) -> dict[str, object]:
        return self.model_dump(mode="json", exclude={"premise_id"})

    @property
    def semantic_id(self) -> str:
        return derived_id("p7-premise-satisfiability", self.semantic_payload())

    @property
    def content_hash(self) -> str:
        return content_hash(self)


class RepairEvaluation(FrozenModel):
    schema_version: Literal["math-p7-repair-evaluation-v1"] = "math-p7-repair-evaluation-v1"
    evaluation_id: str = ""
    proposal_id: str
    candidate_key: Literal[
        "candidate-a-assumption",
        "candidate-b-conclusion",
        "candidate-c-vacuous",
    ]
    repair_kind: Literal["assumption_narrowing", "conclusion_correction", "vacuous_premise"]
    candidate_claim_id: str
    candidate_claim_version: str
    candidate_claim_fingerprint: str
    mathematical_dossier_id: str
    mathematical_dossier_content_hash: str
    mathematical_conclusion: ConclusionStatus
    kernel_statement_audit_ids: tuple[str, ...]
    premise_satisfiability: PremiseStanding
    premise_satisfiability_result_ids: tuple[str, ...] = ()
    seed_counterexample_disposition: SeedDisposition
    fresh_counterexample_status: FreshCounterexampleStatus
    fresh_counterexample_result_id: str | None = None
    non_vacuity_standing: NonVacuityStanding
    repair_eligibility: RepairEligibility
    unresolved_obligations: tuple[str, ...] = ()
    prohibited_inferences: tuple[str, ...] = ()
    limitations: tuple[str, ...] = ()
    provenance: tuple[str, ...] = ()

    @field_validator("candidate_claim_fingerprint", "mathematical_dossier_content_hash")
    @classmethod
    def _hash(cls, value: str) -> str:
        if not is_sha256(value):
            raise ValueError("evaluation hashes must be SHA-256")
        return value

    @field_validator("candidate_claim_id", "candidate_claim_version", "mathematical_dossier_id")
    @classmethod
    def _non_empty(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("evaluation identity fields must be non-empty")
        return value

    @field_validator("proposal_id")
    @classmethod
    def _proposal(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("evaluation proposal ID must be non-empty")
        return value

    @model_validator(mode="after")
    def _closure(self) -> RepairEvaluation:
        if self.premise_satisfiability == "unsatisfiable":
            expected = "rejected_vacuous"
        elif self.fresh_counterexample_status == "refuted":
            expected = "rejected_by_counterexample"
        elif (
            self.premise_satisfiability not in {"satisfiable", "not_applicable"}
            or self.non_vacuity_standing != "satisfied"
            or self.mathematical_conclusion is not ConclusionStatus.FORMAL_STATEMENT_VERIFIED
            or self.fresh_counterexample_status != "none_found"
        ):
            expected = "inconclusive"
        else:
            expected = "mathematically_qualified_candidate"
        if self.repair_eligibility != expected:
            raise ValueError("repair eligibility does not match validated inputs")
        if (
            self.repair_eligibility == "mathematically_qualified_candidate"
            and not self.kernel_statement_audit_ids
        ):
            raise ValueError("qualified repair needs a kernel statement audit")
        if self.candidate_key == "candidate-c-vacuous":
            if self.premise_satisfiability != "unsatisfiable":
                raise ValueError("vacuous candidate needs an unsat premise")
            if self.repair_eligibility != "rejected_vacuous":
                raise ValueError("vacuous candidate cannot be eligible")
        expected_id = self.semantic_id
        if self.evaluation_id and self.evaluation_id != expected_id:
            raise ValueError("evaluation_id does not match semantic identity")
        object.__setattr__(self, "evaluation_id", expected_id)
        return self

    def semantic_payload(self) -> dict[str, object]:
        return self.model_dump(
            mode="json",
            exclude={"evaluation_id", "mathematical_dossier_content_hash"},
        )

    @property
    def semantic_id(self) -> str:
        return derived_id("p7-repair-evaluation", self.semantic_payload())

    @property
    def content_hash(self) -> str:
        return content_hash(self)


class RepairOverfitControl(FrozenModel):
    schema_version: Literal["math-p7-overfit-control-v1"] = "math-p7-overfit-control-v1"
    control_id: str = ""
    candidate_claim_id: str = OVERFIT_CONTROL_CLAIM_ID
    excluded_condition: str
    excluded_witness: RepairCounterexample
    second_witness: RepairCounterexample
    sympy_result_id: str
    z3_result_id: str
    status: Literal["rejected_by_counterexample"] = "rejected_by_counterexample"
    limitations: tuple[str, ...] = ()
    provenance: tuple[str, ...] = ()

    @model_validator(mode="after")
    def _closure(self) -> RepairOverfitControl:
        if self.excluded_witness.residual != "-2":
            raise ValueError("overfit excluded witness must retain residual -2")
        if self.second_witness.dot != "2" or self.second_witness.residual != "-4":
            raise ValueError("overfit second witness must have dot 2 and residual -4")
        expected = self.semantic_id
        if self.control_id and self.control_id != expected:
            raise ValueError("control_id does not match semantic identity")
        object.__setattr__(self, "control_id", expected)
        return self

    def semantic_payload(self) -> dict[str, object]:
        return self.model_dump(mode="json", exclude={"control_id"})

    @property
    def semantic_id(self) -> str:
        return derived_id("p7-overfit-control", self.semantic_payload())

    @property
    def content_hash(self) -> str:
        return content_hash(self)


class RepairComparisonEntry(FrozenModel):
    candidate_key: Literal[
        "candidate-a-assumption",
        "candidate-b-conclusion",
        "candidate-c-vacuous",
    ]
    proposal_id: str
    repair_kind: Literal["assumption_narrowing", "conclusion_correction", "vacuous_premise"]
    domain: Literal["narrowed", "preserved", "empty_or_inconsistent"]
    conclusion: Literal["preserved", "corrected"]
    premise_satisfiable: PremiseStanding
    kernel_evidence: str
    seed_witness: SeedDisposition
    repair_eligibility: RepairEligibility
    governance_acceptance: Literal["not_decided"] = "not_decided"


class RepairComparison(FrozenModel):
    schema_version: Literal["math-p7-repair-comparison-v1"] = "math-p7-repair-comparison-v1"
    comparison_id: str = ""
    entries: tuple[RepairComparisonEntry, ...]
    overfit_control_id: str
    automatic_selection: Literal["none"] = "none"
    limitations: tuple[str, ...] = ()
    provenance: tuple[str, ...] = ()

    @model_validator(mode="after")
    def _closure(self) -> RepairComparison:
        keys = [item.candidate_key for item in self.entries]
        if keys != list(CANDIDATE_KEYS):
            raise ValueError("comparison must contain A, B, and C in order")
        expected = self.semantic_id
        if self.comparison_id and self.comparison_id != expected:
            raise ValueError("comparison_id does not match semantic identity")
        object.__setattr__(self, "comparison_id", expected)
        return self

    def semantic_payload(self) -> dict[str, object]:
        return self.model_dump(mode="json", exclude={"comparison_id"})

    @property
    def semantic_id(self) -> str:
        return derived_id("p7-repair-comparison", self.semantic_payload())

    @property
    def content_hash(self) -> str:
        return content_hash(self)


class RepairDecision(FrozenModel):
    schema_version: Literal["math-p7-repair-decision-v1"] = "math-p7-repair-decision-v1"
    decision_id: str = ""
    status: Literal["not_decided"] = "not_decided"
    proposal_ids: tuple[str, ...]
    comparison_id: str
    rationale: str
    project_acceptance: Literal["not_claimed"] = "not_claimed"
    author_acceptance: Literal["not_claimed"] = "not_claimed"
    publisher_acceptance: Literal["not_claimed"] = "not_claimed"
    selected_proposal_id: Literal[None] = None
    limitations: tuple[str, ...] = ()
    provenance: tuple[str, ...] = ()

    @field_validator("rationale")
    @classmethod
    def _non_empty(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("decision rationale must be non-empty")
        return value

    @field_validator("proposal_ids")
    @classmethod
    def _ids(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if not value or len(value) != len(set(value)):
            raise ValueError("decision proposal IDs must be unique and non-empty")
        return value

    @model_validator(mode="after")
    def _closure(self) -> RepairDecision:
        expected = self.semantic_id
        if self.decision_id and self.decision_id != expected:
            raise ValueError("decision_id does not match semantic identity")
        object.__setattr__(self, "decision_id", expected)
        return self

    def semantic_payload(self) -> dict[str, object]:
        return self.model_dump(mode="json", exclude={"decision_id"})

    @property
    def semantic_id(self) -> str:
        return derived_id("p7-repair-decision", self.semantic_payload())

    @property
    def content_hash(self) -> str:
        return content_hash(self)


def load_model(path: Path, model, label: str):
    try:
        return model.model_validate_json(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise RepairContractError(f"cannot load {label} {path}: {exc}") from exc


def load_repair_plan(path: Path) -> RepairPlan:
    return load_model(path, RepairPlan, "repair plan")


def load_repair_notebook_plan(path: Path) -> RepairNotebookPlan:
    return load_model(path, RepairNotebookPlan, "repair notebook plan")


__all__ = [
    "CANDIDATE_A_CLAIM_FINGERPRINT",
    "CANDIDATE_A_CLAIM_ID",
    "CANDIDATE_A_CLAIM_VERSION",
    "CANDIDATE_A_KEY",
    "CANDIDATE_B_CLAIM_ID",
    "CANDIDATE_B_KEY",
    "CANDIDATE_C_CLAIM_ID",
    "CANDIDATE_C_KEY",
    "CANDIDATE_KEYS",
    "CONTROL_KEY",
    "HISTORICAL_CLAIM_FINGERPRINT",
    "HISTORICAL_CLAIM_ID",
    "HISTORICAL_CLAIM_VERSION",
    "MODERN_CLAIM_FINGERPRINT",
    "MODERN_CLAIM_ID",
    "MODERN_CLAIM_VERSION",
    "OVERFIT_CONTROL_CLAIM_ID",
    "P6_CANONICAL_EXECUTED_SHA256",
    "P6_HISTORICAL_CLAIM_PATH",
    "P6_INDEX_ID",
    "P6_KERNEL_AUDIT_ID",
    "P6_MODERN_CLAIM_PATH",
    "P6_MODERN_DOSSIER_ID",
    "P6_PLAN_ID",
    "P6_PLAN_PATH",
    "P6_RECONSTRUCTION_ID",
    "P6_TARGET_CLAIM_PATH",
    "P6_TARGET_DOSSIER_ID",
    "TARGET_CLAIM_FINGERPRINT",
    "TARGET_CLAIM_ID",
    "TARGET_CLAIM_VERSION",
    "ClaimRepairProposal",
    "RepairComparison",
    "RepairComparisonEntry",
    "RepairContractError",
    "RepairCounterexample",
    "RepairDecision",
    "RepairEvaluation",
    "RepairFormalAuditBinding",
    "RepairKernelDependencies",
    "RepairKernelDependenciesIndex",
    "RepairKernelStatementAudit",
    "RepairNotebookPlan",
    "RepairOverfitControl",
    "RepairP6Requirements",
    "RepairPlan",
    "RepairProposalBinding",
    "RepairTargetReference",
    "SemanticClaimDelta",
    "compute_semantic_delta",
    "load_model",
    "load_repair_notebook_plan",
    "load_repair_plan",
]
