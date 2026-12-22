/-
  Negative control: this file contains no proof placeholders or added
  assumptions. The Lean kernel must reject the false theorem.
-/

theorem kernelRejected : (1 : Nat) = 2 := by
  rfl
