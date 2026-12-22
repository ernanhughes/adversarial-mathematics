import Mathlib

/-!
# P6 coordinate Pythagorean reconstruction

This file proves a modern Cartesian-coordinate theorem. It does not formalize
Euclid's synthetic construction proof, Heath's complete argument, or semantic
equivalence with the historical source statement.
-/

namespace AdversarialMath

/-- Exact algebraic residual for three Cartesian points. -/
theorem pythagoreanCoordinateResidual
    (a_x a_y b_x b_y c_x c_y : ℝ) :
    ((c_x - b_x) ^ 2 + (c_y - b_y) ^ 2)
        - (((b_x - a_x) ^ 2 + (b_y - a_y) ^ 2)
          + ((c_x - a_x) ^ 2 + (c_y - a_y) ^ 2))
      = -2 * (((b_x - a_x) * (c_x - a_x)) + ((b_y - a_y) * (c_y - a_y))) := by
  ring

/-- The coordinate Pythagorean theorem under orthogonality at `A`. -/
theorem pythagoreanCoordinate
    (a_x a_y b_x b_y c_x c_y : ℝ)
    (h : (b_x - a_x) * (c_x - a_x) + (b_y - a_y) * (c_y - a_y) = 0) :
    (c_x - b_x) ^ 2 + (c_y - b_y) ^ 2 =
      ((b_x - a_x) ^ 2 + (b_y - a_y) ^ 2)
        + ((c_x - a_x) ^ 2 + (c_y - a_y) ^ 2) := by
  have hres := pythagoreanCoordinateResidual a_x a_y b_x b_y c_x c_y
  rw [h] at hres
  ring_nf at hres
  linarith

#check @AdversarialMath.pythagoreanCoordinate
#print axioms AdversarialMath.pythagoreanCoordinate
#check @AdversarialMath.pythagoreanCoordinateResidual
#print axioms AdversarialMath.pythagoreanCoordinateResidual

end AdversarialMath
