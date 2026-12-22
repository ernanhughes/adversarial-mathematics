import Mathlib

/-!
Executable examples for Part III chapters. ILLUSTRATIVE: these theorems are not
versioned claims, have no EvidenceResult, and are not in the engine's formal
audit. Run from formal/lean/ so the pinned Mathlib is on the path:

    lake env lean ../../content/examples/math/part3/part3_lean_demo.lean

Expected: no errors or warnings, and one `#print axioms` line per theorem
(each should list only propext, Classical.choice, Quot.sound or a subset).
-/

namespace Part3Demo

-- Ch 19: the two light-cone scaling factors multiply to 1 exactly when
-- gamma^2 (1 - v^2) = 1, the hypothesis of the algebraic Lorentz theorem.
theorem lightConeFactorsMultiplyToOne (v gamma : ℝ)
    (h : gamma ^ 2 * (1 - v ^ 2) = 1) :
    (gamma * (1 + v)) * (gamma * (1 - v)) = 1 := by
  calc (gamma * (1 + v)) * (gamma * (1 - v)) = gamma ^ 2 * (1 - v ^ 2) := by ring
    _ = 1 := h

-- Ch 19: boost acts by scaling the light-cone coordinates t-x and t+x.
theorem boostMinus (t x v gamma : ℝ) :
    gamma * (t - v * x) - gamma * (x - v * t) = gamma * (1 + v) * (t - x) := by ring

theorem boostPlus (t x v gamma : ℝ) :
    gamma * (t - v * x) + gamma * (x - v * t) = gamma * (1 - v) * (t + x) := by ring

-- Ch 21: the boost is inverted by the same formula with v replaced by -v, given hgamma.
theorem boostInverseTime (t x v gamma : ℝ) (h : gamma ^ 2 * (1 - v ^ 2) = 1) :
    gamma * (gamma * (t - v * x) + v * (gamma * (x - v * t))) = t := by
  calc gamma * (gamma * (t - v * x) + v * (gamma * (x - v * t)))
      = (gamma ^ 2 * (1 - v ^ 2)) * t := by ring
    _ = t := by rw [h]; ring

-- Ch 21: time dilation. For two events at the same place in S' (dx' = 0),
-- dt = gamma * dt'.  (Stated on differences of the S' coordinates.)
theorem timeDilation (dt dx v gamma : ℝ) (h : gamma ^ 2 * (1 - v ^ 2) = 1)
    (hsame : gamma * (dx - v * dt) = 0) :
    dt = gamma * (gamma * (dt - v * dx)) := by
  have hg : gamma ≠ 0 := by
    intro h0; rw [h0] at h; norm_num at h
  have hdx : dx = v * dt := by
    have := (mul_eq_zero.mp hsame).resolve_left hg
    linarith
  subst hdx
  calc dt = (gamma ^ 2 * (1 - v ^ 2)) * dt := by rw [h]; ring
    _ = gamma * (gamma * (dt - v * (v * dt))) := by ring

-- Ch 21: length contraction. Two ends measured at the same S time (dt = 0):
-- the S' separation is gamma times the S separation.
theorem lengthContraction (dx v gamma : ℝ) :
    gamma * (dx - v * 0) = gamma * dx := by ring

-- Ch 22: for any subluminal boost, a future timelike separation stays in the future.
theorem timelikeOrderPreserved (t x v : ℝ)
    (hv : |v| < 1) (hx : |x| < t) : 0 < t - v * x := by
  obtain ⟨hv1, hv2⟩ := abs_lt.mp hv
  obtain ⟨hx1, hx2⟩ := abs_lt.mp hx
  have h1 : 0 < (1 - v) * (t + x) := mul_pos (by linarith) (by linarith)
  have h2 : 0 < (1 + v) * (t - x) := mul_pos (by linarith) (by linarith)
  nlinarith

-- Ch 22: a spacelike separation CAN reverse order (t = 1, x = 3, v = 1/2).
theorem spacelikeOrderCanFlip : ∃ t x v : ℝ, |v| < 1 ∧ t > 0 ∧ t ^ 2 < x ^ 2 ∧ t - v * x < 0 :=
  ⟨1, 3, 1/2, by norm_num [abs_of_pos], by norm_num, by norm_num, by norm_num⟩

-- Ch 22: composed subluminal velocities stay subluminal.
theorem velocityAdditionSubluminal (u w : ℝ) (hu : |u| < 1) (hw : |w| < 1) :
    |(u + w) / (1 + u * w)| < 1 := by
  obtain ⟨hu1, hu2⟩ := abs_lt.mp hu
  obtain ⟨hw1, hw2⟩ := abs_lt.mp hw
  have hpos : 0 < 1 + u * w := by nlinarith
  rw [abs_lt]
  constructor
  · rw [lt_div_iff₀ hpos]; nlinarith
  · rw [div_lt_iff₀ hpos]; nlinarith

#print axioms lightConeFactorsMultiplyToOne
#print axioms boostMinus
#print axioms boostPlus
#print axioms boostInverseTime
#print axioms timeDilation
#print axioms lengthContraction
#print axioms timelikeOrderPreserved
#print axioms spacelikeOrderCanFlip
#print axioms velocityAdditionSubluminal

end Part3Demo
