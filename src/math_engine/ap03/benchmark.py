"""Route benchmark evaluation. Wrong confident classifications are scored separately
from abstentions; an honest `possibly_related`/`unknown` is never counted as correct
'same' or 'distinct', and never as a confident error."""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

from math_engine.ap02.campaign import _goal_and_hyps
from math_engine.ap02.targets import TARGETS

ROOT = Path(__file__).resolve().parents[3]
BENCH = ROOT / "experiments/investigations/math-ap-03/benchmark"
THEOREM_TARGET = {
    "lorentz-interval-invariance-1d-algebraic@1.0.0": "null-coordinate",
    "lorentz-gamma-relation-1d@1.1.0": "gamma-bridge",
    "lorentz-factor-lower-bound-1d@0.1.0": "lorentz-factor-bound",
}
CONFIDENT = {"same_route", "distinct_route"}
LABELS = ("same_route", "distinct_route", "possibly_related", "unknown")


def load(split: str, version: str = "v1") -> tuple[dict, list[dict]]:
    proofs = json.loads((BENCH / f"proofs-{version}.json").read_text(encoding="utf-8"))
    pairs = json.loads((BENCH / f"pairs-{split}-{version}.json").read_text(encoding="utf-8"))
    return {p["proof_id"]: p for p in proofs["proofs"]}, pairs["pairs"]


def proof_features(proof: dict, featurize) -> dict:
    target = TARGETS[THEOREM_TARGET[proof["theorem"]]]
    names, goal, hyps, _ = _goal_and_hyps(ROOT, target)
    return featurize(proof["body"], names, goal, hyps, proof.get("kernel_dependencies"))


def evaluate(split: str, featurize, compare, version: str = "v1") -> dict:
    proofs, pairs = load(split, version)
    cache = {pid: proof_features(p, featurize) for pid, p in proofs.items()}
    rows, confusion = [], Counter()
    for pair in pairs:
        verdict = compare(cache[pair["a"]], cache[pair["b"]])
        predicted = verdict["classification"]
        confusion[(pair["expected"], predicted)] += 1
        rows.append(
            {
                "pair": pair["pair_id"],
                "expected": pair["expected"],
                "predicted": predicted,
                "reasons": verdict.get("reasons", []),
                "regression_case": pair.get("regression_case"),
            }
        )
    return {
        "split": split,
        "benchmark_version": version,
        "n": len(pairs),
        "metrics": metrics(confusion),
        "rows": rows,
        "confusion": {f"{e}->{p}": n for (e, p), n in sorted(confusion.items())},
    }


def metrics(confusion: Counter) -> dict:
    def count(expected=None, predicted=None):
        return sum(
            n
            for (e, p), n in confusion.items()
            if (expected is None or e == expected) and (predicted is None or p == predicted)
        )

    out = {}
    for label in ("same_route", "distinct_route"):
        tp = count(label, label)
        out[label] = {
            "tp": tp,
            "predicted": count(predicted=label),
            "expected": count(expected=label),
            "precision": f"{tp}/{count(predicted=label)}",
            "recall": f"{tp}/{count(expected=label)}",
        }
    total = sum(confusion.values())
    confident = sum(count(predicted=label) for label in CONFIDENT)
    out["false_distinct"] = sum(
        n for (e, p), n in confusion.items() if p == "distinct_route" and e != "distinct_route"
    )
    out["false_same"] = sum(
        n for (e, p), n in confusion.items() if p == "same_route" and e != "same_route"
    )
    out["confident_errors"] = out["false_distinct"] + out["false_same"]
    out["abstentions"] = total - confident
    out["coverage"] = f"{confident}/{total}"
    out["correct_abstentions_on_possibly_related"] = count(
        "possibly_related", "possibly_related"
    ) + count("possibly_related", "unknown")
    return out
