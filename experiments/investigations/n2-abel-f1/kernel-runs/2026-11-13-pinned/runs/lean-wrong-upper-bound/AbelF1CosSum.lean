import Mathlib

/-!
# N2-ABEL-F1: the finite cosine sum (Step 1 of the classical proof)

Claim contract: `experiments/investigations/n2-abel-f1/investigation.json`.

For every natural number `N` and real `t` with `sin (t / 2) ≠ 0`,
`∑_{n=1}^{N} cos (n t) = sin ((N + 1/2) t) / (2 sin (t/2)) - 1/2`.

This is a finite identity only. It is the first of five stages towards Abel's
series (`docs/research/book-proofs/N2-CAUCHY-01.md`, §6); nothing here concerns
limits or convergence.
-/

namespace AbelF1

/-- The identity multiplied out: no division, no hypothesis on `t`. -/
theorem two_sin_mul_cos_sum (N : ℕ) (t : ℝ) :
    2 * Real.sin (t / 2) * ∑ n ∈ Finset.Icc 1 N, Real.cos ((n : ℝ) * t)
      = Real.sin (((N : ℝ) + 1 / 2) * t) - Real.sin (t / 2) := by
  induction N with
  | zero =>
    have hI : Finset.Icc 1 0 = (∅ : Finset ℕ) := by
      first
        | decide
        | rfl
        | exact Finset.Icc_eq_empty (by norm_num)
    have h0 : (((0 : ℕ) : ℝ) + 1 / 2) * t = t / 2 := by push_cast; ring
    rw [hI, Finset.sum_empty, mul_zero, h0, sub_self]
  | succ N ih =>
    rw [Finset.sum_Icc_succ_top (by omega), mul_add, ih]
    push_cast
    have e1 : ((N : ℝ) + 1 + 1 / 2) * t = ((N : ℝ) + 1) * t + t / 2 := by ring
    have e2 : ((N : ℝ) + 1 / 2) * t = ((N : ℝ) + 1) * t - t / 2 := by ring
    rw [e1, e2, Real.sin_add, Real.sin_sub]
    ring

/-- Step 1: the closed form of the finite cosine sum. -/
theorem cos_sum_closed (N : ℕ) (t : ℝ) (ht : Real.sin (t / 2) ≠ 0) :
    ∑ n ∈ Finset.Icc 1 N, Real.cos ((n : ℝ) * t) =
      Real.sin (((N : ℝ) + 3 / 2) * t) / (2 * Real.sin (t / 2)) - 1 / 2 := by
  have h := two_sin_mul_cos_sum N t
  have h2 : (2 : ℝ) * Real.sin (t / 2) ≠ 0 := mul_ne_zero two_ne_zero ht
  rw [eq_sub_iff_add_eq, eq_div_iff h2]
  linear_combination h

end AbelF1
