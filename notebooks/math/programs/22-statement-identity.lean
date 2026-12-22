-- Statement identity: what the binding check accepts, and what it does not (core Lean 4).

theorem proved : ∀ n : Nat, 0 + n = n := fun n => Nat.zero_add n

-- 1-3. Bound variables renamed, or notation unfolded: definitionally the same. Accepted.
example : ∀ m : Nat, 0 + m = m := proved
example : ∀ k : Nat, Nat.add 0 k = k := proved

-- 4. Logically equivalent, but only with a proof: the binding check refuses it.
theorem exists_nonzero : ∃ n : Nat, n ≠ 0 := ⟨1, by decide⟩
example : ¬ ∀ n : Nat, n = 0 := exists_nonzero

-- The equivalence is a theorem in its own right, not something the binding sees.
example : ¬ ∀ n : Nat, n = 0 := fun h => absurd (h 1) (by decide)

-- 5. A weaker statement is a different statement. Refused.
theorem small_only : ∀ n : Nat, n ≤ 10 → 0 + n = n := fun n _ => Nat.zero_add n
example : ∀ n : Nat, 0 + n = n := small_only
