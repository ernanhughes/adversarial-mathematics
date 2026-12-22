"""Versioned claim and evidence models.

Evidence belongs to a claim version and an assumption set; a result cannot
silently migrate to a changed proposition.
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class FrozenModel(BaseModel):
    """Immutable value object used in recorded evidence."""

    model_config = ConfigDict(frozen=True, extra="forbid")


class EvidenceStatus(StrEnum):
    FORMALLY_VERIFIED = "formally_verified"
    REFUTED_BY_VALID_COUNTEREXAMPLE = "refuted_by_valid_counterexample"
    COMPUTATION_VERIFIED_WITHIN_DOMAIN = "computation_verified_within_stated_domain"
    EMPIRICALLY_SUPPORTED = "empirically_supported"
    EMPIRICALLY_CHALLENGED = "empirically_challenged"
    INCONCLUSIVE = "inconclusive"
    UNSUPPORTED = "unsupported"
    NOT_EVALUATED = "not_evaluated"


class ExecutionStatus(StrEnum):
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    NOT_INSTALLED = "not_installed"
    UNSUPPORTED = "unsupported"
    TIMED_OUT = "timed_out"
    SKIPPED = "skipped"


class ExecutionMode(StrEnum):
    ACTUAL = "actual"
    SIMULATED = "simulated"


class AssumptionRole(StrEnum):
    AXIOM = "axiom"
    DEFINITION = "definition"
    DOMAIN = "domain"
    SIDE_CONDITION = "side_condition"
    DERIVED = "derived"


class Assumption(FrozenModel):
    assumption_id: str
    statement: str
    canonical_formulation: str
    role: AssumptionRole
    source_ids: tuple[str, ...] = ()


class Quantifier(FrozenModel):
    kind: Literal["forall", "exists"]
    variable: str
    domain: str
    restrictions: tuple[str, ...] = ()


class SourceReference(FrozenModel):
    source_id: str
    title: str
    source_type: Literal[
        "mathematical_literature",
        "historical_source",
        "scientific_experiment",
        "software_documentation",
        "software_repository",
    ]
    url: str
    version: str | None = None
    published_date: str | None = None
    accessed_date: str | None = None
    locator: str | None = None
    limitations: tuple[str, ...] = ()


class ProvenanceRecord(FrozenModel):
    producer: str
    activity: str
    recorded_at: datetime
    command: tuple[str, ...] = ()
    artifact_path: str | None = None
    sha256: str | None = None
    tool_version: str | None = None


class FormalizationBinding(FrozenModel):
    """Declared mapping from a common claim to a tool-specific proposition.

    This record is evidence about intent, not a proof of semantic equivalence.
    """

    binding_id: str
    system: str
    artifact_path: str
    proposition: str
    quantifiers: tuple[Quantifier, ...]
    assumption_ids: tuple[str, ...]
    introduced_assumptions: tuple[Assumption, ...] = ()
    units: str
    conventions: tuple[str, ...] = ()
    equivalence_obligations: tuple[str, ...] = ()

    def contract_signature(self) -> str:
        material = {
            "quantifiers": [item.model_dump(mode="json") for item in self.quantifiers],
            "assumption_ids": sorted(self.assumption_ids),
            "introduced_assumptions": sorted(
                item.canonical_formulation for item in self.introduced_assumptions
            ),
            "units": self.units,
            "conventions": sorted(self.conventions),
        }
        return hashlib.sha256(
            json.dumps(material, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()


class Claim(FrozenModel):
    schema_version: Literal["math-claim-v1"] = "math-claim-v1"
    claim_id: str
    version: str
    human_statement: str
    canonical_formulation: str
    domain: str
    structures: tuple[str, ...]
    definitions: dict[str, str]
    assumptions: tuple[Assumption, ...]
    quantifiers: tuple[Quantifier, ...]
    dependencies: tuple[str, ...] = ()
    sources: tuple[SourceReference, ...] = ()
    applicable_systems: tuple[str, ...] = ()
    formalizations: tuple[FormalizationBinding, ...] = ()
    unresolved_obligations: tuple[str, ...] = ()
    limitations: tuple[str, ...] = ()
    provenance: tuple[ProvenanceRecord, ...] = ()

    @model_validator(mode="after")
    def validate_references(self) -> Claim:
        assumption_ids = [item.assumption_id for item in self.assumptions]
        if len(assumption_ids) != len(set(assumption_ids)):
            raise ValueError("assumption IDs must be unique within a claim")
        source_ids = [item.source_id for item in self.sources]
        if len(source_ids) != len(set(source_ids)):
            raise ValueError("source IDs must be unique within a claim")
        known_sources = set(source_ids)
        for assumption in self.assumptions:
            missing_sources = set(assumption.source_ids) - known_sources
            if missing_sources:
                raise ValueError(
                    f"assumption {assumption.assumption_id} references unknown sources: "
                    f"{sorted(missing_sources)}"
                )
        known = set(assumption_ids)
        for binding in self.formalizations:
            missing = set(binding.assumption_ids) - known
            if missing:
                raise ValueError(
                    f"formalization {binding.binding_id} references unknown assumptions: "
                    f"{sorted(missing)}"
                )
        return self

    @property
    def key(self) -> str:
        return f"{self.claim_id}@{self.version}"

    @property
    def fingerprint(self) -> str:
        material = self.model_dump(mode="json", exclude={"provenance"})
        encoded = json.dumps(material, sort_keys=True, separators=(",", ":")).encode()
        return hashlib.sha256(encoded).hexdigest()


class Counterexample(FrozenModel):
    assignment: dict[str, str]
    expected_expression: str
    actual_expression: str
    residual: str
    validation: str


class EvidenceResult(FrozenModel):
    schema_version: Literal["math-evidence-v1"] = "math-evidence-v1"
    result_id: str
    claim_id: str
    claim_version: str
    claim_fingerprint: str
    system: str
    status: EvidenceStatus
    execution_status: ExecutionStatus
    execution_mode: ExecutionMode
    summary: str
    encoded_domain: str
    assumption_ids: tuple[str, ...]
    tool_version: str | None = None
    command: tuple[str, ...] = ()
    started_at: datetime
    finished_at: datetime
    inputs: dict[str, Any] = Field(default_factory=dict)
    outputs: dict[str, Any] = Field(default_factory=dict)
    counterexample: Counterexample | None = None
    unresolved_obligations: tuple[str, ...] = ()
    limitations: tuple[str, ...] = ()
    artifact_paths: tuple[str, ...] = ()

    @model_validator(mode="after")
    def prevent_evidence_inflation(self) -> EvidenceResult:
        strong = {
            EvidenceStatus.FORMALLY_VERIFIED,
            EvidenceStatus.COMPUTATION_VERIFIED_WITHIN_DOMAIN,
            EvidenceStatus.REFUTED_BY_VALID_COUNTEREXAMPLE,
        }
        if self.status in strong and self.execution_mode is not ExecutionMode.ACTUAL:
            raise ValueError("simulated execution cannot produce strong evidence")
        if self.status in strong and self.execution_status is not ExecutionStatus.SUCCEEDED:
            raise ValueError("strong evidence requires a successful execution")
        if (
            self.status is EvidenceStatus.REFUTED_BY_VALID_COUNTEREXAMPLE
            and self.counterexample is None
        ):
            raise ValueError("refutation requires a concrete validated counterexample")
        return self


class ToolCapability(FrozenModel):
    system: str
    executable: str | None
    available: bool
    version: str | None = None
    reason: str | None = None


class EquivalenceFinding(FrozenModel):
    left_binding: str
    right_binding: str
    declared_metadata_aligned: bool
    mismatches: tuple[str, ...] = ()
    unresolved_obligations: tuple[str, ...] = ()
    conclusion: Literal[
        "declared_alignment_only",
        "declared_mismatch",
        "semantic_equivalence_not_established",
    ]


class ClaimAssessment(FrozenModel):
    claim_id: str
    claim_version: str
    claim_fingerprint: str
    overall_status: EvidenceStatus
    rationale: str
    supporting_result_ids: tuple[str, ...] = ()
    conflicting_result_ids: tuple[str, ...] = ()
    unresolved_obligations: tuple[str, ...] = ()


class QualificationReport(FrozenModel):
    schema_version: Literal["math-investigation-report-v1"] = "math-investigation-report-v1"
    investigation_id: str
    generated_at: datetime
    claims: tuple[Claim, ...]
    results: tuple[EvidenceResult, ...]
    assessments: tuple[ClaimAssessment, ...]
    capabilities: tuple[ToolCapability, ...]
    equivalence_findings: tuple[EquivalenceFinding, ...]
    environment: dict[str, str]
    limitations: tuple[str, ...]


def assess_claim(claim: Claim, results: list[EvidenceResult]) -> ClaimAssessment:
    """Conservatively aggregate evidence without voting between systems."""

    relevant = [
        result
        for result in results
        if result.claim_id == claim.claim_id
        and result.claim_version == claim.version
        and result.claim_fingerprint == claim.fingerprint
    ]
    actual = [
        result
        for result in relevant
        if result.execution_mode is ExecutionMode.ACTUAL
        and result.execution_status is ExecutionStatus.SUCCEEDED
    ]
    verified = [r for r in actual if r.status is EvidenceStatus.FORMALLY_VERIFIED]
    refuted = [
        r for r in actual if r.status is EvidenceStatus.REFUTED_BY_VALID_COUNTEREXAMPLE
    ]
    computed = [
        r
        for r in actual
        if r.status is EvidenceStatus.COMPUTATION_VERIFIED_WITHIN_DOMAIN
    ]

    obligations = tuple(
        dict.fromkeys(
            [*claim.unresolved_obligations]
            + [item for result in relevant for item in result.unresolved_obligations]
        )
    )
    if verified and refuted:
        return ClaimAssessment(
            claim_id=claim.claim_id,
            claim_version=claim.version,
            claim_fingerprint=claim.fingerprint,
            overall_status=EvidenceStatus.INCONCLUSIVE,
            rationale=(
                "A kernel-verification result and a validated counterexample conflict. "
                "The encodings, assumptions, claim fingerprints, and certificates require audit."
            ),
            supporting_result_ids=tuple(r.result_id for r in verified),
            conflicting_result_ids=tuple(r.result_id for r in refuted),
            unresolved_obligations=obligations,
        )
    if refuted:
        return ClaimAssessment(
            claim_id=claim.claim_id,
            claim_version=claim.version,
            claim_fingerprint=claim.fingerprint,
            overall_status=EvidenceStatus.REFUTED_BY_VALID_COUNTEREXAMPLE,
            rationale="At least one concrete counterexample was independently re-evaluated.",
            supporting_result_ids=tuple(r.result_id for r in refuted),
            unresolved_obligations=obligations,
        )
    if verified:
        return ClaimAssessment(
            claim_id=claim.claim_id,
            claim_version=claim.version,
            claim_fingerprint=claim.fingerprint,
            overall_status=EvidenceStatus.FORMALLY_VERIFIED,
            rationale=(
                "At least one actual proof-kernel execution accepted the stated formal claim. "
                "This does not by itself establish cross-system equivalence or physical adequacy."
            ),
            supporting_result_ids=tuple(r.result_id for r in verified),
            unresolved_obligations=obligations,
        )
    if computed:
        return ClaimAssessment(
            claim_id=claim.claim_id,
            claim_version=claim.version,
            claim_fingerprint=claim.fingerprint,
            overall_status=EvidenceStatus.COMPUTATION_VERIFIED_WITHIN_DOMAIN,
            rationale=(
                "Installed computational tools verified the encoded claim in their stated domains; "
                "no executed proof-kernel result is being claimed."
            ),
            supporting_result_ids=tuple(r.result_id for r in computed),
            unresolved_obligations=obligations,
        )
    if relevant:
        return ClaimAssessment(
            claim_id=claim.claim_id,
            claim_version=claim.version,
            claim_fingerprint=claim.fingerprint,
            overall_status=EvidenceStatus.INCONCLUSIVE,
            rationale="Attempts were recorded, but none established or refuted this claim.",
            unresolved_obligations=obligations,
        )
    return ClaimAssessment(
        claim_id=claim.claim_id,
        claim_version=claim.version,
        claim_fingerprint=claim.fingerprint,
        overall_status=EvidenceStatus.NOT_EVALUATED,
        rationale="No result matching this exact claim version and fingerprint was recorded.",
        unresolved_obligations=obligations,
    )
