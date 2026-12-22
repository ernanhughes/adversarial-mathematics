-- Auditing someone else's proof: the questions to ask of a file that compiles (core Lean 4).
-- Imagine this arrived attached to a paper.

axiom helpful_fact : ∀ n : Nat, n * n ≥ n + 1                  -- 4. an axiom of its own (false at n = 1)

theorem lemma_ok (n : Nat) : n ≤ n * n + n := by omega
theorem lemma_gap (n : Nat) : n * n ≥ n := sorry                  -- a gap
theorem main_result (n : Nat) (h : 1 < n) : n < n * n := by
  have := helpful_fact n
  omega

-- 3. What does it state? Read the statements, not the names.
#check @main_result
-- 4. What does each declaration rest on?
#print axioms lemma_ok
#print axioms lemma_gap
#print axioms main_result
-- 5. Is it bound to the claimed statement, "every n > 1 is less than its square"?
example : ∀ n : Nat, 1 < n → n < n * n := main_result
-- The axiom is false: the audit can refute it independently.
example : ¬ (∀ n : Nat, n * n ≥ n + 1) := fun h => absurd (h 1) (by decide)
