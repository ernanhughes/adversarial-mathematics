import Mathlib

-- Illustrative library-semantics checks; no accepted contract is changed.
example : Real.sqrt (-3 : ℝ) = 0 := by
  simp [Real.sqrt_eq_zero_of_nonpos]

example : (1 : ℝ) / 0 = 0 := by simp

example : (1 / Real.sqrt (1 - (2 : ℝ)^2))^2 * (1 - (2 : ℝ)^2) = 0 := by
  norm_num [Real.sqrt_eq_zero_of_nonpos]
