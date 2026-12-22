import Mathlib

/-!
# P08-GABRIEL-01: Gabriel's horn (Torricelli's acute hyperbolic solid)

Claim contract: `experiments/investigations/p08-gabriel/investigation.json`.

Rotate the curve `y = 1/x`, `x ≥ 1`, about the `x`-axis. With the classical
formulas for a solid of revolution,

* volume       `V = ∫₁^∞ π (1/x)² dx`,
* surface area `A = ∫₁^∞ 2π (1/x) √(1 + ((1/x)')²) dx`,

the volume is finite and equals `π`, while the area integral diverges.

What is kernel-checked here is the analysis of these two integrals. That the
integrals *are* the volume and the area of the solid is the classical formula
for solids of revolution: a bridge stated in the contract, not proved in Lean.
-/

-- Opened at file level, not inside the namespace: the binding check appends
-- its own declarations after `end GabrielHorn`, and they use the same names
-- (`Ioi`, `IntegrableOn`, `Tendsto`, `atTop`) as the contract's statements.
open MeasureTheory Set Filter

namespace GabrielHorn

/-- On all of `ℝ`, `x ^ (-2 : ℝ)` (real power) equals `x⁻¹ ^ 2`. -/
theorem rpow_neg_two_eq (x : ℝ) : x ^ (-2 : ℝ) = x⁻¹ ^ 2 := by
  first
    | (rw [show (-2 : ℝ) = ((-2 : ℤ) : ℝ) by norm_num, Real.rpow_intCast]
       simp [zpow_neg, inv_pow])
    | (rw [show (-2 : ℝ) = ((-2 : ℤ) : ℝ) by norm_num, Real.rpow_intCast]
       rw [zpow_neg, inv_pow]
       norm_num)
    | simp [Real.rpow_neg_ofNat, inv_pow]

/-- Volume integrand, as a real power. -/
theorem volume_integrand_eq :
    (fun x : ℝ => Real.pi * x⁻¹ ^ 2) = fun x : ℝ => Real.pi * x ^ (-2 : ℝ) := by
  funext x
  rw [rpow_neg_two_eq]

/-- P08-P02: the volume integral converges (the integrand is integrable on `(1, ∞)`). -/
theorem volume_integrable :
    IntegrableOn (fun x : ℝ => Real.pi * x⁻¹ ^ 2) (Ioi 1) := by
  have h := integrableOn_Ioi_rpow_of_lt (by norm_num : (-2 : ℝ) < -1) (by norm_num : (0 : ℝ) < 1)
  rw [volume_integrand_eq]
  first
    | exact h.const_mul Real.pi
    | exact Integrable.const_mul h Real.pi

/-- P08-P01: the volume of the horn is `π`. -/
theorem volume_eq_pi :
    ∫ x in Ioi (1 : ℝ), Real.pi * x⁻¹ ^ 2 = Real.pi := by
  have h := integral_Ioi_rpow_of_lt (by norm_num : (-2 : ℝ) < -1) (by norm_num : (0 : ℝ) < 1)
  rw [volume_integrand_eq]
  first
    | rw [integral_const_mul, h]
    | rw [integral_mul_left, h]
    | rw [MeasureTheory.integral_const_mul, h]
  norm_num

/-- Every point of `[1, b]` is positive, for `1 ≤ b`. -/
theorem pos_of_mem {b x : ℝ} (hb : 1 ≤ b) (hx : x ∈ uIcc (1 : ℝ) b) : 0 < x := by
  rw [uIcc_of_le hb] at hx
  linarith [hx.1]

/-- `x ↦ x⁻¹` is continuous on `[1, b]`. -/
theorem inv_continuousOn {b : ℝ} (hb : 1 ≤ b) :
    ContinuousOn (fun x : ℝ => x⁻¹) (uIcc (1 : ℝ) b) :=
  continuousOn_inv₀.mono fun x hx => (pos_of_mem hb hx).ne'

/-- P08-P03: the horn cut off at `x = b` has volume `π (1 - 1/b)`, always below `π`. -/
theorem truncated_volume (b : ℝ) (hb : 1 ≤ b) :
    ∫ x in (1 : ℝ)..b, Real.pi * x⁻¹ ^ 2 = Real.pi * (1 - b⁻¹) := by
  have hderiv : ∀ x ∈ uIcc (1 : ℝ) b,
      HasDerivAt (fun y : ℝ => -Real.pi * y⁻¹) (Real.pi * x⁻¹ ^ 2) x := by
    intro x hx
    have h := (hasDerivAt_inv (pos_of_mem hb hx).ne').const_mul (-Real.pi)
    convert h using 1
    rw [inv_pow]
    ring
  have hint : IntervalIntegrable (fun x : ℝ => Real.pi * x⁻¹ ^ 2) volume 1 b :=
    (continuousOn_const.mul ((inv_continuousOn hb).pow 2)).intervalIntegrable
  rw [intervalIntegral.integral_eq_sub_of_hasDerivAt hderiv hint]
  first
    | ring
    | (beta_reduce; ring)
    | (simp only [inv_one]; ring)

/-- P08-P06: for `y = 1/x`, the square of the slope is `(1/x²)²`, the term under the root. -/
theorem slope_sq (x : ℝ) : (deriv (fun y : ℝ => y⁻¹) x) ^ 2 = (x⁻¹ ^ 2) ^ 2 := by
  first
    | simp only [deriv_inv, neg_sq, inv_pow]
    | (rw [deriv_inv]; ring)

/-- P08-P04: the area up to `x = b` is at least `2π log b`. -/
theorem area_lower_bound (b : ℝ) (hb : 1 ≤ b) :
    2 * Real.pi * Real.log b ≤
      ∫ x in (1 : ℝ)..b, 2 * Real.pi * x⁻¹ * Real.sqrt (1 + (x⁻¹ ^ 2) ^ 2) := by
  have hb0 : (0 : ℝ) < b := by linarith
  have hlog : ∫ x in (1 : ℝ)..b, 2 * Real.pi * x⁻¹ = 2 * Real.pi * Real.log b := by
    rw [intervalIntegral.integral_const_mul, integral_inv_of_pos one_pos hb0, div_one]
  have hf : IntervalIntegrable (fun x : ℝ => 2 * Real.pi * x⁻¹) volume 1 b :=
    (continuousOn_const.mul (inv_continuousOn hb)).intervalIntegrable
  have hg : IntervalIntegrable
      (fun x : ℝ => 2 * Real.pi * x⁻¹ * Real.sqrt (1 + (x⁻¹ ^ 2) ^ 2)) volume 1 b :=
    ((continuousOn_const.mul (inv_continuousOn hb)).mul
      (Real.continuous_sqrt.comp_continuousOn
        (continuousOn_const.add (((inv_continuousOn hb).pow 2).pow 2)))).intervalIntegrable
  rw [← hlog]
  apply intervalIntegral.integral_mono_on hb hf hg
  intro x hx
  show 2 * Real.pi * x⁻¹ ≤ 2 * Real.pi * x⁻¹ * Real.sqrt (1 + (x⁻¹ ^ 2) ^ 2)
  have hx0 : 0 < x := by linarith [hx.1]
  have hsq : 0 ≤ (x⁻¹ ^ 2) ^ 2 := by positivity
  have hroot : 1 ≤ Real.sqrt (1 + (x⁻¹ ^ 2) ^ 2) := by
    first
      | exact Real.one_le_sqrt.mpr (by linarith)
      | (rw [show (1 : ℝ) = Real.sqrt 1 by simp]
         exact Real.sqrt_le_sqrt (by linarith))
  have hc : 0 ≤ 2 * Real.pi * x⁻¹ :=
    mul_nonneg (by positivity) (inv_nonneg.mpr hx0.le)
  exact le_mul_of_one_le_right hc hroot

/-- P08-P05: the area integral diverges: the area up to `x = b` grows without bound. -/
theorem area_unbounded :
    Tendsto (fun b : ℝ => ∫ x in (1 : ℝ)..b,
      2 * Real.pi * x⁻¹ * Real.sqrt (1 + (x⁻¹ ^ 2) ^ 2)) atTop atTop := by
  have hpos : (0 : ℝ) < 2 * Real.pi := by positivity
  have hlog : Tendsto (fun b : ℝ => 2 * Real.pi * Real.log b) atTop atTop := by
    first
      | exact Real.tendsto_log_atTop.const_mul_atTop hpos
      | exact Tendsto.const_mul_atTop hpos Real.tendsto_log_atTop
      | exact Tendsto.const_mul_atTop' hpos Real.tendsto_log_atTop
  exact tendsto_atTop_mono' atTop
    ((eventually_ge_atTop (1 : ℝ)).mono fun b hb => area_lower_bound b hb) hlog

end GabrielHorn


-- ===== MATH-INV-02F identity export (generated; appended to a scratch copy) =====
partial def Inv02FIdentity.serLevel : Lean.Level → String
  | .zero => "0"
  | .succ l => s!"(s {Inv02FIdentity.serLevel l})"
  | .max a b => s!"(max {Inv02FIdentity.serLevel a} {Inv02FIdentity.serLevel b})"
  | .imax a b => s!"(imax {Inv02FIdentity.serLevel a} {Inv02FIdentity.serLevel b})"
  | .param n => s!"(p {n})"
  | .mvar _ => "(lmvar)"

def Inv02FIdentity.serBI : Lean.BinderInfo → String
  | .default => "d"
  | .implicit => "i"
  | .strictImplicit => "s"
  | .instImplicit => "c"

partial def Inv02FIdentity.ser : Lean.Expr → String
  | .bvar i => s!"(b {i})"
  | .sort u => s!"(sort {Inv02FIdentity.serLevel u})"
  | .const n us => s!"(c {n} [{" ".intercalate (us.map Inv02FIdentity.serLevel)}])"
  | .app f a => s!"(a {Inv02FIdentity.ser f} {Inv02FIdentity.ser a})"
  | .lam _ t b bi => s!"(l {Inv02FIdentity.serBI bi} {Inv02FIdentity.ser t} {Inv02FIdentity.ser b})"
  | .forallE _ t b bi => s!"(f {Inv02FIdentity.serBI bi} {Inv02FIdentity.ser t} {Inv02FIdentity.ser b})"
  | .letE _ t v b _ => s!"(let {Inv02FIdentity.ser t} {Inv02FIdentity.ser v} {Inv02FIdentity.ser b})"
  | .lit (.natVal n) => s!"(n {n})"
  | .lit (.strVal s) => s!"(str {s.quote})"
  | .mdata _ e => Inv02FIdentity.ser e
  | .proj s i e => s!"(proj {s} {i} {Inv02FIdentity.ser e})"
  | _ => "(?)"

namespace Inv02FIdentity.Spec
def volume_eq_pi : Prop := ∫ x in Ioi (1 : ℝ), Real.pi * x⁻¹ ^ 2 = Real.pi
def volume_integrable : Prop := IntegrableOn (fun x : ℝ => Real.pi * x⁻¹ ^ 2) (Ioi 1)
def truncated_volume : Prop := ∀ (b : ℝ) (hb : 1 ≤ b), ∫ x in (1 : ℝ)..b, Real.pi * x⁻¹ ^ 2 = Real.pi * (1 - b⁻¹)
def area_lower_bound : Prop := ∀ (b : ℝ) (hb : 1 ≤ b), 2 * Real.pi * Real.log b ≤ ∫ x in (1 : ℝ)..b, 2 * Real.pi * x⁻¹ * Real.sqrt (1 + (x⁻¹ ^ 2) ^ 2)
def area_unbounded : Prop := Tendsto (fun b : ℝ => ∫ x in (1 : ℝ)..b, 2 * Real.pi * x⁻¹ * Real.sqrt (1 + (x⁻¹ ^ 2) ^ 2)) atTop atTop
def slope_sq : Prop := ∀ (x : ℝ), (deriv (fun y : ℝ => y⁻¹) x) ^ 2 = (x⁻¹ ^ 2) ^ 2
end Inv02FIdentity.Spec

namespace Inv02FIdentity.Bind
theorem volume_eq_pi : Inv02FIdentity.Spec.volume_eq_pi := @GabrielHorn.volume_eq_pi
theorem volume_integrable : Inv02FIdentity.Spec.volume_integrable := @GabrielHorn.volume_integrable
theorem truncated_volume : Inv02FIdentity.Spec.truncated_volume := @GabrielHorn.truncated_volume
theorem area_lower_bound : Inv02FIdentity.Spec.area_lower_bound := @GabrielHorn.area_lower_bound
theorem area_unbounded : Inv02FIdentity.Spec.area_unbounded := @GabrielHorn.area_unbounded
theorem slope_sq : Inv02FIdentity.Spec.slope_sq := @GabrielHorn.slope_sq
end Inv02FIdentity.Bind

#print axioms Inv02FIdentity.Bind.volume_eq_pi
#print axioms Inv02FIdentity.Bind.volume_integrable
#print axioms Inv02FIdentity.Bind.truncated_volume
#print axioms Inv02FIdentity.Bind.area_lower_bound
#print axioms Inv02FIdentity.Bind.area_unbounded
#print axioms Inv02FIdentity.Bind.slope_sq

open Lean Elab Command in
#eval show CommandElabM Unit from do
  let env ← getEnv
  logInfo m!"INV02F-KERNEL {Lean.versionString}"
  for n in [`GabrielHorn.volume_eq_pi, `GabrielHorn.volume_integrable, `GabrielHorn.truncated_volume, `GabrielHorn.area_lower_bound, `GabrielHorn.area_unbounded, `GabrielHorn.slope_sq] do
    match env.find? n with
    | none =>
      let j := Json.mkObj [("decl", Json.str n.toString), ("present", Json.bool false)]
      logInfo m!"INV02F-EXPORT {j.compress}"
    | some ci =>
      let deps := ci.type.getUsedConstants.filter (fun c => (env.getModuleIdxFor? c).isNone)
      let j := Json.mkObj [("decl", Json.str n.toString), ("present", Json.bool true),
        ("type", Json.str (Inv02FIdentity.ser ci.type)),
        ("local_type_deps", Json.arr (deps.map (fun c => Json.str c.toString)))]
      logInfo m!"INV02F-EXPORT {j.compress}"

#print axioms GabrielHorn.volume_eq_pi
#print axioms GabrielHorn.volume_integrable
#print axioms GabrielHorn.truncated_volume
#print axioms GabrielHorn.area_lower_bound
#print axioms GabrielHorn.area_unbounded
#print axioms GabrielHorn.slope_sq
