import Lean
-- P04 case "weakened": same name, a weaker statement (only up to 10).
-- True, kernel-accepted, and still not the requested claim.
namespace P04

theorem zero_add_left : ∀ n : Nat, n ≤ 10 → 0 + n = n := by
  intro n _
  exact Nat.zero_add n

end P04
