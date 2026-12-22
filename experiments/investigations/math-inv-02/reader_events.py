"""Chapter 3 reader demonstration: Haraux's two collision times, exactly.

    python experiments/investigations/math-inv-02/reader_events.py [--v 3/5]

Units with c = 1 and D = 1; v is a rational in (0, 1). Everything is exact
(SymPy). The script prints the three events in both frames, the photon-M
separation on three slices of M's frame, and the two "collision times" with
the event each one starts from.

This is a reader-sized restatement of results already in the MATH-INV-02
record (D02, D03, D05, D06, D18A). It adds no new finding.
"""

from __future__ import annotations

import argparse
import json
from fractions import Fraction

import sympy as sp


def run(v: Fraction) -> dict:
    c, d = sp.Integer(1), sp.Integer(1)
    v = sp.Rational(v.numerator, v.denominator)
    gamma = 1 / sp.sqrt(1 - v**2 / c**2)
    alpha = 1 / gamma

    def to_m_frame(t, x):  # S -> S', M's rest frame (M moves at -v in S)
        return sp.simplify(gamma * (t + v * x / c**2)), sp.simplify(gamma * (x + v * t))

    events = {
        "E: photon emitted": (sp.Integer(0), sp.Integer(0)),
        "A: M at S-time 0": (sp.Integer(0), d),
        "B: photon meets M": (d / (c + v), c * d / (c + v)),
    }
    ledger = {
        k: {"S": [str(t), str(x)], "S'": [str(u) for u in to_m_frame(t, x)]}
        for k, (t, x) in events.items()
    }
    t_a = to_m_frame(0, d)[0]
    t_b = to_m_frame(d / (c + v), c * d / (c + v))[0]
    x_m = gamma * d  # M's position in S' (it is at rest there)

    def separation(s):  # photon at x' = c s' (emitted at the S' origin at t' = 0)
        return sp.simplify(x_m - c * s)

    s_star = sp.simplify((gamma - alpha) * d / c)
    slices = {
        "t' = 0 (emission)": separation(0),
        "t' = t'_A (M's clock reset at A)": separation(t_a),
        "t' = s* (the one slice giving alpha*D)": separation(s_star),
    }
    t1 = d / (c + v)
    # M's event on slice s*: x' = gamma*D, t' = s*; its S-time is gamma*(t' - v x'/c^2)
    t_m_on_s_star = sp.simplify(gamma * (s_star - v * x_m / c**2))
    t2 = sp.simplify(t1 - t_m_on_s_star)
    return {
        "v_over_c": str(v),
        "gamma": str(sp.nsimplify(gamma)),
        "alpha": str(sp.nsimplify(alpha)),
        "ledger": ledger,
        "photon_speed_in_M_frame": str(sp.simplify((x_m - 0) / (t_b - 0))),
        "E_and_A_simultaneous_in_M_frame": bool(sp.simplify(t_a) == 0),
        "alpha_D": str(sp.nsimplify(alpha * d)),
        "separation_on_slice": {k: str(sp.nsimplify(s)) for k, s in slices.items()},
        "T1": {"value": str(t1), "from": "E (S-time 0)", "to": "B"},
        "T2": {
            "value": str(t2),
            "from": f"M's event on slice s* (S-time {t_m_on_s_star})",
            "to": "B",
        },
        "T2_equals_D_over_c": bool(sp.simplify(t2 - d / c) == 0),
        "start_events_differ_by": str(sp.simplify(t2 - t1)),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="reader_events")
    parser.add_argument("--v", default="3/5", help="v/c as a fraction in (0, 1)")
    args = parser.parse_args(argv)
    v = Fraction(args.v)
    if not 0 < v < 1:
        parser.error("v/c must lie strictly between 0 and 1")
    print(json.dumps(run(v), indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
