(** GÖDEL-01-PILOT-01 negative control (expected kernel failure).

    Wrong-definition control: converse (A -> B) -> (B -> A) is false.
    Proof attempt must fail. *)

Theorem converse_rejected : forall A B : Prop, (A -> B) -> B -> A.
Proof.
  intros A B H HB.
  apply H.
  exact HB.
Qed.
