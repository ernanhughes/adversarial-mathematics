# Haraux's contradiction: two clocks, two questions

**Status: historical_verified_correspondence_pending.** Historical evidence imported and verified: the recorded run's files match their pinned manifest byte for byte. No kernel was run in this execution; any fresh computation is reported separately. The correspondence awaits the author's approval.

Investigation `P03-HARAUX`, run `20261113T232711Z-ca0a4a56` (2026-11-13T23:27:19Z).
Rendered from `result.json` sha256 `2dbcfb9946758889509e3b8f54a9534a8f3f64351c68541def200d8cede00704`.
Claim contract version 1, sha256 `73c223c0f47584ea50bd6b8e0c5f9e859105deae580e0ecc1a81fec4189c6c55` (draft_pending_author_review).

## The claim

> In the Lorentz model of the paper's scenario, the paper's two collision times T1 = D/(c + v) and T2 = D/c both end at the meeting event but start from different events, so their difference is not a contradiction; the three properties the paper names hold together in one Lorentz model.

Attributed to A. Haraux, 'A Mathematical Contradiction in the Special Theory of Relativity', Qeios, version 2 (2 April 2024), DOI 10.32388/MFHAG1.2. The paper is pinned by hash and its signs were read from the rendered page. The reconstruction of its argument (MATH-INV-02) is ours and awaits human review. The author's public reply to a review is an informal concession, not a retraction; version 2 still claims a contradiction.

How we read it:

- The question is whether the derivation shows that the mathematics of special relativity contradicts itself. Whether special relativity describes the world is not the question.
- The kernel-checked part is MATH-INV-02's: 84 authorized declarations (42 in Lean, 42 in Rocq) accepted under the identity contract in the 02F run, with 168 pre-registered mutation decisions. That run is imported here as historical evidence; it is not re-executed.
- The fresh part is an exact computation of the event ledger at one speed, which re-derives T1, T2 and the gap between their start events.

## Historical evidence imported

This part of the investigation was run earlier, by its own procedure, outside this runner. **No kernel was run in this execution.** The runner imported the recorded run read-only and checked that every file matches the manifest pinned in the claim contract, so the evidence below is the original evidence, unaltered. It is not a fresh execution, and it is never relabelled as one.

### `inv02f-run2`: MATH-INV-02F, run 2 on the pinned image: the repaired identity check over all 84 authorized declarations.

- Directory: `experiments/investigations/math-inv-02/kernel-runs/2026-11-13-02f-run2`
- Manifest `SHA256SUMS` sha256 `6fb025d5423238627552a6cd0c8c0db1c916ae171a7cb5fd2913728ff7442f62`
- Result: 78 recorded files match the pinned manifest (as pinned)

As recorded at the time:

- run: 2026-11-13, MATH-INV-02F, pinned math-env image
- investigation gate: passed: 84 declarations accepted under the identity contract, both negative controls rejected mathematically, 168 mutation decisions as pre-registered, no unsafe acceptance
- repository gate: failed only on 14 known failures in tests/test_math_val01_p10a.py, an unrelated legacy validation suite; no unexpected failures

Read from the record's own summary:

- `image_id`: sha256:740060851014b4781fe54d8b08aaa5a2d36c35400fd0064d1944aebc3d740bda
- `run_ids.run1`: 058dc7d8-2a59-4186-9504-2a0457b1ae69
- `run_ids.run2`: bfa77c87-77e8-4f03-ab99-c2e07c80a802
- `registry_sha256`: a74c55a873388e6d4ce8a9c52f0bfdf57b49414cdc39ba5ebc1ea85744fb9b1e
- `gates.investigation`: passed
- `gates.repository`: failed
- `full_suite.unexpected_failures`: []
- `source_commit`: af502e0edc094d37d56a7d6afaaa59a673a6a3b2

## Pinned inputs

The paper, our reconstruction and the reader ledger are frozen.

| File | sha256 (first 16) | Pin |
| --- | --- | --- |
| `docs/research/math-inv-02/sources/files/haraux-2024-MFHAG1.2-v2.pdf` | `6c9d14ced12bb9d2` | matches |
| `docs/research/math-inv-02/MATH-INV-02-ARGUMENT-RECONSTRUCTION.md` | `7c6b9f402a99d1f6` | matches |
| `experiments/investigations/math-inv-02/reader_events.py` | `11f2214c72e9b322` | matches |

## What was checked

| | Statement | Computation or record |
| --- | --- | --- |
| P03-P01 | MATH-INV-02's event ledger, separations, proper time and the claim-exact theorems: kernel-checked in Lean and Rocq on the pinned image, with failure controls and mutation decisions as registered (02F run 2). | recorded run imported, verified |
| P03-P02 | At v = 3/5 (c = D = 1): T1 = 5/8 from the emission E, T2 = 1 from M's event on slice s*, and the start events are 3/8 apart in S-time. | agrees (Python (exact rational event ledger)) |
| P03-P03 | T2 = D/c whatever the speed, and the emission and M's position at S-time 0 are not simultaneous in M's frame. | agrees (Python (exact rational event ledger)) |

No proof kernel is run in this execution. The kernel evidence, where there is any, is the imported record above.

## Failure controls

A check that cannot fail proves nothing. Each control changes one thing and must be rejected, at the place that was changed.

| Control | What it tests | Observed | |
| --- | --- | --- | --- |
| `claim-same-start` | Assert the paper's final step, that T1 and T2 time the same interval: the computation must refuse it. | exit 1, verdict different_start_events | as expected |

## What the evidence corresponds to

MATH-INV-02's formal statements and computations encode our reconstruction of the paper's scenario and derivation (MATH-INV-02-ARGUMENT-RECONSTRUCTION). The correspondence to approve is that the reconstruction reads the paper correctly.

The 02F approval packet (APPROVAL-PACKET.md in the imported run) is the detailed correspondence record; its status is PENDING AUTHOR APPROVAL.

Correspondence `P03-CORR-01`: **pending_author_approval** (0 valid approvals). Approval is recorded only in approvals.json, only by a 'user' or 'human' reviewer. A machine run never approves.

## What this establishes

- MATH-INV-02F's recorded kernel evidence is present and unaltered, and a fresh exact computation reproduces the chapter's central numbers: the two times start from different events.

## What it does not establish

- Anything about whether special relativity describes the physical world.
- That our reconstruction reads the paper correctly: that is the correspondence, pending.
- A fresh kernel execution: the kernel evidence is imported, verified byte for byte, not re-run. Re-running it means the full MATH-INV-02F procedure (run_02f.sh), which is outside the reader workflow.
- A refutation of the author, who has informally conceded in a public comment but not retracted the paper.

## Sources

- A. Haraux, Qeios (2024), DOI 10.32388/MFHAG1.2, version 2 *(pinned by hash)*
- MATH-INV-02 records 02A to 02F, experiments/investigations/math-inv-02/ *(project records)*

## Run record

- Toolchain pinned: **yes** (image `sha256:740060851014b4781fe54d8b08aaa5a2d36c35400fd0064d1944aebc3d740bda`)
- Python 3.13.9, SymPy 1.14.0
- Source commit `1f9158ec74d8d594d3075ae47dde43491731dc9b` (1 tracked files reported modified by git, but none differs in content once file modes and line endings are ignored)
- Checked sources and contract byte-identical to that commit: **yes**

Reproduce with the engine command `math-engine proof haraux`, run inside the math-env image for a pinned result. Check this directory with `math-engine proof haraux --verify <dir>`. The image's own entry point, `docker run --rm math-env proof haraux`, is the intended reader command once it has been smoke-tested in a rebuilt image.
