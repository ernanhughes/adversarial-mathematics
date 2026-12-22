"""Exact-arithmetic check for P07 (Simpson's paradox).

Uses Python's ``fractions.Fraction`` only: no floating point, no sampling.
Reads the two published tables built in below, optionally with one cell
overridden (``--cell table.group.arm=successes/total``) for failure controls.
Prints one JSON object; exit 0 if both published patterns hold as stated
(Simpson 1951: within-group advantage, equal aggregate; kidney stones:
within-group advantage, reversed aggregate), else 1.
"""

from __future__ import annotations

import argparse
import json
from fractions import Fraction

TABLES = {
    # Simpson (1951), Table 4, p. 241: alive / total.
    "simpson": {
        "men": {"untreated": (4, 7), "treated": (8, 13)},
        "women": {"untreated": (2, 5), "treated": (12, 27)},
    },
    # Charig et al. (1986), via Julious and Mullee (1994): successes / total.
    "stones": {
        "small": {"B": (234, 270), "A": (81, 87)},
        "large": {"B": (55, 80), "A": (192, 263)},
    },
}
ARMS = {"simpson": ("untreated", "treated"), "stones": ("B", "A")}


def analyse(tables: dict) -> dict:
    out = {}
    for name, groups in tables.items():
        lo, hi = ARMS[name]
        within = {
            g: {
                "low_arm": str(Fraction(*c[lo])),
                "high_arm": str(Fraction(*c[hi])),
                "high_arm_better": Fraction(*c[hi]) > Fraction(*c[lo]),
            }
            for g, c in groups.items()
        }
        agg = {
            arm: Fraction(
                sum(c[arm][0] for c in groups.values()), sum(c[arm][1] for c in groups.values())
            )
            for arm in (lo, hi)
        }
        if agg[hi] > agg[lo]:
            aggregate = "high_arm_better"
        elif agg[hi] == agg[lo]:
            aggregate = "equal"
        else:
            aggregate = "reversed"
        out[name] = {
            "within": within,
            "aggregate": {k: str(v) for k, v in agg.items()},
            "aggregate_pattern": aggregate,
        }
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="simpson_compute")
    parser.add_argument(
        "--cell", action="append", default=[], help="override, e.g. simpson.men.treated=7/13"
    )
    args = parser.parse_args(argv)
    tables = json.loads(json.dumps(TABLES))
    for spec in args.cell:
        path, _, value = spec.partition("=")
        table, group, arm = path.split(".")
        num, den = value.split("/")
        tables[table][group][arm] = [int(num), int(den)]
    record = {"schema": "p07-simpson-compute/1", "overrides": args.cell, **analyse(tables)}
    simpson_ok = (
        all(g["high_arm_better"] for g in record["simpson"]["within"].values())
        and record["simpson"]["aggregate_pattern"] == "equal"
    )
    stones_ok = (
        all(g["high_arm_better"] for g in record["stones"]["within"].values())
        and record["stones"]["aggregate_pattern"] == "reversed"
    )
    record["verdict"] = "patterns_as_published" if simpson_ok and stones_ok else "pattern_broken"
    if record["verdict"] != "patterns_as_published":
        record["message"] = "published pattern does not hold for the given cells"
    print(json.dumps(record, indent=2))
    return 0 if record["verdict"] == "patterns_as_published" else 1


if __name__ == "__main__":
    raise SystemExit(main())
