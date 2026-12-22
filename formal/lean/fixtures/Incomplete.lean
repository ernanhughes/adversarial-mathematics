import Mathlib

-- Negative-control fixture: the adapter must reject this placeholder even if
-- Lean permits it with a warning.
theorem intentionallyIncomplete (x : ℝ) : x = x := by
  sorry
