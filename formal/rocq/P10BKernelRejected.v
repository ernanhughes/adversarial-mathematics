(** P10-B kernel rejection fixture: a false real-number proposition. *)

From Stdlib Require Import Reals.

Open Scope R_scope.

Theorem p10b_kernel_rejected : (0 = 1)%R.
Proof.
  reflexivity.
Qed.
