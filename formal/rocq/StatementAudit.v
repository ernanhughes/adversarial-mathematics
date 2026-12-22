(** Kernel-elaborated statement audit.

    These commands print the full types of the MATH01 theorems. The R3/R4
    statement-alignment audits compare this output with a committed manifest
    so that a source or elaboration drift is visible even when the proofs
    still compile. *)

From Stdlib Require Import Reals.
Require Import LorentzInterval.
Require Import GammaBridge.
Require Import PhysicalComposition.

Check lorentz_interval_invariant_algebraic.
Check gamma_relation_of_definition.
Check lorentz_interval_invariant_physical.
