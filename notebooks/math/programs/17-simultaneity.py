"""Events, frames and simultaneity, exactly: v = 3/5 c, so gamma = 5/4 (standard library only).

Units with c = 1. An event is (t, x). S' moves at +v relative to S.
"""
from fractions import Fraction as F

v, g = F(3, 5), F(5, 4)
assert g * g * (1 - v * v) == 1


def to_s_prime(t, x):
    return g * (t - v * x), g * (x - v * t)


def to_s(tp, xp):
    return g * (tp + v * xp), g * (xp + v * tp)


def show(e):
    return "(" + ", ".join(str(c) for c in e) + ")"


O = (F(0), F(0))
B = to_s(F(4), F(0))           # clock C' (at rest at x' = 0) reads 4
Bt = (F(4), F(0))              # clock C (at rest at x = 0) reads 4
print("Two clocks, each slow:")
print(f"  C' reads 4 at S'-event (4, 0) = S-event {show(B)}: in S, time 5 has passed, C' shows 4")
print(f"  C  reads 4 at S-event  (4, 0) = S'-event {show(to_s_prime(*Bt))}: in S', time 5 has passed, C shows 4")
print(f"  B and B~ are different events: {B != Bt}")

tau = lambda e1, e2: (e2[0] - e1[0]) ** 2 - (e2[1] - e1[1]) ** 2   # squared proper time
print("\nProper time is what every frame agrees on:")
for name, e in (("O to B", B), ("O to B~", Bt)):
    print(f"  {name}: in S {tau(O, e)}, in S' {tau(to_s_prime(*O), to_s_prime(*e))}  (each = 4^2)")

print("\nSimultaneity is frame-relative: two events at S-time 0")
E1, E2 = (F(0), F(0)), (F(0), F(5))
t1, t2 = to_s_prime(*E1)[0], to_s_prime(*E2)[0]
print(f"  E1 = (0, 0), E2 = (0, 5): S' times {t1} and {t2}; simultaneous in S', {t1 == t2}")

L = F(4)                        # a rod at rest in S' from x' = 0 to x' = 4
rear = to_s(F(0), F(0))
front = to_s(-v * L, L)         # the front end's event that has S-time 0
print("\nLength contraction, stated properly: rest length 4 in S'")
print(f"  rear end at S-event {show(rear)}, front end at S-event {show(front)}: both at S-time 0")
print(f"  length in S = {front[1] - rear[1]} = 4 / gamma = {L / g}; measured on events simultaneous in S")
