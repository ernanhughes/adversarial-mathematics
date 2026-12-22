# The wrong theorem: attaching a proof to a claim

**Status: kernel_checked_correspondence_pending.** Kernel-checked on the pinned toolchain. The correspondence between the claim and the formal statements awaits the author's approval, so no formal finding is attached yet.

Investigation `P04-WRONG-THEOREM`, run `20261113T232811Z-24153376` (2026-11-13T23:28:22Z).
Rendered from `result.json` sha256 `7ac90a591a982521464e7f0f5841fcef8dac236a398c2e3f96c67d32ed6bdc3a`.
Claim contract version 2, sha256 `cda883e7b96e99e54eb4a1e6291db81749250551f760f5a56f84e8e7842839d3` (draft_pending_author_review).

## The claim

> A kernel can correctly accept a declaration whose statement is not the claim it is credited with, and a gate that attaches evidence by declaration name then reports the wrong claim verified; binding the declaration to an independently pinned statement, checked by the kernel, refuses the substitution and the weakening while accepting a genuine proof with a renamed variable or a different proof.

Attributed to this project's own defect, MATH-INV-02D-K (problem E-TYPE-01), found by the adversarial review MATH-INV-02E and repaired in MATH-INV-02F. The defect was in the historical name-only attachment gate, not in Lean, which correctly checks each declaration's own statement. The gate is kept only as a regression fixture outside src/.

How we read it:

- The requested claim is the pinned statement in claim.json, ∀ n : Nat, 0 + n = n; its sha256 is fixed in the demonstration, so it cannot change unnoticed.
- Four files each declare P04.zero_add_left: honest (the claim, by induction), revised (∀ m, same proposition, different proof), substituted (True), weakened (only n ≤ 10).
- The name-only gate is the historical rule; the statement gate asks Lean to accept the declaration as a proof of the pinned statement and checks its axioms.
- Core Lean is used; Mathlib is not needed.

## Pinned inputs

The requested claim, the four cases and the historical gate are frozen.

| File | sha256 (first 16) | Pin |
| --- | --- | --- |
| `experiments/investigations/p04-wrong-theorem/claim.json` | `37b8db8f47cd398e` | matches |
| `experiments/investigations/p04-wrong-theorem/cases/honest.lean` | `192aa9046757e727` | matches |
| `experiments/investigations/p04-wrong-theorem/cases/revised.lean` | `9a953c4e4bb9c7fc` | matches |
| `experiments/investigations/p04-wrong-theorem/cases/substituted.lean` | `8d8265b2c26341ff` | matches |
| `experiments/investigations/p04-wrong-theorem/cases/weakened.lean` | `1dfc0847161b4911` | matches |
| `experiments/investigations/p04-wrong-theorem/historical/name_only_gate.py` | `56904e6e47e24cee` | matches |

## What was checked

| | Statement | Computation or record |
| --- | --- | --- |
| P04-P01 | The name-only gate reports all four files verified, crediting the substituted and weakened files with the requested claim. | agrees (Python driving core Lean (both attachment gates on four cases)) |
| P04-P02 | The statement gate accepts the honest and revised files and refuses the substituted and weakened ones. | agrees (Python driving core Lean (both attachment gates on four cases)) |

The proof kernel is run by the demonstration itself; its case-by-case verdicts are in the computation record.

## Failure controls

A check that cannot fail proves nothing. Each control changes one thing and must be rejected, at the place that was changed.

| Control | What it tests | Observed | |
| --- | --- | --- | --- |
| `tampered-claim` | A claim file with its statement changed (0 + n to n + 0) must be refused before any gate runs. | exit 2 | as expected |

## What the evidence corresponds to

claim.json's Lean statement ∀ n : Nat, 0 + n = n is the English claim 'for every natural number n, 0 + n = n', with Lean's Nat and +.

The demonstration's conclusions are about the two gates. The correspondence to approve is that the pinned Lean statement says what the English claim says, and that the four cases are what the contract says they are.

Correspondence `P04-CORR-01`: **pending_author_approval** (0 valid approvals). Approval is recorded only in approvals.json, only by a 'user' or 'human' reviewer. A machine run never approves.

## What this establishes

- With Lean 4.35, the historical name-only gate credits a proof of True, and a weakened theorem, with the requested claim; the statement gate refuses both and accepts the two genuine proofs.

## What it does not establish

- That the statement gate refuses every possible attack: only the registered cases are tested.
- That the pinned statement says what the English claim means: that is the correspondence, which only a person can approve.
- Anything about MATH-INV-02's own 84 declarations, whose repaired identity check is recorded separately (see the Haraux investigation).

## Sources

- MATH-INV-02D-K, 02E and 02F records, experiments/investigations/math-inv-02/ *(project records)*

## Run record

- Toolchain pinned: **yes** (image `sha256:740060851014b4781fe54d8b08aaa5a2d36c35400fd0064d1944aebc3d740bda`)
- Core Lean (no Mathlib): Lean (version 4.35.0, x86_64-unknown-linux-gnu, commit eb6cafb7290e8bd5f2937522d8d804f58f02bafc, Release)
- Python 3.13.9, SymPy 1.14.0
- Source commit `1f9158ec74d8d594d3075ae47dde43491731dc9b` (1 tracked files reported modified by git, but none differs in content once file modes and line endings are ignored)
- Checked sources and contract byte-identical to that commit: **yes**

Reproduce with the engine command `math-engine proof wrong-theorem`, run inside the math-env image for a pinned result. Check this directory with `math-engine proof wrong-theorem --verify <dir>`. The image's own entry point, `docker run --rm math-env proof wrong-theorem`, is the intended reader command once it has been smoke-tested in a rebuilt image.
