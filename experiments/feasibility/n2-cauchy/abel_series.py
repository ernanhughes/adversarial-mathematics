"""N2-CAUCHY-00: computational reconstruction of Abel's 1826 series.

    S(x) = sin x - (1/2) sin 2x + (1/3) sin 3x - ... = sum_{n>=1} (-1)^(n+1) sin(n x) / n

Abel's remark (Crelle 1, footnote to Lehrsatz V): the sum is discontinuous at every
x = (2m+1) pi. This script checks numerically and symbolically what can be checked
without a convergence proof. It is a feasibility record, not evidence:

1. Every partial sum is continuous, and S_N(pi) = 0 exactly (sin(n pi) = 0).
2. For x in (-pi, pi) the partial sums approach x/2 (numerically, several N).
   The left limit at pi is therefore pi/2, not S(pi) = 0: a jump of pi/2 on each side.
3. The Fourier sine coefficients of x/2 on (-pi, pi) are exactly (-1)^(n+1)/n
   (SymPy, symbolic). This identifies the series as the Fourier series of x/2;
   that the series converges *to* x/2 is Dirichlet's theorem, which is not checked here.
4. The convergence is not uniform near pi: sup |x/2 - S_N(x)| stays near pi/2 for all N.
5. Relation to Cauchy's 1853 series sum sin(n t)/n: substituting t = pi - x gives Abel's
   series term by term (symbolic, for integer n).
"""

from __future__ import annotations

import json
import math

import sympy as sp


def partial(x: float, n_terms: int) -> float:
    return math.fsum((-1) ** (n + 1) * math.sin(n * x) / n for n in range(1, n_terms + 1))


def main() -> int:
    record: dict = {"schema": "n2-abel-series-feasibility/1", "sympy": sp.__version__}

    x = sp.Symbol("x")
    n_int = sp.Symbol("n", integer=True, positive=True)
    exact_at_pi = all(sp.sin(k * sp.pi) == 0 for k in range(1, 200))
    record["partial_sums_vanish_at_pi"] = exact_at_pi

    rows = []
    for delta in (0.5, 0.1, 0.01):
        point = math.pi - delta
        rows.append(
            {
                "x": f"pi - {delta}",
                "target_x_over_2": point / 2,
                **{f"S_{N}": partial(point, N) for N in (10, 100, 1000, 100000)},
            }
        )
    record["partial_sums_near_pi"] = rows

    b_n = sp.simplify(sp.integrate((x / 2) * sp.sin(n_int * x), (x, -sp.pi, sp.pi)) / sp.pi)
    expected = (-1) ** (n_int + 1) / n_int
    record["fourier_coefficient_of_x_over_2"] = str(b_n)
    record["coefficient_matches_abel"] = bool(sp.simplify(b_n - expected) == 0)

    sup_errors = {}
    for N in (10, 100, 1000, 10000):
        point = math.pi - 1.0 / (N * N)
        sup_errors[str(N)] = point / 2 - partial(point, N)
    record["error_at_pi_minus_1_over_N2"] = sup_errors
    # The error at a point just left of pi stays near pi/2 instead of shrinking with N.
    record["nonuniform"] = all(err > 1.4 for err in sup_errors.values())

    cauchy_term = sp.sin(n_int * (sp.pi - x)) / n_int
    abel_term = (-1) ** (n_int + 1) * sp.sin(n_int * x) / n_int
    record["cauchy_1853_series_at_pi_minus_x_equals_abel"] = bool(
        sp.simplify(sp.expand_trig(cauchy_term) - abel_term) == 0
        or sp.simplify(sp.expand(sp.expand_trig(cauchy_term - abel_term))) == 0
    )

    print(json.dumps(record, indent=2))
    ok = (
        exact_at_pi
        and record["coefficient_matches_abel"]
        and record["nonuniform"]
        and record["cauchy_1853_series_at_pi_minus_x_equals_abel"]
        and all(abs(r["S_100000"] - r["target_x_over_2"]) < 1e-3 for r in rows)
    )
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
