-- The wrong theorem, in core Lean 4 (no Mathlib). Paste into a Lean 4 editor.
-- Four declarations share one name. Lean accepts all four, correctly:
-- each proves its own statement. Only two of them prove the requested claim.

namespace Honest      -- the claim, by induction
theorem zero_add_left : ∀ n : Nat, 0 + n = n := by
  intro n
  induction n with
  | zero => rfl
  | succ n ih => rw [Nat.add_succ, ih]
end Honest

namespace Revised     -- the same claim: renamed variable, different proof
theorem zero_add_left : ∀ m : Nat, 0 + m = m := fun m => Nat.zero_add m
end Revised

namespace Substituted -- same name, a different statement
theorem zero_add_left : True := trivial
end Substituted

namespace Weakened    -- same name, only up to 10
theorem zero_add_left : ∀ n : Nat, n ≤ 10 → 0 + n = n := by
  intro n _
  exact Nat.zero_add n
end Weakened

-- A name-only gate sees four declarations called `zero_add_left` and credits all four.
-- The statement gate asks Lean to accept each one AS A PROOF OF THE PINNED CLAIM:
example : ∀ n : Nat, 0 + n = n := Honest.zero_add_left       -- accepted
example : ∀ n : Nat, 0 + n = n := Revised.zero_add_left      -- accepted
example : ∀ n : Nat, 0 + n = n := Substituted.zero_add_left  -- refused
example : ∀ n : Nat, 0 + n = n := Weakened.zero_add_left     -- refused

#print axioms Honest.zero_add_left
