"""Elementary Ramsey investigation: R(3,3) = 6 by exhaustive computation.

Deterministic, standard library only. Enumerates all 2^15 red/blue edge-colorings
of K6, checks every triangle for monochromaticity, and validates the 5-cycle
lower-bound witness. This demonstrates the *finite exact* R(3,3)=6 base case used
as a teaching bridge to OpenAI's multicolor asymptotic bound
(`erdos_problem_183_explicit`); it does not verify that bound.
"""

from __future__ import annotations

N6 = 6
N5 = 5
EDGES_6 = [(i, j) for i in range(N6) for j in range(i + 1, N6)]
TRIANGLES_6 = [(i, j, k) for i in range(N6) for j in range(i + 1, N6) for k in range(j + 1, N6)]
EDGES_5 = [(i, j) for i in range(N5) for j in range(i + 1, N5)]
TRIANGLES_5 = [(i, j, k) for i in range(N5) for j in range(i + 1, N5) for k in range(j + 1, N5)]

# Standard extremal 2-coloring of K5 with no monochromatic triangle:
# red 5-cycle 0-1-2-3-4-0, remaining edges blue.
RED_CYCLE = {frozenset(e) for e in [(0, 1), (1, 2), (2, 3), (3, 4), (4, 0)]}


def coloring_dict(n: int, bits: int) -> dict[frozenset, int]:
    edges = [(i, j) for i in range(n) for j in range(i + 1, n)]
    return {frozenset(e): (bits >> k) & 1 for k, e in enumerate(edges)}


def has_monochromatic_triangle(coloring: dict[frozenset, int], triangles: list) -> bool:
    for i, j, k in triangles:
        c = coloring[frozenset((i, j))]
        if coloring[frozenset((i, k))] == c and coloring[frozenset((j, k))] == c:
            return True
    return False


def five_cycle_witness() -> dict[frozenset, int]:
    return {frozenset(e): (1 if frozenset(e) in RED_CYCLE else 0) for e in EDGES_5}


def check_k6() -> dict:
    total = 0
    bad = 0
    for bits in range(1 << len(EDGES_6)):
        total += 1
        if not has_monochromatic_triangle(coloring_dict(N6, bits), TRIANGLES_6):
            bad += 1
    return {"colorings_enumerated": total, "counterexamples": bad,
            "expected_colorings": 2**15, "claim_holds": bad == 0}


def check_k5_witness() -> dict:
    w = five_cycle_witness()
    return {"witness_has_mono_triangle": has_monochromatic_triangle(w, TRIANGLES_5),
            "lower_bound_holds": not has_monochromatic_triangle(w, TRIANGLES_5)}


def main() -> dict:
    k6 = check_k6()
    k5 = check_k5_witness()
    holds = k6["claim_holds"] and k5["lower_bound_holds"]
    result = {"k6": k6, "k5": k5, "verdict": "R33_equals_6" if holds else "FAILED"}
    print(f"enumerated: {k6['colorings_enumerated']} (expected {k6['expected_colorings']})")
    print(f"K6 counterexamples (mono-triangle-free): {k6['counterexamples']}")
    print(f"K5 red-5-cycle has mono triangle: {k5['witness_has_mono_triangle']}")
    print(f"verdict: {result['verdict']}")
    return result


if __name__ == "__main__":
    main()
