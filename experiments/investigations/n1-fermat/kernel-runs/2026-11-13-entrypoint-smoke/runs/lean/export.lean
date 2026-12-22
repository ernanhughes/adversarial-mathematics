import Mathlib

/-!
# N1-FERMAT-01: Fermat's claim about `2 ^ (2 ^ n) + 1`, and Euler's divisor 641

Claim contract: `experiments/investigations/n1-fermat/investigation.json`.

Fermat (1640) believed every number `2 ^ (2 ^ n) + 1` is prime. The first five
are. Euler (E26, 1732) found that the sixth, `2 ^ 32 + 1`, is divisible by 641.

Every statement below is written out in full, without local definitions, so
that the statement the kernel checks is the statement in the claim contract.
The proofs use `decide` (evaluation by the kernel) and `norm_num`; nothing is
trusted from outside the kernel.
-/

namespace FermatEuler

/-- Our numbers are Mathlib's Fermat numbers. -/
theorem fermat_number_def (n : ℕ) : Nat.fermatNumber n = 2 ^ (2 ^ n) + 1 := rfl

/-- Fermat's evidence: the first five are prime (3, 5, 17, 257, 65537). -/
theorem first_five_prime :
    Nat.Prime (2 ^ (2 ^ 0) + 1) ∧ Nat.Prime (2 ^ (2 ^ 1) + 1) ∧
      Nat.Prime (2 ^ (2 ^ 2) + 1) ∧ Nat.Prime (2 ^ (2 ^ 3) + 1) ∧
        Nat.Prime (2 ^ (2 ^ 4) + 1) := by
  norm_num

/-- The sixth number, for n = 5. -/
theorem fifth_value : (2 : ℕ) ^ (2 ^ 5) + 1 = 4294967297 := by decide

/-- Euler's factorization. -/
theorem euler_factorization : (2 : ℕ) ^ (2 ^ 5) + 1 = 641 * 6700417 := by decide

/-- Euler's divisor. -/
theorem euler_divisor : 641 ∣ (2 : ℕ) ^ (2 ^ 5) + 1 := ⟨6700417, by decide⟩

/-- The other factor is prime too, so the factorization is complete. -/
theorem cofactor_prime : Nat.Prime 6700417 := by norm_num

/-- Fermat's claim is false. -/
theorem fermat_claim_false : ¬ ∀ n : ℕ, Nat.Prime (2 ^ (2 ^ n) + 1) := by
  intro h
  rcases (h 5).eq_one_or_self_of_dvd 641 euler_divisor with h1 | h2
  · exact absurd h1 (by decide)
  · exact absurd h2 (by decide)

end FermatEuler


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
def fermat_claim_false : Prop := ¬ ∀ n : ℕ, Nat.Prime (2 ^ (2 ^ n) + 1)
def euler_divisor : Prop := 641 ∣ (2 : ℕ) ^ (2 ^ 5) + 1
def euler_factorization : Prop := (2 : ℕ) ^ (2 ^ 5) + 1 = 641 * 6700417
def fifth_value : Prop := (2 : ℕ) ^ (2 ^ 5) + 1 = 4294967297
def first_five_prime : Prop := Nat.Prime (2 ^ (2 ^ 0) + 1) ∧ Nat.Prime (2 ^ (2 ^ 1) + 1) ∧ Nat.Prime (2 ^ (2 ^ 2) + 1) ∧ Nat.Prime (2 ^ (2 ^ 3) + 1) ∧ Nat.Prime (2 ^ (2 ^ 4) + 1)
def cofactor_prime : Prop := Nat.Prime 6700417
def fermat_number_def : Prop := ∀ (n : ℕ), Nat.fermatNumber n = 2 ^ (2 ^ n) + 1
end Inv02FIdentity.Spec

namespace Inv02FIdentity.Bind
theorem fermat_claim_false : Inv02FIdentity.Spec.fermat_claim_false := @FermatEuler.fermat_claim_false
theorem euler_divisor : Inv02FIdentity.Spec.euler_divisor := @FermatEuler.euler_divisor
theorem euler_factorization : Inv02FIdentity.Spec.euler_factorization := @FermatEuler.euler_factorization
theorem fifth_value : Inv02FIdentity.Spec.fifth_value := @FermatEuler.fifth_value
theorem first_five_prime : Inv02FIdentity.Spec.first_five_prime := @FermatEuler.first_five_prime
theorem cofactor_prime : Inv02FIdentity.Spec.cofactor_prime := @FermatEuler.cofactor_prime
theorem fermat_number_def : Inv02FIdentity.Spec.fermat_number_def := @FermatEuler.fermat_number_def
end Inv02FIdentity.Bind

#print axioms Inv02FIdentity.Bind.fermat_claim_false
#print axioms Inv02FIdentity.Bind.euler_divisor
#print axioms Inv02FIdentity.Bind.euler_factorization
#print axioms Inv02FIdentity.Bind.fifth_value
#print axioms Inv02FIdentity.Bind.first_five_prime
#print axioms Inv02FIdentity.Bind.cofactor_prime
#print axioms Inv02FIdentity.Bind.fermat_number_def

open Lean Elab Command in
#eval show CommandElabM Unit from do
  let env ← getEnv
  logInfo m!"INV02F-KERNEL {Lean.versionString}"
  for n in [`FermatEuler.fermat_claim_false, `FermatEuler.euler_divisor, `FermatEuler.euler_factorization, `FermatEuler.fifth_value, `FermatEuler.first_five_prime, `FermatEuler.cofactor_prime, `FermatEuler.fermat_number_def] do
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

#print axioms FermatEuler.fermat_claim_false
#print axioms FermatEuler.euler_divisor
#print axioms FermatEuler.euler_factorization
#print axioms FermatEuler.fifth_value
#print axioms FermatEuler.first_five_prime
#print axioms FermatEuler.cofactor_prime
#print axioms FermatEuler.fermat_number_def
