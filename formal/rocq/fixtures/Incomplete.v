From Stdlib Require Import Reals.

(* Negative-control fixture: an admitted theorem is never formal evidence. *)
Theorem intentionally_incomplete : forall x : R, x = x.
Admitted.
