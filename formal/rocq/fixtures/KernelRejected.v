(** Negative control: no proof placeholders or added assumptions.  The Rocq
    kernel must reject the false theorem. *)

From Stdlib Require Import Reals.

Theorem kernel_rejected : (1 = 2)%R.
Proof.
  reflexivity.
Qed.
