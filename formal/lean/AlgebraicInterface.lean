import Mathlib

/-!
# Algebraic interface theorem

The MATH01 interval identity is a polynomial identity. This version states it
over an arbitrary commutative ring, isolating the interface used by the real
proof.
-/

namespace AdversarialMath

theorem lorentzIntervalInvariantCommRing
    {F : Type*} [CommRing F]
    (t x v gamma : F)
    (hgamma : gamma ^ 2 * (1 - v ^ 2) = 1) :
    (gamma * (t - v * x)) ^ 2 - (gamma * (x - v * t)) ^ 2 = t ^ 2 - x ^ 2 := by
  calc
    (gamma * (t - v * x)) ^ 2 - (gamma * (x - v * t)) ^ 2 =
        (gamma ^ 2 * (1 - v ^ 2)) * (t ^ 2 - x ^ 2) := by ring
    _ = 1 * (t ^ 2 - x ^ 2) := by rw [hgamma]
    _ = t ^ 2 - x ^ 2 := by ring

end AdversarialMath
