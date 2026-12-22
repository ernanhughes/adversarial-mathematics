"""Theorem communication: source, interpretation, and one exact claim."""

from __future__ import annotations

import re
from enum import StrEnum
from typing import Literal

from pydantic import Field, field_validator, model_validator

from math_engine.canonical import canonical_json, derived_id, is_sha256
from math_engine.models import Claim, FrozenModel, Quantifier
from math_engine.source_artifacts import (
    LanguageSourceRef,
    LanguageStateRef,
    SourceArtifact,
    SourceSpan,
)


class InterpretationStanding(StrEnum):
    SELECTED = "selected"
    ALTERNATIVE = "alternative"
    UNRESOLVED = "unresolved"
    REJECTED = "rejected"
    SUPERSEDED = "superseded"


class CommunicationStanding(StrEnum):
    DRAFT = "draft"
    CONTRACTED = "contracted"
    MIGRATED = "migrated"
    STALE = "stale"
    RETIRED = "retired"


class ClaimRole(StrEnum):
    SOURCE_CLAIM = "source_claim"
    FORMAL_STATEMENT = "formal_statement"
    NEGATIVE_CONTROL = "negative_control"
    COMPARATOR = "comparator"
    DERIVED = "derived"


class ClaimNormalization(FrozenModel):
    field: Literal["statement", "definitions", "assumptions", "quantifiers"]
    source_value: str
    claim_value: str
    explanation: str

    @field_validator("explanation")
    @classmethod
    def _explained(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("a normalization explanation is required")
        return value


class InterpretationCandidate(FrozenModel):
    schema_version: Literal["math-interpretation-v1"] = "math-interpretation-v1"
    interpretation_id: str
    span_id: str
    statement: str
    definitions: dict[str, str] = Field(default_factory=dict)
    assumptions: tuple[str, ...] = ()
    quantifiers: tuple[Quantifier, ...] = ()
    standing: InterpretationStanding
    rationale: str
    provenance: tuple[str, ...] = ()
    unresolved_obligations: tuple[str, ...] = ()

    @field_validator("statement", "rationale")
    @classmethod
    def _non_empty(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("interpretation statement and rationale must be non-empty")
        return value

    def semantic_payload(self) -> dict[str, object]:
        return self.model_dump(mode="json", exclude={"interpretation_id"})

    @property
    def semantic_id(self) -> str:
        return derived_id("interpretation", self.semantic_payload())

    @model_validator(mode="after")
    def _derived_id(self) -> InterpretationCandidate:
        expected = self.semantic_id
        if self.interpretation_id and self.interpretation_id != expected:
            raise ValueError("interpretation_id does not match semantic identity")
        object.__setattr__(self, "interpretation_id", expected)
        return self


class TheoremCommunication(FrozenModel):
    schema_version: Literal["math-theorem-communication-v1"] = (
        "math-theorem-communication-v1"
    )
    communication_id: str
    name: str
    source_artifacts: tuple[SourceArtifact, ...]
    source_spans: tuple[SourceSpan, ...]
    language_source: LanguageSourceRef | None = None
    language_state: LanguageStateRef | None = None
    interpretations: tuple[InterpretationCandidate, ...]
    selected_interpretation_id: str | None = None
    claim: Claim
    claim_fingerprint: str
    claim_role: ClaimRole
    standing: CommunicationStanding
    claim_normalizations: tuple[ClaimNormalization, ...] = ()
    lineage: tuple[str, ...] = ()
    migration_note: str | None = None
    limitations: tuple[str, ...] = ()
    provenance: tuple[str, ...] = ()
    unresolved_obligations: tuple[str, ...] = ()

    @field_validator("name")
    @classmethod
    def _name_does_not_assert_truth(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("communication name must be non-empty")
        lowered = value.lower()
        if re.search(r"\b(?:proved|proven|verified|is true|true theorem)\b", lowered):
            raise ValueError("communication name must not imply truth")
        return value

    @field_validator("claim_fingerprint")
    @classmethod
    def _fingerprint(cls, value: str) -> str:
        if not is_sha256(value):
            raise ValueError("claim_fingerprint must be lowercase SHA-256")
        return value

    def semantic_payload(self) -> dict[str, object]:
        return self.model_dump(mode="json", exclude={"communication_id"})

    @property
    def semantic_id(self) -> str:
        return derived_id("communication", self.semantic_payload())

    @property
    def content_hash(self) -> str:
        from math_engine.canonical import content_hash

        return content_hash(self)

    @model_validator(mode="after")
    def _validate_closure(self) -> TheoremCommunication:
        expected = self.semantic_id
        if self.communication_id and self.communication_id != expected:
            raise ValueError("communication_id does not match semantic identity")
        object.__setattr__(self, "communication_id", expected)
        artifact_ids = [item.artifact_id for item in self.source_artifacts]
        if len(artifact_ids) != len(set(artifact_ids)):
            raise ValueError("source artifact IDs must be unique")
        span_ids = [item.span_id for item in self.source_spans]
        if len(span_ids) != len(set(span_ids)):
            raise ValueError("source span IDs must be unique")
        if self.claim_role is ClaimRole.SOURCE_CLAIM and not (
            self.source_artifacts and self.source_spans and self.interpretations
        ):
            raise ValueError(
                "a source claim needs an artifact, a span, and an interpretation"
            )
        for span in self.source_spans:
            if span.artifact_id not in artifact_ids:
                raise ValueError("source span references an unknown artifact")
        interpretation_ids = [
            item.interpretation_id for item in self.interpretations
        ]
        if len(interpretation_ids) != len(set(interpretation_ids)):
            raise ValueError("interpretation IDs must be unique")
        for interpretation in self.interpretations:
            if interpretation.span_id not in span_ids:
                raise ValueError("interpretation references an unknown source span")
        if self.language_source is not None:
            unknown = set(self.language_source.artifact_ids) - set(artifact_ids)
            if unknown:
                raise ValueError(
                    "language source references unknown source artifacts"
                )
        if self.claim_fingerprint != self.claim.fingerprint:
            raise ValueError("claim_fingerprint does not match the embedded claim")
        if self.standing is CommunicationStanding.CONTRACTED:
            if self.selected_interpretation_id is None:
                raise ValueError("contracted communication needs a selected interpretation")
            selected = [
                item
                for item in self.interpretations
                if item.interpretation_id == self.selected_interpretation_id
            ]
            if len(selected) != 1:
                raise ValueError("selected interpretation must resolve uniquely")
            if selected[0].standing is not InterpretationStanding.SELECTED:
                raise ValueError("selected interpretation must have standing=selected")
        elif self.selected_interpretation_id is not None:
            if self.selected_interpretation_id not in interpretation_ids:
                raise ValueError("selected interpretation ID is unknown")
        if (
            self.standing
            in {CommunicationStanding.MIGRATED, CommunicationStanding.STALE}
            and not self.migration_note
            and not self.lineage
        ):
            raise ValueError("migrated or stale communication needs lineage or note")
        if self.communication_id in self.lineage:
            raise ValueError("communication cannot be its own lineage")
        self._validate_selected_claim_alignment()
        return self

    def _validate_selected_claim_alignment(self) -> None:
        if self.selected_interpretation_id is None:
            return
        selected = next(
            item
            for item in self.interpretations
            if item.interpretation_id == self.selected_interpretation_id
        )
        comparisons = {
            "statement": (
                selected.statement,
                self.claim.canonical_formulation,
            ),
            "definitions": (
                canonical_json(selected.definitions),
                canonical_json(self.claim.definitions),
            ),
            "assumptions": (
                canonical_json(selected.assumptions),
                canonical_json(
                    tuple(item.canonical_formulation for item in self.claim.assumptions)
                ),
            ),
            "quantifiers": (
                canonical_json(selected.quantifiers),
                canonical_json(self.claim.quantifiers),
            ),
        }
        for field, (source_value, claim_value) in comparisons.items():
            if source_value == claim_value:
                continue
            match = next(
                (
                    item
                    for item in self.claim_normalizations
                    if item.field == field
                    and item.source_value == source_value
                    and item.claim_value == claim_value
                    and item.explanation.strip()
                ),
                None,
            )
            if match is None:
                raise ValueError(
                    f"selected interpretation field {field!r} differs from the claim "
                    "without an exact normalization explanation"
                )


def build_interpretation(**data: object) -> InterpretationCandidate:
    payload = dict(data)
    payload["interpretation_id"] = ""
    return InterpretationCandidate.model_validate(payload)


def build_theorem_communication(**data: object) -> TheoremCommunication:
    payload = dict(data)
    payload["communication_id"] = ""
    return TheoremCommunication.model_validate(payload)
