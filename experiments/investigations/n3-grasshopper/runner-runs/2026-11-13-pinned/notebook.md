# The AI proof that wasn't finished: auditing the Grasshopper artifact

**Status: historical_verified_correspondence_pending.** Historical evidence imported and verified: the recorded run's files match their pinned manifest byte for byte. No kernel was run in this execution; any fresh computation is reported separately. The correspondence awaits the author's approval.

Investigation `N3-GRASSHOPPER`, run `20261113T232915Z-a62abc70` (2026-11-13T23:29:17Z).
Rendered from `result.json` sha256 `c9bb9c27d5f152a38bc18e7de84bdf7cbdaacf7f57e11f3d6fee32c5b692be91`.
Claim contract version 1, sha256 `c19401797afe6fddb9a2c836ba30641d78cd964372866f057d66dae107a6a5f5` (draft_pending_author_review).

## The claim

> In the published artifact, the four helper lemmas rest only on Lean's standard axioms, while the main theorem rests on sorryAx; a gap injected into one helper surfaces in exactly the helpers that depend on it; a changed helper statement is refused; and a main theorem restated so that it proves trivially is axiom-clean but fails to bind to the frozen statement.

Attributed to The Lean artifact attached to Lau (2026), arXiv:2605.20120v1, pinned by the sha256 of its e-print. Its licence is unknown: the artifact is described, never reproduced. Whether the artifact's main statement matches IMO 2009 Problem 6 awaits human mathematical review. The recorded logs contain elaborated statements from the artifact, so they stay in the private repository and are not published.

How we read it:

- The question is what the artifact's kernel output certifies, declaration by declaration. Whether its lemmas are progress towards a proof is a mathematical judgement this investigation does not make.
- The kernel part is the recorded audit run of 2026-11-13: five variants compiled with Lean 4.28.0 in the separate grasshopper-env image. It is imported here as historical evidence and not re-executed, because math-env does not carry the artifact's toolchain.
- The fresh part re-reads the five recorded kernel logs and re-derives every finding from Lean's own #print axioms and error lines, without using the recorded result.json.

## Historical evidence imported

This part of the investigation was run earlier, by its own procedure, outside this runner. **No kernel was run in this execution.** The runner imported the recorded run read-only and checked that every file matches the manifest pinned in the claim contract, so the evidence below is the original evidence, unaltered. It is not a fresh execution, and it is never relabelled as one.

### `audit-2026-11-13`: The pinned audit run: five variants compiled with Lean 4.28.0 in grasshopper-env.

- Directory: `experiments/investigations/n3-grasshopper/kernel-runs/2026-11-13-pinned`
- Manifest `SHA256SUMS` sha256 `fb5eb1d800a85846553fdd2840ff6811c201f4827b75bdd7ef5460f49b259454`
- Result: 7 recorded files match the pinned manifest (as pinned)

As recorded at the time:

- run: 2026-11-13, N3-GRASSHOPPER audit, grasshopper-env:4.28.0 image, no network
- fresh re-run: docker build -t grasshopper-env:4.28.0 docker/grasshopper, then run audit.py in that image (Part I, chapter 5, 'Run it'). It is outside math-env by design: the artifact needs Lean 4.28.0.

Read from the record's own summary:

- `status`: audit_as_expected
- `eprint_sha256`: 5e3dfe1eb70f858999564cb9296c8c995e8f266c57c99bfa26adeb252569044a
- `environment.image_id`: sha256:7ef79083af09c66871dc330172f825c0be303ed6e4901f647c0e6db2e49f45bd
- `environment.lean_version`: Lean (version 4.28.0, x86_64-unknown-linux-gnu, commit 7e01a1bf5c70fc6167d49c345d3bf80596e9a79b, Release)
- `started`: 2026-11-13T14:30:49+00:00

## Pinned inputs

The audit script, its isolated image definition and the log analysis are frozen.

| File | sha256 (first 16) | Pin |
| --- | --- | --- |
| `experiments/investigations/n3-grasshopper/audit.py` | `ab02c671af29fe79` | matches |
| `docker/grasshopper/Dockerfile` | `1273f11e7b701584` | matches |
| `docker/grasshopper/env/AuditEnv.lean` | `1015f8f4676a27ea` | matches |
| `docker/grasshopper/env/lakefile.toml` | `ab87bfc0f635ff70` | matches |
| `docker/grasshopper/env/lean-toolchain` | `db7bb24b756d745b` | matches |
| `src/math_engine/proofs/grasshopper_logs.py` | `f72c5b11b9d0979d` | matches |

## What was checked

| | Statement | Computation or record |
| --- | --- | --- |
| N3-P01 | The 2026-11-13 audit run compiled five variants with the pinned Lean 4.28.0 image; its logs and record are present and unaltered. | recorded run imported, verified |
| N3-P02 | From the recorded logs: helpers clean and main theorem on sorryAx in the original; the injected gap reaches PS_swap_eq and maximizer_swap_in_M only; the changed statement is refused; the substituted main theorem is clean but does not bind. | agrees (Python (independent computation)) |

No proof kernel is run in this execution. The kernel evidence, where there is any, is the imported record above.

## Failure controls

A check that cannot fail proves nothing. Each control changes one thing and must be rejected, at the place that was changed.

| Control | What it tests | Observed | |
| --- | --- | --- | --- |
| `claim-main-proved` | Assert that the artifact proves its headline theorem: the analysis must refuse it. | exit 1, verdict main_theorem_rests_on_sorry | as expected |

## What the evidence corresponds to

The audit reports what the kernel certified about the published file. The correspondence to approve is (a) that the pinned e-print is the published artifact and (b) that the frozen main statement is the artifact's own. Whether that statement is IMO 2009 Problem 6 is a separate, open question.

Recorded in N3-GRASSHOPPER-00 and Part I, chapter 5.

Correspondence `N3-CORR-01`: **pending_author_approval** (0 valid approvals). Approval is recorded only in approvals.json, only by a 'user' or 'human' reviewer. A machine run never approves.

## What this establishes

- The recorded audit is present and unaltered, and a fresh reading of its kernel logs reproduces every finding: the helpers are proved from the standard axioms, the main theorem is not, and the audit's attacks were each refused as designed.

## What it does not establish

- A fresh kernel execution: this run imports the 2026-11-13 kernel output and re-reads it. Re-running the kernel means the separate grasshopper-env procedure.
- That the artifact's main statement is IMO 2009 Problem 6: that comparison awaits human review.
- Anything about what the AI system contributed to the artifact, or about the paper's claims.
- Permission to publish the artifact or its logs: the licence is unknown, and the logs quote elaborated statements.

## Sources

- Lau (2026), arXiv:2605.20120v1, e-print pinned by sha256 5e3dfe1e... *(pinned by hash)*
- N3-GRASSHOPPER-00 and the 2026-11-13 audit run *(project records)*

## Run record

- Toolchain pinned: **yes** (image `sha256:740060851014b4781fe54d8b08aaa5a2d36c35400fd0064d1944aebc3d740bda`)
- Python 3.13.9, SymPy 1.14.0
- Source commit `1f9158ec74d8d594d3075ae47dde43491731dc9b` (1 tracked files reported modified by git, but none differs in content once file modes and line endings are ignored)
- Checked sources and contract byte-identical to that commit: **yes**

Reproduce with the engine command `math-engine proof grasshopper`, run inside the math-env image for a pinned result. Check this directory with `math-engine proof grasshopper --verify <dir>`. The image's own entry point, `docker run --rm math-env proof grasshopper`, is the intended reader command once it has been smoke-tested in a rebuilt image.
