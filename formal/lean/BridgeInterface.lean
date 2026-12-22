import Mathlib

/-!
# Gamma-bridge interface theorem

This version isolates the square-root assumption used by the MATH01 gamma
bridge. It quantifies over an arbitrary linearly ordered field and an arbitrary
square-root operation satisfying the square law on nonnegative arguments. The
positive-root convention is deliberately not assumed.
-/

namespace AdversarialMath

theorem gammaRelationOfDefinitionAbstract
    {F : Type*} [Field F] [LinearOrder F] [IsStrictOrderedRing F]
    (sqrt : F → F)
    (hsqrt : ∀ x, 0 ≤ x → sqrt x ^ 2 = x)
    (v gamma : F)
    (hv : |v| < 1)
    (hgamma : gamma = 1 / sqrt (1 - v ^ 2)) :
    gamma ^ 2 * (1 - v ^ 2) = 1 := by
  have hv' : -1 < v ∧ v < 1 := abs_lt.mp hv
  have hpos : 0 < 1 - v ^ 2 := by
    have hleft : 0 < 1 + v := by linarith [hv'.1]
    have hright : 0 < 1 - v := by linarith [hv'.2]
    nlinarith [mul_pos hleft hright]
  rw [hgamma]
  have hsqrt_sq : sqrt (1 - v ^ 2) ^ 2 = 1 - v ^ 2 :=
    hsqrt _ (le_of_lt hpos)
  rw [div_pow, one_pow, hsqrt_sq]
  exact div_mul_cancel₀ 1 (ne_of_gt hpos)

end AdversarialMath
