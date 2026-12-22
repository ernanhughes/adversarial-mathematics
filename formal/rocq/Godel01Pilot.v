(** GÖDEL-01-PILOT-01: project-authored natural-deduction illustration.

    Status: research pilot only. Not a chapter. Not Gödel.

    - Project-authored, illustrative. No Gödel manuscript claim formalized,
      no proof attributed to Gödel.
    - Standard positive-logic tautologies used only as small checkable
      examples of valid vs repaired vs vacuous proofs.
    - historical_correspondence = not_established
    - statement_correspondence = not_evaluated
    - cross_kernel_equivalence = not_established
    - Mirrors PythagoreanRepair.v pattern.
    - No admit, no added axioms. *)

(** Standard K combinator / Frege axiom 1: A -> (B -> A). *)
Theorem k_combinator : forall A B : Prop, A -> B -> A.
Proof.
  intros A B HA HB.
  exact HA.
Qed.

(** Standard W / contraction: (A -> (A -> B)) -> (A -> B). Repaired candidate. *)
Theorem w_contraction : forall A B : Prop, (A -> A -> B) -> A -> B.
Proof.
  intros A B H HA.
  apply H.
  - exact HA.
  - exact HA.
Qed.

(** Explicit repaired form with restored second use of the premise. *)
Theorem w_repaired_explicit : forall A B : Prop, (A -> A -> B) -> A -> B.
Proof.
  intros A B H HA.
  pose (H1 := H HA).
  exact (H1 HA).
Qed.

(** Vacuous implication from False. Kernel-accepted but INELIGIBLE. *)
Theorem vacuous_from_false : forall P : Prop, False -> P.
Proof.
  intros P H.
  destruct H.
Qed.

(** Vacuous implication from jointly inconsistent premises (A and ~A).
    Accepted, marked ineligible in the pilot report. *)
Theorem vacuous_from_inconsistent_pair : forall A B : Prop, A -> (A -> False) -> B.
Proof.
  intros A B HA HNA.
  destruct (HNA HA).
Qed.

Check k_combinator.
Print Assumptions k_combinator.
Check w_contraction.
Print Assumptions w_contraction.
Check w_repaired_explicit.
Print Assumptions w_repaired_explicit.
Check vacuous_from_false.
Print Assumptions vacuous_from_false.
Check vacuous_from_inconsistent_pair.
Print Assumptions vacuous_from_inconsistent_pair.
