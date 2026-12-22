"""The Lorentz transformation and the invariant interval, exactly (standard library only)."""
from fractions import Fraction as F


def gamma(v):
    """gamma for speeds where 1 - v^2 is a rational square, so everything stays exact."""
    num, den = (1 - v * v).numerator, (1 - v * v).denominator
    r_num, r_den = round(num ** 0.5), round(den ** 0.5)
    assert r_num * r_num == num and r_den * r_den == den, "choose v with rational gamma"
    return 1 / F(r_num, r_den)


def boost(v):
    g = gamma(v)
    return lambda t, x: (g * (t - v * x), g * (x - v * t))


def interval(e):
    return e[0] ** 2 - e[1] ** 2


events = [(F(5), F(3)), (F(1), F(2)), (F(2), F(2)), (F(-3), F(7, 2))]
print("The interval t^2 - x^2 before and after boosts at v = 3/5, 5/13, -8/17:")
for e in events:
    after = [interval(boost(v)(*e)) for v in (F(3, 5), F(5, 13), F(-8, 17))]
    kind = "timelike" if interval(e) > 0 else "spacelike" if interval(e) < 0 else "lightlike"
    print(f"  ({e[0]}, {e[1]}): {interval(e)} -> {', '.join(map(str, after))}   {kind}")

print("\nLight-cone coordinates u = t - x, w = t + x are scaled by k and 1/k:")
v = F(3, 5)
for e in events[:2]:
    t2, x2 = boost(v)(*e)
    print(f"  ({e[0]}, {e[1]}): u {e[0] - e[1]} -> {t2 - x2}, w {e[0] + e[1]} -> {t2 + x2}, "
          f"ratios {(t2 - x2) / (e[0] - e[1])} and {(t2 + x2) / (e[0] + e[1])}")

print("\nThe order of events can change only for spacelike separation:")
for e in [(F(1), F(2)), (F(5), F(3))]:
    flipped = [v for v in (F(3, 5), F(5, 13), F(12, 13), F(-3, 5)) if boost(v)(*e)[0] < 0]
    print(f"  O then ({e[0]}, {e[1]}), {'spacelike' if interval(e) < 0 else 'timelike'}: "
          f"order reversed for v in {[str(x) for x in flipped] or 'none of the tested speeds'}")

print("\nComposing boosts: 3/5 then 5/13 is one boost at (u + w)/(1 + u w)")
u, w = F(3, 5), F(5, 13)
both = lambda t, x: boost(w)(*boost(u)(t, x))
single = boost((u + w) / (1 + u * w))
print(f"  composite speed {(u + w) / (1 + u * w)}; same on every test event: "
      f"{all(both(*e) == single(*e) for e in events)}")

print("\nA control: the Galilean shear does not preserve the interval")
shear = lambda t, x: (t, x - F(3, 5) * t)
print(f"  (5, 3): {interval((F(5), F(3)))} -> {interval(shear(F(5), F(3)))}")
