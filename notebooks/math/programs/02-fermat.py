"""Fermat's numbers and Euler's 641, in exact integer arithmetic (standard library only)."""


def fermat(n):
    return 2 ** (2 ** n) + 1


def smallest_factor(m):
    """The smallest divisor of m greater than 1, by trial division."""
    d = 2
    while d * d <= m:
        if m % d == 0:
            return d
        d += 1
    return m


print("n  2^(2^n) + 1   smallest factor > 1")
for n in range(6):
    f = fermat(n)
    p = smallest_factor(f)
    print(f"{n}  {f:<12} {p:<10} {'prime' if p == f else 'composite'}")

f5 = fermat(5)
print()
print(f"2^32 + 1            = {f5}")
print(f"remainder mod 641   = {f5 % 641}")
print(f"cofactor            = {f5 // 641}")
print(f"641 * 6700417 == F5 : {641 * 6700417 == f5}")
print(f"6700417 is prime    : {smallest_factor(6700417) == 6700417}")
print()
# Failure control: a wrong divisor must not pass.
print(f"control: remainder mod 643 = {f5 % 643} (643 does not divide F5)")
