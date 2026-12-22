"""Gabriel's horn: y = 1/x for x >= 1, rotated about the x-axis (standard library only).

Volume up to b:   V(b) = integral_1^b pi / x^2 dx = pi (1 - 1/b)   -> pi
Area up to b:     A(b) = integral_1^b 2 pi (1/x) sqrt(1 + 1/x^4) dx >= 2 pi ln b -> infinity
"""
import math


def integrate(f, a, b, steps=20000):
    """Simpson's rule in the variable u = ln x, which suits a horn this long."""
    lo, hi = math.log(a), math.log(b)
    h = (hi - lo) / steps
    s = f(a) * a + f(b) * b
    for k in range(1, steps):
        x = math.exp(lo + k * h)
        s += (4 if k % 2 else 2) * f(x) * x
    return s * h / 3


volume = lambda x: math.pi / x ** 2
area = lambda x: 2 * math.pi / x * math.sqrt(1 + x ** -4)

print("       b      V(b)          pi(1 - 1/b)    A(b)          2 pi ln b")
for k in range(1, 7):
    b = 10.0 ** k
    print(f"{b:10.0e}  {integrate(volume, 1, b):.10f}  {math.pi * (1 - 1 / b):.10f}  "
          f"{integrate(area, 1, b):12.6f}  {2 * math.pi * math.log(b):12.6f}")
print()
print(f"pi = {math.pi:.10f}: the volume approaches it; the area passes every bound.")
print()
# Failure control: a wrong volume (say 2 pi) is contradicted by the computed values.
print(f"control: V(1e6) = {integrate(volume, 1, 1e6):.6f}, not 2 pi = {2 * math.pi:.6f}")
