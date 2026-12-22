"""Route analysis v2 (`ap03-route-analysis-v2`). v1 (`ap02.routes`) stays frozen.

Each change below was motivated by dev-set errors only; held-out labels were frozen
before this module existed (benchmark MANIFEST-v1.json).

Route content = core equations + core comparisons + proof structure, where:
* core equations exclude goal/hypothesis sides, numeric sides, single library-lemma
  instances (e.g. `Real.sq_sqrt h`), and ring identities about a quantity that the proof
  only uses for positivity/nonzero facts (scaffolding);
* core comparisons are direction-free keys of inequalities ("compares A with B"), minus
  positivity/nonzero facts, domain restatements and the goal comparison itself, so a
  contrapositive and a direct bound share a key;
* structure markers record contradiction / case analysis.

Decision (conservative; wrong confident labels are worse than abstention):
  same_route      non-empty core equations equal, and comparisons and structure equal
  possibly_related  any shared core fact; or one core factor basis contains the other
                    (same factorisation at a different granularity)
  distinct_route  no shared core fact, and EITHER disjoint non-empty core equations with
                  factor bases that are not subset-related, OR
                  disjoint non-empty comparison chains plus a structural or quantity
                  difference
  unknown / possibly_related otherwise
"""

from __future__ import annotations

import contextlib
import re

import sympy

from math_engine.ap02.routes import RouteParser, _additive_factors, _statements

VERSION = "ap03-route-analysis-v2"
CONTRADICTION = re.compile(
    r"\b(by_contra|by_contradiction|absurd|exfalso|contradiction|"
    r"lt_irrefl|push_neg)\b"
)
CASES = re.compile(r"\b(rcases|by_cases|cases|interval_cases)\b")
LIBRARY_TERM = re.compile(r"^(?:by\s+)?(?:exact\s+)?\(?([A-Za-z_][\w.'₀-₉]*)(?:\s|\(|\)|$)")
TACTIC_HEADS = {
    "ring",
    "ring_nf",
    "nlinarith",
    "linarith",
    "positivity",
    "norm_num",
    "simp",
    "field_simp",
    "rw",
    "calc",
    "le_of_lt",
    "ne_of_gt",
    "ne_of_lt",
    "by",
    "exact",
}


def preprocess(body: str) -> str:
    body = re.sub("\\(\\s*(\\d+)\\s*:\\s*\u211d\\s*\\)", r"\1", body)
    return re.sub(
        "\\blet\\s+(\\w+)\\s*(?::\\s*\u211d\\s*)?:=\\s*(.+)", r"set \1 := \2 with \1_def", body
    )


def _numeric_sqrt(e):
    return e.replace(
        lambda x: isinstance(x, sympy.Function) and str(x.func) == "Sqrt" and x.args[0].is_number,
        lambda x: sympy.sqrt(x.args[0]),
    )


def _library_instances(body: str) -> set[str]:
    """Statements of `have` facts whose entire proof is one library-lemma application."""
    lines = body.splitlines()
    out = set()
    for index, line in enumerate(lines):
        m = re.match(r"^(\s*)have\s+\w*\s*:(?!=)(.*)$", line)
        if not m:
            continue
        indent = len(m[1])
        block = [m[2]]
        for nxt in lines[index + 1 :]:
            if nxt.strip() and len(nxt) - len(nxt.lstrip()) <= indent:
                break
            block.append(nxt)
        text = " ".join(" ".join(block).split())
        if ":=" not in text:
            continue
        statement, proof = text.split(":=", 1)
        proof = re.sub(r"^\s*by\s+(exact\s+)?", "", proof.strip())
        head = LIBRARY_TERM.match(proof)
        single = head and not re.search(
            r";|<;>|\bby\b|\b(nlinarith|linarith|ring|simp|"
            r"field_simp|norm_num|positivity|rw)\b",
            proof,
        )
        if single and head[1] not in TACTIC_HEADS and ("." in head[1] or "_" in head[1]):
            out.add(" ".join(statement.split()))
    return out


def _key(expr) -> str:
    """Direction-free comparison key: a fact and its contrapositive share it."""
    e = sympy.expand(expr)
    return min(str(e), str(sympy.expand(-e)))


def featurize(body, names, goal, hyps, kernel_dependencies=None) -> dict:
    body = preprocess(body)
    parser = RouteParser(names)
    statements, defs, _ = _statements(body)
    library = _library_instances(body)
    goal_sides, hyp_sides = set(), set()
    for side in goal:
        with contextlib.suppress(ValueError):
            goal_sides.add(str(_numeric_sqrt(parser.expr(side, {}))))
    for h in hyps:
        for rel in ("≤", "≥", "≠", "<", ">", "="):
            if rel in h:
                for side in h.split(rel, 1):
                    with contextlib.suppress(ValueError):
                        hyp_sides.add(str(parser.expr(side, {})))
                break
    try:
        goal_key = _key(parser.expr(goal[1], {}) - parser.expr(goal[0], {}))
    except ValueError:
        goal_key = None
    relations, previous, unparsed = [], goal[0], 0
    for text in statements:
        text = text.strip()
        if text.startswith("_"):
            text = previous + text[1:]
        try:
            rel, left, right = parser.relation(text, defs)
        except (ValueError, SyntaxError, TypeError, ZeroDivisionError, sympy.SympifyError):
            unparsed += 1
            continue
        previous = text.split(rel, 1)[1].strip()
        left, right = _numeric_sqrt(left), _numeric_sqrt(right)
        relations.append((rel, left, right, " ".join(text.split()) in library))
    subjects, prerequisites, comparisons = set(), [], set()
    for rel, left, right, _lib in relations:
        if rel == "=":
            continue
        if left == 0 or right == 0 or rel == "≠":
            subjects.add(_key(right if left == 0 else left))
            prerequisites.append(f"{rel}:{left}|{right}")
            continue
        diff = right - left
        free = diff.free_symbols
        plain = not diff.atoms(sympy.Function) and all(
            p.exp.is_Integer and p.exp > 0 for p in diff.atoms(sympy.Pow)
        )
        if plain and len(free) == 1 and sympy.Poly(sympy.expand(diff), *free).degree() <= 2:
            prerequisites.append(f"{rel}:{left}|{right}")  # domain restatement, e.g. v^2 < 1
            continue
        key = _key(diff)
        if key != goal_key:
            comparisons.add(key)
    core, scaffold, library_facts = set(), [], []
    for rel, left, right, lib in relations:
        if rel != "=":
            continue
        if lib:
            library_facts.append(f"{left} = {right}")
            continue
        if sympy.expand(left - right) == 0 and {_key(left), _key(right)} & subjects:
            scaffold.append(f"{left} = {right}")
            continue
        for side in (left, right):
            if side.is_number or str(side) in goal_sides or str(side) in hyp_sides:
                continue
            core.add(str(side))
    basis_all, objects = set(), {}
    for rel, left, right, lib in relations:
        if rel == "=" and not lib:
            for side in (left, right):
                if str(side) in core:
                    objects[str(side)] = side
    for e in objects.values():
        basis_all |= _additive_factors(e)
    excluded = set()
    for text in [*goal, *[s for h in hyps for s in re.split(r"[=<>≤≥≠]", h)]]:
        with contextlib.suppress(ValueError):
            excluded |= _additive_factors(parser.expr(text, {}))
    quantities = sorted(
        {n for e in [*core, *comparisons] for n in names if re.search(rf"\b{re.escape(n)}\b", e)}
    )
    structure = sorted(
        ({"contradiction"} if CONTRADICTION.search(body) else set())
        | ({"cases"} if CASES.search(body) else set())
    )
    return {
        "analysis_version": VERSION,
        "core_expressions": sorted(core),
        "comparisons": sorted(comparisons),
        "core_basis": sorted(basis_all - excluded),
        "basis_all": sorted(basis_all),
        "quantities": quantities,
        "structure": structure,
        "prerequisites": sorted(prerequisites),
        "scaffolding": scaffold,
        "library_facts": library_facts,
        "unparsed_statements": unparsed,
    }


def compare(a: dict, b: dict) -> dict:
    ea, eb = set(a["core_expressions"]), set(b["core_expressions"])
    ca, cb = set(a["comparisons"]), set(b["comparisons"])
    ba, bb = set(a["core_basis"]), set(b["core_basis"])
    if ea and ea == eb and ca == cb and a["structure"] == b["structure"]:
        return {
            "classification": "same_route",
            "uncertain": [],
            "reasons": ["identical core equations, comparisons and proof structure"],
        }
    shared = (ea & eb) | (ca & cb)
    if shared:
        return {
            "classification": "possibly_related",
            "reasons": [f"shared core facts {sorted(shared)[:4]}"],
            "uncertain": ["shared core facts; remaining differences may be cosmetic"],
        }
    if ba and bb and ba != bb and (ba <= bb or bb <= ba):
        return {
            "classification": "possibly_related",
            "reasons": [
                f"core factor basis {sorted(ba)} vs {sorted(bb)}: one contains the "
                "other (likely the same factorisation at another granularity)"
            ],
            "uncertain": ["granularity"],
        }
    signals = []
    if ea and eb:
        aa, ab = set(a["basis_all"]), set(b["basis_all"])
        if aa != ab and not (aa <= ab or ab <= aa):
            signals.append(
                f"disjoint core equations; factor bases {sorted(aa)[:4]} vs {sorted(ab)[:4]}"
            )
        if signals:
            return {"classification": "distinct_route", "reasons": signals, "uncertain": []}
    if ca and cb:
        extra = []
        if a["structure"] != b["structure"]:
            extra.append(f"proof structure {a['structure']} vs {b['structure']}")
        if a["quantities"] != b["quantities"]:
            extra.append(f"quantities {a['quantities']} vs {b['quantities']}")
        if extra:
            return {
                "classification": "distinct_route",
                "uncertain": [],
                "reasons": ["disjoint comparison chains", *extra],
            }
    if not (ea or ca) or not (eb or cb):
        return {
            "classification": "unknown",
            "reasons": ["a proof exposes no core facts"],
            "uncertain": ["no structural evidence"],
        }
    return {
        "classification": "possibly_related",
        "reasons": ["no shared facts but no independent difference signal"],
        "uncertain": ["insufficient evidence"],
    }
