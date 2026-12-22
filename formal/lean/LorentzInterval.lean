import Mathlib

/-!
# Algebraic Lorentz interval invariance in 1+1 dimensions

This theorem deliberately assumes `gamma² * (1 - v²) = 1`. It does not prove
that assumption from `gamma = 1 / sqrt (1 - v²)` and `|v| < 1`; that bridge is
a separately tracked MATH01 obligation.
-/

namespace AdversarialMath

theorem lorentzIntervalInvariantAlgebraic
    (t x v gamma : ℝ)
    (hgamma : gamma ^ 2 * (1 - v ^ 2) = 1) :
    (gamma * (t - v * x)) ^ 2 - (gamma * (x - v * t)) ^ 2 = t ^ 2 - x ^ 2 := by
  calc
    (gamma * (t - v * x)) ^ 2 - (gamma * (x - v * t)) ^ 2 =
        (gamma ^ 2 * (1 - v ^ 2)) * (t ^ 2 - x ^ 2) := by ring
    _ = 1 * (t ^ 2 - x ^ 2) := by rw [hgamma]
    _ = t ^ 2 - x ^ 2 := by ring

end AdversarialMath
