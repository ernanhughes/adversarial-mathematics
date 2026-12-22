# Tutorial: n³ − n is divisible by 6, and a generalization that fails

> **Tutorial.** This is a worked example for Part III, chapter 9. It is not one of the book's eight investigations, and no approval of its correspondence is sought.

**Status: kernel_checked_correspondence_pending.** Kernel-checked on the pinned toolchain. The correspondence between the claim and the formal statements awaits the author's approval, so no formal finding is attached yet.

Investigation `T1-CUBE-TUTORIAL`, run `20261114T001509Z-429adb22` (2026-11-14T00:15:26Z).
Rendered from `result.json` sha256 `a8647204155b2038f5aaf78425f49509176c56df9d5e728087fa11edb5892af4`.
Claim contract version 1, sha256 `3d4099443b4aeffebbb7ec8a5cc8c969cf4f5edd946e408e5a68551c4f18b8d4` (tutorial_demonstration).

## The claim

> For every natural number n, 6 divides n³ − n. The tempting generalization, that k divides nᵏ − n for every k ≥ 1 and every n, is false.

Attributed to A standard exercise in elementary number theory, chosen for Part III, chapter 9. Not a historical claim: no source is being checked. The tutorial checks a textbook fact; there is no historical wording to transcribe.

How we read it:

- n and k range over the natural numbers 0, 1, 2, …; n³ − n is never negative, since n³ ≥ n.
- 'Divides' has its usual meaning: a divides b when b = a·c for some natural number c.
- The generalization holds when k is prime (Fermat's little theorem) and fails for some composite k; one counterexample refutes it.

## What was checked

| | Statement | Lean (core) | Rocq | Computation or record |
| --- | --- | --- | --- | --- |
| T1-P01 | 6 divides n³ − n for every natural number n. | accepted | — | agrees (Python (exact integer arithmetic), `--up-to 10000`) |
| T1-P02 | 4 does not divide 2⁴ − 2 = 14. | accepted | — | agrees (Python (exact integer arithmetic), `--up-to 10000`) |
| T1-P03 | Not every k ≥ 1 divides nᵏ − n for every n. | accepted | — | agrees (Python (exact integer arithmetic), `--up-to 10000`) |
| T1-P04 | 3 divides n³ − n for every n: a prime case, one reason the generalization is tempting. | accepted | — | — |

"Accepted" means four things together: the file compiled, the declaration exists, the kernel accepted it *as the statement written in the contract* (not merely under the same name), and it uses no axioms beyond the allowed set (no `sorryAx`, no `native_decide`).

## Failure controls

A check that cannot fail proves nothing. Each control changes one thing and must be rejected, at the place that was changed.

| Control | What it tests | Observed | |
| --- | --- | --- | --- |
| `lean-wrong-modulus` | 12 does not divide 2³ − 2 = 6; the proof must not go through. Lean reports the failure where the case analysis stops working, a few lines below the statement, hence the window of 8. | rejected at the mutation | as expected |
| `lean-wrong-witness` | 7 does divide 14, so the claim that it does not is false; the kernel must refuse it. | rejected at the mutation | as expected |
| `lean-prime-witness` | k = 3 is prime and 3 divides 2³ − 2 = 6, so it is no counterexample; the refutation must not go through. | rejected at the mutation | as expected |
| `lean-binding-wrong-statement` | The identity check must refuse to attach the theorem to a stronger statement. | binding refused | as expected |
| `compute-claim-all-k` | Assert the generalization: the computation must refuse it and name the counterexample. | exit 1, verdict claim_holds_generalization_refuted | as expected |

## Identity record

| System | Declaration | Type fingerprint (first 16) | Axioms |
| --- | --- | --- | --- |
| Lean (core) | `CubeTutorial.six_dvd_cube_sub` | `1b1854ad83db4ee3` | propext |
| Lean (core) | `CubeTutorial.four_not_dvd` | `37414551e64d5158` | propext |
| Lean (core) | `CubeTutorial.generalization_false` | `415582ed999e57d7` | propext |
| Lean (core) | `CubeTutorial.three_dvd_cube_sub` | `2ac15c57188fbba3` | propext |

## What the formal statement corresponds to

T1-P01 is the claim, with n over ℕ and Lean's truncated subtraction, which agrees with ordinary subtraction here because n³ ≥ n. T1-P03 is the negation of the generalization (with k ≥ 1), and T1-P02 is its witness k = 4, n = 2.

Single kernel (core Lean 4.35, no Mathlib). This is a tutorial: its correspondence is for the reader to judge, and no approval is sought.

Correspondence `T1-CORR-01`: **pending_author_approval** (0 valid approvals). Approval is recorded only in approvals.json, only by a 'user' or 'human' reviewer. A machine run never approves.

## What this establishes

- 6 divides n³ − n for every natural number n, kernel-checked in Lean.
- The generalization 'k divides nᵏ − n for every k ≥ 1' is false: k = 4, n = 2 is a counterexample, kernel-checked and found independently by exact computation.

## What it does not establish

- For which k the generalization does hold. The primes do (Fermat's little theorem); so do some composite k, the Carmichael numbers such as 561. None of this is checked here.
- Anything beyond the tutorial: this investigation is a worked example for Part III, chapter 9, not one of the book's eight investigations, and no approval of its correspondence is sought.

## Sources

- Fermat's little theorem and Carmichael numbers: any elementary number theory text *(cited, not checked)*

## Run record

- Toolchain pinned: **yes** (image `sha256:740060851014b4781fe54d8b08aaa5a2d36c35400fd0064d1944aebc3d740bda`)
- Lean: Lean (version 4.35.0, x86_64-unknown-linux-gnu, commit eb6cafb7290e8bd5f2937522d8d804f58f02bafc, Release)
- Rocq: The Rocq Prover, version 9.0.1
- Python 3.13.9, SymPy 1.14.0
- Source commit `17d01d5bfbfba79acf75ef6199ae7d45c9cb51c4` (1 tracked files reported modified by git, but none differs in content once file modes and line endings are ignored)
- Checked sources and contract byte-identical to that commit: **yes**

Reproduce with the engine command `math-engine proof cube-tutorial`, run inside the math-env image for a pinned result. Check this directory with `math-engine proof cube-tutorial --verify <dir>`. The image's own entry point, `docker run --rm math-env proof cube-tutorial`, is the intended reader command once it has been smoke-tested in a rebuilt image.
