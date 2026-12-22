/-!
# GÖDEL-01-PILOT-01: project-authored natural-deduction illustration

Status: research pilot only. Not a chapter. Not Gödel.

- No Mathlib import: pure kernel `Prop` logic, so the check runs with the
  pinned Lean 4.35.0 binary directly and the axiom audit is minimal.
- This file is project-authored and illustrative. It does not formalize any
  Gödel manuscript claim and does not attribute any proof to Gödel.
- The two implication principles below are standard positive-logic
  tautologies (Frege's Begriffsschrift axioms 1-2, also recalled as public
  background in von Plato's AITP 2026 "Deciphering Gödel" slides). They are
  used here only as small, checkable examples of valid vs repaired vs
  vacuous proofs.
- `historical_correspondence = not_established`
- `statement_correspondence = not_evaluated` (no independent reviewer yet)
- `cross_kernel_equivalence = not_established`
- The 2018 von Plato article is paywalled; no exercise is reconstructed from
  its abstract. Per author authorisation, this pilot uses an explicitly
  modern example instead.
- Mirrors `PythagoreanRepair.lean` pattern: valid repair vs kernel-accepted
  but ineligible vacuous implication.
- No `sorry`, no `admit`, no added axioms.
-/

namespace Godel01Pilot

/-- Standard K combinator / Frege axiom 1: A → (B → A). Project-authored. -/
theorem k_combinator (A B : Prop) (ha : A) (_hb : B) : A :=
  ha

/-- Standard W / contraction principle (Frege axiom 2 variant):
    (A → (A → B)) → (A → B). Project-authored repaired candidate. -/
theorem w_contraction (A B : Prop) (h : A → A → B) (ha : A) : B :=
  h ha ha

/-- Explicit repaired form with the restored second use of the premise.
    The "incomplete sketch" (not compiled) would use `h` only once and fail
    to close the goal; the repair restores the second `ha`. -/
theorem w_repaired_explicit (A B : Prop) (h : A → A → B) (ha : A) : B := by
  have h1 : A → B := h ha
  exact h1 ha

/-- Vacuous implication from `False`. Kernel-accepted but INELIGIBLE as a
    repair: validity does not make it a faithful reconstruction. -/
theorem vacuous_from_false (P : Prop) (h : False) : P :=
  False.elim h

/-- Vacuous implication from jointly inconsistent premises (A and ¬A).
    Mirrors `PythagoreanRepair.pythagoreanVacuousImplication`: accepted by
    the kernel, marked ineligible in the pilot report. -/
theorem vacuous_from_inconsistent_pair (A B : Prop) (ha : A) (hna : A → False) :
    B :=
  False.elim (hna ha)

#check @Godel01Pilot.k_combinator
#print axioms Godel01Pilot.k_combinator
#check @Godel01Pilot.w_contraction
#print axioms Godel01Pilot.w_contraction
#check @Godel01Pilot.w_repaired_explicit
#print axioms Godel01Pilot.w_repaired_explicit
#check @Godel01Pilot.vacuous_from_false
#print axioms Godel01Pilot.vacuous_from_false
#check @Godel01Pilot.vacuous_from_inconsistent_pair
#print axioms Godel01Pilot.vacuous_from_inconsistent_pair

end Godel01Pilot
