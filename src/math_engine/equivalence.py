"""Conservative declared-contract comparison across formal systems."""

from __future__ import annotations

from itertools import combinations

from math_engine.models import Claim, EquivalenceFinding, FormalizationBinding


def compare_bindings(
    left: FormalizationBinding, right: FormalizationBinding
) -> EquivalenceFinding:
    mismatches: list[str] = []
    if left.quantifiers != right.quantifiers:
        mismatches.append("quantifiers")
    if set(left.assumption_ids) != set(right.assumption_ids):
        mismatches.append("common assumptions")
    left_added = {item.canonical_formulation for item in left.introduced_assumptions}
    right_added = {item.canonical_formulation for item in right.introduced_assumptions}
    if left_added != right_added:
        mismatches.append("introduced assumptions")
    if left.units != right.units:
        mismatches.append("units")
    if set(left.conventions) != set(right.conventions):
        mismatches.append("conventions")

    obligations = tuple(
        dict.fromkeys([*left.equivalence_obligations, *right.equivalence_obligations])
    )
    aligned = not mismatches
    if not aligned:
        conclusion = "declared_mismatch"
    elif obligations:
        conclusion = "semantic_equivalence_not_established"
    else:
        conclusion = "declared_alignment_only"
    return EquivalenceFinding(
        left_binding=left.binding_id,
        right_binding=right.binding_id,
        declared_metadata_aligned=aligned,
        mismatches=tuple(mismatches),
        unresolved_obligations=obligations,
        conclusion=conclusion,
    )


def audit_claim_bindings(claim: Claim) -> tuple[EquivalenceFinding, ...]:
    """Compare every declared pair without claiming semantic equivalence."""

    pairs = combinations(claim.formalizations, 2)
    return tuple(compare_bindings(left, right) for left, right in pairs)
