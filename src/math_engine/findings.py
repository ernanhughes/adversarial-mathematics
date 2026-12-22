"""Structured investigation findings (MATH-INV-02C).

A *finding* is the conclusion an investigation draws about a step, a set of
premises, a formalization, or a reading of a published argument.  It is kept
separate from :class:`~math_engine.models.EvidenceResult`:

* a **claim** is a proposition that can be tested;
* **evidence** is what a tool or reviewer established about a claim;
* a **finding** interprets specified evidence about a specified step,
  premise set, or reading, and records its scope and limitations.

Findings reference claims and evidence by stable identity (id, version,
fingerprint, content hash); they never embed or rewrite them, never feed
:func:`~math_engine.models.assess_claim`, and cannot change an evidence status.
Existing evidence semantics and serialized records are untouched.

The finding vocabulary is versioned (:data:`FINDING_VOCABULARY_VERSION`).
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from pathlib import Path
from typing import Literal

from pydantic import field_validator, model_validator

from math_engine.canonical import content_hash, derived_id, is_sha256
from math_engine.models import (
    Claim,
    EvidenceResult,
    EvidenceStatus,
    ExecutionMode,
    ExecutionStatus,
    FrozenModel,
)

FINDING_VOCABULARY_VERSION = "math-finding-kinds-v1"


class FindingKind(StrEnum):
    """Versioned finding vocabulary (``math-finding-kinds-v1``).

    * ``inconsistent_premises``: a named *set* of assumptions has no model.
    * ``invalid_inference``: one *step* does not follow from its stated
      premises (the premises can hold while the conclusion fails).
    * ``missing_assumption``: a step's implication fails as stated but holds
      once a named additional premise is added.
    * ``formalization_mismatch``: two statements that are meant to correspond
      differ in a named aspect (domain, quantifier, event identity, ...).
    * ``interpretation_dispute``: two or more source-supported readings of
      the same expression lead to different mathematical content; may stay
      unresolved.
    * ``confirmed_within_scope``: an exact statement survived the stated
      checks, within an explicit scope.
    * ``refuted_exact_claim``: one exact, versioned claim is refuted.
    * ``inconclusive``: the investigation could not decide.
    * ``out_of_scope``: the question is outside what the investigation can
      decide (for example an empirical assertion).

    A local finding is never a global verdict about a source or a theory.
    """

    INCONSISTENT_PREMISES = "inconsistent_premises"
    INVALID_INFERENCE = "invalid_inference"
    MISSING_ASSUMPTION = "missing_assumption"
    FORMALIZATION_MISMATCH = "formalization_mismatch"
    INTERPRETATION_DISPUTE = "interpretation_dispute"
    CONFIRMED_WITHIN_SCOPE = "confirmed_within_scope"
    REFUTED_EXACT_CLAIM = "refuted_exact_claim"
    INCONCLUSIVE = "inconclusive"
    OUT_OF_SCOPE = "out_of_scope"


class SupportKind(StrEnum):
    """What kind of check produced a piece of support."""

    KERNEL = "kernel"  # a proof kernel accepted a statement
    SOLVER = "solver"  # an SMT/SAT solver result (sat witness or unsat)
    COMPUTATION = "computation"  # exact symbolic or numeric computation
    ANALYSIS = "analysis"  # written mathematical analysis, not machine-checked
    SOURCE = "source"  # source reconstruction / quotation; never mathematical proof


class SupportOutcome(StrEnum):
    """What a referenced check actually established."""

    ESTABLISHES = "establishes"
    REFUTES = "refutes"
    UNSAT = "unsat"
    SAT_WITNESS = "sat_witness"
    DOCUMENTS = "documents"  # e.g. a source span shows what the author wrote
    INCONCLUSIVE = "inconclusive"
    FAILED_ATTEMPT = "failed_attempt"  # a failed tactic or timeout


_NON_SUPPORTING = {SupportOutcome.INCONCLUSIVE, SupportOutcome.FAILED_ATTEMPT}


class SupportLevel(StrEnum):
    """Ordered mathematical-support level derived from evidence."""

    PROPOSED = "proposed"
    COMPUTATIONALLY_SUPPORTED = "computationally_supported"
    FORMALLY_SUPPORTED = "formally_supported"


_SUPPORT_ORDER = {
    SupportLevel.PROPOSED: 0,
    SupportLevel.COMPUTATIONALLY_SUPPORTED: 1,
    SupportLevel.FORMALLY_SUPPORTED: 2,
}


class ReviewLevel(StrEnum):
    """Review level derived from review records.  AI is never human."""

    UNREVIEWED = "unreviewed"
    AI_REVIEWED = "ai_reviewed"
    HUMAN_REVIEWED = "human_reviewed"


class ReviewerKind(StrEnum):
    AI = "ai"
    HUMAN = "human"


class Lifecycle(StrEnum):
    PROPOSED = "proposed"
    QUALIFIED = "qualified"


class MismatchAspect(StrEnum):
    DOMAIN = "domain"
    QUANTIFIER = "quantifier"
    EVENT_IDENTITY = "event_identity"
    DEFINITION = "definition"
    ASSUMPTION = "assumption"
    CONCLUSION = "conclusion"


def _require_sha(value: str, name: str) -> str:
    if not is_sha256(value):
        raise ValueError(f"{name} must be lowercase SHA-256")
    return value


def _non_empty(value: str, name: str) -> str:
    if not value.strip():
        raise ValueError(f"{name} must be non-empty")
    return value


# --------------------------------------------------------------------------
# Source and argument reconstruction
# --------------------------------------------------------------------------


class SourceBinding(FrozenModel):
    """Exact primary-source identity a reconstruction or finding is bound to."""

    source_id: str
    version: str
    content_sha256: str

    @field_validator("content_sha256")
    @classmethod
    def _hash(cls, value: str) -> str:
        return _require_sha(value, "content_sha256")


class Premise(FrozenModel):
    """A versioned premise or assumption used by a reconstructed step."""

    premise_id: str
    statement: str
    canonical_formulation: str = ""

    @field_validator("premise_id", "statement")
    @classmethod
    def _filled(cls, value: str) -> str:
        return _non_empty(value, "premise fields")

    @property
    def version_hash(self) -> str:
        return content_hash(self)


class ArgumentStep(FrozenModel):
    """One separately inspectable inference of a reconstructed argument."""

    step_id: str
    locator: str
    premise_ids: tuple[str, ...]
    conclusion: str
    interpretation_ids: tuple[str, ...] = ()
    linked_claim_ids: tuple[str, ...] = ()
    note: str = ""

    @field_validator("step_id", "locator", "conclusion")
    @classmethod
    def _filled(cls, value: str) -> str:
        return _non_empty(value, "step fields")


class Interpretation(FrozenModel):
    """A reading of an expression or claim, with its source support."""

    interpretation_id: str
    label: str
    reading: str
    premise_ids: tuple[str, ...] = ()
    source_support: tuple[str, ...]

    @model_validator(mode="after")
    def _supported(self) -> Interpretation:
        _non_empty(self.reading, "interpretation reading")
        if not self.source_support:
            raise ValueError("an interpretation needs at least one source locator")
        return self


class ArgumentReconstruction(FrozenModel):
    """A revisioned, source-bound reconstruction of a published argument.

    The reconstruction *document* is pinned by hash; the step/premise structure
    here is the machine-readable index that findings bind to.
    """

    schema_version: Literal["math-argument-reconstruction-v1"] = "math-argument-reconstruction-v1"
    reconstruction_id: str
    revision: str
    document_path: str
    document_sha256: str
    source: SourceBinding
    premises: tuple[Premise, ...]
    steps: tuple[ArgumentStep, ...]
    interpretations: tuple[Interpretation, ...] = ()
    limitations: tuple[str, ...] = ()

    @field_validator("document_sha256")
    @classmethod
    def _hash(cls, value: str) -> str:
        return _require_sha(value, "document_sha256")

    @model_validator(mode="after")
    def _closure(self) -> ArgumentReconstruction:
        premise_ids = [item.premise_id for item in self.premises]
        if len(premise_ids) != len(set(premise_ids)):
            raise ValueError("premise IDs must be unique within a reconstruction")
        step_ids = [item.step_id for item in self.steps]
        if len(step_ids) != len(set(step_ids)):
            raise ValueError("step IDs must be unique within a reconstruction")
        reading_ids = [item.interpretation_id for item in self.interpretations]
        if len(reading_ids) != len(set(reading_ids)):
            raise ValueError("interpretation IDs must be unique")
        known_premises = set(premise_ids)
        known_readings = set(reading_ids)
        for step in self.steps:
            if missing := set(step.premise_ids) - known_premises:
                raise ValueError(f"step {step.step_id} uses unknown premises {sorted(missing)}")
            if missing := set(step.interpretation_ids) - known_readings:
                raise ValueError(
                    f"step {step.step_id} uses unknown interpretations {sorted(missing)}"
                )
        for reading in self.interpretations:
            if missing := set(reading.premise_ids) - known_premises:
                raise ValueError(
                    f"interpretation {reading.interpretation_id} uses unknown premises "
                    f"{sorted(missing)}"
                )
        return self

    def step(self, step_id: str) -> ArgumentStep | None:
        return next((item for item in self.steps if item.step_id == step_id), None)

    def premise(self, premise_id: str) -> Premise | None:
        return next((item for item in self.premises if item.premise_id == premise_id), None)

    def step_fingerprint(self, step_id: str) -> str:
        """Semantic fingerprint of a step: its text plus the premises it uses.

        A change to any premise the step depends on changes the fingerprint,
        which makes dependent findings stale.
        """

        step = self.step(step_id)
        if step is None:
            raise KeyError(step_id)
        premises = [self.premise(pid) for pid in step.premise_ids]
        return content_hash(
            {
                "source": self.source,
                "step": step,
                "premises": [item for item in premises if item is not None],
            }
        )

    @property
    def key(self) -> str:
        return f"{self.reconstruction_id}@{self.revision}"


# --------------------------------------------------------------------------
# References used by findings (identity only; records are never embedded)
# --------------------------------------------------------------------------


class ReconstructionRef(FrozenModel):
    reconstruction_id: str
    revision: str
    document_sha256: str

    @field_validator("document_sha256")
    @classmethod
    def _hash(cls, value: str) -> str:
        return _require_sha(value, "document_sha256")


class StepRef(FrozenModel):
    step_id: str
    step_fingerprint: str

    @field_validator("step_fingerprint")
    @classmethod
    def _hash(cls, value: str) -> str:
        return _require_sha(value, "step_fingerprint")


class PremiseRef(FrozenModel):
    premise_id: str
    version_hash: str

    @field_validator("version_hash")
    @classmethod
    def _hash(cls, value: str) -> str:
        return _require_sha(value, "premise version_hash")


class ClaimRef(FrozenModel):
    claim_id: str
    claim_version: str
    claim_fingerprint: str

    @field_validator("claim_fingerprint")
    @classmethod
    def _hash(cls, value: str) -> str:
        return _require_sha(value, "claim_fingerprint")

    @property
    def key(self) -> str:
        return f"{self.claim_id}@{self.claim_version}"


class SupportRef(FrozenModel):
    """Reference to one piece of support, by stable identity.

    ``evidence_result`` references point at an :class:`EvidenceResult`; the
    recorded ``evidence_status`` must match that record exactly.  Other kinds
    (analysis notes, source spans, solver logs) are pinned by content hash.
    """

    support_id: str
    record_kind: Literal[
        "evidence_result", "analysis", "source_span", "solver_log", "kernel_log", "fixture"
    ]
    support_kind: SupportKind
    outcome: SupportOutcome
    content_sha256: str
    claim: ClaimRef | None = None
    evidence_status: EvidenceStatus | None = None
    summary: str

    @field_validator("content_sha256")
    @classmethod
    def _hash(cls, value: str) -> str:
        return _require_sha(value, "content_sha256")

    @model_validator(mode="after")
    def _closure(self) -> SupportRef:
        _non_empty(self.summary, "support summary")
        if self.record_kind == "evidence_result":
            if self.claim is None or self.evidence_status is None:
                raise ValueError("an evidence_result reference needs its claim and status")
        elif self.evidence_status is not None:
            raise ValueError("only evidence_result references carry an evidence status")
        if self.support_kind is SupportKind.SOURCE and self.outcome not in {
            SupportOutcome.DOCUMENTS,
            *_NON_SUPPORTING,
        }:
            raise ValueError("source support can only document, never establish or refute")
        return self

    @property
    def supports(self) -> bool:
        return self.outcome not in _NON_SUPPORTING


class Countermodel(FrozenModel):
    """A concrete assignment satisfying the premises and violating the conclusion."""

    assignment: dict[str, str]
    satisfied_premise_ids: tuple[str, ...]
    violated_conclusion: str
    validated_by: str  # support_id of the check that re-evaluated it

    @model_validator(mode="after")
    def _closure(self) -> Countermodel:
        if not self.assignment:
            raise ValueError("a countermodel needs a concrete assignment")
        _non_empty(self.violated_conclusion, "violated conclusion")
        return self


class AssumptionDelta(FrozenModel):
    """The additional premise a step needs, with both sides of the evidence."""

    added: PremiseRef
    rationale: str
    without_support_id: str
    with_support_id: str | None = None


class MismatchDetail(FrozenModel):
    aspect: MismatchAspect
    left: str
    right: str
    description: str
    semantic_difference: Literal["established", "syntactic_only"]
    justification_support_ids: tuple[str, ...] = ()


class FindingReview(FrozenModel):
    """A review of a finding.  An AI reviewer can never count as human."""

    reviewer: str
    reviewer_kind: ReviewerKind
    model_id: str | None = None
    statement: str
    reviewed_at: datetime
    signature: str | None = None

    @model_validator(mode="after")
    def _closure(self) -> FindingReview:
        _non_empty(self.reviewer, "reviewer")
        _non_empty(self.statement, "review statement")
        if self.reviewer_kind is ReviewerKind.AI:
            if not self.model_id:
                raise ValueError("an AI review must name the model that produced it")
        else:
            if self.model_id:
                raise ValueError("a human review cannot name a model as its reviewer")
            if not self.signature:
                raise ValueError("a human review must be signed")
        return self


# --------------------------------------------------------------------------
# The finding record
# --------------------------------------------------------------------------


_WITNESS_KINDS = {
    FindingKind.INCONSISTENT_PREMISES,
    FindingKind.INVALID_INFERENCE,
    FindingKind.MISSING_ASSUMPTION,
    FindingKind.CONFIRMED_WITHIN_SCOPE,
    FindingKind.REFUTED_EXACT_CLAIM,
}


class InvestigationFinding(FrozenModel):
    """A versioned, source- and revision-bound investigation finding."""

    schema_version: Literal["math-investigation-finding-v1"] = "math-investigation-finding-v1"
    vocabulary_version: Literal["math-finding-kinds-v1"] = "math-finding-kinds-v1"
    finding_id: str = ""
    finding_version: int = 1
    investigation_id: str
    source: SourceBinding
    reconstruction: ReconstructionRef
    steps: tuple[StepRef, ...] = ()
    interpretation_ids: tuple[str, ...] = ()
    claims: tuple[ClaimRef, ...] = ()
    premises: tuple[PremiseRef, ...] = ()
    kind: FindingKind
    statement: str
    scope: str = ""
    support: tuple[SupportRef, ...] = ()
    countermodel: Countermodel | None = None
    assumption_delta: AssumptionDelta | None = None
    mismatch: MismatchDetail | None = None
    resolution: Literal["resolved", "unresolved", "not_applicable"] = "not_applicable"
    unresolved_obligations: tuple[str, ...] = ()
    limitations: tuple[str, ...] = ()
    reviews: tuple[FindingReview, ...] = ()
    declared_support: SupportLevel = SupportLevel.PROPOSED
    declared_review: ReviewLevel = ReviewLevel.UNREVIEWED
    lifecycle: Lifecycle = Lifecycle.PROPOSED
    supersedes: str | None = None
    fixture: bool = False
    created_at: datetime
    provenance: tuple[str, ...] = ()

    # ---- derived authority -------------------------------------------------

    @property
    def supporting(self) -> tuple[SupportRef, ...]:
        return tuple(item for item in self.support if item.supports)

    @property
    def derived_support(self) -> SupportLevel:
        kinds = {item.support_kind for item in self.supporting}
        if SupportKind.KERNEL in kinds:
            return SupportLevel.FORMALLY_SUPPORTED
        if kinds & {SupportKind.SOLVER, SupportKind.COMPUTATION}:
            return SupportLevel.COMPUTATIONALLY_SUPPORTED
        return SupportLevel.PROPOSED

    @property
    def derived_review(self) -> ReviewLevel:
        kinds = {item.reviewer_kind for item in self.reviews}
        if ReviewerKind.HUMAN in kinds:
            return ReviewLevel.HUMAN_REVIEWED
        if ReviewerKind.AI in kinds:
            return ReviewLevel.AI_REVIEWED
        return ReviewLevel.UNREVIEWED

    def semantic_payload(self) -> dict[str, object]:
        # Identity is the mathematical content only.  Reviews and lifecycle are
        # appended to the same finding; changing content creates a new version.
        return self.model_dump(
            mode="json",
            exclude={"finding_id", "created_at", "reviews", "declared_review", "lifecycle"},
        )

    @property
    def semantic_id(self) -> str:
        return derived_id("finding", self.semantic_payload())

    # ---- intrinsic validation --------------------------------------------

    @model_validator(mode="after")
    def _validate(self) -> InvestigationFinding:
        _non_empty(self.investigation_id, "investigation_id")
        _non_empty(self.statement, "finding statement")
        if self.finding_version < 1:
            raise ValueError("finding_version starts at 1")
        if not (self.steps or self.claims or self.interpretation_ids):
            raise ValueError(
                "a finding must be local: name at least one step, claim or interpretation"
            )
        self._validate_ids()
        self._validate_authority()
        _CATEGORY_RULES[self.kind](self)
        expected = self.semantic_id
        if self.finding_id and self.finding_id != expected:
            raise ValueError("finding_id does not match semantic identity")
        object.__setattr__(self, "finding_id", expected)
        return self

    def _validate_ids(self) -> None:
        support_ids = [item.support_id for item in self.support]
        if len(support_ids) != len(set(support_ids)):
            raise ValueError("support IDs must be unique within a finding")
        known = set(support_ids)
        referenced: list[str] = []
        if self.countermodel is not None:
            referenced.append(self.countermodel.validated_by)
        if self.assumption_delta is not None:
            referenced.append(self.assumption_delta.without_support_id)
            if self.assumption_delta.with_support_id:
                referenced.append(self.assumption_delta.with_support_id)
        if self.mismatch is not None:
            referenced.extend(self.mismatch.justification_support_ids)
        if missing := set(referenced) - known:
            raise ValueError(f"finding references unknown support IDs {sorted(missing)}")
        for item in self.support:
            if item.claim is not None and self.claims and item.claim not in self.claims:
                raise ValueError(
                    f"support {item.support_id} concerns {item.claim.key}, "
                    "which is not one of this finding's claims"
                )

    def _validate_authority(self) -> None:
        if _SUPPORT_ORDER[self.declared_support] > _SUPPORT_ORDER[self.derived_support]:
            raise ValueError(
                f"declared support {self.declared_support} exceeds what the referenced "
                f"evidence establishes ({self.derived_support})"
            )
        order = list(ReviewLevel)
        if order.index(self.declared_review) > order.index(self.derived_review):
            raise ValueError(
                f"declared review {self.declared_review} is not backed by review records "
                f"({self.derived_review}); AI review is never human review"
            )
        if self.lifecycle is Lifecycle.QUALIFIED:
            if self.derived_review is not ReviewLevel.HUMAN_REVIEWED:
                raise ValueError("only a human-reviewed finding can be qualified")
            if self.kind in _WITNESS_KINDS and self.derived_support is SupportLevel.PROPOSED:
                raise ValueError("a qualified finding of this kind needs checked support")
            if self.fixture:
                raise ValueError("a test fixture can never be qualified")


def _rule_inconsistent(finding: InvestigationFinding) -> None:
    if not finding.premises:
        raise ValueError("inconsistent_premises needs an explicit premise set")
    proofs = [
        item
        for item in finding.supporting
        if (item.outcome is SupportOutcome.UNSAT and item.support_kind is SupportKind.SOLVER)
        or (
            item.outcome is SupportOutcome.ESTABLISHES
            and item.support_kind in {SupportKind.KERNEL, SupportKind.ANALYSIS}
        )
    ]
    if not proofs:
        raise ValueError(
            "inconsistent_premises needs an unsat result, a contradiction proof, or a "
            "written analysis"
        )


def _rule_invalid_inference(finding: InvestigationFinding) -> None:
    if len(finding.steps) != 1:
        raise ValueError("invalid_inference concerns exactly one step")
    if not finding.premises:
        raise ValueError("invalid_inference must name the premises of the inference")
    if finding.countermodel is not None:
        premise_ids = {item.premise_id for item in finding.premises}
        if not premise_ids <= set(finding.countermodel.satisfied_premise_ids):
            raise ValueError("the countermodel must satisfy every premise of the inference")
        validator = next(
            item for item in finding.support if item.support_id == finding.countermodel.validated_by
        )
        if not validator.supports or validator.support_kind is SupportKind.SOURCE:
            raise ValueError("the countermodel must be re-evaluated by a supporting check")
        return
    reasons = [
        item
        for item in finding.supporting
        if item.support_kind is not SupportKind.SOURCE
        and item.outcome in {SupportOutcome.REFUTES, SupportOutcome.ESTABLISHES}
    ]
    if not reasons:
        raise ValueError(
            "invalid_inference needs a countermodel or a mathematical reason; a failed "
            "tactic or a source quotation is not enough"
        )


def _rule_missing_assumption(finding: InvestigationFinding) -> None:
    delta = finding.assumption_delta
    if delta is None:
        raise ValueError("missing_assumption must name the additional condition")
    _non_empty(delta.rationale, "missing-assumption rationale")
    by_id = {item.support_id: item for item in finding.support}
    without = by_id[delta.without_support_id]
    if not without.supports or without.support_kind is SupportKind.SOURCE:
        raise ValueError(
            "missing_assumption needs a check showing the implication fails without it"
        )
    if delta.with_support_id is None:
        if not finding.unresolved_obligations:
            raise ValueError(
                "without a check of the repaired implication, record it as an unresolved obligation"
            )
    elif not by_id[delta.with_support_id].supports:
        raise ValueError("the repaired-implication check does not support the finding")


def _rule_mismatch(finding: InvestigationFinding) -> None:
    detail = finding.mismatch
    if detail is None:
        raise ValueError("formalization_mismatch must name the exact difference")
    _non_empty(detail.description, "mismatch description")
    if detail.semantic_difference == "established":
        by_id = {item.support_id: item for item in finding.support}
        backed = [
            by_id[sid]
            for sid in detail.justification_support_ids
            if by_id[sid].supports and by_id[sid].support_kind is not SupportKind.SOURCE
        ]
        if not backed:
            raise ValueError(
                "a semantic difference needs a justification; a syntactic difference is "
                "not a proved semantic difference"
            )
    elif not finding.unresolved_obligations:
        raise ValueError("a syntactic-only mismatch must record the open semantic question")


def _rule_dispute(finding: InvestigationFinding) -> None:
    if len(set(finding.interpretation_ids)) < 2:
        raise ValueError("interpretation_dispute needs at least two competing readings")
    if finding.resolution == "not_applicable":
        raise ValueError("interpretation_dispute must say whether it is resolved")
    if finding.resolution == "unresolved" and not finding.unresolved_obligations:
        raise ValueError("an unresolved dispute must list what would resolve it")


def _rule_confirmed(finding: InvestigationFinding) -> None:
    _non_empty(finding.scope, "confirmed_within_scope scope")
    if not finding.claims:
        raise ValueError("confirmed_within_scope must identify the exact claim")
    if not [
        item
        for item in finding.supporting
        if item.outcome is SupportOutcome.ESTABLISHES
        and item.support_kind is not SupportKind.SOURCE
    ]:
        raise ValueError("confirmed_within_scope needs a supporting check of the exact statement")


def _rule_refuted(finding: InvestigationFinding) -> None:
    if len(finding.claims) != 1:
        raise ValueError("refuted_exact_claim concerns exactly one claim")
    claim = finding.claims[0]
    tied = [
        item
        for item in finding.supporting
        if item.claim == claim
        and item.outcome in {SupportOutcome.REFUTES, SupportOutcome.SAT_WITNESS}
        and item.support_kind is not SupportKind.SOURCE
    ]
    if not tied:
        raise ValueError("refuted_exact_claim needs refuting evidence tied to that exact claim")


def _rule_open(finding: InvestigationFinding) -> None:
    if not finding.limitations:
        raise ValueError(f"{finding.kind} needs an explanation in limitations")
    if not finding.unresolved_obligations:
        raise ValueError(f"{finding.kind} needs its unresolved obligations")
    if finding.declared_support is not SupportLevel.PROPOSED:
        raise ValueError(f"{finding.kind} cannot declare mathematical support")


_CATEGORY_RULES = {
    FindingKind.INCONSISTENT_PREMISES: _rule_inconsistent,
    FindingKind.INVALID_INFERENCE: _rule_invalid_inference,
    FindingKind.MISSING_ASSUMPTION: _rule_missing_assumption,
    FindingKind.FORMALIZATION_MISMATCH: _rule_mismatch,
    FindingKind.INTERPRETATION_DISPUTE: _rule_dispute,
    FindingKind.CONFIRMED_WITHIN_SCOPE: _rule_confirmed,
    FindingKind.REFUTED_EXACT_CLAIM: _rule_refuted,
    FindingKind.INCONCLUSIVE: _rule_open,
    FindingKind.OUT_OF_SCOPE: _rule_open,
}


def build_finding(**data: object) -> InvestigationFinding:
    payload = dict(data)
    payload["finding_id"] = ""
    return InvestigationFinding.model_validate(payload)


# --------------------------------------------------------------------------
# Contextual validation: references, staleness, supersession, conflicts
# --------------------------------------------------------------------------


class FindingStanding(StrEnum):
    CURRENT = "current"
    STALE = "stale"
    SUPERSEDED = "superseded"
    INVALID = "invalid"


class FindingCheck(FrozenModel):
    finding_id: str
    standing: FindingStanding
    problems: tuple[str, ...] = ()
    stale_reasons: tuple[str, ...] = ()
    superseded_by: tuple[str, ...] = ()


class FindingConflict(FrozenModel):
    """Two findings that disagree.  Surfaced; never resolved automatically."""

    left_finding_id: str
    right_finding_id: str
    subject: str
    reason: str


@dataclass
class FindingContext:
    """Everything a finding's references must resolve against."""

    reconstructions: Mapping[str, ArgumentReconstruction]  # keyed by "id@revision"
    sources: Mapping[str, SourceBinding] = field(default_factory=dict)  # by source_id
    claims: Mapping[str, Claim] = field(default_factory=dict)  # by "id@version"
    evidence: Mapping[str, EvidenceResult] = field(default_factory=dict)  # by result_id
    current_revisions: Mapping[str, str] = field(default_factory=dict)  # id -> revision


def check_finding(
    finding: InvestigationFinding,
    context: FindingContext,
    findings: Iterable[InvestigationFinding] = (),
) -> FindingCheck:
    """Resolve every reference of a finding and report its standing.

    *Invalid* means a reference cannot be resolved or contradicts its target.
    *Stale* means the finding was valid for an earlier version of something it
    depends on (source, reconstruction revision, step or premise) and needs
    reassessment.  *Superseded* means a later finding replaces it; its record
    is kept.
    """

    problems: list[str] = []
    stale: list[str] = []
    key = f"{finding.reconstruction.reconstruction_id}@{finding.reconstruction.revision}"
    reconstruction = context.reconstructions.get(key)
    if reconstruction is None:
        problems.append(f"unknown reconstruction {key}")
    else:
        if reconstruction.document_sha256 != finding.reconstruction.document_sha256:
            problems.append("reconstruction document hash does not match the finding")
        if reconstruction.source != finding.source:
            problems.append(
                f"finding is bound to {finding.source.source_id} {finding.source.version}, "
                f"but the reconstruction is of {reconstruction.source.source_id} "
                f"{reconstruction.source.version}"
            )
        current = context.current_revisions.get(finding.reconstruction.reconstruction_id)
        if current is not None and current != finding.reconstruction.revision:
            current_rec = context.reconstructions.get(
                f"{finding.reconstruction.reconstruction_id}@{current}"
            )
            if current_rec is None:
                stale.append(f"reconstruction is now at revision {current}")
            else:
                for ref in finding.steps:
                    if current_rec.step(ref.step_id) is None:
                        stale.append(f"step {ref.step_id} no longer exists in {current}")
                    elif current_rec.step_fingerprint(ref.step_id) != ref.step_fingerprint:
                        stale.append(f"step {ref.step_id} changed in revision {current}")
        for ref in finding.steps:
            if reconstruction.step(ref.step_id) is None:
                problems.append(f"unknown step {ref.step_id} in {key}")
            elif reconstruction.step_fingerprint(ref.step_id) != ref.step_fingerprint:
                stale.append(f"step {ref.step_id} fingerprint differs from {key}")
        for pref in finding.premises:
            premise = reconstruction.premise(pref.premise_id)
            if premise is None:
                problems.append(f"unknown premise {pref.premise_id} in {key}")
            elif premise.version_hash != pref.version_hash:
                stale.append(f"premise {pref.premise_id} has a different version")
        if finding.assumption_delta is not None:
            added = finding.assumption_delta.added
            premise = reconstruction.premise(added.premise_id)
            if premise is None:
                problems.append(f"unknown added assumption {added.premise_id}")
            elif premise.version_hash != added.version_hash:
                stale.append(f"added assumption {added.premise_id} has a different version")
        known_readings = {item.interpretation_id for item in reconstruction.interpretations}
        for reading in finding.interpretation_ids:
            if reading not in known_readings:
                problems.append(f"unknown interpretation {reading} in {key}")

    registered = context.sources.get(finding.source.source_id)
    if registered is not None and registered != finding.source:
        stale.append(
            f"source {finding.source.source_id} is now {registered.version} "
            f"({registered.content_sha256[:12]})"
        )

    for cref in finding.claims:
        claim = context.claims.get(cref.key)
        if claim is None:
            problems.append(f"unknown claim {cref.key}")
        elif claim.fingerprint != cref.claim_fingerprint:
            stale.append(f"claim {cref.key} fingerprint changed")

    for item in finding.support:
        if item.record_kind != "evidence_result":
            continue
        result = context.evidence.get(item.support_id)
        if result is None:
            problems.append(f"unknown evidence result {item.support_id}")
            continue
        if item.evidence_status is not result.status:
            problems.append(
                f"support {item.support_id} records status {item.evidence_status}, "
                f"but the evidence record says {result.status}"
            )
        if item.claim is not None and (
            item.claim.claim_id != result.claim_id
            or item.claim.claim_version != result.claim_version
            or item.claim.claim_fingerprint != result.claim_fingerprint
        ):
            problems.append(f"support {item.support_id} is attached to a different claim")
        if item.content_sha256 != content_hash(result):
            problems.append(f"support {item.support_id} hash does not match its record")
        if item.support_kind in {
            SupportKind.KERNEL,
            SupportKind.SOLVER,
            SupportKind.COMPUTATION,
        } and (
            result.execution_mode is not ExecutionMode.ACTUAL
            or result.execution_status is not ExecutionStatus.SUCCEEDED
        ):
            problems.append(f"support {item.support_id} was not an actual successful execution")

    superseded_by = tuple(
        other.finding_id
        for other in findings
        if other.supersedes == finding.finding_id and other.finding_id != finding.finding_id
    )
    if problems:
        standing = FindingStanding.INVALID
    elif superseded_by:
        standing = FindingStanding.SUPERSEDED
    elif stale:
        standing = FindingStanding.STALE
    else:
        standing = FindingStanding.CURRENT
    return FindingCheck(
        finding_id=finding.finding_id,
        standing=standing,
        problems=tuple(problems),
        stale_reasons=tuple(stale),
        superseded_by=superseded_by,
    )


_POSITIVE = {FindingKind.CONFIRMED_WITHIN_SCOPE}
_NEGATIVE = {
    FindingKind.INVALID_INFERENCE,
    FindingKind.REFUTED_EXACT_CLAIM,
    FindingKind.INCONSISTENT_PREMISES,
    FindingKind.MISSING_ASSUMPTION,
}


def detect_conflicts(findings: Iterable[InvestigationFinding]) -> tuple[FindingConflict, ...]:
    """List pairs of active findings that disagree about the same subject.

    The engine does not pick a winner.  Superseded findings are excluded.
    """

    items = list(findings)
    replaced = {item.supersedes for item in items if item.supersedes}
    active = [item for item in items if item.finding_id not in replaced]
    conflicts: list[FindingConflict] = []
    for index, left in enumerate(active):
        for right in active[index + 1 :]:
            kinds = {left.kind, right.kind}
            if not (kinds & _POSITIVE and kinds & _NEGATIVE):
                continue
            if (
                left.interpretation_ids
                and right.interpretation_ids
                and not (set(left.interpretation_ids) & set(right.interpretation_ids))
            ):
                continue  # different readings may legitimately disagree
            shared_steps = {s.step_id for s in left.steps} & {s.step_id for s in right.steps}
            shared_claims = {c.key for c in left.claims} & {c.key for c in right.claims}
            for subject in sorted(
                [f"step {s}" for s in shared_steps] + [f"claim {c}" for c in shared_claims]
            ):
                conflicts.append(
                    FindingConflict(
                        left_finding_id=left.finding_id,
                        right_finding_id=right.finding_id,
                        subject=subject,
                        reason=f"{left.kind} and {right.kind} disagree; requires review",
                    )
                )
    return tuple(conflicts)


def supersede(old: InvestigationFinding, **changes: object) -> InvestigationFinding:
    """Create the next version of a finding.  The old record is not altered."""

    payload = old.model_dump(mode="python", exclude={"finding_id"})
    payload.update(changes)
    payload["supersedes"] = old.finding_id
    payload["finding_version"] = old.finding_version + 1
    payload["reviews"] = changes.get("reviews", ())
    payload["declared_review"] = changes.get("declared_review", ReviewLevel.UNREVIEWED)
    payload["lifecycle"] = changes.get("lifecycle", Lifecycle.PROPOSED)
    return build_finding(**payload)


# --------------------------------------------------------------------------
# Persistence and dossier export (JSON files, like the other engine records)
# --------------------------------------------------------------------------


class FindingStore:
    """Directory of one JSON file per finding.  Records are never overwritten."""

    def __init__(self, root: Path) -> None:
        self.root = root

    def path_for(self, finding_id: str) -> Path:
        return self.root / f"{finding_id}.json"

    def save(self, finding: InvestigationFinding) -> Path:
        """Write a finding.  An existing record may only gain reviews.

        Content changes need a new finding version (see :func:`supersede`).
        """

        self.root.mkdir(parents=True, exist_ok=True)
        path = self.path_for(finding.finding_id)
        encoded = finding.model_dump_json(indent=2) + "\n"
        if path.exists():
            existing = InvestigationFinding.model_validate_json(path.read_text(encoding="utf-8"))
            if existing.created_at != finding.created_at:
                raise ValueError(f"refusing to rewrite the creation record of {path.name}")
            if finding.reviews[: len(existing.reviews)] != existing.reviews:
                raise ValueError(f"reviews of {path.name} are append-only")
        path.write_text(encoded, encoding="utf-8")
        return path

    def load(self, finding_id: str) -> InvestigationFinding:
        return InvestigationFinding.model_validate_json(
            self.path_for(finding_id).read_text(encoding="utf-8")
        )

    def all(self) -> list[InvestigationFinding]:
        if not self.root.exists():
            return []
        return [
            InvestigationFinding.model_validate_json(path.read_text(encoding="utf-8"))
            for path in sorted(self.root.glob("finding-*.json"))
        ]

    def for_investigation(self, investigation_id: str) -> list[InvestigationFinding]:
        return [item for item in self.all() if item.investigation_id == investigation_id]


def export_dossier(
    findings: Iterable[InvestigationFinding],
    context: FindingContext,
) -> dict[str, object]:
    """A stable, reviewable summary of findings with their standing and conflicts."""

    items = sorted(findings, key=lambda item: item.finding_id)
    checks = {item.finding_id: check_finding(item, context, items) for item in items}
    entries = []
    for item in items:
        check = checks[item.finding_id]
        entries.append(
            {
                "finding_id": item.finding_id,
                "finding_version": item.finding_version,
                "kind": item.kind.value,
                "statement": item.statement,
                "source": item.source.model_dump(mode="json"),
                "reconstruction": item.reconstruction.model_dump(mode="json"),
                "steps": [ref.step_id for ref in item.steps],
                "interpretations": list(item.interpretation_ids),
                "claims": [ref.key for ref in item.claims],
                "support": [
                    {
                        "support_id": ref.support_id,
                        "kind": ref.support_kind.value,
                        "outcome": ref.outcome.value,
                    }
                    for ref in item.support
                ],
                "support_level": item.derived_support.value,
                "review_level": item.derived_review.value,
                "lifecycle": item.lifecycle.value,
                "standing": check.standing.value,
                "problems": list(check.problems),
                "stale_reasons": list(check.stale_reasons),
                "superseded_by": list(check.superseded_by),
                "unresolved_obligations": list(item.unresolved_obligations),
                "limitations": list(item.limitations),
                "fixture": item.fixture,
            }
        )
    return {
        "schema_version": "math-finding-dossier-v1",
        "vocabulary_version": FINDING_VOCABULARY_VERSION,
        "findings": entries,
        "conflicts": [item.model_dump(mode="json") for item in detect_conflicts(items)],
    }


def load_reconstruction(path: Path) -> ArgumentReconstruction:
    return ArgumentReconstruction.model_validate_json(path.read_text(encoding="utf-8"))


def dossier_json(dossier: Mapping[str, object]) -> str:
    return json.dumps(dossier, indent=2, sort_keys=True) + "\n"
