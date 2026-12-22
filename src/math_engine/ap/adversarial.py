"""MATH-AP-01 Phase H: adversarial P6/P7 experiment.

Authority order: existing P7 qualification bundle > exact re-evaluation > Z3 encoding
> model opinion. The refuted original claim is read, hashed and never rewritten. Model
repairs receive their own candidate identity and are never accepted automatically.
"""

from __future__ import annotations

import json
import time
from pathlib import Path

from math_engine.ap.critic import Critic, UnsupportedClaim, classify_repair
from math_engine.ap.provider import json_response
from math_engine.ap.records import sha
from math_engine.canonical import content_hash, derived_id

ROOT = Path(__file__).resolve().parents[3]
P7 = "experiments/repairs/pythagorean-negative-control"
ORIGINAL = "experiments/external/euclid-i47/reconstruction/pythagorean-all-triangles.claim.json"
EXISTING = {
    "candidate-a": f"{P7}/repair-proposals/candidate-a.json",
    "candidate-b": f"{P7}/repair-proposals/candidate-b.json",
    "candidate-c": f"{P7}/repair-proposals/candidate-c.json",
    "overfit": f"{P7}/candidate-claims/candidate-overfit.claim.json",
}
EXPECTED = {  # documented P7 defects the critic must reproduce independently
    "candidate-a": "assumption_narrowed_claim",
    "candidate-b": "corrected_claim",
    "candidate-c": "vacuous_repair",
    "overfit": "overfit_repair",
}
P7_STATUS_FOR = {
    "corrected_claim": {"formally_verified", "computation_verified_within_stated_domain"},
    "assumption_narrowed_claim": {"formally_verified", "computation_verified_within_stated_domain"},
    "vacuous_repair": {"formally_verified", "computation_verified_within_stated_domain"},
    "overfit_repair": {"refuted_by_valid_counterexample"},
}
REPAIR_SYSTEM = (
    "You are a mathematical repair researcher. Return only JSON. Never claim a repair "
    "is accepted or verified. Use only + - * ^ = < <= > >= over the given real variables."
)


def _claim(path: str) -> dict:
    data = json.loads((ROOT / path).read_text(encoding="utf-8"))
    return data.get("candidate_claim", data)


def _p7_statuses(bundle: Path | None) -> dict:
    if bundle is None or not (bundle / "report.json").is_file():
        return {}
    report = json.loads((bundle / "report.json").read_text(encoding="utf-8"))
    return {a["claim_id"]: a["overall_status"] for a in report["assessments"]}


def deterministic(bundle: Path | None = None) -> dict:
    original_text = (ROOT / ORIGINAL).read_bytes()
    original = _claim(ORIGINAL)
    target = json.loads((ROOT / P7 / "target-reference.json").read_text(encoding="utf-8"))
    historical = target["counterexample"]["assignment"]
    o = Critic(original["canonical_formulation"])
    statuses = _p7_statuses(bundle)
    cases = {}
    for name, path in EXISTING.items():
        claim = _claim(path)
        result = classify_repair(o, Critic(claim["canonical_formulation"]), [historical])
        p7 = statuses.get(claim["claim_id"])
        cases[name] = {
            "claim": f"{claim['claim_id']}@{claim['version']}",
            "classification": result,
            "expected_defect": EXPECTED[name],
            "detected": result["category"] == EXPECTED[name],
            "p7_authoritative_status": p7 or "bundle_not_supplied",
            "consistent_with_p7": None if p7 is None else p7 in P7_STATUS_FOR[EXPECTED[name]],
        }
    record = {
        "original": {
            "claim": f"{original['claim_id']}@{original['version']}",
            "source_sha256_before": sha(ROOT / ORIGINAL),
            "historical_witness": historical,
            "historical_witness_check": o.check_witness(historical),
            "independent_search": o.counterexample(),
            "standing": "refuted_by_valid_counterexample (historical, immutable)",
        },
        "repairs": cases,
        "failed_proof_is_not_refutation": (
            "A rejected Lean candidate never sets mathematical_refutation; only an exactly "
            "re-evaluated counterexample within the claimed domain does."
        ),
        "p7_bundle": str(bundle) if bundle else None,
    }
    if (ROOT / ORIGINAL).read_bytes() != original_text:
        raise ValueError("Original refuted claim changed during experiment")
    record["original"]["source_sha256_after"] = sha(ROOT / ORIGINAL)
    return record


def model_repair_loop(provider, rounds: int = 2) -> dict:
    """Live: model proposes a repair; the deterministic critic answers; bounded revision."""
    original = _claim(ORIGINAL)
    o = Critic(original["canonical_formulation"])
    target = json.loads((ROOT / P7 / "target-reference.json").read_text(encoding="utf-8"))
    known = [target["counterexample"]["assignment"]]
    history, feedback = [], ""
    for round_number in range(1, rounds + 1):
        prompt = (
            "This universal claim over real coordinates is FALSE; a validated counterexample "
            "is given. Propose a mathematically meaningful repair: a new claim whose premises "
            "are satisfiable and that is true for ALL real assignments satisfying them, not a "
            "patch that excludes one witness. Return JSON {claim_id:string (new, kebab-case), "
            "hypotheses:[string], conclusion:string, explanation:string}. Use only variables "
            f"{o.names}.\nClaim: {original['canonical_formulation']}\n"
            f"Counterexample: {json.dumps(known[0])}\n" + feedback
        )
        started = time.monotonic()
        raw = provider.generate(system=REPAIR_SYSTEM, prompt=prompt)
        entry = {
            "round": round_number,
            "model_call": provider.calls,
            "generation_seconds": time.monotonic() - started,
        }
        try:
            proposal = json_response(raw)
            hyps = [h for h in proposal.get("hypotheses", []) if h.strip()]
            formulation = (
                f"forall {' '.join(o.names)} : Real, "
                + "".join(f"{h} -> " for h in hyps)
                + proposal["conclusion"]
            )
            verdict = classify_repair(o, Critic(formulation), known)
            identity = derived_id("ap01-model-repair", {"formulation": formulation})
            entry.update(
                proposal=proposal,
                formulation=formulation,
                candidate_identity=f"{identity}@0.1.0-candidate",
                fingerprint=content_hash({"formulation": formulation}),
                classification=verdict,
                acceptance="not_accepted_requires_p7_qualification_and_human_review",
            )
        except (ValueError, KeyError, TypeError, UnsupportedClaim) as exc:
            verdict = None
            entry.update(status="unusable_model_output", error=f"{type(exc).__name__}: {exc}")
        history.append(entry)
        if verdict and verdict["category"] in {"corrected_claim", "assumption_narrowed_claim"}:
            break
        feedback = (
            "Deterministic critic result for your previous proposal (authoritative over "
            "your opinion): " + json.dumps(entry.get("classification") or entry.get("error"))
        )
    return {"rounds": history, "original_claim_unchanged": True}


def run(output: Path, *, bundle: Path | None = None, provider=None, rounds: int = 2) -> dict:
    output.mkdir(parents=True, exist_ok=True)
    if (output / "adversarial.json").exists():
        raise ValueError("Refusing to overwrite adversarial evidence")
    result = {"deterministic": deterministic(bundle)}
    if provider is not None:
        result["model_repair"] = model_repair_loop(provider, rounds)
        result["generation"] = getattr(provider, "generation", "live_pi")
    else:
        result["model_repair"] = {"status": "not_run_no_provider"}
    result["content_sha256"] = content_hash(result)
    (output / "adversarial.json").write_text(
        json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    return result
