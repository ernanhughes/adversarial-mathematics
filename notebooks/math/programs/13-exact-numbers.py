"""Exact numbers and misleading aggregates (standard library only)."""
from decimal import Decimal, getcontext
from fractions import Fraction as F

print("Floating point:")
print(f"  0.1 + 0.2 == 0.3 -> {0.1 + 0.2 == 0.3}  (stored as {0.1 + 0.2!r})")
print(f"  as fractions     -> {F(1, 10) + F(2, 10) == F(3, 10)}")
f6 = 2 ** 64 + 1
print(f"  F6 = 2^64 + 1 = {f6}")
print(f"  float(F6) % 2 = {float(f6) % 2}   (the float is exactly 2^64: 'even')")
print(f"  F6 % 2        = {f6 % 2}     (exact: odd)")
print(f"  F6 == 274177 * 67280421310721: {f6 == 274177 * 67280421310721}")
print(f"  (10**16 + 1) - 10**16 as floats: {(1e16 + 1) - 1e16}, as integers: {(10**16 + 1) - 10**16}")


def pi_decimal(digits):
    """pi by Machin's formula, to the current Decimal precision."""
    getcontext().prec = digits + 10

    def arctan_inv(n):
        x, n2, total, k, sign = Decimal(1) / n, n * n, Decimal(0), 1, 1
        term = x
        while term:
            total += sign * term / k
            x /= n2
            term, k, sign = x, k + 2, -sign
        return total

    return 16 * arctan_inv(5) - 4 * arctan_inv(239)


print("\nHigh precision is still not exact: exp(pi * sqrt(163))")
for digits in (15, 30, 40):
    getcontext().prec = digits + 10
    value = (pi_decimal(digits) * Decimal(163).sqrt()).exp()
    getcontext().prec = digits
    print(f"  {digits} digits: {+value}")
print("  At 15 or 30 digits it looks like an integer; at 40 it is ...743.99999999999925: not an integer.")

print("\nA combined rate is the mediant, a weighted average of the group rates (open surgery, kidney stones):")
small, large = F(81, 87), F(192, 263)
combined = F(81 + 192, 87 + 263)
print(f"  small 81/87 = {float(small):.3f}, large 192/263 = {float(large):.3f}, combined 273/350 = {float(combined):.3f}")
print(f"  combined == 87/350 * small + 263/350 * large: {combined == F(87, 350) * small + F(263, 350) * large}")
print(f"  lies between the group rates: {min(small, large) < combined < max(small, large)}")
