(** P7 counterexample-guided repair proofs.

    Candidate B corrects the P6 distance conclusion by restoring the missing
    cross term. Candidate C is a real kernel check of an implication from an
    inconsistent premise; kernel acceptance alone does not make that repair
    eligible. *)

From Stdlib Require Import Reals.
From Stdlib Require Import Ring.

Open Scope R_scope.

Theorem squared_distance_decomposition :
  forall a_x a_y b_x b_y c_x c_y : R,
    (c_x - b_x) ^ 2 + (c_y - b_y) ^ 2 =
      (b_x - a_x) ^ 2 + (b_y - a_y) ^ 2
        + ((c_x - a_x) ^ 2 + (c_y - a_y) ^ 2)
        - 2 * (((b_x - a_x) * (c_x - a_x))
          + ((b_y - a_y) * (c_y - a_y))).
Proof.
  intros.
  ring.
Qed.

Theorem pythagorean_vacuous_implication :
  forall a_x a_y b_x b_y c_x c_y : R,
    0 = 1 ->
    (c_x - b_x) ^ 2 + (c_y - b_y) ^ 2 =
      (b_x - a_x) ^ 2 + (b_y - a_y) ^ 2
        + ((c_x - a_x) ^ 2 + (c_y - a_y) ^ 2).
Proof.
  intros a_x a_y b_x b_y c_x c_y H.
  exfalso.
  apply R1_neq_R0.
  symmetry.
  exact H.
Qed.

Check squared_distance_decomposition.
Print Assumptions squared_distance_decomposition.
Check pythagorean_vacuous_implication.
Print Assumptions pythagorean_vacuous_implication.
