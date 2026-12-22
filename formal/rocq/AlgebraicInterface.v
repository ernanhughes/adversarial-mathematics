(** Algebraic interface theorem.

    The MATH01 interval identity is a polynomial identity. This version states
    it over an arbitrary commutative ring using Rocq's [Cring] interface,
    isolating the ring laws used by the real proof. *)

From Stdlib Require Import Cring.

Section AlgebraicInterface.
Context {A : Type} `{Rr : Ring A}.
Context (Hc : Cring (Rr:=Rr)).

Theorem lorentz_interval_invariant_cring :
  forall t x v gamma : A,
    gamma * gamma * (1 - v * v) == 1 ->
    (gamma * (t - v * x)) * (gamma * (t - v * x)) -
    (gamma * (x - v * t)) * (gamma * (x - v * t)) ==
    t * t - x * x.
Proof.
  intros t x v gamma Hgamma.
  transitivity ((gamma * gamma * (1 - v * v)) * (t * t - x * x)).
  - cring.
  - rewrite Hgamma. cring.
Qed.

End AlgebraicInterface.
