"""Source-fidelity demonstration: a lost overbar flips success to failure.

Synthetic fixture (not the quantum formula). It shows the exact failure mode behind
the withdrawn Chapter 6 audit objection: text extraction drops a meaning-bearing
mark, an AI critic reads the corrupted form, and comparison with the rendered
source revises the objection's standing without deleting its history.
"""

from __future__ import annotations

RENDERED = "P̄succ"  # success probability written with combining overbar (the complement mark)
CORRUPTED = "Psucc"  # extraction drops the overbar: now reads as success itself


def criticize(extracted: str) -> dict:
    if extracted == "Psucc":
        return {"objection": "polarity_error",
                "reason": "bound exceeds 1 for a success probability; proof step rejected"}
    return {"objection": None, "reason": "bound is a valid failure-probability decay"}


def reconcile(extracted: str, rendered: str) -> dict:
    criticism = criticize(extracted)
    if extracted != rendered and criticism["objection"] is not None:
        return {"extracted": extracted, "rendered": rendered,
                "criticism": criticism["objection"],
                "standing": "withdrawn_after_rendered_source_recovery",
                "lesson": "evidence used to challenge a claim must itself be challenged"}
    return {"standing": "retained", "criticism": criticism["objection"]}


def main() -> dict:
    print(f"rendered source form: {RENDERED}")
    print(f"extracted text form:  {CORRUPTED}")
    print(f"critic on extracted:  {criticize(CORRUPTED)}")
    out = reconcile(CORRUPTED, RENDERED)
    print(f"after rendered-source check: {out['standing']}")
    return out


if __name__ == "__main__":
    main()
