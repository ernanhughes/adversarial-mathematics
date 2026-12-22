"""Minimal AI boundary; MATH01 does not require or invoke a model."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Literal, Protocol

from pydantic import BaseModel, ConfigDict


class AgentRole(StrEnum):
    FORMALIZER = "formalizer"
    PROVER = "prover"
    CRITIC = "critic"
    EQUIVALENCE_AUDITOR = "equivalence_auditor"
    EVIDENCE_EVALUATOR = "evidence_evaluator"
    RESEARCH_REPORTER = "research_reporter"


class CandidateProposal(BaseModel):
    """Untrusted model output that can never itself be verification evidence."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    proposal_id: str
    role: AgentRole
    claim_id: str
    claim_version: str
    content: str
    provider: str
    model: str
    created_at: datetime
    status: Literal["unverified_candidate"] = "unverified_candidate"


class ModelProvider(Protocol):
    """The only boundary through which a future configured model may be called."""

    @property
    def provider_name(self) -> str: ...

    def generate(self, *, system: str, prompt: str) -> str: ...


class InvestigationAgent(Protocol):
    role: AgentRole

    def propose(self, *, claim_json: str) -> CandidateProposal: ...
