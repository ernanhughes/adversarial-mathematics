import Mathlib

/-!
# P07 Simpson's paradox: exact rational comparisons

Claim contract: `experiments/investigations/p07-simpson/investigation.json`.

Every rate is written as a fraction of its cell counts, in `ℚ`; nothing is
sampled or rounded. Two published tables:

* Simpson (1951), Table 4 (p. 241): within each sex the treated survive at a
  higher rate, and in the combined table the rates are **equal**. The
  association vanishes; it does not reverse.
* Charig et al. (1986), kidney stones: open surgery (A) succeeds more often for
  small stones and for large stones, yet less often overall. This is a reversal.
-/

namespace SimpsonParadox

/-- Simpson (1951): men, untreated 4 alive of 7, treated 8 alive of 13. -/
theorem simpson_men : (4 : ℚ) / 7 < 8 / 13 := by norm_num

/-- Simpson (1951): women, untreated 2 alive of 5, treated 12 alive of 27. -/
theorem simpson_women : (2 : ℚ) / 5 < 12 / 27 := by norm_num

/-- Simpson (1951): combined, untreated 6 of 12, treated 20 of 40: equal rates. -/
theorem simpson_combined_equal : ((4 : ℚ) + 2) / (7 + 5) = (8 + 12) / (13 + 27) := by
  norm_num

/-- Simpson's own table shows a vanishing association, not a reversal. -/
theorem simpson_not_reversal : ¬ (((8 : ℚ) + 12) / (13 + 27) < (4 + 2) / (7 + 5)) := by
  norm_num

/-- Kidney stones, small: B 234/270 < A 81/87. -/
theorem stones_small : (234 : ℚ) / 270 < 81 / 87 := by norm_num

/-- Kidney stones, large: B 55/80 < A 192/263. -/
theorem stones_large : (55 : ℚ) / 80 < 192 / 263 := by norm_num

/-- Kidney stones, all: A 273/350 < B 289/350, the reversal. -/
theorem stones_combined : ((81 : ℚ) + 192) / (87 + 263) < (234 + 55) / (270 + 80) := by
  norm_num

end SimpsonParadox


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
def simpson_men : Prop := (4 : ℚ) / 7 < 8 / 13
def simpson_women : Prop := (2 : ℚ) / 5 < 12 / 27
def simpson_combined_equal : Prop := ((4 : ℚ) + 2) / (7 + 5) = (8 + 12) / (13 + 27)
def simpson_not_reversal : Prop := ¬ (((8 : ℚ) + 12) / (13 + 27) < (4 + 2) / (7 + 5))
def stones_small : Prop := (234 : ℚ) / 270 < 81 / 87
def stones_large : Prop := (55 : ℚ) / 80 < 192 / 263
def stones_combined : Prop := ((81 : ℚ) + 192) / (87 + 263) < (234 + 55) / (270 + 80)
end Inv02FIdentity.Spec

namespace Inv02FIdentity.Bind
theorem simpson_men : Inv02FIdentity.Spec.simpson_men := @SimpsonParadox.simpson_men
theorem simpson_women : Inv02FIdentity.Spec.simpson_women := @SimpsonParadox.simpson_women
theorem simpson_combined_equal : Inv02FIdentity.Spec.simpson_combined_equal := @SimpsonParadox.simpson_combined_equal
theorem simpson_not_reversal : Inv02FIdentity.Spec.simpson_not_reversal := @SimpsonParadox.simpson_not_reversal
theorem stones_small : Inv02FIdentity.Spec.stones_small := @SimpsonParadox.stones_small
theorem stones_large : Inv02FIdentity.Spec.stones_large := @SimpsonParadox.stones_large
theorem stones_combined : Inv02FIdentity.Spec.stones_combined := @SimpsonParadox.stones_combined
end Inv02FIdentity.Bind

#print axioms Inv02FIdentity.Bind.simpson_men
#print axioms Inv02FIdentity.Bind.simpson_women
#print axioms Inv02FIdentity.Bind.simpson_combined_equal
#print axioms Inv02FIdentity.Bind.simpson_not_reversal
#print axioms Inv02FIdentity.Bind.stones_small
#print axioms Inv02FIdentity.Bind.stones_large
#print axioms Inv02FIdentity.Bind.stones_combined

open Lean Elab Command in
#eval show CommandElabM Unit from do
  let env ← getEnv
  logInfo m!"INV02F-KERNEL {Lean.versionString}"
  for n in [`SimpsonParadox.simpson_men, `SimpsonParadox.simpson_women, `SimpsonParadox.simpson_combined_equal, `SimpsonParadox.simpson_not_reversal, `SimpsonParadox.stones_small, `SimpsonParadox.stones_large, `SimpsonParadox.stones_combined] do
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

#print axioms SimpsonParadox.simpson_men
#print axioms SimpsonParadox.simpson_women
#print axioms SimpsonParadox.simpson_combined_equal
#print axioms SimpsonParadox.simpson_not_reversal
#print axioms SimpsonParadox.stones_small
#print axioms SimpsonParadox.stones_large
#print axioms SimpsonParadox.stones_combined
