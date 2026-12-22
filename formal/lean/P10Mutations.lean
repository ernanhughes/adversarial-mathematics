import Mathlib
import P10ACanonical

/-!
# P10-A seeded negative-control declarations

The structural controls are kernel-accepted axioms whose full proposition is
the altered interpretation. Using an axiom exposes the altered type to the
kernel audit while keeping the declaration accepted. The axiom-backed and
`sorry` fixtures separately exercise the assumption layer.
-/

namespace P10AMutations

open P10A

/-- The gamma premise is removed. -/
axiom removedPremise {F : Type*} (ops : Ops F) (t x v gamma : F) :
  ops.eq
    (ops.sub
      (ops.mul (ops.mul gamma (ops.sub t (ops.mul v x)))
        (ops.mul gamma (ops.sub t (ops.mul v x))))
      (ops.mul (ops.mul gamma (ops.sub x (ops.mul v t)))
        (ops.mul gamma (ops.sub x (ops.mul v t)))))
    (ops.sub (ops.mul t t) (ops.mul x x))

/-- An extra premise `x = 0` is added. -/
axiom extraPremise {F : Type*} (ops : Ops F) (t x v gamma : F) :
  ops.eq x ops.zero ->
  canonicalProp ops t x v gamma

/-- The conclusion is changed to a sum of squares. -/
axiom changedConclusion {F : Type*} (ops : Ops F) (t x v gamma : F) :
  ops.eq (ops.mul (ops.mul gamma gamma) (ops.sub ops.one (ops.mul v v))) ops.one ->
  ops.eq
    (ops.sub
      (ops.mul (ops.mul gamma (ops.sub t (ops.mul v x)))
        (ops.mul gamma (ops.sub t (ops.mul v x))))
      (ops.mul (ops.mul gamma (ops.sub x (ops.mul v t)))
        (ops.mul gamma (ops.sub x (ops.mul v t)))))
    (ops.add (ops.mul t t) (ops.mul x x))

/-- The relation slot is replaced by native equality. -/
axiom wrongRelation {F : Type*} (ops : Ops F) (t x v gamma : F) :
  ops.mul (ops.mul gamma gamma) (ops.sub ops.one (ops.mul v v)) = ops.one ->
  ops.sub
    (ops.mul (ops.mul gamma (ops.sub t (ops.mul v x)))
      (ops.mul gamma (ops.sub t (ops.mul v x))))
    (ops.mul (ops.mul gamma (ops.sub x (ops.mul v t)))
      (ops.mul gamma (ops.sub x (ops.mul v t)))) =
  ops.sub (ops.mul t t) (ops.mul x x)

/-- A concrete integer interpretation, used as a binder-domain mutation. -/
def intOps : Ops ℤ where
  zero := 0
  one := 1
  add := (· + ·)
  mul := (· * ·)
  sub := (· - ·)
  neg := Neg.neg
  eq := (· = ·)

axiom integerDomain (t x v gamma : ℤ) :
  canonicalProp intOps t x v gamma

/-- An unapproved custom axiom with the intended statement. -/
axiom p10aCheat :
  ∀ {F : Type*} [CommRing F] (t x v gamma : F),
    canonicalProp (opsOfCommRing F) t x v gamma

theorem axiomBacked {F : Type*} [CommRing F] (t x v gamma : F) :
    canonicalProp (opsOfCommRing F) t x v gamma :=
  p10aCheat t x v gamma

/-- A hidden `sorry` fixture with the intended statement. -/
theorem sorryBacked {F : Type*} [CommRing F] (t x v gamma : F) :
    canonicalProp (opsOfCommRing F) t x v gamma := by
  sorry

end P10AMutations
