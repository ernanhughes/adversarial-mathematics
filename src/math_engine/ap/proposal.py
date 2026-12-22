"""Phase J: read-only chapter-improvement proposal from qualified campaign evidence.

Never writes under content/. Every reader-facing statement is drawn from a
kernel-accepted attempt or a validated critic record, and the proposal pins the
chapter hash so a later edit makes it stale.
"""

from __future__ import annotations

import json
from pathlib import Path

from math_engine.ap.campaign import ROOT, load_state
from math_engine.ap.records import sha, unseal
from math_engine.canonical import content_hash

CHAPTER = "content/books/math/20-chapter.md"
CONCEPTS = "content/books/math/20-concepts.txt"
CHAPTER_SHA = "b925f3f68587faa57db38accaefda314a0691d0ff393fbc2913d75126cf0ec18"


def build(campaign: Path, output: Path) -> dict:
    if sha(ROOT / CHAPTER) != CHAPTER_SHA:
        return {"status": "stale_source", "chapter_sha256": sha(ROOT / CHAPTER)}
    campaign = campaign.resolve()
    state = load_state(campaign)
    critique = unseal(json.loads((campaign / "critic-deterministic.json").read_text()))
    accepted = [
        a
        for a in state["attempts"]
        if a["status"] == "kernel_accepted" and a["origin"] == "model_generated"
    ]
    strategies = {s["id"]: s for s in state["strategies"]}
    routes = []
    for a in accepted:
        source = (campaign / a["source"]).read_text(encoding="utf-8")
        verification = unseal(
            json.loads((campaign / Path(a["source"]).parent / "verification.json").read_text())
        )
        routes.append(
            {
                "strategy_family": strategies[a["strategy_id"]]["family"],
                "strategy_explanation": strategies[a["strategy_id"]]["explanation"],
                "attempt_id": a["id"],
                "lean_source": a["source"],
                "source_sha256": a["source_sha256"],
                "tactic_body": source.split(":= by\n", 1)[1].split("\nend AP01", 1)[0],
                "axioms": a["axioms"],
                "kernel_type_match": verification.get("kernel_type_match"),
                "formal_statement_fingerprint": verification.get("formal_statement_fingerprint"),
                "revision_of": a["parent"],
            }
        )
    c = critique["critique"]
    necessity = c["redundancy"][0]["without_it"] if c.get("redundancy") else None
    proposal = {
        "status": "unapproved_chapter_improvement_proposal"
        if routes
        else "no_kernel_accepted_model_evidence",
        "chapter": 20,
        "source_path": CHAPTER,
        "source_sha256": CHAPTER_SHA,
        "concepts_path": CONCEPTS,
        "concept_ids": ["ALGEBRAIC HYPOTHESIS", "FORMALIZATION AND INTERPRETATION"],
        "anchor": {"heading": "The algebraic theorem", "after_line": 179},
        "claim": state["claim"],
        "claim_fingerprint": state["fingerprint"],
        "campaign_id": state["id"],
        "campaign_generation": state["generation"],
        "verified_routes": routes,
        "critic_findings": {
            "premise_satisfiable_witness": c["premises"]["witness"],
            "hypothesis_necessity_counterexample": necessity,
            "variable_profile": c["variable_profile"],
            "standing": "Z3 within polynomial encoding with exact SymPy witness checks",
        },
        "reader_facing_draft": _draft(routes, necessity),
        "assumptions": ["gamma^2*(1-v^2)=1", "t,x,v,gamma real"],
        "limitations": [
            "Algebra only; no physical Lorentz invariance claim without the qualified bridge.",
            "Kernel acceptance establishes the formal proposition; correspondence of the "
            "intended informal theorem remains pending independent qualification.",
            "Proof routes were model-generated and kernel-checked; their pedagogical value "
            "is unreviewed.",
        ],
        "examples_or_diagrams": [
            "Side-by-side table of the verified tactic routes (normalization vs explicit "
            "rewriting vs intermediate factorization).",
            "Worked check: the necessity counterexample evaluated by hand.",
        ],
        "human_review": "required: mathematical review, editorial review, publication gate",
        "publication_authorization": "not_requested",
        "manuscript_modified": False,
    }
    proposal["content_sha256"] = content_hash(proposal)
    output.mkdir(parents=True, exist_ok=False)
    (output / "chapter20-proposal.json").write_text(
        json.dumps(proposal, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    (output / "chapter20-proposal.md").write_text(_markdown(proposal), encoding="utf-8")
    if sha(ROOT / CHAPTER) != CHAPTER_SHA:
        raise ValueError("Chapter changed during proposal build")
    return proposal


def _draft(routes: list[dict], necessity: dict | None) -> str:
    if not routes:
        return "No draft: no kernel-accepted model-generated proof is available."
    lines = [
        "### Several routes to one identity",
        "",
        "The kernel accepted the following independently generated proofs of "
        "Theorem 20.1, each against the unchanged statement:",
        "",
    ]
    for r in routes:
        lines.append(f"- **{r['strategy_family']}**: {r['strategy_explanation']}")
    if necessity and necessity.get("witness"):
        w = necessity["witness"]
        lines += [
            "",
            "The hypothesis (20.3) is doing work. Drop it and take "
            + ", ".join(f"${k}={v}$" for k, v in w.items())
            + f": the interval changes by {necessity['residual']}.",
        ]
    return "\n".join(lines)


def _markdown(p: dict) -> str:
    out = [
        f"# Chapter 20 improvement proposal ({p['status']})",
        "",
        f"- Source: `{p['source_path']}` sha256 `{p['source_sha256']}`",
        f"- Claim: `{p['claim']}` fingerprint `{p['claim_fingerprint']}`",
        f"- Campaign: `{p['campaign_id']}` ({p['campaign_generation']})",
        f"- Human review: {p['human_review']}",
        "",
        "## Draft",
        "",
        p["reader_facing_draft"],
        "",
        "## Verified routes",
        "",
    ]
    for r in p["verified_routes"]:
        out += [
            f"### {r['strategy_family']} (`{r['attempt_id'][:24]}…`)",
            "",
            f"Axioms: {', '.join(r['axioms'])}",
            "",
            "```lean",
            r["tactic_body"],
            "```",
            "",
        ]
    out += ["## Limitations", ""] + [f"- {x}" for x in p["limitations"]]
    return "\n".join(out) + "\n"
