"""Read-only Chapter 20 improvement-opportunity report.

Claims "alternative derivations" only for routes the analyser certified distinct; the
Stage 01 draft (three 'routes') is explicitly superseded. Never writes under content/.
"""

from __future__ import annotations

import json
from pathlib import Path

from math_engine.ap.records import sha
from math_engine.ap02.campaign import ROOT, load_state, report, stage01_regression
from math_engine.canonical import content_hash

CHAPTER = "content/books/math/20-chapter.md"
CHAPTER_SHA = "b925f3f68587faa57db38accaefda314a0691d0ff393fbc2913d75126cf0ec18"


def chapter20_opportunity(campaign: Path, output: Path) -> dict:
    if sha(ROOT / CHAPTER) != CHAPTER_SHA:
        return {"status": "stale_source"}
    state = load_state(campaign)
    if state["target"] != "null-coordinate":
        raise ValueError("Chapter 20 opportunity uses the null-coordinate campaign")
    summary = report(campaign)
    evaluation = state["evaluation"]["route_evaluation"]
    certified = evaluation["certified_set"]
    routes = {r["id"]: r for r in state["routes"]}
    alternatives = []
    for group in certified:
        for member in group:
            if member in routes:
                r = routes[member]
                alternatives.append(
                    {
                        "attempt": member,
                        "family": r["family"],
                        "representation": r["features"]["intermediate_expressions"],
                        "factor_basis": r["features"]["factor_basis"],
                        "adherence": r["adherence"]["status"],
                        "source": next(a["source"] for a in state["attempts"] if a["id"] == member),
                    }
                )
    sealed = state["evaluation"]["sealed_reference_comparison"]
    rediscovery = [
        {"reference": s["reference"], "attempt": v["attempt"]}
        for s in sealed
        for v in s["vs_campaign"]
        if v["classification"] == "same_route"
    ]
    n = evaluation["certified_distinct_routes"]
    opportunity = {
        "status": "unapproved_improvement_opportunity"
        if n >= 2
        else "no_certified_alternative_route",
        "chapter": 20,
        "source_path": CHAPTER,
        "source_sha256": CHAPTER_SHA,
        "claim": state["claim"],
        "claim_fingerprint": state["fingerprint"],
        "existing_accepted_proof": "formal/lean/LorentzInterval.lean "
        "(lorentzIntervalInvariantAlgebraic)",
        "certified_distinct_routes": n,
        "route_groups": evaluation["groups"],
        "uncertain_pairs": evaluation["uncertain_pairs"],
        "campaign_new_routes": alternatives,
        "rediscovery_of_sealed_references": rediscovery,
        "assumptions": ["gamma^2*(1-v^2)=1", "t,x,v,gamma real"],
        "new_intermediate_lemmas": "none certified as new; see campaign lemma records",
        "limitations": [
            "Algebraic theorem only; physical invariance needs the qualified bridge.",
            "Route distinctness is structural evidence, not semantic equivalence; human review "
            "is required before any claim of independent derivations.",
            "A route matching a sealed reference is rediscovery of a known alternative, not a "
            "new mathematical result.",
            "Correspondence to the manuscript's informal theorem remains pending.",
        ],
        "reader_facing_opportunity": (
            "If review confirms the certified alternative, Chapter 20 could show the "
            "interval as a product of null coordinates whose scale factors multiply to one, "
            "beside the existing expansion proof."
            if n >= 2
            else "No reader-facing alternative derivation is supported by the evidence."
        ),
        "supersedes": ".ci/math-ap01-proposal-20261111-171347 draft (claimed three routes; "
        "MATH-AP-02 regression certifies one)",
        "stage01_regression": {
            k: v
            for k, v in stage01_regression().items()
            if k in ("stage01_apparent_routes", "fixture_sha256")
        }
        | {"stage01_certified": stage01_regression()["stage01"]["certified_distinct_routes"]},
        "campaign_summary": {k: summary[k] for k in ("campaign", "termination", "generation")},
        "human_review": "required: mathematical, editorial, publication gate",
        "manuscript_modified": False,
    }
    opportunity["content_sha256"] = content_hash(opportunity)
    output.mkdir(parents=True, exist_ok=False)
    (output / "chapter20-opportunity.json").write_text(
        json.dumps(opportunity, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    if sha(ROOT / CHAPTER) != CHAPTER_SHA:
        raise ValueError("Chapter changed during report")
    return opportunity
