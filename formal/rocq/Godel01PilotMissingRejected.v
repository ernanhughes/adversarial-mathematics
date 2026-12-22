(** GÖDEL-01-PILOT-01 negative control (expected kernel failure).

    Missing-premise: tries to produce B from only A. Must be rejected. *)

Theorem missing_premise_rejected : forall A B : Prop, A -> B.
Proof.
  intros A B HA.
  exact HA.
Qed.
