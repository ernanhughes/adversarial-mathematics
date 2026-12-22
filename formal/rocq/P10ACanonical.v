From Stdlib Require Import Cring.

(** P10-A generated canonical shared-ring module.

    Generated deterministically from the frozen P10-A shared specification.
    Do not edit by hand; run `scripts/generate_math_val01_p10a_fixtures.py --write`.

    - spec: `p10a-shared-spec-43ecebd2436edcfd73721766a67e8b85238cb4cfd47970aa109616a9248df22d`
    - content hash: `c14806d2b9c4f7e011f0c1beb45762d2b9fd35ed159fcf7e69e6c1d00da1f43e`
    - relation laws: `eq_refl, eq_sym, eq_trans, eq_congruent_add, eq_congruent_mul, eq_congruent_sub, eq_congruent_neg`
    - display: `(forall (t x v gamma) (=> (eq (mul (mul gamma gamma) (sub (one ) (mul v v))) (one )) (eq (sub (mul (mul gamma (sub t (mul v x))) (mul gamma (sub t (mul v x)))) (mul (mul gamma (sub x (mul v t))) (mul gamma (sub x (mul v t))))) (sub (mul t t) (mul x x)))))` *)

Record p10a_ops (A : Type) := {
  p10a_zero : A;
  p10a_one : A;
  p10a_add : A -> A -> A;
  p10a_mul : A -> A -> A;
  p10a_sub : A -> A -> A;
  p10a_neg : A -> A;
  p10a_ring_eq : A -> A -> Prop;
}.

Arguments p10a_zero {A} _.
Arguments p10a_one {A} _.
Arguments p10a_add {A} _ _ _.
Arguments p10a_mul {A} _ _ _.
Arguments p10a_sub {A} _ _ _.
Arguments p10a_neg {A} _ _.
Arguments p10a_ring_eq {A} _ _ _.

Section P10ACanonicalSection.
Context {A : Type} `{Rr : Ring A}.

Definition p10a_ops_of_ring : p10a_ops A :=
  {| p10a_zero := 0;
     p10a_one := 1;
     p10a_add := add;
     p10a_mul := mul;
     p10a_sub := sub;
     p10a_neg := opp;
     p10a_ring_eq := ring_eq |}.

Definition p10a_canonical_prop (ops : p10a_ops A) (t x v gamma : A) : Prop :=
  p10a_ring_eq ops (p10a_mul ops (p10a_mul ops (gamma) (gamma)) (p10a_sub ops (p10a_one ops) (p10a_mul ops (v) (v)))) (p10a_one ops) ->
  p10a_ring_eq ops (p10a_sub ops (p10a_mul ops (p10a_mul ops (gamma) (p10a_sub ops (t) (p10a_mul ops (v) (x)))) (p10a_mul ops (gamma) (p10a_sub ops (t) (p10a_mul ops (v) (x))))) (p10a_mul ops (p10a_mul ops (gamma) (p10a_sub ops (x) (p10a_mul ops (v) (t)))) (p10a_mul ops (gamma) (p10a_sub ops (x) (p10a_mul ops (v) (t)))))) (p10a_sub ops (p10a_mul ops (t) (t)) (p10a_mul ops (x) (x))).

End P10ACanonicalSection.
