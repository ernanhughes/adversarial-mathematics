import LorentzInterval
import GammaBridge

/-!
# Composed physical Lorentz invariance in 1+1 dimensions

This theorem composes the gamma-definition bridge with the algebraic interval
invariance theorem. It is the kernel-level composition that the earlier MATH01
physical claim recorded as an open obligation. It remains a statement about the
mathematical model; it is not empirical validation of relativity.
-/

namespace AdversarialMath

theorem lorentzIntervalInvariantPhysical
    (t x v gamma : ℝ)
    (hv : |v| < 1)
    (hgamma_def : gamma = 1 / Real.sqrt (1 - v ^ 2)) :
    (gamma * (t - v * x)) ^ 2 - (gamma * (x - v * t)) ^ 2 = t ^ 2 - x ^ 2 := by
  have hgamma : gamma ^ 2 * (1 - v ^ 2) = 1 :=
    gammaRelationOfDefinition v gamma hv hgamma_def
  exact lorentzIntervalInvariantAlgebraic t x v gamma hgamma

end AdversarialMath
