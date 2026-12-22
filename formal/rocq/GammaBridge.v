(** Gamma-definition bridge in 1+1 dimensions.

    This theorem connects the physical definition
    [gamma = 1 / sqrt (1 - v^2)] to the algebraic hypothesis
    [gamma^2 * (1 - v^2) = 1].  It is deliberately separate from
    [lorentz_interval_invariant_algebraic], which assumes the algebraic
    relation. *)

From Stdlib Require Import Reals.
From Stdlib Require Import Ring.
From Stdlib Require Import Lra.

Open Scope R_scope.

Theorem gamma_relation_of_definition :
  forall v gamma : R,
    Rabs v < 1 ->
    gamma = 1 / sqrt (1 - v ^ 2) ->
    gamma ^ 2 * (1 - v ^ 2) = 1.
Proof.
  intros v gamma Hv Hgamma.
  apply Rabs_def2 in Hv.
  destruct Hv as [Hv_lt Hv_gt].
  assert (Hpos : 0 < 1 - v ^ 2) by nra.
  assert (Hsqrt : sqrt (1 - v ^ 2) <> 0).
  { apply Rgt_not_eq. apply sqrt_lt_R0. exact Hpos. }
  rewrite Hgamma.
  field_simplify.
  - replace (sqrt (1 - v ^ 2) ^ 2)
      with (sqrt (1 - v ^ 2) * sqrt (1 - v ^ 2)) by ring.
    rewrite sqrt_sqrt by lra.
    field.
    nra.
  - exact Hsqrt.
Qed.
