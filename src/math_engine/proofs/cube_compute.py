"""Independent computation for the tutorial investigation T1 (Part III, chapter 9).

    python -m math_engine.proofs.cube_compute [--up-to N] [--claim-all-k]

Exact integer arithmetic, standard library only. It checks the claim
"6 divides n**3 - n" for n = 0..N, and tests the tempting generalization
"k divides n**k - n" for k = 1..12 and n = 0..12, reporting which k fail and
the first counterexample.

A computation over finitely many n proves nothing about all n (Part II,
chapter 1). It is an independent check of the kernel's result on the cases it
covers, and a search for counterexamples to the generalization.

``--claim-all-k`` is a failure control: it asserts the generalization and
must be refused.
"""

from __future__ import annotations

import argparse
import json


def first_counterexample(k_max: int, n_max: int) -> tuple[int, int] | None:
    for k in range(1, k_max + 1):
        for n in range(n_max + 1):
            if (n**k - n) % k:
                return k, n
    return None


def compute(up_to: int, k_max: int = 12, n_max: int = 12) -> dict:
    six_fails = [n for n in range(up_to + 1) if (n**3 - n) % 6]
    failing_k = [k for k in range(1, k_max + 1) if any((n**k - n) % k for n in range(n_max + 1))]
    holding_k = [k for k in range(1, k_max + 1) if k not in failing_k]
    witness = first_counterexample(k_max, n_max)
    ok = not six_fails and witness == (4, 2)
    return {
        "schema": "t1-cube-compute/1",
        "claim": "6 divides n^3 - n",
        "checked_n": f"0..{up_to}",
        "claim_failures": six_fails[:10],
        "generalization": "k divides n^k - n",
        "checked_k": f"1..{k_max}",
        "checked_generalization_n": f"0..{n_max}",
        "k_that_hold_on_this_range": holding_k,
        "k_that_fail": failing_k,
        "first_counterexample": {"k": witness[0], "n": witness[1]} if witness else None,
        "witness_value": (2**4 - 2) if witness == (4, 2) else None,
        "verdict": "claim_holds_generalization_refuted" if ok else "not_as_claimed",
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="cube_compute")
    parser.add_argument("--up-to", type=int, default=10000)
    parser.add_argument(
        "--claim-all-k",
        action="store_true",
        help="failure control: assert that k divides n^k - n for every k and n",
    )
    args = parser.parse_args(argv)
    record = compute(args.up_to)
    print(json.dumps(record, indent=2))
    if args.claim_all_k:
        w = record["first_counterexample"]
        if w is not None:
            print(f"claim fails: k = {w['k']}, n = {w['n']}: {w['k']} does not divide "
                  f"{w['n']}^{w['k']} - {w['n']} = {w['n'] ** w['k'] - w['n']}")
            return 1
        return 0
    return 0 if record["verdict"] == "claim_holds_generalization_refuted" else 1


if __name__ == "__main__":
    raise SystemExit(main())
