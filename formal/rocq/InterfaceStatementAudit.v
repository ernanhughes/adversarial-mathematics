(** Interface statement audit.

    These commands print the full types of the R3 interface theorems. The
    interface audit compares them with a committed baseline and checks the
    interface properties that distinguish the two kernels. *)

From Stdlib Require Import Reals.
Require Import AlgebraicInterface.
Require Import BridgeInterface.

Check @lorentz_interval_invariant_cring.
Check @gamma_relation_of_definition_abstract.
