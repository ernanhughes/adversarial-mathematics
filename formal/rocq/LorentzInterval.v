(**
  Algebraic Lorentz interval invariance in 1+1 dimensions.

  The gamma relation is an explicit hypothesis. Connecting it to the positive
  real square-root definition of gamma is a separate MATH01 obligation.
*)

From Stdlib Require Import Reals.
From Stdlib Require Import Ring.

Open Scope R_scope.

Theorem lorentz_interval_invariant_algebraic :
  forall t x v gamma : R,
    gamma ^ 2 * (1 - v ^ 2) = 1 ->
    (gamma * (t - v * x)) ^ 2 - (gamma * (x - v * t)) ^ 2 =
      t ^ 2 - x ^ 2.
Proof.
  intros t x v gamma Hgamma.
  replace
    ((gamma * (t - v * x)) ^ 2 - (gamma * (x - v * t)) ^ 2)
    with ((gamma ^ 2 * (1 - v ^ 2)) * (t ^ 2 - x ^ 2)) by ring.
  rewrite Hgamma.
  ring.
Qed.
