# Step 1 towards Abel's series: the finite cosine sum

**Status: kernel_checked_correspondence_pending.** Kernel-checked on the pinned toolchain. The Lean/Rocq correspondence awaits the author's approval, so no formal finding is attached yet.

Investigation `N2-ABEL-F1`, run `20261113T133159Z-2e4aa81c` (2026-11-13T13:32:52Z).
Rendered from `result.json` sha256 `9309d4ac2c86d2410e5f6069d7b7dc99178d807fe0094b9dbd38e1747c063b94`.
Claim contract version 1, sha256 `7f9de3e565b397c59cffa61fd961f2269a11a60c622de56a3c2840afab876d4d` (draft_pending_author_review).

## The claim

> For every natural number N and real t with sin(t/2) ≠ 0: cos t + cos 2t + … + cos Nt = sin((N + 1/2) t) / (2 sin(t/2)) − 1/2.

Attributed to the classical proof in N2-CAUCHY-01 §4, Step 1 (a standard identity; not attributed to Abel or Cauchy). This is a modern finite identity used as a building block, not a historical claim; there is no source wording to transcribe.

How we read it:

- The sum is over n = 1, …, N; for N = 0 it is empty and both sides are 0.
- The domain condition sin(t/2) ≠ 0 excludes exactly t ∈ 2πℤ, where the right-hand side is undefined.
- Finite identity only: nothing about limits, integrals or convergence is claimed.

## What was checked

| | Statement | Lean + Mathlib | Rocq | Computation |
| --- | --- | --- | --- | --- |
| N2-F1-P01 | Closed form of the finite cosine sum, for sin(t/2) ≠ 0. | accepted | — | agrees |
| N2-F1-P02 | The same identity multiplied by 2 sin(t/2): valid for every real t. | accepted | — | — |

"Accepted" means four things together: the file compiled, the declaration exists, the kernel accepted it *as the statement written in the contract* (not merely under the same name), and it uses no axioms beyond the allowed set (no `sorryAx`, no `native_decide`).

## Failure controls

A check that cannot fail proves nothing. Each control changes one thing and must be rejected, at the place that was changed.

| Control | What it tests | Observed | |
| --- | --- | --- | --- |
| `lean-wrong-coefficient` | With constant 1/3 instead of 1/2 the identity is false; the kernel must refuse it. | rejected at the mutation | as expected |
| `lean-wrong-lower-bound` | Starting the sum at n = 0 adds cos 0 = 1; the identity is then false. | rejected at the mutation | as expected |
| `lean-wrong-upper-bound` | N + 3/2 is the closed form for the sum up to N + 1, not N; the kernel must refuse the shifted bound. | rejected at the mutation | as expected |
| `lean-binding-wrong-statement` | The identity check must refuse to attach the theorem to a different statement. | binding refused | as expected |
| `compute-wrong-constant` | The numerical check must detect the wrong constant. | exit 1, verdict identity_fails | as expected |

## Identity record

| System | Declaration | Type fingerprint (first 16) | Axioms |
| --- | --- | --- | --- |
| Lean + Mathlib | `AbelF1.cos_sum_closed` | `3bb92419067842e0` | propext, Classical.choice, Quot.sound |
| Lean + Mathlib | `AbelF1.two_sin_mul_cos_sum` | `a3bf885ecbf08606` | propext, Classical.choice, Quot.sound |

## What the formal statement corresponds to

N2-F1-P01 is the mathematical statement verbatim: Finset.Icc 1 N is {1, …, N}, the casts are the inclusion ℕ → ℝ, and the hypothesis is the stated domain condition.

Single kernel (Lean + Mathlib). No Rocq counterpart is claimed for this stage.

Correspondence `N2-F1-CORR-01`: **pending_author_approval** (0 valid approvals). Approval is recorded only in approvals.json, only by a 'user' or 'human' reviewer. A machine run never approves.

## What this establishes

- The finite cosine-sum identity (Step 1 of the classical proof of Abel's series), kernel-checked in Lean with Mathlib, with its exact domain; independently confirmed numerically at 50 digits.

## What it does not establish

- Anything about the infinite series: Steps 2–5 (integration, the oscillating-integral estimate, convergence, the discontinuity) are not formalized.
- Anything historical: Abel did not state this identity; it belongs to the modern reconstruction.
- A Rocq check: this stage is single-kernel.

## Sources

- docs/research/book-proofs/N2-CAUCHY-01.md, §4 Step 1 and §6 stage F1. *(internal)*

## Run record

- Toolchain pinned: **yes** (image `sha256:740060851014b4781fe54d8b08aaa5a2d36c35400fd0064d1944aebc3d740bda`)
- Lean: Lean (version 4.35.0, x86_64-unknown-linux-gnu, commit eb6cafb7290e8bd5f2937522d8d804f58f02bafc, Release)
- Rocq: The Rocq Prover, version 9.0.1
- Python 3.13.9, SymPy 1.14.0
- Source commit `88e436aaed9e5056ff38dd77a7e0f05290093edd` (**4 tracked files differ in content from the commit**)
- Checked sources and contract byte-identical to that commit: **no: `experiments/investigations/n2-abel-f1/investigation.json`, `formal/lean/AbelF1CosSum.lean`**

Reproduce with the engine command `math-engine proof abel-f1`, run inside the math-env image for a pinned result. Check this directory with `math-engine proof abel-f1 --verify <dir>`. The image's own entry point, `docker run --rm math-env proof abel-f1`, is the intended reader command once it has been smoke-tested in a rebuilt image.
