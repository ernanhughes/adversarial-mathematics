import AlgebraicInterface
import BridgeInterface

/-!
# Interface statement audit

These commands print the full types of the R3 interface theorems. The
interface audit compares them with a committed baseline and checks the
interface properties that distinguish the two kernels.
-/

#check @AdversarialMath.lorentzIntervalInvariantCommRing
#check @AdversarialMath.gammaRelationOfDefinitionAbstract
#print axioms AdversarialMath.lorentzIntervalInvariantCommRing
#print axioms AdversarialMath.gammaRelationOfDefinitionAbstract
