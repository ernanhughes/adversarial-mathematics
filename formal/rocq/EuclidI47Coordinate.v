(** P6 coordinate Pythagorean reconstruction.

    This file proves a modern Cartesian-coordinate theorem. It does not
    formalize Euclid's synthetic construction proof, Heath's complete argument,
    or semantic equivalence with the historical source statement. *)

From Stdlib Require Import Reals.
From Stdlib Require Import Ring.
From Stdlib Require Import Lra.

Open Scope R_scope.

Theorem pythagorean_coordinate_residual :
  forall a_x a_y b_x b_y c_x c_y : R,
    ((c_x - b_x) ^ 2 + (c_y - b_y) ^ 2)
      - (((b_x - a_x) ^ 2 + (b_y - a_y) ^ 2)
        + ((c_x - a_x) ^ 2 + (c_y - a_y) ^ 2))
    = -2 * (((b_x - a_x) * (c_x - a_x)) + ((b_y - a_y) * (c_y - a_y))).
Proof.
  intros.
  ring.
Qed.

Theorem pythagorean_coordinate :
  forall a_x a_y b_x b_y c_x c_y : R,
    (b_x - a_x) * (c_x - a_x) + (b_y - a_y) * (c_y - a_y) = 0 ->
    (c_x - b_x) ^ 2 + (c_y - b_y) ^ 2 =
      (b_x - a_x) ^ 2 + (b_y - a_y) ^ 2
        + ((c_x - a_x) ^ 2 + (c_y - a_y) ^ 2).
Proof.
  intros a_x a_y b_x b_y c_x c_y Hdot.
  assert (Hres := pythagorean_coordinate_residual a_x a_y b_x b_y c_x c_y).
  rewrite Hdot in Hres.
  ring_simplify in Hres.
  lra.
Qed.

Check pythagorean_coordinate.
Print Assumptions pythagorean_coordinate.
Check pythagorean_coordinate_residual.
Print Assumptions pythagorean_coordinate_residual.
