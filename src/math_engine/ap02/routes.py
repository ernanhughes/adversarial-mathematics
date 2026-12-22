"""Proof-route representation and conservative route comparison (analysis v1).

A route is described by what the *executed* proof asserts, not by its plan:
  E  intermediate equality expressions (SymPy-flattened, NOT expanded; goal and
     hypothesis sides removed) - the representation the proof passes through
  B  factor basis: additive factors appearing in E (e.g. t^2-x^2 vs t+x, t-x)
  I  intermediate order/nonzero facts (prerequisites such as 0 < 1 - v^2)
  L  library lemmas (kernel-extracted when available, else textual)
  T  tactic profile
Different names, tactic order, or ring/ring_nf/nlinarith invocations do not create
routes. Equal E means same route. Distinct requires disjoint E with a different
factor basis. Everything else is possibly_related or unknown.
"""

from __future__ import annotations

import contextlib
import re
from itertools import combinations

import sympy
from sympy.parsing.sympy_parser import parse_expr

from math_engine.canonical import content_hash

VERSION = "ap02-route-analysis-v1"
TACTICS = {
    "ring",
    "ring_nf",
    "nlinarith",
    "linarith",
    "positivity",
    "field_simp",
    "norm_num",
    "simp",
    "simp_all",
    "rw",
    "rewrite",
    "calc",
    "have",
    "exact",
    "gcongr",
    "polyrith",
    "linear_combination",
    "apply",
    "refine",
    "constructor",
    "intro",
    "obtain",
    "set",
    "show",
    "suffices",
    "subst",
    "unfold",
    "nth_rewrite",
    "conv",
    "congr",
    "omega",
    "trivial",
    "decide",
    "symm",
    "rcases",
    "use",
    "exists",
    "left",
    "right",
    "by",
    "at",
    "with",
    "fun",
    "from",
    "only",
    "this",
    "le_of_lt",
    "le_refl",
}
STRUCTURAL = re.compile(
    r"^(Mathlib\.(Tactic|Meta)\.|inst|Eq\.|Trans\.|HEq|congr|id$|rfl$|Iff\.|And\.|Or\.|"
    r"Real\.(inst|commRing|ring|field|linearOrder|partialOrder|isStrictOrderedRing)|"
    r"Nat\.|Int\.|OfNat|One\.|Zero\.|.*\.to[A-Z]|.*\.mk$|.*\.rec$|of_eq_true|eq_self|"
    r"Lean\.|Classical\.|propext|Quot\.|letFun|outParam|Bool\.|True|False|Not$|Ne$|LE\.|LT\.|"
    r"H(Add|Mul|Sub|Div|Pow)\.|Neg\.|Inv\.|Real$|Nat$|Int$)"
)


INSTANCE_NAMES = {
    "semiring",
    "commRing",
    "ring",
    "field",
    "linearOrder",
    "partialOrder",
    "commSemiring",
    "orderedSemiring",
    "inferInstance",
    "rfl",
    "id",
}


def _is_lemma(name: str) -> bool:
    """Named mathematical facts only: drop type classes, instances, tactic internals."""
    if STRUCTURAL.match(name) or name in {"_", "Eq", "Ring"}:
        return False
    last = name.rsplit(".", 1)[-1]
    return (
        bool(last)
        and last[0].islower()
        and last not in INSTANCE_NAMES
        and not last.startswith("inst")
    )


def _py(text: str, defs: dict) -> str:
    text = re.sub(r"\|([^|]+)\|", r"Abs(\1)", text)
    text = re.sub(r"(Real\.)?sqrt\s+([A-Za-z_]\w*|\d+)", r"sqrt(\2)", text)
    text = re.sub(r"(Real\.)?sqrt\s*\(", "sqrt(", text).replace("√", "sqrt")
    text = text.replace("⁻¹", "**(-1)").replace("^", "**").replace("·", "*")
    for name, value in defs.items():
        text = re.sub(rf"\b{re.escape(name)}\b", f"({value})", text)
    return text


class RouteParser:
    def __init__(self, names: list[str]):
        self.symbols = {n: sympy.Symbol(n, real=True) for n in names}
        # Opaque functions: keep sqrt(e)^2 and |v| visible instead of simplifying them away.
        self.local = {**self.symbols, "sqrt": sympy.Function("Sqrt"), "Abs": sympy.Function("Abs")}

    def expr(self, text: str, defs: dict):
        text = text.strip().rstrip(",")
        if re.search(r"[A-Za-z_][\w.]*\s*\(", re.sub(r"\b(sqrt|Abs)\s*\(", "", _py(text, defs))):
            raise ValueError("function application")
        unknown = set(re.findall(r"[A-Za-z_]\w*", _py(text, defs))) - set(self.local)
        if unknown:
            raise ValueError(f"unbound {sorted(unknown)}")
        try:
            return parse_expr(_py(text, defs), local_dict=self.local)  # evaluated, not expanded
        except Exception as exc:  # SymPy raises TokenError, SyntaxError, etc. on foreign syntax
            raise ValueError(f"unparseable: {type(exc).__name__}") from exc

    def relation(self, text: str, defs: dict):
        for rel in ("≤", "≥", "≠", "<", ">", "="):
            if rel in text:
                left, right = text.split(rel, 1)
                return rel, self.expr(left, defs), self.expr(right, defs)
        raise ValueError("no relation")


def _additive_factors(e) -> set[str]:
    out = set()
    for node in sympy.preorder_traversal(e):
        if node.is_Add:
            norm = sympy.expand(node)
            try:
                if (
                    norm.free_symbols
                    and sympy.Poly(norm, *sorted(norm.free_symbols, key=str)).LC() < 0
                ):
                    norm = -norm
            except sympy.PolynomialError:
                pass
            out.add(str(norm))
    return out


def _statements(body: str) -> tuple[list[str], dict, set[str]]:
    """have/show/suffices statements, calc steps, set-definitions, local names."""
    flat = " ".join(body.split())
    statements, defs, local = [], {}, set()
    for m in re.finditer(
        "\\bset\\s+(\\w+)\\s*(?::\\s*\u211d\\s*)?:=\\s*(.+?)\\s+with\\s+(\\w+)", flat
    ):
        defs[m[1]] = m[2]
        local.update({m[1], m[3]})
    for m in re.finditer(r"\b(?:have|suffices|obtain)\s+(\w+)?\s*:(?!=)\s*(.+?)\s*:=", flat):
        if m[1]:
            local.add(m[1])
        statements.append(m[2])
    for m in re.finditer(r"\bshow\s+(.+?)(?:\s+from\b|\s+by\b|$)", flat):
        statements.append(m[1])
    for m in re.finditer(r"⟨([\w\s,]+)⟩", flat):
        local.update(x.strip() for x in m[1].split(","))
    calc = re.search(r"\bcalc\s+(.+)", flat)
    if calc:
        pieces = re.split(r":=", calc[1])
        for index, piece in enumerate(pieces[:-1]):
            piece = piece.strip()
            if index:
                # drop the previous step's proof term; keep from the standalone '_'
                found = re.search(r"(?:^|\s)(_\s*(?:=|≤|<|≥|>).*)$", piece)
                if not found:
                    break
                piece = found[1]
            statements.append(piece)
    return statements, defs, local


def features(
    body: str,
    names: list[str],
    goal: tuple[str, str],
    hyps: list[str],
    kernel_dependencies: list[str] | None = None,
) -> dict:
    parser = RouteParser(names)
    statements, defs, local = _statements(body)
    excluded = set()
    for side in goal:
        with contextlib.suppress(ValueError, SyntaxError, TypeError, sympy.SympifyError):
            excluded.add(str(parser.expr(side, {})))
    for hyp in hyps:
        try:
            _, left, right = parser.relation(hyp, {})
            excluded.update({str(left), str(right)})
        except (ValueError, SyntaxError, TypeError, sympy.SympifyError):
            pass
    eq_exprs, order_facts, unparsed = set(), set(), 0
    eq_objects: dict = {}
    previous = goal[0]
    for statement in statements:
        text = statement.strip()
        if text.startswith("_"):
            text = previous + text[1:]
        try:
            rel, left, right = parser.relation(text, defs)
        except (ValueError, SyntaxError, TypeError, sympy.SympifyError, ZeroDivisionError):
            unparsed += 1
            continue
        previous = text.split(rel, 1)[1].strip()
        if rel == "=":
            for side in (left, right):
                if str(side) not in excluded and not side.is_Number:
                    eq_exprs.add(str(side))
                    eq_objects[str(side)] = side
        else:
            if rel in (">", "≥"):
                rel, left, right = {">": "<", "≥": "≤"}[rel], right, left
            order_facts.add(f"{rel}:{sympy.expand(right - left)}")
    basis = set()
    for e in eq_objects.values():
        basis |= _additive_factors(e)
    tokens = set(re.findall(r"[A-Za-z_][\w.'₀-₉]*", body))
    textual = {
        t
        for t in tokens - TACTICS - local - set(names)
        if ("_" in t or "." in t) and not t.startswith("h") and _is_lemma(t)
    }
    kernel = sorted(d for d in (kernel_dependencies or []) if _is_lemma(d))
    tactics = sorted(tokens & TACTICS)
    record = {
        "analysis_version": VERSION,
        "intermediate_expressions": sorted(eq_exprs),
        "factor_basis": sorted(basis),
        "order_facts": sorted(order_facts),
        "library_lemmas": kernel if kernel_dependencies else sorted(textual),
        "library_source": "kernel" if kernel_dependencies else "text",
        "textual_lemmas": sorted(textual),
        "tactics": tactics,
        "coordinate_definitions": defs,
        "unparsed_statements": unparsed,
    }
    record["route_fingerprint"] = content_hash(
        {"E": record["intermediate_expressions"], "B": record["factor_basis"]}
    )
    return record


def compare(a: dict, b: dict) -> dict:
    ea, eb = set(a["intermediate_expressions"]), set(b["intermediate_expressions"])
    ba, bb = set(a["factor_basis"]), set(b["factor_basis"])
    la, lb = set(a["library_lemmas"]), set(b["library_lemmas"])
    reasons = []
    if ea and ea == eb:
        if la != lb:
            reasons.append(
                f"same intermediate representation; lemma bookkeeping differs "
                f"({sorted(la ^ lb)[:6]})"
            )
        return {
            "classification": "same_route",
            "reasons": reasons or ["identical intermediate representation"],
        }
    if not ea and not eb:
        if la and la == lb and a["tactics"] == b["tactics"]:
            return {
                "classification": "same_route",
                "reasons": ["no intermediate expressions; identical lemma and tactic sets"],
            }
        if la or lb:
            return {
                "classification": "possibly_related" if la & lb else "unknown",
                "reasons": [
                    "no intermediate representation to compare; lemma sets "
                    f"share {sorted(la & lb)[:6]}, differ {sorted(la ^ lb)[:6]}"
                ],
            }
        return {"classification": "unknown", "reasons": ["no structural evidence"]}
    if ea and eb and not (ea & eb) and ba != bb:
        reasons.append(
            f"disjoint intermediate representations; factor bases differ: "
            f"only-first {sorted(ba - bb)}, only-second {sorted(bb - ba)}"
        )
        if la != lb:
            reasons.append(f"library lemmas differ: {sorted(la ^ lb)[:8]}")
        return {"classification": "distinct_route", "reasons": reasons}
    if ea & eb:
        reasons.append(f"shared intermediate expressions {sorted(ea & eb)[:4]}")
    if ba == bb:
        reasons.append("same factor basis")
    if not ea or not eb:
        reasons.append("one proof exposes no intermediate representation")
    return {"classification": "possibly_related", "reasons": reasons}


def group(routes: list[dict]) -> dict:
    """Union same_route pairs; certify distinctness only for pairwise distinct groups."""
    n = len(routes)
    parent = list(range(n))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    pairs = []
    for i, j in combinations(range(n), 2):
        c = compare(routes[i]["features"], routes[j]["features"])
        pairs.append({"a": routes[i]["id"], "b": routes[j]["id"], **c})
        if c["classification"] == "same_route":
            parent[find(i)] = find(j)
    groups: dict[int, list[int]] = {}
    for i in range(n):
        groups.setdefault(find(i), []).append(i)
    reps = list(groups.values())

    def relation(g1, g2):
        kinds = {
            compare(routes[i]["features"], routes[j]["features"])["classification"]
            for i in g1
            for j in g2
        }
        return (
            "distinct_route"
            if kinds == {"distinct_route"}
            else ("unknown" if "unknown" in kinds else "possibly_related")
        )

    best: list[list[int]] = []
    for size in range(len(reps), 0, -1):
        for combo in combinations(reps, size):
            if all(relation(x, y) == "distinct_route" for x, y in combinations(combo, 2)):
                best = list(combo)
                break
        if best:
            break
    return {
        "analysis_version": VERSION,
        "groups": [[routes[i]["id"] for i in g] for g in reps],
        "certified_distinct_routes": len(best) if n else 0,
        "certified_set": [[routes[i]["id"] for i in g] for g in best],
        "pairs": pairs,
        "uncertain_pairs": [
            p for p in pairs if p["classification"] in {"possibly_related", "unknown"}
        ],
    }


def adherence(declared: list[str], route: dict, names, goal, hyps) -> dict:
    """Did the executed proof pass through the strategy's declared intermediate claims?"""
    parser = RouteParser(names)
    want_e, want_o, bad = set(), set(), 0
    for d in declared:
        try:
            rel, left, right = parser.relation(d, {})
        except (ValueError, SyntaxError, TypeError, sympy.SympifyError, ZeroDivisionError):
            bad += 1
            continue
        if rel == "=":
            want_e.update(str(s) for s in (left, right) if not s.is_Number)
        else:
            if rel in (">", "≥"):
                rel, left, right = {">": "<", "≥": "≤"}[rel], right, left
            want_o.add(f"{rel}:{sympy.expand(right - left)}")
    have_e = set(route["intermediate_expressions"])
    have_o = set(route["order_facts"])
    goal_sides = set()
    for side in goal:
        with contextlib.suppress(ValueError, SyntaxError, TypeError, sympy.SympifyError):
            goal_sides.add(str(parser.expr(side, {})))
    want_e -= goal_sides
    hit_e, hit_o = want_e & have_e, want_o & have_o
    if not want_e and not want_o:
        status = "unknown"
    elif hit_e or (not want_e and hit_o):
        status = "implemented" if (len(hit_e) * 2 >= len(want_e)) else "partially_implemented"
    elif have_e or have_o:
        status = "not_implemented"
    else:
        status = "unknown"
    return {
        "status": status,
        "declared_expressions": sorted(want_e),
        "matched_expressions": sorted(hit_e),
        "declared_order_facts": sorted(want_o),
        "matched_order_facts": sorted(hit_o),
        "unparseable_declarations": bad,
    }
