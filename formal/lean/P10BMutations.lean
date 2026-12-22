import Mathlib

/-!
# P10-B seeded negative-control declarations (Lean)

The structural controls are kernel-accepted axioms whose full proposition is
an altered concrete real-number interpretation. Using an axiom exposes the
altered type to the kernel audit while keeping the declaration accepted. The
axiom-backed and `sorry` fixtures separately exercise the assumption layer.

None of these declarations is part of the frozen P10-B contract. Each one
must be detected at its documented layer.
-/

namespace P10BMutations

/-- Wrong carrier: associativity stated over the naturals, not the reals. -/
axiom wrongCarrierAddAssoc (x y z : ℕ) : (x + y) + z = x + (y + z)

/-- Altered operation: the commutativity conclusion is changed. -/
axiom alteredAddComm (x y : ℝ) : x + y = y + y

/-- Extra premise: the identity law gains an unneeded hypothesis. -/
axiom extraPremiseAddZero (x : ℝ) : x = 0 → x + 0 = x

/-- Removed premise: division cancellation without the nonzero hypothesis. -/
axiom removedPremiseDivCancel (a c : ℝ) : (a / c) * c = a

/-- Relation mismatch: commutativity stated with disequality. -/
axiom wrongRelationAddComm (x y : ℝ) : x + y ≠ y + x

/-- Unsupported square root: the square law without the nonnegativity domain. -/
axiom unsupportedSqrtSq (x : ℝ) : Real.sqrt x * Real.sqrt x = x

/-- Vacuous bridge: the gamma conclusion follows from a trivially true premise. -/
axiom vacuousGammaBridge (v gamma : ℝ) :
    1 = 1 → gamma ^ 2 * (1 - v ^ 2) = 1

/-- An unapproved custom axiom with the intended associativity statement. -/
axiom p10bCheat (x y z : ℝ) : (x + y) + z = x + (y + z)

theorem axiomBackedAddAssoc (x y z : ℝ) : (x + y) + z = x + (y + z) :=
  p10bCheat x y z

/-- A hidden `sorry` fixture with the intended associativity statement. -/
theorem sorryBackedAddAssoc (x y z : ℝ) : (x + y) + z = x + (y + z) := by
  sorry

end P10BMutations
