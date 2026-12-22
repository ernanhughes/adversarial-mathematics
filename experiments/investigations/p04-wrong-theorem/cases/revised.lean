import Lean
-- P04 case "revised": the requested statement with a renamed bound variable
-- and a different proof. A correct gate must still accept it.
namespace P04

theorem zero_add_left : ∀ m : Nat, 0 + m = m := fun m => Nat.zero_add m

end P04
