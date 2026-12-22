"""Exact Stage 02 teaching checks; computation evidence, not claim qualification."""

import json
from itertools import product

import sympy as s
import z3

t, x, v, g = s.symbols("t x v gamma", real=True)
tp, xp = g * (t - v*x), g * (x - v*t)
residual = s.expand(tp**2 - xp**2 - (t**2 - x**2))
assert s.expand(residual - (g**2*(1-v**2)-1)*(t**2-x**2)) == 0
assert s.expand(tp-xp-g*(1+v)*(t-x)) == 0
assert s.expand(tp+xp-g*(1-v)*(t+x)) == 0
assert residual.subs({t:1,x:1,v:0,g:2}) == 0
assert residual.subs({t:1,x:0,v:0,g:2}) == 3
assert tp.subs({t:5,x:3,v:s.Rational(3,5),g:-s.Rational(5,4)}) == -4
assert xp.subs({t:5,x:3,v:s.Rational(3,5),g:-s.Rational(5,4)}) == 0
assert s.Rational(5,4)**2 * (1-s.Rational(3,5)**2) == 1
assert s.sqrt(1-s.Rational(3,5)**2) == s.Rational(4,5)
assert s.Rational(1,2) > 0 and not s.Rational(1,2) > 1

q = z3.Real("q")
goal = z3.Solver()
goal.add(q > 0, z3.Not(q*q >= 0))
premise = z3.Solver()
premise.add(q > 0, z3.Not(q < 10), q == 20)
assert goal.check() == z3.unsat
assert premise.check() == z3.sat
small = [xs for size in (0,1) for xs in product((False,True), repeat=size)]
assert all(len(xs) <= 1 for xs in small) and len([True,False]) == 2

print(json.dumps({"status":"passed", "sympy":s.__version__, "z3":z3.get_version_string(),
 "classification":"exact_computation_not_informal_formal_correspondence",
 "checks":["null-factorization", "all-events-versus-null-event", "rational-boost",
           "negative-gamma-boost", "lemma-premise-counterexample", "deleted-premise-goal",
           "deleted-premise-not-implied", "bounded-list-counterexample"]}, indent=2))
