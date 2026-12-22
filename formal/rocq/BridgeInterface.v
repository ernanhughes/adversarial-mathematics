(** Gamma-bridge interface theorem.

    This version isolates the square-root assumption used by the MATH01 gamma
    bridge. It quantifies over an arbitrary square-root operation on [R]
    satisfying the square law on nonnegative arguments. The positive-root
    convention is deliberately not assumed. *)

From Stdlib Require Import Reals.
From Stdlib Require Import Lra.

Open Scope R_scope.

Section BridgeInterface.
Variable sqrt' : R -> R.
Hypothesis sqrt'_sq : forall x, 0 <= x -> sqrt' x * sqrt' x = x.

Theorem gamma_relation_of_definition_abstract :
  forall v gamma : R,
    Rabs v < 1 ->
    gamma = 1 / sqrt' (1 - v ^ 2) ->
    gamma ^ 2 * (1 - v ^ 2) = 1.
Proof.
  intros v gamma Hv Hgamma.
  apply Rabs_def2 in Hv.
  destruct Hv as [Hv_lt Hv_gt].
  assert (Hpos : 0 < 1 - v ^ 2) by nra.
  assert (Hsq : sqrt' (1 - v ^ 2) * sqrt' (1 - v ^ 2) = 1 - v ^ 2)
    by (apply sqrt'_sq; lra).
  assert (Hneq : sqrt' (1 - v ^ 2) <> 0).
  { intro Hzero. rewrite Hzero in Hsq. nra. }
  rewrite Hgamma.
  field_simplify.
  - replace (sqrt' (1 - v ^ 2) ^ 2)
      with (sqrt' (1 - v ^ 2) * sqrt' (1 - v ^ 2)) by ring.
    rewrite Hsq.
    field.
    nra.
  - exact Hneq.
Qed.

End BridgeInterface.
