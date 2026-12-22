"""Independent numerical check for N2-ABEL-F1 (the finite cosine sum).

Evaluates both sides of

    sum_{n=1}^{N} cos(n t) = sin((N + 1/2) t) / (2 sin(t/2)) - c

at 50 significant digits (mpmath) for N = 0..60 and t on a grid in (0, 2 pi)
and (-2 pi, 0), with c given on the command line (the true constant is 1/2).
Prints one JSON object; exit 0 if every difference is below 1e-40, else 1.
"""

from __future__ import annotations

import argparse
import json
from fractions import Fraction


def check(constant: Fraction) -> dict:
    import mpmath as mp

    mp.mp.dps = 50
    c = mp.mpf(constant.numerator) / constant.denominator
    worst = mp.mpf(0)
    points = 0
    ts = [mp.mpf(k) / 7 for k in range(1, 44)] + [-mp.mpf(k) / 7 for k in range(1, 44)]
    for t in ts:
        if abs(mp.sin(t / 2)) < mp.mpf("1e-20"):
            continue
        for big_n in range(61):
            lhs = mp.fsum(mp.cos(n * t) for n in range(1, big_n + 1))
            rhs = mp.sin((big_n + mp.mpf(1) / 2) * t) / (2 * mp.sin(t / 2)) - c
            worst = max(worst, abs(lhs - rhs))
            points += 1
    ok = worst < mp.mpf("1e-40")
    record = {
        "schema": "n2-abel-f1-compute/1",
        "mpmath": mp.__version__,
        "digits": 50,
        "constant": str(constant),
        "points": points,
        "max_abs_difference": mp.nstr(worst, 5),
        "verdict": "identity_holds" if ok else "identity_fails",
    }
    if not ok:
        record["message"] = f"identity fails with constant {constant}"
    return record


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="abel_f1_compute")
    parser.add_argument("--constant", default="1/2")
    args = parser.parse_args(argv)
    record = check(Fraction(args.constant))
    print(json.dumps(record, indent=2))
    return 0 if record["verdict"] == "identity_holds" else 1


if __name__ == "__main__":
    raise SystemExit(main())
