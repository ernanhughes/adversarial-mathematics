-- What a formal proposition says: the symbols mean what the library says (core Lean 4).

-- Natural-number subtraction is truncated: there is no -1 in Nat.
#eval (2 - 3 : Nat)            -- 0
#eval (2 - 3 : Int)            -- -1

-- Division by zero is defined, and is 0. A total function, not a fact about numbers.
#eval (7 / 0 : Nat)            -- 0

-- So an identity over the integers can fail over the naturals.
example : ∀ m n : Int, (m - n) + n = m := by intro m n; omega        -- true
example : ¬ ∀ m n : Nat, (m - n) + n = m := by                         -- false on Nat
  intro h
  have := h 2 3
  omega

-- A vacuous hypothesis: the kernel accepts this, correctly. It says nothing.
theorem anything_from_false (h : 0 = 1) : 2 + 2 = 5 := by omega

-- The name says nothing either. This "fermat_is_false" proves something else entirely.
theorem fermat_is_false : 1 + 1 = 2 := rfl
#check @fermat_is_false        -- the statement is what counts, not the name
