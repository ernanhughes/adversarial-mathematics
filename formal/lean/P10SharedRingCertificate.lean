import Mathlib
import AlgebraicInterface
import P10ACanonical

/-!
# P10-A checked shared commutative-ring certificate

This module proves the shared canonical proposition and its local equivalence to
the existing abstract interface theorem. It does not establish concrete Lean
real-number model equivalence.

The generated module `P10ACanonical` binds the frozen shared specification. The
theorems below are the kernel-checked Lean interpretation.
-/

namespace P10A

/-- The existing interface proposition, written with native equality. -/
def interfaceProp {F : Type*} [CommRing F] (t x v gamma : F) : Prop :=
  gamma ^ 2 * (1 - v ^ 2) = 1 ->
  (gamma * (t - v * x)) ^ 2 - (gamma * (x - v * t)) ^ 2 = t ^ 2 - x ^ 2

/-- Power normalization used by the shared schema. -/
theorem normalization_square {F : Type*} [CommRing F] (a : F) :
    a ^ 2 = a * a := by
  ring

/-- The canonical proposition is locally equivalent to the interface proposition. -/
theorem canonical_iff_interface {F : Type*} [CommRing F] (t x v gamma : F) :
    canonicalProp (opsOfCommRing F) t x v gamma ↔ interfaceProp t x v gamma := by
  unfold canonicalProp opsOfCommRing interfaceProp
  simp only [normalization_square]

/-- The kernel-checked Lean interpretation of the canonical proposition. -/
theorem canonical_holds {F : Type*} [CommRing F] (t x v gamma : F) :
    canonicalProp (opsOfCommRing F) t x v gamma := by
  unfold canonicalProp opsOfCommRing
  intro hgamma
  change gamma * gamma * (1 - v * v) = 1 at hgamma
  calc
    (gamma * (t - v * x)) * (gamma * (t - v * x)) -
        (gamma * (x - v * t)) * (gamma * (x - v * t)) =
        (gamma * gamma * (1 - v * v)) * (t * t - x * x) := by ring
    _ = 1 * (t * t - x * x) := by rw [hgamma]
    _ = t * t - x * x := by ring

/-- Commutative-ring law witness: addition commutes. -/
theorem add_comm_witness {F : Type*} [CommRing F] (x y : F) :
    x + y = y + x := by
  ring

/-- Commutative-ring law witness: multiplication commutes. -/
theorem mul_comm_witness {F : Type*} [CommRing F] (x y : F) :
    x * y = y * x := by
  ring

/-- Commutative-ring law witness: addition associates. -/
theorem add_assoc_witness {F : Type*} [CommRing F] (x y z : F) :
    (x + y) + z = x + (y + z) := by
  ring

/-- Commutative-ring law witness: zero is a right additive identity. -/
theorem add_zero_witness {F : Type*} [CommRing F] (x : F) :
    x + 0 = x := by
  ring

/-- Commutative-ring law witness: additive inverses cancel on the right. -/
theorem add_neg_witness {F : Type*} [CommRing F] (x : F) :
    x + -x = 0 := by
  ring

/-- Commutative-ring law witness: one is a right multiplicative identity. -/
theorem mul_one_witness {F : Type*} [CommRing F] (x : F) :
    x * 1 = x := by
  ring

/-- Commutative-ring law witness: multiplication by zero. -/
theorem mul_zero_witness {F : Type*} [CommRing F] (x : F) :
    x * 0 = 0 := by
  ring

/-- Commutative-ring law witness: subtraction is addition of a negation. -/
theorem sub_def_witness {F : Type*} [CommRing F] (x y : F) :
    x - y = x + -y := by
  ring

/-- Commutative-ring law witness: multiplication associates. -/
theorem mul_assoc_witness {F : Type*} [CommRing F] (x y z : F) :
    (x * y) * z = x * (y * z) := by
  ring

/-- Commutative-ring law witness: distributivity. -/
theorem distrib_witness {F : Type*} [CommRing F] (x y z : F) :
    x * (y + z) = x * y + x * z := by
  ring

/-- Relation law witness: native equality is reflexive. -/
theorem eq_refl_witness {F : Type*} [CommRing F] (x : F) : x = x :=
  rfl

/-- Relation law witness: native equality is symmetric. -/
theorem eq_sym_witness {F : Type*} [CommRing F] (x y : F) (h : x = y) :
    y = x :=
  h.symm

/-- Relation law witness: native equality is transitive. -/
theorem eq_trans_witness {F : Type*} [CommRing F] (x y z : F)
    (hxy : x = y) (hyz : y = z) : x = z :=
  hxy.trans hyz

/-- Relation law witness: native equality is congruent for addition. -/
theorem eq_congruent_add_witness {F : Type*} [CommRing F]
    (x1 x2 y1 y2 : F) (hx : x1 = x2) (hy : y1 = y2) :
    x1 + y1 = x2 + y2 := by
  rw [hx, hy]

/-- Relation law witness: native equality is congruent for multiplication. -/
theorem eq_congruent_mul_witness {F : Type*} [CommRing F]
    (x1 x2 y1 y2 : F) (hx : x1 = x2) (hy : y1 = y2) :
    x1 * y1 = x2 * y2 := by
  rw [hx, hy]

/-- Relation law witness: native equality is congruent for subtraction. -/
theorem eq_congruent_sub_witness {F : Type*} [CommRing F]
    (x1 x2 y1 y2 : F) (hx : x1 = x2) (hy : y1 = y2) :
    x1 - y1 = x2 - y2 := by
  rw [hx, hy]

/-- Relation law witness: native equality is congruent for negation. -/
theorem eq_congruent_neg_witness {F : Type*} [CommRing F]
    (x y : F) (h : x = y) : -x = -y := by
  rw [h]

end P10A
