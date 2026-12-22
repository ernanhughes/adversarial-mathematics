(** P10-A kernel rejection fixture: a false arithmetic proposition. *)

From Stdlib Require Import Arith.

Theorem p10a_kernel_rejected : 0 = 1.
Proof.
  reflexivity.
Qed.
