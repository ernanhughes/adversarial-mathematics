"""What a theorem assumes: delete a hypothesis, then repair honestly (standard library only)."""
import math


def vec(p, q):
    return (q[0] - p[0], q[1] - p[1])


def dot(u, w):
    return u[0] * w[0] + u[1] * w[1]


def d2(p, q):
    return dot(vec(p, q), vec(p, q))


def residual(A, B, C):            # d2(B,C) - d2(A,B) - d2(A,C)
    return d2(B, C) - d2(A, B) - d2(A, C)


triangles = [((0, 0), (1, 0), (1, 1)), ((0, 0), (1, 0), (2, 1)), ((0, 0), (1, 0), (0, 1)),
             ((2, -1), (5, 3), (-1, 7)), ((0, 0), (3, 0), (0, 4))]

print("Deleting the right angle: residual = -2 (AB . AC) for every triangle")
for A, B, C in triangles:
    r, ab_ac = residual(A, B, C), dot(vec(A, B), vec(A, C))
    print(f"  A={A} B={B} C={C}: residual {r:>4}, -2 AB.AC = {-2 * ab_ac:>4}")
    assert r == -2 * ab_ac

print("\nFour repairs of 'd2(B,C) = d2(A,B) + d2(A,C) for all A, B, C':")
holds = lambda hyp, concl: all(concl(*t) for t in triangles if hyp(*t))
satisfiable = lambda hyp: any(hyp(*t) for t in triangles)
repairs = {
    "1. narrow: assume AB.AC = 0": (lambda A, B, C: dot(vec(A, B), vec(A, C)) == 0,
                                    lambda A, B, C: residual(A, B, C) == 0),
    "2. correct: add -2 AB.AC":     (lambda A, B, C: True,
                                    lambda A, B, C: d2(B, C) == d2(A, B) + d2(A, C) - 2 * dot(vec(A, B), vec(A, C))),
    "3. vacuous: assume 0 = 1":     (lambda A, B, C: 0 == 1, lambda A, B, C: residual(A, B, C) == 0),
    "4. patch: assume AB.AC != 1":  (lambda A, B, C: dot(vec(A, B), vec(A, C)) != 1,
                                    lambda A, B, C: residual(A, B, C) == 0),
}
for name, (hyp, concl) in repairs.items():
    print(f"  {name:30} holds on the test set: {holds(hyp, concl)!s:5}  hypothesis satisfiable: {satisfiable(hyp)}")

print("\nDeleting |v| < 1 from gamma = 1/sqrt(1 - v^2), with a proof library's total conventions:")
lean_sqrt = lambda x: math.sqrt(x) if x >= 0 else 0.0     # Mathlib: sqrt of a negative is 0
lean_div = lambda a, b: a / b if b != 0 else 0.0           # Mathlib: division by 0 is 0
for v in (0.6, 2.0):
    g = lean_div(1.0, lean_sqrt(1 - v * v))
    print(f"  v = {v}: gamma = {g}, gamma^2 (1 - v^2) = {g * g * (1 - v * v) + 0.0}  (should be 1)")
