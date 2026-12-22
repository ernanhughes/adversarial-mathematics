import Mathlib

/-!
# P10-A generated canonical shared-ring module

Generated deterministically from the frozen P10-A shared specification.
Do not edit by hand; run `scripts/generate_math_val01_p10a_fixtures.py --write`.

- spec: `p10a-shared-spec-43ecebd2436edcfd73721766a67e8b85238cb4cfd47970aa109616a9248df22d`
- content hash: `c14806d2b9c4f7e011f0c1beb45762d2b9fd35ed159fcf7e69e6c1d00da1f43e`
- relation laws: `eq_refl, eq_sym, eq_trans, eq_congruent_add, eq_congruent_mul, eq_congruent_sub, eq_congruent_neg`
- display: `(forall (t x v gamma) (=> (eq (mul (mul gamma gamma) (sub (one ) (mul v v))) (one )) (eq (sub (mul (mul gamma (sub t (mul v x))) (mul gamma (sub t (mul v x)))) (mul (mul gamma (sub x (mul v t))) (mul gamma (sub x (mul v t))))) (sub (mul t t) (mul x x)))))`
-/

namespace P10A

/-- Shared explicit operation and relation signature. -/
structure Ops (F : Type*) where
  zero : F
  one : F
  add : F → F → F
  mul : F → F → F
  sub : F → F → F
  neg : F → F
  eq : F → F → Prop

/-- Interpret the explicit signature by native commutative-ring operations. -/
def opsOfCommRing (F : Type*) [CommRing F] : Ops F where
  zero := 0
  one := 1
  add := (· + ·)
  mul := (· * ·)
  sub := (· - ·)
  neg := Neg.neg
  eq := (· = ·)

/-- The frozen canonical proposition. -/
def canonicalProp {F : Type*} (ops : Ops F) (t x v gamma : F) : Prop :=
  ops.eq (ops.mul (ops.mul (gamma) (gamma)) (ops.sub (ops.one) (ops.mul (v) (v)))) (ops.one) ->
  ops.eq (ops.sub (ops.mul (ops.mul (gamma) (ops.sub (t) (ops.mul (v) (x)))) (ops.mul (gamma) (ops.sub (t) (ops.mul (v) (x))))) (ops.mul (ops.mul (gamma) (ops.sub (x) (ops.mul (v) (t)))) (ops.mul (gamma) (ops.sub (x) (ops.mul (v) (t)))))) (ops.sub (ops.mul (t) (t)) (ops.mul (x) (x)))

end P10A
