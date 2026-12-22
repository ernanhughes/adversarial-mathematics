(** Composed physical Lorentz invariance in 1+1 dimensions.

    This theorem composes the gamma-definition bridge with the algebraic
    interval invariance theorem. It is the kernel-level composition that the
    earlier MATH01 physical claim recorded as an open obligation. It remains a
    statement about the mathematical model; it is not empirical validation of
    relativity. *)

From Stdlib Require Import Reals.
Require Import LorentzInterval.
Require Import GammaBridge.

Open Scope R_scope.

Theorem lorentz_interval_invariant_physical :
  forall t x v gamma : R,
    Rabs v < 1 ->
    gamma = 1 / sqrt (1 - v ^ 2) ->
    (gamma * (t - v * x)) ^ 2 - (gamma * (x - v * t)) ^ 2 = t ^ 2 - x ^ 2.
Proof.
  intros t x v gamma Hv Hgamma_def.
  apply lorentz_interval_invariant_algebraic.
  apply gamma_relation_of_definition; assumption.
Qed.
