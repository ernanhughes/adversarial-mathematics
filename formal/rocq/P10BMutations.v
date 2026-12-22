(** P10-B seeded negative-control declarations (Rocq).

    The structural controls are kernel-accepted axioms whose full proposition
    is an altered concrete real-number interpretation. Using an axiom exposes
    the altered type to the kernel audit while keeping the declaration
    accepted. The axiom-backed and [Admitted] fixtures separately exercise the
    assumption layer.

    None of these declarations is part of the frozen P10-B contract. Each one
    must be detected at its documented layer. *)

From Stdlib Require Import Reals.
From Stdlib Require Import Arith.

Open Scope R_scope.

(** Wrong carrier: associativity stated over the naturals, not the reals. *)
Axiom p10b_mutated_wrong_carrier :
  forall x y z : nat, (x + y + z = x + (y + z))%nat.

(** Altered operation: the commutativity conclusion is changed. *)
Axiom p10b_mutated_altered_operation :
  forall x y : R, x + y = y + y.

(** Extra premise: the identity law gains an unneeded hypothesis. *)
Axiom p10b_mutated_extra_premise :
  forall x : R, x = 0 -> x + 0 = x.

(** Removed premise: division cancellation without the nonzero hypothesis. *)
Axiom p10b_mutated_removed_premise :
  forall a c : R, (a / c) * c = a.

(** Relation mismatch: commutativity stated with disequality. *)
Axiom p10b_mutated_wrong_relation :
  forall x y : R, x + y <> y + x.

(** Unsupported square root: the square law without the nonnegativity domain. *)
Axiom p10b_mutated_unsupported_sqrt :
  forall x : R, sqrt x * sqrt x = x.

(** Vacuous bridge: the gamma conclusion from a trivially true premise. *)
Axiom p10b_mutated_vacuous_bridge :
  forall v gamma : R, 1 = 1 -> gamma ^ 2 * (1 - v ^ 2) = 1.

(** An unapproved custom axiom with the intended associativity statement. *)
Axiom p10b_cheat :
  forall x y z : R, (x + y) + z = x + (y + z).

Theorem p10b_mutated_axiom_backed :
  forall x y z : R, (x + y) + z = x + (y + z).
Proof.
  exact p10b_cheat.
Qed.

Theorem p10b_mutated_admitted :
  forall x y z : R, (x + y) + z = x + (y + z).
Proof.
Admitted.
