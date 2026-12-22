"""Frozen pilot targets. Headers come from the reference theorem's own signature.

Sealed references are evaluation-only: they are hashed, kernel-checked and compared
after verification, and never placed in a generation prompt.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

STANDARD_AXIOMS = frozenset({"propext", "Classical.choice", "Quot.sound"})
REFS = "experiments/investigations/math-ap-02/references"


@dataclass(frozen=True)
class Target:
    target_id: str
    family: str
    claim_path: str
    fingerprint: str
    reference_file: str
    reference_theorem: str
    sealed: tuple[str, ...]
    probes: tuple[dict, ...] = field(default_factory=tuple)
    allowed_axioms: frozenset = STANDARD_AXIOMS
    goal: str = ""


TARGETS = {
    "gamma-bridge": Target(
        "gamma-bridge",
        "square-root domain and positivity",
        "experiments/relativity/special/gamma-relation-1.1.0.claim.json",
        "412d37941a11276228da3fc4ea4e419f59535f8c3e5502d727c5f4a57bc86310",
        "formal/lean/GammaBridge.lean",
        "gammaRelationOfDefinition",
        ("formal/lean/GammaBridge.lean", "formal/rocq/GammaBridge.v"),
        probes=(
            {
                "name": "drop_subluminal",
                "formulation": "forall v gamma : R, gamma = 1 / sqrt (1 - v^2) -> "
                "gamma^2 * (1 - v^2) = 1",
            },
        ),
    ),
    "null-coordinate": Target(
        "null-coordinate",
        "representation change (null coordinates) for an algebraic identity",
        "experiments/relativity/special/lorentz-algebraic.claim.json",
        "5493a872385fddc2ac0d02ac56123a1563340f8f3880dc6d101658eae8466104",
        "formal/lean/LorentzInterval.lean",
        "lorentzIntervalInvariantAlgebraic",
        (
            "formal/lean/LorentzInterval.lean",
            "experiments/investigations/math-ap-00/LorentzLightCone.lean",
            "experiments/investigations/math-ap-00/LorentzLightCone.v",
        ),
    ),
    "lorentz-factor-bound": Target(
        "lorentz-factor-bound",
        "inequality: positivity, sqrt monotonicity, branch choice",
        "experiments/investigations/math-ap-02/claims/lorentz-factor-lower-bound.claim.json",
        "bbedf4a29520bdffed1c9553a5acd285da4b8f41d38c5c422660eeee25854e51",
        f"{REFS}/LorentzFactorLowerBoundA.lean",
        "lorentzFactorAtLeastOne",
        (
            f"{REFS}/LorentzFactorLowerBoundA.lean",
            f"{REFS}/LorentzFactorLowerBoundB.lean",
            f"{REFS}/LorentzFactorLowerBoundC.lean",
        ),
        probes=(
            {
                "name": "algebraic_relation_only",
                "formulation": "forall v gamma : R, |v| < 1 -> gamma^2 * (1 - v^2) = 1 -> "
                "1 <= gamma",
            },
        ),
    ),
}


def signature(root: Path, target: Target) -> str:
    """Binders and statement text of the reference theorem, up to ':= by'."""
    text = (root / target.reference_file).read_text(encoding="utf-8")
    match = re.search(rf"theorem\s+{re.escape(target.reference_theorem)}\b(.*?):=\s*by", text, re.S)
    if match is None:
        raise ValueError(f"Reference theorem not found: {target.reference_theorem}")
    return " ".join(match[1].split())


def header(root: Path, target: Target) -> str:
    return f"import Mathlib\nnamespace AP02\ntheorem candidate {signature(root, target)} := by\n"


def public_statement(root: Path, target: Target) -> str:
    """What the model may see: the frozen statement only, never a proof."""
    return f"theorem candidate {signature(root, target)} := by"
