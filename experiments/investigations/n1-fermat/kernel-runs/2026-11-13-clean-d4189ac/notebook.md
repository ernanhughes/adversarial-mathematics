# Fermat's primes and Euler's 641

**Status: kernel_checked_correspondence_pending.** Kernel-checked on the pinned toolchain. The Lean/Rocq correspondence awaits the author's approval, so no formal finding is attached yet.

Investigation `N1-FERMAT-01`, run `20261113T121659Z-e91fdfcd` (2026-11-13T12:17:55Z).
Rendered from `result.json` sha256 `892169a228d42bedbabaf0dd4baf83d332408a93596c9b683cd702ca1448eed6`.
Claim contract version 1, sha256 `ef384bbfd65f8bdaca0f466cb252a855dc3b9e2578fcb24b83a69eb4d71d0704` (draft_pending_author_review).

## The claim

> For every natural number n, the number 2^(2^n) + 1 is prime.

Attributed to Pierre de Fermat, letter to Frénicle, 1640. Fermat wrote that he was 'quasi persuadé' (almost convinced) that every 2^(2^n)+1 is prime. That phrase is known to us only from secondary sources, which quote the 1640 letter to Frénicle. The primary transcription from Œuvres de Fermat II (Tannery and Henry, 1894) is outstanding.

How we read it:

- n ranges over 0, 1, 2, ...: the numbers are 3, 5, 17, 257, 65537, 4294967297, ...
- 'Prime' has its usual meaning: a natural number greater than 1 whose only divisors are 1 and itself.
- The claim is universal. One composite value refutes it, and the true cases n = 0..4 do not support it beyond themselves.

## The evidence Fermat had, and the next number

| n | 2^(2^n) + 1 | |
| --- | --- | --- |
| 0 | 3 | prime |
| 1 | 5 | prime |
| 2 | 17 | prime |
| 3 | 257 | prime |
| 4 | 65537 | prime |
| 5 | 4294967297 | **composite**: 641 × 6700417 |

The values and primality marks come from the independent computation (Python 3.13.9, SymPy 1.14.0).

## Euler's witness

$$2^{32} + 1 = 4294967297 = 641 \times 6700417.$$

The remainder of 4294967297 on division by 641 is 0. Since 1 < 641 < 4294967297, the number has a divisor other than 1 and itself, so it is not prime, and the universal claim fails at n = 5. A universal claim needs to fail only once, so the five prime cases before it do not rescue it.

## What was checked

| | Statement | Lean + Mathlib | Rocq | Computation |
| --- | --- | --- | --- | --- |
| N1-P01 | Not every number 2^(2^n) + 1 is prime. | accepted | accepted | — |
| N1-P02 | 641 divides 2^(2^5) + 1. | accepted | accepted | agrees |
| N1-P03 | 2^(2^5) + 1 = 641 × 6700417. | accepted | accepted | agrees |
| N1-P04 | 2^(2^5) + 1 = 4294967297. | accepted | accepted | agrees |
| N1-P05 | The first five numbers, 3, 5, 17, 257 and 65537, are prime: Fermat's evidence. | accepted | — | agrees |
| N1-P06 | 6700417 is prime, so 641 × 6700417 is the complete factorization. | accepted | — | agrees |
| N1-P07 | The numbers here are Mathlib's Fermat numbers. | accepted | — | — |

"Accepted" means four things together: the file compiled, the declaration exists, the kernel accepted it *as the statement written in the contract* (not merely under the same name), and it uses no axioms beyond the allowed set (no `sorryAx`, no `native_decide`).

## Failure controls

A check that cannot fail proves nothing. Each control changes one thing and must be rejected, at the place that was changed.

| Control | What it tests | Observed | |
| --- | --- | --- | --- |
| `lean-wrong-divisor` | 643 is not a divisor; the kernel must refuse the claim that it is. | rejected at the mutation | as expected |
| `lean-wrong-cofactor` | A factorization off by 2 must be refused. | rejected at the mutation | as expected |
| `lean-wrong-index` | Euler's witness works for n = 5, not n = 4 (65537 is prime). | rejected at the mutation | as expected |
| `rocq-wrong-divisor` | 643 is not a divisor; the kernel must refuse the claim that it is. | rejected at the mutation | as expected |
| `rocq-wrong-cofactor` | A factorization off by 2 must be refused. | rejected at the mutation | as expected |
| `rocq-wrong-index` | Euler's witness works for n = 5, not n = 4. | rejected at the mutation | as expected |
| `lean-binding-wrong-statement` | The identity check must refuse to attach the theorem to a different statement. | binding refused | as expected |
| `rocq-binding-wrong-statement` | The identity check must refuse to attach the theorem to a different statement. | binding refused | as expected |
| `compute-wrong-divisor` | The computation must report a non-divisor as one. | exit 1, verdict not_established | as expected |

## Identity record

| System | Declaration | Type fingerprint (first 16) | Axioms |
| --- | --- | --- | --- |
| Lean + Mathlib | `FermatEuler.fermat_claim_false` | `3d1126e3fda7b7a8` | propext |
| Lean + Mathlib | `FermatEuler.euler_divisor` | `f3fe7e0294e8b90f` | propext |
| Lean + Mathlib | `FermatEuler.euler_factorization` | `67d7c33753788f95` | propext |
| Lean + Mathlib | `FermatEuler.fifth_value` | `74f0b07301e13496` | propext |
| Lean + Mathlib | `FermatEuler.first_five_prime` | `b814b1695a1e4090` | propext, Classical.choice, Quot.sound |
| Lean + Mathlib | `FermatEuler.cofactor_prime` | `6be247331558e537` | propext, Classical.choice, Quot.sound |
| Lean + Mathlib | `FermatEuler.fermat_number_def` | `1f4b0a4f7acbed31` | propext |
| Rocq | `N1.FermatEuler.fermat_claim_false` | `c1c2b33dd20f00c8` | none |
| Rocq | `N1.FermatEuler.euler_divisor` | `f1979d8beeb47588` | none |
| Rocq | `N1.FermatEuler.euler_factorization` | `7934da992569afae` | none |
| Rocq | `N1.FermatEuler.fifth_value` | `4e969de577810ff9` | none |

## Do Lean and Rocq say the same thing?

N1-C01 is refuted exactly when N1-P01 holds: N1-P01 is the negation of the mathematical statement, with n over the natural numbers and 'prime' in its usual sense.

The two kernels state the claim in their own languages: Lean over the natural numbers with Mathlib's `Nat.Prime`, Rocq over the integers with `Znumtheory.prime`. They agree through these bridges:

- **N1-B01** (stated_not_kernel_checked): For a natural number p, Mathlib's Nat.Prime p holds exactly when Rocq's Znumtheory.prime (Z.of_nat p) holds. Lean defines prime as irreducible over ℕ; Rocq defines it as 1 < p with every 1 ≤ k < p coprime to p. Both are the usual notion for p > 1, and both are false for 0 and 1.
- **N1-B02** (stated_not_kernel_checked): Rocq's integer arithmetic (Z.pow with a non-negative exponent, +, *) agrees with Lean's natural-number arithmetic on the values used: Z.of_nat (2 ^ (2 ^ n) + 1) = 2 ^ (2 ^ Z.of_nat n) + 1.
- **N1-B03** (stated_not_kernel_checked): Divisibility: Lean's a ∣ b over ℕ is ∃ c, b = a * c; Rocq's (a | b) over Z is ∃ c, b = c * a. For non-negative values they coincide.

Correspondence `N1-CORR-01`: **pending_author_approval** (0 valid approvals). Approval is recorded only in approvals.json, only by a 'user' or 'human' reviewer. A machine run never approves.

## What this establishes

- Fermat's universal claim is false: 2^32 + 1 = 4294967297 = 641 × 6700417. Two kernels check this independently (Lean with Mathlib, and Rocq), and so does an independent computation.
- One counterexample is decisive for a universal claim; the five true cases do not change that.

## What it does not establish

- Anything about 2^(2^n) + 1 for n > 5. The numbers for n = 5 to 32 are known to be composite (external literature, not checked here). Whether the number for n = 33 is prime is unknown. Whether there are further Fermat primes beyond 65537 is open.
- How Euler found 641. E26 does not say, and later explanations are historians' reconstructions.
- What exactly Fermat wrote, until the primary transcription is done.
- That the Lean and Rocq statements say the same thing. That is the correspondence (N1-CORR-01), which awaits the author's approval.

## Sources

- P. de Fermat, letter to Frénicle, 1640. In P. Tannery and C. Henry (eds), Œuvres de Fermat, vol. II, Correspondance (Paris, 1894). The editors' note on p. 206 identifies it as Fermat's earliest statement of the proposition. *(located; page and wording to be transcribed from the scan)*
- L. Euler, 'Observationes de theoremate quodam Fermatiano aliisque ad numeros primos spectantibus', Commentarii academiae scientiarum Petropolitanae 6 (1738), 103–107; presented 26 September 1732. E26 in the Eneström index; Opera Omnia I.2, 1–5. *(bibliographic data confirmed; the 641 statement confirmed in the Opera Omnia summary and in the translation)*
- J. Bell (translator), 'Observations on a certain theorem of Fermat and on others concerning prime numbers', arXiv:math/0501118 (v3, 2008). *(consulted)*
- W. Keller, 'Prime factors of Fermat numbers' (Fermat factoring status), prothsearch.com. *(to be consulted for the current status of n ≥ 5 at publication time)*

## Run record

- Toolchain pinned: **yes** (image `sha256:740060851014b4781fe54d8b08aaa5a2d36c35400fd0064d1944aebc3d740bda`)
- Lean: Lean (version 4.35.0, x86_64-unknown-linux-gnu, commit eb6cafb7290e8bd5f2937522d8d804f58f02bafc, Release)
- Rocq: The Rocq Prover, version 9.0.1
- Python 3.13.9, SymPy 1.14.0
- Source commit `d4189aca3ca41b354f996b6d8db70aaed2ba8305` (tracked files modified)

Reproduce with the engine command `math-engine proof fermat`, run inside the math-env image for a pinned result. Check this directory with `math-engine proof fermat --verify <dir>`. The image's own entry point, `docker run --rm math-env proof fermat`, is the intended reader command once it has been smoke-tested in a rebuilt image.
