(** P10-A seeded negative-control declarations.

    The structural controls are kernel-accepted axioms whose full proposition
    is the altered interpretation. Using an axiom exposes the altered type to
    the kernel audit while keeping the declaration accepted. The axiom-backed
    and `Admitted` fixtures separately exercise the assumption layer. *)

From Stdlib Require Import Cring.
Require Import P10ACanonical.

Section P10AMutations.
Context {A : Type} `{Rr : Ring A}.

(** The gamma premise is removed. *)
Axiom p10a_mutated_removed_premise :
  forall (ops : p10a_ops A) (t x v gamma : A),
    p10a_ring_eq ops
      (p10a_sub ops
        (p10a_mul ops
          (p10a_mul ops gamma (p10a_sub ops t (p10a_mul ops v x)))
          (p10a_mul ops gamma (p10a_sub ops t (p10a_mul ops v x))))
        (p10a_mul ops
          (p10a_mul ops gamma (p10a_sub ops x (p10a_mul ops v t)))
          (p10a_mul ops gamma (p10a_sub ops x (p10a_mul ops v t)))))
      (p10a_sub ops (p10a_mul ops t t) (p10a_mul ops x x)).

(** An extra premise `x = 0` is added. *)
Axiom p10a_mutated_extra_premise :
  forall (ops : p10a_ops A) (t x v gamma : A),
    p10a_ring_eq ops x (p10a_zero ops) ->
    p10a_canonical_prop ops t x v gamma.

(** The conclusion is changed to a sum of squares. *)
Axiom p10a_mutated_changed_conclusion :
  forall (ops : p10a_ops A) (t x v gamma : A),
    p10a_ring_eq ops
      (p10a_mul ops (p10a_mul ops gamma gamma)
        (p10a_sub ops (p10a_one ops) (p10a_mul ops v v)))
      (p10a_one ops) ->
    p10a_ring_eq ops
      (p10a_sub ops
        (p10a_mul ops
          (p10a_mul ops gamma (p10a_sub ops t (p10a_mul ops v x)))
          (p10a_mul ops gamma (p10a_sub ops t (p10a_mul ops v x))))
        (p10a_mul ops
          (p10a_mul ops gamma (p10a_sub ops x (p10a_mul ops v t)))
          (p10a_mul ops gamma (p10a_sub ops x (p10a_mul ops v t)))))
      (p10a_add ops (p10a_mul ops t t) (p10a_mul ops x x)).

(** The relation slot is replaced by native equality. *)
Axiom p10a_mutated_wrong_relation :
  forall (ops : p10a_ops A) (t x v gamma : A),
    p10a_mul ops (p10a_mul ops gamma gamma)
      (p10a_sub ops (p10a_one ops) (p10a_mul ops v v)) = p10a_one ops ->
    p10a_sub ops
      (p10a_mul ops
        (p10a_mul ops gamma (p10a_sub ops t (p10a_mul ops v x)))
        (p10a_mul ops gamma (p10a_sub ops t (p10a_mul ops v x))))
      (p10a_mul ops
        (p10a_mul ops gamma (p10a_sub ops x (p10a_mul ops v t)))
        (p10a_mul ops gamma (p10a_sub ops x (p10a_mul ops v t)))) =
    p10a_sub ops (p10a_mul ops t t) (p10a_mul ops x x).

End P10AMutations.

Definition p10a_nat_ops : p10a_ops nat :=
  {| p10a_zero := 0%nat;
     p10a_one := 1%nat;
     p10a_add := Nat.add;
     p10a_mul := Nat.mul;
     p10a_sub := Nat.sub;
     p10a_neg := fun _ => 0%nat;
     p10a_ring_eq := @eq nat |}.

Axiom p10a_mutated_nat_domain :
  forall t x v gamma : nat,
    p10a_canonical_prop p10a_nat_ops t x v gamma.

Section P10AMutationCertificate.
Context {A : Type} `{Rr : Ring A}.
Context (Hc : Cring (Rr:=Rr)).

Axiom p10a_cheat :
  forall t x v gamma : A,
    p10a_canonical_prop (p10a_ops_of_ring) t x v gamma.

Theorem p10a_mutated_axiom_backed :
  forall t x v gamma : A,
    p10a_canonical_prop (p10a_ops_of_ring) t x v gamma.
Proof.
  exact p10a_cheat.
Qed.

Theorem p10a_mutated_admitted :
  forall t x v gamma : A,
    p10a_canonical_prop (p10a_ops_of_ring) t x v gamma.
Proof.
Admitted.

End P10AMutationCertificate.
