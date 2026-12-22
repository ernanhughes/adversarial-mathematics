"""Simpson's paradox in two published tables, compared exactly as fractions.

Simpson (1951), Table 4: alive / total, untreated vs treated.
Charig et al. (1986), Tables I and II: success / total, percutaneous (B) vs all open
procedures (A); 'small' is mean stone diameter under 2 cm, 'large' is 2 cm or more,
or multiple stones. Standard library only: no floating point, nothing rounded.
"""
from fractions import Fraction as F

TABLES = {
    "Simpson 1951": ("untreated", "treated",
                     {"men": {"untreated": (4, 7), "treated": (8, 13)},
                      "women": {"untreated": (2, 5), "treated": (12, 27)}}),
    "kidney stones": ("B", "A",
                      {"small": {"B": (234, 270), "A": (81, 87)},
                       "large": {"B": (55, 80), "A": (192, 263)}}),
}


def analyse(lo, hi, groups):
    for g, c in groups.items():
        print(f"  {g:6} {lo}: {F(*c[lo])!s:>7}  {hi}: {F(*c[hi])!s:>7}  {hi} better? {F(*c[hi]) > F(*c[lo])}")
    total = {arm: F(sum(c[arm][0] for c in groups.values()), sum(c[arm][1] for c in groups.values()))
             for arm in (lo, hi)}
    pattern = "equal" if total[hi] == total[lo] else ("reversed" if total[hi] < total[lo] else "same way")
    print(f"  {'all':6} {lo}: {total[lo]!s:>7}  {hi}: {total[hi]!s:>7}  combined: {pattern}")
    return pattern


for name, (lo, hi, groups) in TABLES.items():
    print(name)
    analyse(lo, hi, groups)
    print()

# Failure control: one changed cell (7 treated survivors instead of 8) breaks the pattern.
lo, hi, groups = TABLES["Simpson 1951"]
changed = {**groups, "men": {"untreated": (4, 7), "treated": (7, 13)}}
print("control: Simpson's table with 7/13 instead of 8/13")
analyse(lo, hi, changed)
