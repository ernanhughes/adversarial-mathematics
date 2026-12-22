import LorentzInterval
import GammaBridge
import PhysicalComposition

/-!
# Kernel-elaborated statement audit

These commands print the full types of the two MATH01 theorems. The R3
statement-alignment audit compares this output with a committed manifest so
that a source or elaboration drift is visible even when the proofs still
compile.
-/

#check @AdversarialMath.lorentzIntervalInvariantAlgebraic
#check @AdversarialMath.gammaRelationOfDefinition
#check @AdversarialMath.lorentzIntervalInvariantPhysical
