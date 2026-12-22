"""The finite cosine-sum identity behind Abel's counterexample (standard library only).

    cos t + cos 2t + ... + cos Nt  =  sin((N + 1/2) t) / (2 sin(t/2))  -  1/2,
    for every N >= 0 and every real t with sin(t/2) != 0.

The proof is the Lean theorem; this is an independent numerical check.
"""
import math


def worst_difference(constant):
    ts = [k / 7 for k in range(1, 44)] + [-k / 7 for k in range(1, 44)]
    worst, points = 0.0, 0
    for t in ts:
        if abs(math.sin(t / 2)) < 1e-12:
            continue
        for big_n in range(61):
            lhs = math.fsum(math.cos(n * t) for n in range(1, big_n + 1))
            rhs = math.sin((big_n + 0.5) * t) / (2 * math.sin(t / 2)) - constant
            worst = max(worst, abs(lhs - rhs))
            points += 1
    return worst, points


worst, points = worst_difference(0.5)
print(f"points checked (N = 0..60, t on a grid in (-6.2, 6.2)): {points}")
print(f"largest |left - right| with the constant 1/2: {worst:.1e}")
print(f"N = 0 is the empty sum: left = 0, right = {math.sin(0.5 * 1.0) / (2 * math.sin(0.5)) - 0.5:.1e} at t = 1")
print()
# Failure control: the wrong constant must show up immediately.
worst, _ = worst_difference(1 / 3)
print(f"control: with the constant 1/3 the largest difference is {worst:.4f}")
