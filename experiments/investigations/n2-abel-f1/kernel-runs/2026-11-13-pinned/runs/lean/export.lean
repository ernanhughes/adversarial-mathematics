import Mathlib

/-!
# N2-ABEL-F1: the finite cosine sum (Step 1 of the classical proof)

Claim contract: `experiments/investigations/n2-abel-f1/investigation.json`.

For every natural number `N` and real `t` with `sin (t / 2) ≠ 0`,
`∑_{n=1}^{N} cos (n t) = sin ((N + 1/2) t) / (2 sin (t/2)) - 1/2`.

This is a finite identity only. It is the first of five stages towards Abel's
series (`docs/research/book-proofs/N2-CAUCHY-01.md`, §6); nothing here concerns
limits or convergence.
-/

namespace AbelF1

/-- The identity multiplied out: no division, no hypothesis on `t`. -/
theorem two_sin_mul_cos_sum (N : ℕ) (t : ℝ) :
    2 * Real.sin (t / 2) * ∑ n ∈ Finset.Icc 1 N, Real.cos ((n : ℝ) * t)
      = Real.sin (((N : ℝ) + 1 / 2) * t) - Real.sin (t / 2) := by
  induction N with
  | zero =>
    have hI : Finset.Icc 1 0 = (∅ : Finset ℕ) := by
      first
        | decide
        | rfl
        | exact Finset.Icc_eq_empty (by norm_num)
    have h0 : (((0 : ℕ) : ℝ) + 1 / 2) * t = t / 2 := by push_cast; ring
    rw [hI, Finset.sum_empty, mul_zero, h0, sub_self]
  | succ N ih =>
    rw [Finset.sum_Icc_succ_top (by omega), mul_add, ih]
    push_cast
    have e1 : ((N : ℝ) + 1 + 1 / 2) * t = ((N : ℝ) + 1) * t + t / 2 := by ring
    have e2 : ((N : ℝ) + 1 / 2) * t = ((N : ℝ) + 1) * t - t / 2 := by ring
    rw [e1, e2, Real.sin_add, Real.sin_sub]
    ring

/-- Step 1: the closed form of the finite cosine sum. -/
theorem cos_sum_closed (N : ℕ) (t : ℝ) (ht : Real.sin (t / 2) ≠ 0) :
    ∑ n ∈ Finset.Icc 1 N, Real.cos ((n : ℝ) * t) =
      Real.sin (((N : ℝ) + 1 / 2) * t) / (2 * Real.sin (t / 2)) - 1 / 2 := by
  have h := two_sin_mul_cos_sum N t
  have h2 : (2 : ℝ) * Real.sin (t / 2) ≠ 0 := mul_ne_zero two_ne_zero ht
  rw [eq_sub_iff_add_eq, eq_div_iff h2]
  linear_combination h

end AbelF1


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
def cos_sum_closed : Prop := ∀ (N : ℕ) (t : ℝ) (ht : Real.sin (t / 2) ≠ 0), ∑ n ∈ Finset.Icc 1 N, Real.cos ((n : ℝ) * t) = Real.sin (((N : ℝ) + 1 / 2) * t) / (2 * Real.sin (t / 2)) - 1 / 2
def two_sin_mul_cos_sum : Prop := ∀ (N : ℕ) (t : ℝ), 2 * Real.sin (t / 2) * ∑ n ∈ Finset.Icc 1 N, Real.cos ((n : ℝ) * t) = Real.sin (((N : ℝ) + 1 / 2) * t) - Real.sin (t / 2)
end Inv02FIdentity.Spec

namespace Inv02FIdentity.Bind
theorem cos_sum_closed : Inv02FIdentity.Spec.cos_sum_closed := @AbelF1.cos_sum_closed
theorem two_sin_mul_cos_sum : Inv02FIdentity.Spec.two_sin_mul_cos_sum := @AbelF1.two_sin_mul_cos_sum
end Inv02FIdentity.Bind

#print axioms Inv02FIdentity.Bind.cos_sum_closed
#print axioms Inv02FIdentity.Bind.two_sin_mul_cos_sum

open Lean Elab Command in
#eval show CommandElabM Unit from do
  let env ← getEnv
  logInfo m!"INV02F-KERNEL {Lean.versionString}"
  for n in [`AbelF1.cos_sum_closed, `AbelF1.two_sin_mul_cos_sum] do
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

#print axioms AbelF1.cos_sum_closed
#print axioms AbelF1.two_sin_mul_cos_sum
