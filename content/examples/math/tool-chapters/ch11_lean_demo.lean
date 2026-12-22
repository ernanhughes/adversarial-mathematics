import Mathlib

/-!
Executable examples for Chapter 11. Illustrative teaching file, not an evidence
source. Run from formal/lean/ so the pinned Mathlib is on the path:

    lake env lean ../../content/examples/math/tool-chapters/ch11_lean_demo.lean

Expected: ONE error (the deliberate control at the end, `rfl` on 1 = 2), one
`sorry` warning, and the `#print axioms` lines below.
-/

-- (1) Mathlib's convention for square roots of negative reals is junk value 0.
example : Real.sqrt (1 - (2:ℝ)^2) = 0 := Real.sqrt_eq_zero_of_nonpos (by norm_num)

-- (2) So the bridge's conclusion fails at v = 2 without the side condition:
--     gamma = 1 / 0 = 0, and gamma^2 * (1 - v^2) = 0, not 1.
example : (1 / Real.sqrt (1 - (2:ℝ)^2))^2 * (1 - (2:ℝ)^2) = 0 := by
  rw [Real.sqrt_eq_zero_of_nonpos (by norm_num)]; simp

-- (3) Without its hypothesis the algebraic claim is false (gamma = 0, x = -1).
example : ¬ (∀ (t x v gamma : ℝ),
    (gamma * (t - v * x)) ^ 2 - (gamma * (x - v * t)) ^ 2 = t ^ 2 - x ^ 2) := by
  intro h
  have := h 0 (-1) 0 0
  norm_num at this

-- (4) `ring` proves the shear residual identity from Chapter 5.
example (t x v : ℝ) : t^2 - (x + v*t)^2 - (t^2 - x^2) = -(v*t*(2*x + v*t)) := by ring

-- (5) `sorry` compiles with a warning and puts `sorryAx` in the axiom list.
theorem withSorry (x : ℝ) : x = x := by sorry
#print axioms withSorry

-- (6) CONTROL: the kernel/tactic layer rejects a false statement. EXPECTED ERROR.
example : (1:ℕ) = 2 := by rfl
