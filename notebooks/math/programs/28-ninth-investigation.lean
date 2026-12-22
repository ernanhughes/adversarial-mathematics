/-
  Tutorial investigation T1 (Part III, chapter 9): not one of the book's
  eight investigations. Core Lean only: no Mathlib is imported. `import Lean`
  is needed by the runner's identity footer, not by the proofs.

  Claim: for every natural number n, 6 divides n³ − n.
  Tempting generalization: for every k ≥ 1 and every n, k divides nᵏ − n.
  It holds for k = 1, 2, 3, 5, 7, … but fails at k = 4, n = 2.
-/
import Lean

namespace CubeTutorial

/-- T1-P01: 6 divides n³ − n for every natural number n. -/
theorem six_dvd_cube_sub (n : Nat) : 6 ∣ n ^ 3 - n := by
  apply Nat.dvd_of_mod_eq_zero
  apply Nat.sub_mod_eq_zero_of_mod_eq
  rw [Nat.pow_mod]
  have h : n % 6 < 6 := Nat.mod_lt _ (by decide)
  generalize n % 6 = r at h ⊢
  revert r
  decide

/-- T1-P02: the witness. 2⁴ − 2 = 14, and 4 does not divide 14. -/
theorem four_not_dvd : ¬ 4 ∣ 2 ^ 4 - 2 := by decide

/-- T1-P03: the generalization is false. -/
theorem generalization_false : ¬ ∀ k n : Nat, 1 ≤ k → k ∣ n ^ k - n :=
  fun h => four_not_dvd (h 4 2 (by decide))

/-- T1-P04: the prime case k = 3, one reason the generalization is tempting. -/
theorem three_dvd_cube_sub (n : Nat) : 3 ∣ n ^ 3 - n := by
  apply Nat.dvd_of_mod_eq_zero
  apply Nat.sub_mod_eq_zero_of_mod_eq
  rw [Nat.pow_mod]
  have h : n % 3 < 3 := Nat.mod_lt _ (by decide)
  generalize n % 3 = r at h ⊢
  revert r
  decide

end CubeTutorial

-- Reader's additions (not part of the pinned file formal/lean/CubeTutorial.lean):
#print axioms CubeTutorial.six_dvd_cube_sub
#print axioms CubeTutorial.generalization_false
#eval (List.range 12).map (fun n => (n ^ 3 - n) % 6)        -- all 0
#eval (List.range 6).map (fun k => (2 ^ k - 2) % max k 1)  -- k ∣ 2^k − 2 fails first at k = 4
