"""Limits that do not commute: x^n on [0, 1], and Abel's series (standard library only)."""
import math

print("x^n: the two orders of limit")
print(f"  limit over n first, then x -> 1:  x^1000 at x = 0.999 is {0.999 ** 1000:.2e}, and -> 0 as n grows")
print(f"  limit over x first, then n:       x^n at x = 1 is {1.0 ** 1000} for every n")

print("\nPointwise, not uniform: the n needed for x^n < 1/2 at x = 1 - 1/k")
for k in (10, 100, 1000, 10000):
    x = 1 - 1 / k
    n = math.ceil(math.log(0.5) / math.log(x))
    print(f"  k = {k:>5}: n = {n:>5}   (k ln 2 = {k * math.log(2):8.1f})")
print("  sup over [0,1) of |x^n - 0| is 1 for every n: no single n serves every x.")


def abel(x, terms):
    """Partial sum of sum_{n>=1} (-1)^(n+1) sin(n x) / n, which converges to x/2 on (-pi, pi)."""
    return math.fsum((-1) ** (n + 1) * math.sin(n * x) / n for n in range(1, terms + 1))


print("\nAbel's series: each term continuous, the sum x/2 on (-pi, pi), but 0 at x = pi")
for x in (3.0, 3.1, 3.14, math.pi):
    print(f"  x = {x:.5f}: partial sum (100000 terms) {abel(x, 100000): .5f}   x/2 = {x / 2:.5f}")
print("  The limit jumps from pi/2 to 0 at x = pi: a convergent sum of continuous functions, discontinuous.")
