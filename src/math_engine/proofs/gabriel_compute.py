"""Independent computation for P08-GABRIEL-01 (Gabriel's horn).

Two separate checks, sharing no code with the Lean proofs:

* symbolic (SymPy): the improper volume integral of pi / x**2 over [1, oo),
  compared exactly with the claimed volume given on the command line (the true
  value is pi); the truncated volume pi * (1 - 1/b); and the divergence of the
  lower-bound integral of 2 pi / x;
* numerical (mpmath, 30 digits): the area integral up to b = 10, 10**2, ...,
  10**6, each compared with 2 pi log b, to show the lower bound holding and the
  area growing without bound.

Prints one JSON object; exit 0 if every check agrees with the claim, else 1.
"""

from __future__ import annotations

import argparse
import json


def check(claimed_volume: str) -> dict:
    import mpmath as mp
    import sympy as sp

    x, b = sp.symbols("x b", positive=True)
    claimed = sp.sympify(claimed_volume)
    volume = sp.integrate(sp.pi / x**2, (x, 1, sp.oo))
    truncated = sp.simplify(sp.integrate(sp.pi / x**2, (x, 1, b)))
    lower = sp.integrate(2 * sp.pi / x, (x, 1, sp.oo))

    volume_ok = sp.simplify(volume - claimed) == 0
    truncated_ok = sp.simplify(truncated - sp.pi * (1 - 1 / b)) == 0
    lower_diverges = lower == sp.oo

    mp.mp.dps = 30

    def area_integrand(t):
        return 2 * mp.pi / t * mp.sqrt(1 + t**-4)

    rows = []
    bound_ok = True
    for k in range(1, 7):
        upper = mp.mpf(10) ** k
        points = [mp.mpf(10) ** j for j in range(0, k + 1)]
        area = mp.quad(area_integrand, points)
        bound = 2 * mp.pi * mp.log(upper)
        bound_ok = bound_ok and area >= bound
        rows.append({"b": f"1e{k}", "area": mp.nstr(area, 12), "two_pi_log_b": mp.nstr(bound, 12)})
    growing = all(
        mp.mpf(rows[i + 1]["area"]) > mp.mpf(rows[i]["area"]) for i in range(len(rows) - 1)
    )

    ok = volume_ok and truncated_ok and lower_diverges and bound_ok and growing
    record = {
        "schema": "p08-gabriel-compute/1",
        "sympy": sp.__version__,
        "mpmath": mp.__version__,
        "claimed_volume": str(claimed),
        "volume_symbolic": str(volume),
        "volume_matches_claim": bool(volume_ok),
        "truncated_volume_symbolic": str(truncated),
        "truncated_matches_pi_1_minus_1_over_b": bool(truncated_ok),
        "lower_bound_integral": str(lower),
        "area_rows": rows,
        "area_at_least_2_pi_log_b": bool(bound_ok),
        "area_increasing": bool(growing),
        "verdict": "horn_as_claimed" if ok else "claim_fails",
    }
    if not ok:
        record["message"] = f"volume claim fails: the integral is {volume}, not {claimed}"
    return record


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="gabriel_compute")
    parser.add_argument("--volume", default="pi", help="claimed volume (SymPy expression)")
    args = parser.parse_args(argv)
    record = check(args.volume)
    print(json.dumps(record, indent=2))
    return 0 if record["verdict"] == "horn_as_claimed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
