import Mathlib

/-!
# P07 Simpson's paradox: exact rational comparisons

Claim contract: `experiments/investigations/p07-simpson/investigation.json`.

Every rate is written as a fraction of its cell counts, in `ℚ`; nothing is
sampled or rounded. Two published tables:

* Simpson (1951), Table 4 (p. 241): within each sex the treated survive at a
  higher rate, and in the combined table the rates are **equal**. The
  association vanishes; it does not reverse.
* Charig et al. (1986), kidney stones: open surgery (A) succeeds more often for
  small stones and for large stones, yet less often overall. This is a reversal.
-/

namespace SimpsonParadox

/-- Simpson (1951): men, untreated 4 alive of 7, treated 8 alive of 13. -/
theorem simpson_men : (4 : ℚ) / 7 < 8 / 13 := by norm_num

/-- Simpson (1951): women, untreated 2 alive of 5, treated 12 alive of 27. -/
theorem simpson_women : (2 : ℚ) / 5 < 12 / 27 := by norm_num

/-- Simpson (1951): combined, untreated 6 of 12, treated 20 of 40: equal rates. -/
theorem simpson_combined_equal : ((4 : ℚ) + 2) / (7 + 5) = (8 + 12) / (13 + 27) := by
  norm_num

/-- Simpson's own table shows a vanishing association, not a reversal. -/
theorem simpson_not_reversal : ¬ (((8 : ℚ) + 12) / (13 + 27) < (4 + 2) / (7 + 5)) := by
  norm_num

/-- Kidney stones, small: B 234/270 < A 81/87. -/
theorem stones_small : (234 : ℚ) / 270 < 81 / 87 := by norm_num

/-- Kidney stones, large: B 55/80 < A 192/263. -/
theorem stones_large : (55 : ℚ) / 80 < 192 / 263 := by norm_num

/-- Kidney stones, all: A 273/350 < B 289/350, the reversal. -/
theorem stones_combined : ((81 : ℚ) + 192) / (87 + 263) > (234 + 55) / (270 + 80) := by
  norm_num

end SimpsonParadox
