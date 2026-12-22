"""Deterministic adversarial critic for bounded polynomial claims over the reals.

The critic parses the frozen claim text itself (it never sees constructor reasoning),
uses Z3 for bounded search, and accepts a counterexample only after exact SymPy
rational re-evaluation. Every result carries its encoded domain and limitations.
Model criticism is compared against this record; it never overrides it.
"""

from __future__ import annotations

import re
from fractions import Fraction

import sympy
import z3

ENCODING = "nonlinear real arithmetic over the claim's universally quantified variables"
LIMITS = (
    "Z3 'unsat' is solver evidence within this polynomial encoding, not kernel evidence.",
    "Only polynomial (in)equalities with integer exponents are encoded; division and "
    "roots are reported as domain obligations, not decided.",
    "Informal-to-formal and physical correspondence are outside this critic.",
)
PHYSICAL = re.compile(r"lorentz|relativ|spacetime|velocity|light|physical|observer", re.I)
RELATIONS = ("<=", ">=", "!=", "=", "<", ">")


class UnsupportedClaim(ValueError):
    pass


def _split_top(text: str, token: str) -> list[str]:
    parts, depth, start, i = [], 0, 0, 0
    while i < len(text):
        c = text[i]
        depth += c == "("
        depth -= c == ")"
        if depth == 0 and text.startswith(token, i):
            parts.append(text[start:i])
            i += len(token)
            start = i
            continue
        i += 1
    parts.append(text[start:])
    return [p.strip() for p in parts]


def parse_formulation(text: str):
    """Parse 'forall v.. : Real, H -> .. -> C' or 'forall v.. in R, H -> C'."""
    flat = " ".join(text.split())
    match = re.fullmatch(r"forall\s+(.+?)\s*(?::\s*Real|in\s+R)\s*,\s*(.+)", flat)
    if not match:
        raise UnsupportedClaim("Unsupported quantifier prefix")
    names = [n for n in re.split(r"[\s,]+", match[1]) if n]
    symbols = {n: sympy.Symbol(n, real=True) for n in names}
    atoms = [_parse_atom(a, symbols) for a in _split_top(match[2], "->")]
    return names, symbols, atoms[:-1], atoms[-1]


def _parse_atom(text: str, symbols: dict):
    for relation in RELATIONS:
        sides = _split_top(text, relation)
        if len(sides) == 2 and not (relation == "=" and re.search(r"[<>!]=", text)):
            left, right = (_expr(s, symbols) for s in sides)
            return relation, left, right
    raise UnsupportedClaim(f"No supported relation in: {text}")


def _expr(text: str, symbols: dict):
    if re.search(r"[A-Za-z_][A-Za-z_0-9]*\s*\(", text):
        raise UnsupportedClaim("Function application is outside the polynomial fragment")
    unknown = set(re.findall(r"[A-Za-z_][A-Za-z_0-9]*", text)) - set(symbols)
    if unknown:
        raise UnsupportedClaim(f"Unbound names: {sorted(unknown)}")
    return sympy.sympify(text.replace("^", "**"), locals=symbols, rational=True)


def _holds(atom, env) -> bool:
    relation, left, right = atom
    value = sympy.nsimplify(left.subs(env) - right.subs(env))
    return {
        "=": value == 0,
        "!=": value != 0,
        "<": value < 0,
        ">": value > 0,
        "<=": value <= 0,
        ">=": value >= 0,
    }[relation]


def _z3(expr, zvars):
    if expr.is_Symbol:
        return zvars[expr.name]
    if expr.is_Rational:
        return z3.RealVal(f"{expr.p}/{expr.q}")
    if expr.is_Add:
        return z3.Sum([_z3(a, zvars) for a in expr.args])
    if expr.is_Mul:
        product = _z3(expr.args[0], zvars)
        for a in expr.args[1:]:
            product = product * _z3(a, zvars)
        return product
    if expr.is_Pow and expr.exp.is_Integer and expr.exp >= 0:
        base = _z3(expr.base, zvars)
        result = z3.RealVal(1)
        for _ in range(int(expr.exp)):
            result = result * base
        return result
    raise UnsupportedClaim(f"Non-polynomial term: {expr}")


def _z3_atom(atom, zvars):
    relation, left, right = atom
    a, b = _z3(left, zvars), _z3(right, zvars)
    return {"=": a == b, "!=": a != b, "<": a < b, ">": a > b, "<=": a <= b, ">=": a >= b}[relation]


def _domain_obligations(atoms) -> list[dict]:
    found = []
    for atom in atoms:
        for side in atom[1:]:
            for power in side.atoms(sympy.Pow):
                if power.exp.is_negative:
                    found.append({"kind": "division", "denominator": str(power.base)})
                elif not power.exp.is_Integer:
                    found.append({"kind": "root", "radicand": str(power.base)})
    return found


class Critic:
    def __init__(self, formulation: str, timeout_ms: int = 10000):
        self.formulation = formulation
        self.names, self.symbols, self.hypotheses, self.conclusion = parse_formulation(formulation)
        self.zvars = {n: z3.Real(n) for n in self.names}
        self.timeout_ms = timeout_ms

    def _solve(self, constraints) -> tuple[str, dict | None]:
        solver = z3.Solver()
        solver.set("timeout", self.timeout_ms)
        solver.add(*constraints)
        verdict = str(solver.check())
        if verdict != "sat":
            return verdict, None
        model = solver.model()
        witness = {}
        for name, var in self.zvars.items():
            value = model.eval(var, model_completion=True)
            if not z3.is_rational_value(value):
                return "sat_irrational_witness", None
            witness[name] = str(Fraction(value.numerator_as_long(), value.denominator_as_long()))
        return "sat", witness

    def _env(self, witness):
        return {self.symbols[k]: sympy.Rational(v) for k, v in witness.items()}

    def premises(self, hypotheses=None) -> dict:
        hypotheses = self.hypotheses if hypotheses is None else hypotheses
        verdict, witness = self._solve([_z3_atom(h, self.zvars) for h in hypotheses])
        exact = witness is not None and all(_holds(h, self._env(witness)) for h in hypotheses)
        return {
            "status": "satisfiable"
            if exact
            else ("unsatisfiable" if verdict == "unsat" else "undetermined"),
            "solver": verdict,
            "witness": witness if exact else None,
            "exact_validation": exact,
        }

    def counterexample(self, hypotheses=None, exclude: list[dict] | None = None) -> dict:
        hypotheses = self.hypotheses if hypotheses is None else hypotheses
        constraints = [_z3_atom(h, self.zvars) for h in hypotheses]
        constraints.append(z3.Not(_z3_atom(self.conclusion, self.zvars)))
        for known in exclude or []:
            constraints.append(z3.Or([self.zvars[k] != z3.RealVal(v) for k, v in known.items()]))
        verdict, witness = self._solve(constraints)
        if witness is not None:
            env = self._env(witness)
            valid = all(_holds(h, env) for h in hypotheses) and not _holds(self.conclusion, env)
            _relation, left, right = self.conclusion
            return {
                "status": "counterexample_validated" if valid else "solver_witness_rejected",
                "witness": witness,
                "residual": str(sympy.nsimplify(left.subs(env) - right.subs(env))),
                "validation": "exact SymPy rational substitution",
            }
        return {
            "status": {
                "unsat": "no_counterexample_in_encoding",
                "unknown": "undetermined_resource_or_solver_limit",
            }.get(verdict, "undetermined_irrational_witness"),
            "solver": verdict,
        }

    def check_witness(self, witness: dict) -> dict:
        env = self._env(witness)
        premises = all(_holds(h, env) for h in self.hypotheses)
        conclusion = _holds(self.conclusion, env)
        return {
            "premises_hold": premises,
            "conclusion_holds": conclusion,
            "valid_counterexample": premises and not conclusion,
        }

    def redundancy(self) -> list[dict]:
        out = []
        for index, hypothesis in enumerate(self.hypotheses):
            rest = self.hypotheses[:index] + self.hypotheses[index + 1 :]
            result = self.counterexample(rest)
            out.append(
                {
                    "hypothesis": _show(hypothesis),
                    "redundant": result["status"] == "no_counterexample_in_encoding",
                    "without_it": result,
                }
            )
        return out

    def variable_profile(self) -> dict:
        """Hidden consequences of the premises: sign freedom and unit bounds."""
        profile = {}
        base = [_z3_atom(h, self.zvars) for h in self.hypotheses]
        for name, var in self.zvars.items():
            probes = {
                "can_be_negative": var < 0,
                "can_be_zero": var == 0,
                "can_be_positive": var > 0,
                "can_have_square_at_least_one": var * var >= 1,
            }
            profile[name] = {
                k: self._solve([*base, c])[0].replace("sat_irrational_witness", "sat")
                for k, c in probes.items()
            }
        return profile

    def report(self, claim: dict | None = None) -> dict:
        premises = self.premises()
        record = {
            "encoding": ENCODING,
            "limitations": list(LIMITS),
            "variables": self.names,
            "hypotheses": [_show(h) for h in self.hypotheses],
            "conclusion": _show(self.conclusion),
            "premises": premises,
            "vacuous": premises["status"] == "unsatisfiable",
            "counterexample": self.counterexample(),
            "redundancy": self.redundancy(),
            "variable_profile": self.variable_profile(),
            "domain_obligations": _domain_obligations([*self.hypotheses, self.conclusion]),
        }
        if claim is not None:
            record["informal_formal"] = self._assumption_alignment(claim)
            text = " ".join(
                str(claim.get(k, ""))
                for k in ("title", "human_statement", "claim_id", "limitations")
            )
            if PHYSICAL.search(text):
                record["physical_interpretation"] = (
                    "Claim text uses physical vocabulary; this critic checks only the "
                    "algebraic encoding. A physical bridge is not established."
                )
        return record

    def _assumption_alignment(self, claim: dict) -> dict:
        encoded = {_canon(h) for h in self.hypotheses}
        unmatched, matched = [], []
        for assumption in claim.get("assumptions", []):
            text = assumption["canonical_formulation"]
            try:
                atom = _parse_atom(text, self.symbols)
            except (UnsupportedClaim, sympy.SympifyError, TypeError):
                unmatched.append({"assumption": text, "reason": "not an encodable relation"})
                continue
            (matched if _canon(atom) in encoded else unmatched).append({"assumption": text})
        return {
            "encoded_assumptions": matched,
            "unencoded_assumptions": unmatched,
            "hypotheses_without_declared_assumption": max(0, len(encoded) - len(matched)),
        }


def _show(atom) -> str:
    return f"{atom[1]} {atom[0]} {atom[2]}"


def _canon(atom) -> str:
    relation, left, right = atom
    return f"{relation}:{sympy.expand(left - right)}"


def classify_repair(original: Critic, repair: Critic, known_witnesses: list[dict]) -> dict:
    """Classifies a candidate repair against the frozen refuted original.

    Categories: vacuous_repair, overfit_repair, still_false, corrected_claim,
    assumption_narrowed_claim, undetermined. Classification is evidence for P7
    review; it never accepts a repair.
    """
    quantifier = "changed_variables" if repair.names != original.names else "same_variables"
    same_conclusion = _canon(repair.conclusion) == _canon(original.conclusion)
    added = [
        h for h in repair.hypotheses if _canon(h) not in {_canon(o) for o in original.hypotheses}
    ]
    premises = repair.premises()
    excluded = [w for w in known_witnesses if not repair.check_witness(w)["premises_hold"]]
    fresh = repair.counterexample(exclude=known_witnesses)
    if premises["status"] == "unsatisfiable":
        category = "vacuous_repair"
    elif fresh["status"] == "counterexample_validated":
        category = "overfit_repair" if excluded else "still_false"
    elif fresh["status"] != "no_counterexample_in_encoding" or premises["status"] != "satisfiable":
        category = "undetermined"
    else:
        any_known = repair.counterexample()
        if any_known["status"] == "counterexample_validated":
            category = "still_false"
        elif same_conclusion:
            category = "assumption_narrowed_claim"
        else:
            category = "corrected_claim"
    return {
        "category": category,
        "quantifier": quantifier,
        "conclusion_changed": not same_conclusion,
        "added_hypotheses": [_show(h) for h in added],
        "excluded_known_witnesses": excluded,
        "premises": premises,
        "counterexample_beyond_known_witnesses": fresh,
        "authority": "evidence for existing P7 qualification; never repair acceptance",
    }
