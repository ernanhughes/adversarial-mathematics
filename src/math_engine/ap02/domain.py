"""Domain-aware critic using Lean's total real semantics.

Encodes sqrt (sqrt x = 0 for x < 0), division (x / 0 = 0) and |.| exactly, so solver
findings concern the formal statement, not an idealised one. Parsing is unevaluated
so SymPy cannot silently cancel sqrt(e)^2 with e. Witnesses are re-evaluated exactly
under the same semantics before being reported as counterexamples.
"""

from __future__ import annotations

import re
from fractions import Fraction

import sympy
import z3
from sympy.parsing.sympy_parser import parse_expr

LIMITS = (
    "Lean total semantics: sqrt of a negative is 0, division by zero is 0.",
    "Z3 'unsat' is solver evidence within this nonlinear real encoding, not kernel evidence.",
    "Irrational solver models are reported as undetermined rather than validated.",
)
RELS = ("<=", ">=", "!=", "=", "<", ">")


class Unsupported(ValueError):
    pass


def _split(text: str, token: str) -> list[str]:
    parts, depth, start, i = [], 0, 0, 0
    while i < len(text):
        depth += text[i] == "("
        depth -= text[i] == ")"
        if depth == 0 and text.startswith(token, i):
            parts.append(text[start:i])
            i += len(token)
            start = i
            continue
        i += 1
    return [p.strip() for p in [*parts, text[start:]]]


def _py(text: str) -> str:
    text = re.sub(r"\|([^|]+)\|", r"Abs(\1)", text)
    text = re.sub(r"\b(Real\.)?sqrt\s*\(", "sqrt(", text)
    return text.replace("^", "**").replace("√", "sqrt")


def parse(formulation: str):
    flat = " ".join(formulation.split())
    m = re.fullmatch("forall\\s+(.+?)\\s*(?::\\s*(?:Real|R|\u211d)|in\\s+R)\\s*,\\s*(.+)", flat)
    if not m:
        raise Unsupported("unsupported quantifier prefix")
    names = [n for n in re.split(r"[\s,]+", m[1]) if n]
    symbols = {n: sympy.Symbol(n, real=True) for n in names}
    local = {**symbols, "sqrt": sympy.sqrt, "Abs": sympy.Abs}
    atoms = []
    for piece in _split(m[2], "->"):
        for rel in RELS:
            sides = _split(piece, rel)
            if len(sides) == 2 and not (rel == "=" and re.search(r"[<>!]=", piece)):
                left, right = (parse_expr(_py(s), local_dict=local, evaluate=False) for s in sides)
                atoms.append((rel, left, right))
                break
        else:
            raise Unsupported(f"no relation in {piece}")
    return names, symbols, atoms[:-1], atoms[-1]


class Encoder:
    def __init__(self, names):
        self.vars = {n: z3.Real(n) for n in names}
        self.side: list = []
        self.obligations: list[dict] = []
        self.fresh = 0

    def _new(self, prefix):
        self.fresh += 1
        return z3.Real(f"__{prefix}{self.fresh}")

    def expr(self, e, where: int):
        if e.is_Symbol:
            return self.vars[e.name]
        if e.is_Rational:
            return z3.RealVal(f"{e.p}/{e.q}")
        if isinstance(e, sympy.Abs):
            inner, a = self.expr(e.args[0], where), self._new("abs")
            self.side += [a >= 0, z3.Or(a == inner, a == -inner)]
            return a
        if e.is_Add:
            return z3.Sum([self.expr(a, where) for a in e.args])
        if e.is_Mul:
            out = self.expr(e.args[0], where)
            for a in e.args[1:]:
                out = out * self.expr(a, where)
            return out
        if e.is_Pow:
            base, exp = e.args
            if exp == sympy.Rational(1, 2):
                radicand, s = self.expr(base, where), self._new("sqrt")
                self.side += [
                    z3.Implies(radicand >= 0, z3.And(s >= 0, s * s == radicand)),
                    z3.Implies(radicand < 0, s == 0),
                ]
                self.obligations.append(
                    {
                        "kind": "sqrt_radicand_nonnegative",
                        "term": str(base),
                        "z3": radicand,
                        "where": where,
                    }
                )
                return s
            if exp.is_Integer:
                k = int(exp)
                b = self.expr(base, where)
                if k < 0:
                    q = self._new("inv")
                    self.side += [z3.Implies(b != 0, q * b == 1), z3.Implies(b == 0, q == 0)]
                    self.obligations.append(
                        {"kind": "denominator_nonzero", "term": str(base), "z3": b, "where": where}
                    )
                    b, k = q, -k
                out = z3.RealVal(1)
                for _ in range(k):
                    out = out * b
                return out
        raise Unsupported(f"unsupported term {e}")

    def atom(self, atom, where):
        rel, left, right = atom
        a, b = self.expr(left, where), self.expr(right, where)
        return {"=": a == b, "!=": a != b, "<": a < b, ">": a > b, "<=": a <= b, ">=": a >= b}[rel]


def _lean(e, env):
    """Exact evaluation under Lean's total semantics."""
    if e.is_Symbol:
        return env[e.name]
    if e.is_Number:
        return e
    if isinstance(e, sympy.Abs):
        return sympy.Abs(_lean(e.args[0], env))
    if e.is_Add:
        return sympy.Add(*[_lean(a, env) for a in e.args])
    if e.is_Mul:
        return sympy.Mul(*[_lean(a, env) for a in e.args])
    base, exp = e.args
    b = _lean(base, env)
    if exp == sympy.Rational(1, 2):
        return sympy.sqrt(b) if b >= 0 else sympy.Integer(0)
    if exp.is_Integer and exp < 0:
        return sympy.Integer(0) if sympy.simplify(b) == 0 else b**exp
    return b**exp


def holds(atom, env) -> bool:
    rel, left, right = atom
    d = sympy.nsimplify(sympy.simplify(_lean(left, env) - _lean(right, env)))
    return {"=": d == 0, "!=": d != 0, "<": d < 0, ">": d > 0, "<=": d <= 0, ">=": d >= 0}[rel]


class DomainCritic:
    def __init__(self, formulation: str, timeout_ms: int = 15000):
        self.formulation = formulation
        self.names, self.symbols, self.hyps, self.goal = parse(formulation)
        self.timeout_ms = timeout_ms

    def _solve(self, hyps, *, negate_goal=False, extra=None):
        enc = Encoder(self.names)
        constraints = [enc.atom(h, i) for i, h in enumerate(hyps)]
        if negate_goal:
            constraints.append(z3.Not(enc.atom(self.goal, len(hyps))))
        if extra is not None:
            constraints.append(extra(enc))
        solver = z3.Solver()
        solver.set("timeout", self.timeout_ms)
        solver.add(*enc.side, *constraints)
        verdict = str(solver.check())
        witness = None
        if verdict == "sat":
            model, witness = solver.model(), {}
            for n, v in enc.vars.items():
                val = model.eval(v, model_completion=True)
                if not z3.is_rational_value(val):
                    return "sat_irrational", None
                witness[n] = str(Fraction(val.numerator_as_long(), val.denominator_as_long()))
        return verdict, witness

    def _env(self, w):
        return {k: sympy.Rational(v) for k, v in w.items()}

    def counterexample(self, hyps=None) -> dict:
        hyps = self.hyps if hyps is None else hyps
        verdict, w = self._solve(hyps, negate_goal=True)
        if w is not None:
            env = self._env(w)
            ok = all(holds(h, env) for h in hyps) and not holds(self.goal, env)
            return {
                "status": "counterexample_validated" if ok else "solver_witness_rejected",
                "witness": w,
                "validation": "exact, Lean total semantics",
            }
        return {
            "status": {"unsat": "no_counterexample_in_encoding"}.get(
                verdict, f"undetermined_{verdict}"
            )
        }

    def premises(self) -> dict:
        verdict, w = self._solve(self.hyps)
        ok = w is not None and all(holds(h, self._env(w)) for h in self.hyps)
        return {
            "status": "satisfiable"
            if ok
            else ("unsatisfiable" if verdict == "unsat" else f"undetermined_{verdict}"),
            "witness": w if ok else None,
        }

    def domain_obligations(self) -> list[dict]:
        """Can a radicand be negative / a denominator be zero where it occurs?"""
        enc = Encoder(self.names)
        for i, h in enumerate([*self.hyps, self.goal]):
            enc.atom(h, i)
        results = []
        for ob in enc.obligations:
            prior = Encoder(self.names)
            constraints = [prior.atom(h, i) for i, h in enumerate(self.hyps[: ob["where"]])]
            bad = ob["z3"] < 0 if ob["kind"].startswith("sqrt") else ob["z3"] == 0
            solver = z3.Solver()
            solver.set("timeout", self.timeout_ms)
            solver.add(*enc.side, *prior.side, *constraints, bad)
            for name, var in prior.vars.items():
                solver.add(var == enc.vars[name])
            verdict = str(solver.check())
            results.append(
                {
                    "kind": ob["kind"],
                    "term": ob["term"],
                    "position": "goal"
                    if ob["where"] == len(self.hyps)
                    else f"hypothesis {ob['where']}",
                    "status": {
                        "unsat": "discharged_by_preceding_hypotheses",
                        "sat": "violable_lean_total_semantics_apply",
                    }.get(verdict, f"undetermined_{verdict}"),
                }
            )
        return results

    def necessity(self) -> list[dict]:
        out = []
        for i, h in enumerate(self.hyps):
            rest = self.hyps[:i] + self.hyps[i + 1 :]
            result = self.counterexample(rest)
            out.append(
                {
                    "hypothesis": f"{h[1]} {h[0]} {h[2]}",
                    "necessary": result["status"] == "counterexample_validated",
                    "without_it": result,
                }
            )
        return out

    def report(self, probes=()) -> dict:
        return {
            "formulation": self.formulation,
            "limitations": list(LIMITS),
            "premises": self.premises(),
            "counterexample": self.counterexample(),
            "domain_obligations": self.domain_obligations(),
            "necessity": self.necessity(),
            "probes": [
                {**p, "result": DomainCritic(p["formulation"]).counterexample()} for p in probes
            ],
        }
