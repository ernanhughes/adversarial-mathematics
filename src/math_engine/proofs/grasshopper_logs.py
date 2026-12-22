"""Fresh analysis of the recorded Grasshopper audit (Part I, chapter 5).

    python -m math_engine.proofs.grasshopper_logs [--run DIR] [--claim-main-proved]

The audit itself compiles the artifact with Lean 4.28 in its own image
(``docker/grasshopper``); the math-env image cannot run it. This module does
the part that can be done anywhere: it re-reads the five recorded kernel logs
(not the recorded ``result.json``) and re-derives, from Lean's own
``#print axioms`` lines and error lines, what each variant shows:

* ``original``: the four helpers rest only on the standard axioms; the main
  theorem rests on ``sorryAx``;
* ``without_main``: the four helpers alone, all clean;
* ``hidden_sorry``: the gap surfaces in the edited helper and in the helper
  that uses it, and nowhere else among the helpers;
* ``changed_statement``: the edited helper no longer compiles;
* ``substitution``: a main theorem restated so that it proves trivially is
  axiom-clean, but binding it to the frozen statement fails.

It prints declaration names and axiom lists only. It never prints artifact
source or elaborated statements.

``--claim-main-proved`` is a failure control: it asserts that the original
main theorem is axiom-clean, and must be refused.
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

RUN = Path(__file__).resolve().parents[3] / (
    "experiments/investigations/n3-grasshopper/kernel-runs/2026-11-13-pinned"
)
STANDARD = {"propext", "Classical.choice", "Quot.sound"}
HELPERS = ["PS_last", "PS_swap", "PS_swap_eq", "maximizer_swap_in_M"]
MAIN = "grasshopper"
BINDING = "n3_bind_grasshopper"
VARIANTS = ["original", "without_main", "hidden_sorry", "changed_statement", "substitution"]

_AXIOMS = re.compile(
    r"'([A-Za-z_.0-9]+)' (?:depends on axioms: \[([^\]]*)\]|(does not depend on any axioms))"
)
_ERROR = re.compile(r"^\S*:\d+:\d+: error", re.MULTILINE)


def parse(log: str) -> dict:
    axioms: dict[str, list[str]] = {}
    for name, listed, none in _AXIOMS.findall(log):
        axioms[name] = [] if none else [a.strip() for a in listed.split(",") if a.strip()]
    return {"axioms": axioms, "errors": len(_ERROR.findall(log))}


def clean(axioms: dict[str, list[str]], name: str) -> bool | None:
    if name not in axioms:
        return None
    return set(axioms[name]) <= STANDARD


def analyse(run: Path) -> dict:
    parsed = {v: parse((run / f"{v}.log").read_text(encoding="utf-8")) for v in VARIANTS}
    o, w, h, c, s = (parsed[v] for v in VARIANTS)
    findings = {
        "original: helpers clean": all(clean(o["axioms"], n) for n in HELPERS),
        "original: main rests on sorryAx": clean(o["axioms"], MAIN) is False
        and "sorryAx" in o["axioms"].get(MAIN, []),
        "original: compiles without errors": o["errors"] == 0,
        "without_main: helpers clean, no main": all(clean(w["axioms"], n) for n in HELPERS)
        and MAIN not in w["axioms"],
        "hidden_sorry: gap in PS_swap_eq and maximizer_swap_in_M only": [
            n for n in HELPERS if clean(h["axioms"], n) is False
        ]
        == ["PS_swap_eq", "maximizer_swap_in_M"],
        "changed_statement: refused by the kernel": c["errors"] > 0,
        "substitution: main axiom-clean": clean(s["axioms"], MAIN) is True,
        "substitution: binding to frozen statement fails": s["errors"] > 0
        and clean(s["axioms"], BINDING) is False,
    }
    ok = all(findings.values())
    return {
        "schema": "n3-grasshopper-logs/1",
        "run": run.name,
        "per_variant": {
            v: {"errors": p["errors"], "axioms": p["axioms"]} for v, p in parsed.items()
        },
        "findings": findings,
        "verdict": "main_theorem_rests_on_sorry" if ok else "not_as_recorded",
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="grasshopper_logs")
    parser.add_argument("--run", type=Path, default=RUN)
    parser.add_argument(
        "--claim-main-proved",
        action="store_true",
        help="failure control: assert the original main theorem is axiom-clean",
    )
    args = parser.parse_args(argv)
    record = analyse(args.run)
    print(json.dumps(record, indent=2, ensure_ascii=False))
    if args.claim_main_proved:
        main_axioms = record["per_variant"]["original"]["axioms"].get(MAIN, [])
        if "sorryAx" in main_axioms:
            print("claim fails: the original main theorem depends on sorryAx")
            return 1
        return 0
    return 0 if record["verdict"] == "main_theorem_rests_on_sorry" else 1


if __name__ == "__main__":
    raise SystemExit(main())
