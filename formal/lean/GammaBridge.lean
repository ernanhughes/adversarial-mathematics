import Mathlib

/-!
# Gamma-definition bridge in 1+1 dimensions

This theorem connects the physical definition
`gamma = 1 / sqrt (1 - v^2)` to the algebraic hypothesis
`gamma^2 * (1 - v^2) = 1`.  It is deliberately separate from
`lorentzIntervalInvariantAlgebraic`, which assumes the algebraic relation.
-/

namespace AdversarialMath

theorem gammaRelationOfDefinition
    (v gamma : ℝ)
    (hv : |v| < 1)
    (hgamma : gamma = 1 / Real.sqrt (1 - v ^ 2)) :
    gamma ^ 2 * (1 - v ^ 2) = 1 := by
  have hv' : -1 < v ∧ v < 1 := abs_lt.mp hv
  have hpos : 0 < 1 - v ^ 2 := by
    have hleft : 0 < 1 + v := by linarith [hv'.1]
    have hright : 0 < 1 - v := by linarith [hv'.2]
    nlinarith [mul_pos hleft hright]
  rw [hgamma]
  have hsqrt : Real.sqrt (1 - v ^ 2) ^ 2 = 1 - v ^ 2 :=
    Real.sq_sqrt (le_of_lt hpos)
  rw [div_pow, one_pow, hsqrt]
  exact div_mul_cancel₀ 1 (ne_of_gt hpos)

end AdversarialMath
