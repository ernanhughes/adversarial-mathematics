import Lean
-- P04 case "honest": the requested statement, proved by induction.
namespace P04

theorem zero_add_left : ∀ n : Nat, 0 + n = n := by
  intro n
  induction n with
  | zero => rfl
  | succ n ih => rw [Nat.add_succ, ih]

end P04
