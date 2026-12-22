"""Strict records and content identities using the existing Math contracts."""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Literal

from pydantic import Field

from math_engine.canonical import content_hash, derived_id
from math_engine.models import FrozenModel


class Budget(FrozenModel):
    """Configurable hard limits. Stage 01 Chapter 20 values live in chapter20.json.

    MATH-AP-01 first live run showed a reasoning model can spend a 4096-token output
    cap entirely on hidden reasoning, so output and total ceilings are configurable.
    """

    strategies: int = Field(default=3, ge=3, le=6)
    candidates_per_strategy: int = Field(default=2, ge=1, le=4)
    total_attempts: int = Field(default=7, ge=1, le=24)
    seconds: int = Field(default=2400, ge=1, le=7200)
    checker_seconds: int = Field(default=120, ge=1, le=600)
    tokens: int = Field(default=150000, ge=1, le=500000)
    output_tokens: int = Field(default=12000, ge=256, le=32000)
    cost: float = Field(default=0.75, gt=0, le=5.0)
    model_calls: int = Field(default=14, ge=1, le=60)
    truncation_retries: int = Field(default=1, ge=0, le=3)


class Strategy(FrozenModel):
    family: Literal["normalization", "expansion", "structural"]
    explanation: str = Field(min_length=15, max_length=4000)
    intermediate_lemmas: tuple[str, ...]
    assumptions: tuple[str, ...]
    system: Literal["lean4"] = "lean4"


class Candidate(FrozenModel):
    proof: str = Field(min_length=1, max_length=16000)
    explanation: str = Field(min_length=1, max_length=4000)
    dependencies: tuple[str, ...] = ()
    auxiliary_lemmas: tuple[str, ...] = ()
    assumptions: tuple[str, ...] = ()


class CampaignConfig(FrozenModel):
    schema_version: Literal["math-ap01-campaign-v1"] = "math-ap01-campaign-v1"
    pilot: Literal["chapter20"] = "chapter20"
    claim_path: Literal["experiments/relativity/special/lorentz-algebraic.claim.json"]
    expected_fingerprint: str
    protection_path: str
    adversarial_config: str
    budget: Budget = Budget()
    thinking: Literal["off", "minimal", "low", "medium", "high", "xhigh"] | None = "medium"


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def identified(kind: str, **payload) -> dict:
    return {"id": derived_id(f"ap01-{kind}", payload), **payload}


def sealed(payload: dict) -> dict:
    return {**payload, "content_sha256": content_hash(payload)}


def unseal(record: dict) -> dict:
    payload = {k: v for k, v in record.items() if k != "content_sha256"}
    if content_hash(payload) != record.get("content_sha256"):
        raise ValueError("Evidence integrity mismatch")
    return payload
