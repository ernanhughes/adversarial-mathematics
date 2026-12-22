import Mathlib

/-!
# P7 counterexample-guided repair proofs

Candidate B corrects the P6 distance conclusion by restoring the missing cross
term. Candidate C is a real kernel check of an implication from an inconsistent
premise; kernel acceptance alone does not make that repair eligible.

These are project-authored repair candidates, not Euclid's historical claim.
-/

namespace AdversarialMath

/-- Candidate B: the universal squared-distance decomposition identity. -/
theorem squaredDistanceDecomposition
    (a_x a_y b_x b_y c_x c_y : ℝ) :
    (c_x - b_x) ^ 2 + (c_y - b_y) ^ 2 =
      (b_x - a_x) ^ 2 + (b_y - a_y) ^ 2
        + ((c_x - a_x) ^ 2 + (c_y - a_y) ^ 2)
        - 2 * (((b_x - a_x) * (c_x - a_x))
          + ((b_y - a_y) * (c_y - a_y))) := by
  ring

/-- Candidate C: a kernel-accepted implication from an inconsistent premise. -/
theorem pythagoreanVacuousImplication
    (a_x a_y b_x b_y c_x c_y : ℝ)
    (h : (0 : ℝ) = 1) :
    (c_x - b_x) ^ 2 + (c_y - b_y) ^ 2 =
      (b_x - a_x) ^ 2 + (b_y - a_y) ^ 2
        + ((c_x - a_x) ^ 2 + (c_y - a_y) ^ 2) := by
  exfalso
  exact zero_ne_one h

#check @AdversarialMath.squaredDistanceDecomposition
#print axioms AdversarialMath.squaredDistanceDecomposition
#check @AdversarialMath.pythagoreanVacuousImplication
#print axioms AdversarialMath.pythagoreanVacuousImplication

end AdversarialMath
