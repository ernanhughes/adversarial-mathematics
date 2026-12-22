"""The fresh computation for the Haraux investigation (Part I, chapter 3).

    python -m math_engine.proofs.haraux_compute [--v 3/5] [--claim-same-start]

Runs the chapter's reader ledger (``experiments/investigations/math-inv-02/
reader_events.py``) exactly, at one speed, and adds a verdict: the paper's two
"collision times" T1 and T2 both end at the meeting event B, but start from
different events, so their difference is the gap between their start events.

``--claim-same-start`` is a failure control. It asserts the paper's final step,
that T1 and T2 time the same interval, and must be refused.

This re-derives, at reader scale, results already in the MATH-INV-02 record
(D02, D03, D05, D06, D18A). It is a fresh computation, not a kernel run.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
from fractions import Fraction
from pathlib import Path

READER = Path(__file__).resolve().parents[3] / (
    "experiments/investigations/math-inv-02/reader_events.py"
)


def _reader():
    spec = importlib.util.spec_from_file_location("reader_events", READER)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def compute(v: Fraction) -> dict:
    ledger = _reader().run(v)
    t1 = Fraction(ledger["T1"]["value"])
    t2 = Fraction(ledger["T2"]["value"])
    gap = Fraction(ledger["start_events_differ_by"])
    different_starts = gap != 0 and t2 - t1 == gap
    ok = ledger["T2_equals_D_over_c"] and different_starts and t1 != t2
    return {
        "schema": "p03-haraux-compute/1",
        "v_over_c": str(v),
        "T1": ledger["T1"],
        "T2": ledger["T2"],
        "T2_equals_D_over_c": ledger["T2_equals_D_over_c"],
        "start_events_differ_by": str(gap),
        "E_and_A_simultaneous_in_M_frame": ledger["E_and_A_simultaneous_in_M_frame"],
        "separation_on_slice": ledger["separation_on_slice"],
        "alpha_D": ledger["alpha_D"],
        "verdict": "different_start_events" if ok else "not_as_reconstructed",
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="haraux_compute")
    parser.add_argument("--v", default="3/5", help="v/c as a fraction in (0, 1)")
    parser.add_argument(
        "--claim-same-start",
        action="store_true",
        help="failure control: assert that T1 and T2 time the same interval",
    )
    args = parser.parse_args(argv)
    v = Fraction(args.v)
    if not 0 < v < 1:
        parser.error("v/c must lie strictly between 0 and 1")
    record = compute(v)
    print(json.dumps(record, indent=2, ensure_ascii=False))
    if args.claim_same_start:
        if record["start_events_differ_by"] != "0":
            print(
                "claim fails: T1 and T2 start from different events, "
                f"{record['start_events_differ_by']} apart in S-time"
            )
            return 1
        return 0
    return 0 if record["verdict"] == "different_start_events" else 1


if __name__ == "__main__":
    raise SystemExit(main())
