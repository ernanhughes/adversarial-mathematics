import Mathlib

/-!
# N2-CAUCHY-00 feasibility probe (Lean 4 + Mathlib). Not qualification evidence.

Covers the two candidates the specification expects to be straightforward:

* (A) the **modern teaching example** `x ^ n` on `[0, 1]`: continuous functions
  whose pointwise limit is discontinuous. This is *not* Abel's example and is
  not attributed to him.
* (C) the **modern repair**: a uniform limit of continuous functions is
  continuous (Mathlib's `TendstoUniformlyOn.continuousOn`), and as a
  consequence `x ^ n` does not converge uniformly on `[0, 1]`.

It also states the pointwise reading of the 1821 sum theorem (sequence form)
and refutes it. Whether that reading is Cauchy's is a historical question
this file does not answer.

Abel's own series (B) is not attempted here; see N2-CAUCHY-00.md.
-/

open Filter Topology Set

namespace CauchyAbelProbe

/-- The pointwise limit of `x ^ n` on `[0, 1]`. -/
noncomputable def powLim (x : ℝ) : ℝ := if x = 1 then 1 else 0

theorem pow_continuous (n : ℕ) : Continuous (fun x : ℝ => x ^ n) := continuous_pow n

theorem pow_tendsto_pointwise {x : ℝ} (hx : x ∈ Icc (0 : ℝ) 1) :
    Tendsto (fun n : ℕ => x ^ n) atTop (𝓝 (powLim x)) := by
  rcases eq_or_lt_of_le hx.2 with h | h
  · subst h
    simp [powLim]
  · rw [show powLim x = 0 by simp [powLim, ne_of_lt h]]
    exact tendsto_pow_atTop_nhds_zero_of_lt_one hx.1 h

theorem powLim_not_continuousOn : ¬ ContinuousOn powLim (Icc (0 : ℝ) 1) := by
  intro h
  have hw : ContinuousWithinAt powLim (Ico (0 : ℝ) 1) 1 :=
    (h 1 ⟨zero_le_one, le_rfl⟩).mono Ico_subset_Icc_self
  have hzero : Tendsto powLim (𝓝[Ico (0 : ℝ) 1] 1) (𝓝 0) := by
    apply tendsto_const_nhds.congr'
    filter_upwards [self_mem_nhdsWithin] with x hx
    simp [powLim, ne_of_lt hx.2]
  have : (𝓝[Ico (0 : ℝ) 1] 1).NeBot := by
    rw [← mem_closure_iff_nhdsWithin_neBot, closure_Ico zero_ne_one]
    exact ⟨zero_le_one, le_rfl⟩
  have h1 : powLim 1 = 0 :=
    tendsto_nhds_unique (hw : Tendsto powLim (𝓝[Ico (0 : ℝ) 1] 1) (𝓝 (powLim 1))) hzero
  simp [powLim] at h1

/-- (A) The pointwise reading of the sum theorem, in sequence form, is false. -/
theorem pointwise_reading_false :
    ¬ ∀ (F : ℕ → ℝ → ℝ) (f : ℝ → ℝ) (s : Set ℝ),
        (∀ n, ContinuousOn (F n) s) →
        (∀ x ∈ s, Tendsto (fun n => F n x) atTop (𝓝 (f x))) →
        ContinuousOn f s := by
  intro h
  exact powLim_not_continuousOn
    (h (fun n x => x ^ n) powLim (Icc 0 1) (fun n => (pow_continuous n).continuousOn)
      (fun x hx => pow_tendsto_pointwise hx))

/-- (C) The repair, with its exact hypotheses: a uniform limit on `s` of functions
continuous on `s` is continuous on `s`. -/
theorem uniform_limit_continuousOn {F : ℕ → ℝ → ℝ} {f : ℝ → ℝ} {s : Set ℝ}
    (h : TendstoUniformlyOn F f atTop s) (hc : ∀ n, ContinuousOn (F n) s) :
    ContinuousOn f s :=
  h.continuousOn (Frequently.of_forall hc)

/-- Consequence of (C): the convergence of `x ^ n` on `[0, 1]` is not uniform. -/
theorem pow_not_uniform :
    ¬ TendstoUniformlyOn (fun (n : ℕ) (x : ℝ) => x ^ n) powLim atTop (Icc 0 1) :=
  fun h => powLim_not_continuousOn
    (uniform_limit_continuousOn h (fun n => (pow_continuous n).continuousOn))

end CauchyAbelProbe

#print axioms CauchyAbelProbe.pointwise_reading_false
#print axioms CauchyAbelProbe.uniform_limit_continuousOn
#print axioms CauchyAbelProbe.pow_not_uniform
