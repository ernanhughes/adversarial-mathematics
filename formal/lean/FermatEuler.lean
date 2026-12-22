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
