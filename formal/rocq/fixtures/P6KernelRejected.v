(** Negative control: this P6 coordinate file contains no proof placeholders or
    added assumptions. The false conclusion must be rejected by the Rocq
    kernel. *)

From Stdlib Require Import Reals.
From Stdlib Require Import Ring.

Open Scope R_scope.

Theorem pythagorean_coordinate_rejected :
  forall a_x a_y b_x b_y c_x c_y : R,
    (c_x - b_x) ^ 2 + (c_y - b_y) ^ 2 = 0.
Proof.
  intros.
  ring.
Qed.
