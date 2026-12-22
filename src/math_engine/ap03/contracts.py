"""Strategy execution contracts, adherence and known-route collapse (v2 analyser).

A contract guides generation; it never rejects a kernel-accepted proof. Adherence and
collapse are judged from the executed proof, never from the strategy description.
"""

from __future__ import annotations

import json
import re

import sympy

from math_engine.ap02.routes import RouteParser
from math_engine.ap03.routes_v2 import compare, featurize, preprocess


def declared_relation(claim: str) -> str:
    text = " ".join(claim.split())
    m = re.match(r"^(?:have|show)\s+(?:\w+\s*)?:(?!=)\s*(.+?)(?:\s*:=.*)?$", text)
    return m[1] if m else text.split(":=", 1)[0].strip()


def contract(
    target_id: str,
    statement: str,
    strategy: dict,
    prohibited: list[dict],
    attempted: list[str],
    max_attempts: int,
) -> dict:
    claims = [declared_relation(c) for c in strategy["intermediate_claims"]]
    return {
        "theorem": target_id,
        "frozen_statement": statement,
        "route_family": strategy["family"],
        "principle": strategy["principle"],
        "required_representation": claims,
        "expected_transformations": strategy.get("why_it_proves", ""),
        "prohibited_routes": [
            {"id": p["id"], "representation": p["representation"]} for p in prohibited
        ],
        "known_attempted_approaches": attempted,
        "permitted_assumptions": [],
        "checker": "Lean 4 kernel via pinned image; frozen statement and axiom audit",
        "max_attempts": max_attempts,
        "skeleton": "\n".join(f"have c{i} : {c} := by\n  <proof>" for i, c in enumerate(claims))
        + f"\n<close the goal using c0..c{max(0, len(claims) - 1)}>",
    }


def render_contract(c: dict) -> str:
    return (
        "STRATEGY CONTRACT (follow it; the kernel and a route analyser will check the proof):\n"
        + json.dumps({k: v for k, v in c.items() if k != "skeleton"}, indent=1, ensure_ascii=False)
        + "\nRequired proof skeleton - keep every `have` statement verbatim, replace each "
        "<proof> with a real proof, then close the goal:\n"
        + c["skeleton"]
        + "\nDo not pass through any prohibited representation."
    )


def _rel(text: str, names):
    """Key on the written (flattened, unexpanded) sides: every ring identity expands to 0."""
    parser = RouteParser(names)
    rel, left, right = parser.relation(preprocess(text), {})
    if rel in (">", "≥"):
        rel, left, right = {">": "<", "≥": "≤"}[rel], right, left
    sides = (str(left), str(right))
    return rel, tuple(sorted(sides)) if rel in ("=", "≠") else sides


def adherence(claims: list[str], proof: str, names) -> dict:
    """Which declared claims does the executed proof state (up to algebraic restatement)?"""
    stated = []
    flat = " ".join(preprocess(proof).split())
    for m in re.finditer(r"\bhave\s+\w*\s*:(?!=)\s*(.+?)\s*:=", flat):
        stated.append(m[1])
    for m in re.finditer(r"(?:calc|_)\s+(.+?)\s*:=", flat):
        stated.append(m[1])
    keys = set()
    for s in stated:
        try:
            keys.add(_rel(s, names))
        except (ValueError, SyntaxError, TypeError, sympy.SympifyError):
            continue
    hits, parsed = [], 0
    for c in claims:
        try:
            k = _rel(declared_relation(c), names)
        except (ValueError, SyntaxError, TypeError, sympy.SympifyError):
            continue
        parsed += 1
        if k in keys:
            hits.append(c)
    if not parsed:
        status = "unknown"
    elif len(hits) == parsed:
        status = "implemented"
    elif hits:
        status = "partially_implemented"
    else:
        status = "not_implemented"
    return {
        "status": status,
        "declared_parsed": parsed,
        "matched": hits,
        "note": "exact restatement match; a proof can follow a strategy without restating "
        "its claims verbatim, so 'not_implemented' is a conservative reading",
    }


def collapse(route_v2: dict, prohibited: list[dict]) -> dict:
    """Compare an executed route with prohibited (known) routes using analyser v2."""
    verdicts = []
    for p in prohibited:
        v = compare(route_v2, p["features_v2"])
        verdicts.append({"route": p["id"], **v})
    kinds = {v["classification"] for v in verdicts}
    if not verdicts:
        status = "no_known_routes"
    elif "same_route" in kinds:
        status = "collapsed"
    elif "possibly_related" in kinds:
        status = "possibly_collapsed"
    elif "unknown" in kinds:
        status = "unknown"
    else:
        status = "distinct_from_known"
    return {"status": status, "verdicts": verdicts}


__all__ = ["adherence", "collapse", "contract", "declared_relation", "featurize", "render_contract"]
