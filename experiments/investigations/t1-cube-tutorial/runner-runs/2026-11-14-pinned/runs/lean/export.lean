/-
  Tutorial investigation T1 (Part III, chapter 9): not one of the book's
  eight investigations. Core Lean only: no Mathlib is imported. `import Lean`
  is needed by the runner's identity footer, not by the proofs.

  Claim: for every natural number n, 6 divides n³ − n.
  Tempting generalization: for every k ≥ 1 and every n, k divides nᵏ − n.
  It holds for k = 1, 2, 3, 5, 7, … but fails at k = 4, n = 2.
-/
import Lean

namespace CubeTutorial

/-- T1-P01: 6 divides n³ − n for every natural number n. -/
theorem six_dvd_cube_sub (n : Nat) : 6 ∣ n ^ 3 - n := by
  apply Nat.dvd_of_mod_eq_zero
  apply Nat.sub_mod_eq_zero_of_mod_eq
  rw [Nat.pow_mod]
  have h : n % 6 < 6 := Nat.mod_lt _ (by decide)
  generalize n % 6 = r at h ⊢
  revert r
  decide

/-- T1-P02: the witness. 2⁴ − 2 = 14, and 4 does not divide 14. -/
theorem four_not_dvd : ¬ 4 ∣ 2 ^ 4 - 2 := by decide

/-- T1-P03: the generalization is false. -/
theorem generalization_false : ¬ ∀ k n : Nat, 1 ≤ k → k ∣ n ^ k - n :=
  fun h => four_not_dvd (h 4 2 (by decide))

/-- T1-P04: the prime case k = 3, one reason the generalization is tempting. -/
theorem three_dvd_cube_sub (n : Nat) : 3 ∣ n ^ 3 - n := by
  apply Nat.dvd_of_mod_eq_zero
  apply Nat.sub_mod_eq_zero_of_mod_eq
  rw [Nat.pow_mod]
  have h : n % 3 < 3 := Nat.mod_lt _ (by decide)
  generalize n % 3 = r at h ⊢
  revert r
  decide

end CubeTutorial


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
def six_dvd_cube_sub : Prop := ∀ n : Nat, 6 ∣ n ^ 3 - n
def four_not_dvd : Prop := ¬ 4 ∣ 2 ^ 4 - 2
def generalization_false : Prop := ¬ ∀ k n : Nat, 1 ≤ k → k ∣ n ^ k - n
def three_dvd_cube_sub : Prop := ∀ n : Nat, 3 ∣ n ^ 3 - n
end Inv02FIdentity.Spec

namespace Inv02FIdentity.Bind
theorem six_dvd_cube_sub : Inv02FIdentity.Spec.six_dvd_cube_sub := @CubeTutorial.six_dvd_cube_sub
theorem four_not_dvd : Inv02FIdentity.Spec.four_not_dvd := @CubeTutorial.four_not_dvd
theorem generalization_false : Inv02FIdentity.Spec.generalization_false := @CubeTutorial.generalization_false
theorem three_dvd_cube_sub : Inv02FIdentity.Spec.three_dvd_cube_sub := @CubeTutorial.three_dvd_cube_sub
end Inv02FIdentity.Bind

#print axioms Inv02FIdentity.Bind.six_dvd_cube_sub
#print axioms Inv02FIdentity.Bind.four_not_dvd
#print axioms Inv02FIdentity.Bind.generalization_false
#print axioms Inv02FIdentity.Bind.three_dvd_cube_sub

open Lean Elab Command in
#eval show CommandElabM Unit from do
  let env ← getEnv
  logInfo m!"INV02F-KERNEL {Lean.versionString}"
  for n in [`CubeTutorial.six_dvd_cube_sub, `CubeTutorial.four_not_dvd, `CubeTutorial.generalization_false, `CubeTutorial.three_dvd_cube_sub] do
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

#print axioms CubeTutorial.six_dvd_cube_sub
#print axioms CubeTutorial.four_not_dvd
#print axioms CubeTutorial.generalization_false
#print axioms CubeTutorial.three_dvd_cube_sub
