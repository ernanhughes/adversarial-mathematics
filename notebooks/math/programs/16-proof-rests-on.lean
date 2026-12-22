-- What a proof rests on: trust flows along the dependency graph (core Lean 4).

theorem stepA (n : Nat) : n + 0 = n := sorry                    -- unproved
theorem stepB (n : Nat) : (n + 0) + 0 = n := (stepA (n + 0)).trans (stepA n)
theorem stepC (n : Nat) : 0 * n = 0 := Nat.zero_mul n

#print axioms stepA   -- sorryAx
#print axioms stepB   -- sorryAx: careful proof, unproved foundation
#print axioms stepC   -- nothing: independent of stepA

-- Classical reasoning is an axiom too, and it shows up.
theorem em_used (p : Prop) : p ∨ ¬ p := Classical.em p
#print axioms em_used

-- The kernel must be seen to say no: a false statement is rejected.
theorem wrong : 2 ^ 5 + 1 = 34 := by decide
