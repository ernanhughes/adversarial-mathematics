# When every group says yes: Simpson's paradox in exact arithmetic

**Status: kernel_checked_correspondence_pending.** Kernel-checked on the pinned toolchain. The Lean/Rocq correspondence awaits the author's approval, so no formal finding is attached yet.

Investigation `P07-SIMPSON-01`, run `20261113T133253Z-69f10dc2` (2026-11-13T13:33:16Z).
Rendered from `result.json` sha256 `8ec926124cb21f9b1ed9c3d3c1ab6f9458818bf6c0504acc9e8c7c4f68ae0ae9`.
Claim contract version 1, sha256 `d6d6d87be16df5448f24bcc91c1454b7c071ea3a9a0b0b2a7e990a9bd7460f7c` (draft_pending_author_review).

## The claim

> There are published 2×2×2 tables in which one arm has the higher success rate within every group, yet in the combined table the rates are equal (Simpson 1951) or reversed (kidney stones).

Attributed to E. H. Simpson, JRSS B 13 (1951), 238–241, Table 4; and the kidney-stone data of Charig et al., BMJ 292 (1986), 879–882. Simpson's Table 4 counts were read from a scan of the 1951 paper and agree with the Stanford Encyclopedia of Philosophy's table. The stratified kidney-stone table is usually cited from Julious and Mullee, BMJ 309 (1994), 1480–1481, which re-analyses Charig's data; that table is still to be checked against the BMJ originals.

How we read it:

- A rate is successes divided by total, compared exactly as rational numbers; nothing is rounded or sampled.
- Simpson's own example shows the association vanishing (both combined rates are 1/2), not reversing. The common description of it as a reversal is refuted here (P07-P04).
- These are arithmetic facts about the published counts. Nothing here makes a causal claim or says which table a decision should use.

## What was checked

| | Statement | Lean + Mathlib | Rocq | Computation |
| --- | --- | --- | --- | --- |
| P07-P01 | Simpson (1951), men: treated survive at a higher rate (8/13 > 4/7). | accepted | accepted | agrees |
| P07-P02 | Simpson (1951), women: treated survive at a higher rate (12/27 > 2/5). | accepted | accepted | agrees |
| P07-P03 | Simpson (1951), combined: the rates are equal (20/40 = 6/12). | accepted | accepted | agrees |
| P07-P04 | Simpson's own table is not a reversal: the treated combined rate is not below the untreated one. | accepted | accepted | agrees |
| P07-P05 | Kidney stones, small: A succeeds more often (81/87 > 234/270). | accepted | accepted | agrees |
| P07-P06 | Kidney stones, large: A succeeds more often (192/263 > 55/80). | accepted | accepted | agrees |
| P07-P07 | Kidney stones, all: A succeeds less often (273/350 < 289/350): the reversal. | accepted | accepted | agrees |

"Accepted" means four things together: the file compiled, the declaration exists, the kernel accepted it *as the statement written in the contract* (not merely under the same name), and it uses no axioms beyond the allowed set (no `sorryAx`, no `native_decide`).

## Failure controls

A check that cannot fail proves nothing. Each control changes one thing and must be rejected, at the place that was changed.

| Control | What it tests | Observed | |
| --- | --- | --- | --- |
| `lean-wrong-cell` | With 7 treated survivors instead of 8 the within-group advantage disappears (7/13 < 4/7). | rejected at the mutation | as expected |
| `lean-claim-reversal` | Claiming that Simpson's own table reverses must be refused: its combined rates are equal. | rejected at the mutation | as expected |
| `lean-stones-no-reversal` | Denying the kidney-stone reversal must be refused. | rejected at the mutation | as expected |
| `rocq-wrong-cell` | With 7 treated survivors instead of 8 the within-group advantage disappears. | rejected at the mutation | as expected |
| `rocq-claim-reversal` | Claiming that Simpson's own table reverses must be refused. | rejected at the mutation | as expected |
| `lean-binding-wrong-statement` | The identity check must refuse to attach the equality to an inequality. | binding refused | as expected |
| `rocq-binding-wrong-statement` | The identity check must refuse to attach the equality to an inequality. | binding refused | as expected |
| `compute-wrong-cell` | The exact computation must detect the changed cell. | exit 1, verdict pattern_broken | as expected |

## Identity record

| System | Declaration | Type fingerprint (first 16) | Axioms |
| --- | --- | --- | --- |
| Lean + Mathlib | `SimpsonParadox.simpson_men` | `006354e4d11c14b8` | propext, Classical.choice, Quot.sound |
| Lean + Mathlib | `SimpsonParadox.simpson_women` | `42eb62d47ba29463` | propext, Classical.choice, Quot.sound |
| Lean + Mathlib | `SimpsonParadox.simpson_combined_equal` | `87ec4d8d65861a66` | propext, Classical.choice, Quot.sound |
| Lean + Mathlib | `SimpsonParadox.simpson_not_reversal` | `0a407e259fb64b8b` | propext, Classical.choice, Quot.sound |
| Lean + Mathlib | `SimpsonParadox.stones_small` | `7800e4b8f1ee0340` | propext, Classical.choice, Quot.sound |
| Lean + Mathlib | `SimpsonParadox.stones_large` | `7da25a7ac019fab7` | propext, Classical.choice, Quot.sound |
| Lean + Mathlib | `SimpsonParadox.stones_combined` | `93b9f7bde6e9c8b5` | propext, Classical.choice, Quot.sound |
| Rocq | `P7.SimpsonParadox.simpson_men` | `42733dc68fb61f12` | none |
| Rocq | `P7.SimpsonParadox.simpson_women` | `307b5a90e0a6c9cf` | none |
| Rocq | `P7.SimpsonParadox.simpson_combined_equal` | `80be3284dc8a316c` | none |
| Rocq | `P7.SimpsonParadox.simpson_not_reversal` | `dc61a22fbc83db53` | none |
| Rocq | `P7.SimpsonParadox.stones_small` | `5dcfaca065979f6e` | none |
| Rocq | `P7.SimpsonParadox.stones_large` | `226100e260389019` | none |
| Rocq | `P7.SimpsonParadox.stones_combined` | `1e45e498bf06df88` | none |

## Do Lean and Rocq say the same thing?

Each rate a/b in the tables is the rational number a/b; a comparison of two rates is the corresponding order or equality of rationals.

Lean states the rates in Mathlib's ℚ with = and <. Rocq states them as Q values a # b with == (Qeq) and < (Qlt). They agree through these bridges:

- **P07-B01** (stated_not_kernel_checked): For integers a and positive b, Lean's (a : ℚ) / b and Rocq's a # b denote the same rational number; sums of literals are evaluated the same way in both.
- **P07-B02** (stated_not_kernel_checked): Rocq's Qeq (==) and Qlt (<) compare a # b and c # d by cross-multiplication (a·d versus c·b), which is equality and order of rationals for positive denominators, the same relations as Lean's = and < on ℚ.

Correspondence `P07-CORR-01`: **pending_author_approval** (0 valid approvals). Approval is recorded only in approvals.json, only by a 'user' or 'human' reviewer. A machine run never approves.

## What this establishes

- For the published counts, the within-group comparisons and the combined comparisons are exactly as stated: Simpson's 1951 table shows a vanishing association, and the kidney-stone table shows a reversal. Two kernels and exact rational arithmetic agree.

## What it does not establish

- Any causal conclusion, or which table a decision should rely on: that needs assumptions about how the groups were formed, which arithmetic cannot supply.
- That the kidney-stone stratified counts are exactly as in the BMJ originals: they are taken from the widely reproduced Julious and Mullee (1994) table and still need checking against it and Charig et al. (1986).
- Anything about statistical significance.

## Sources

- E. H. Simpson, 'The Interpretation of Interaction in Contingency Tables', Journal of the Royal Statistical Society B 13 (1951), 238–241; Table 4, p. 241. *(counts read from a scan of the paper)*
- C. R. Charig, D. R. Webb, S. R. Payne, J. E. A. Wickham, 'Comparison of treatment of renal calculi by open surgery, percutaneous nephrolithotomy, and extracorporeal shockwave lithotripsy', BMJ 292 (1986), 879–882. *(cited; stratified table not yet checked in the original)*
- S. A. Julious, M. A. Mullee, 'Confounding and Simpson's paradox', BMJ 309 (1994), 1480–1481. *(to be checked (source of the stratified table))*
- J. Sprenger, N. Weinberger, 'Simpson's Paradox', Stanford Encyclopedia of Philosophy (2021), Table 1. *(consulted; agrees with Simpson's counts)*

## Run record

- Toolchain pinned: **yes** (image `sha256:740060851014b4781fe54d8b08aaa5a2d36c35400fd0064d1944aebc3d740bda`)
- Lean: Lean (version 4.35.0, x86_64-unknown-linux-gnu, commit eb6cafb7290e8bd5f2937522d8d804f58f02bafc, Release)
- Rocq: The Rocq Prover, version 9.0.1
- Python 3.13.9, SymPy 1.14.0
- Source commit `88e436aaed9e5056ff38dd77a7e0f05290093edd` (**4 tracked files differ in content from the commit**)
- Checked sources and contract byte-identical to that commit: **no: `experiments/investigations/p07-simpson/investigation.json`, `formal/lean/SimpsonParadox.lean`, `formal/rocq/SimpsonParadox.v`**

Reproduce with the engine command `math-engine proof simpson`, run inside the math-env image for a pinned result. Check this directory with `math-engine proof simpson --verify <dir>`. The image's own entry point, `docker run --rm math-env proof simpson`, is the intended reader command once it has been smoke-tested in a rebuilt image.
