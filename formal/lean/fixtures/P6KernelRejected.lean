import Mathlib

/-!
Negative control: this P6 coordinate file contains no proof placeholders or
added assumptions. The false conclusion must be rejected by the Lean kernel.
-/

namespace AdversarialMath

theorem pythagoreanCoordinateRejected
    (a_x a_y b_x b_y c_x c_y : ℝ) :
    (c_x - b_x) ^ 2 + (c_y - b_y) ^ 2 = 0 := by
  ring

end AdversarialMath
