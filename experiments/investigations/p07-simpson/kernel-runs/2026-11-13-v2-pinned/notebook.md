# When every group says yes: Simpson's paradox in exact arithmetic

**Status: kernel_checked_correspondence_pending.** Kernel-checked on the pinned toolchain. The correspondence between the claim and the formal statements awaits the author's approval, so no formal finding is attached yet.

Investigation `P07-SIMPSON-01`, run `20261113T155438Z-ea1fcdd4` (2026-11-13T15:55:37Z).
Rendered from `result.json` sha256 `272f3b3c588e044dba2857771ed083de882a07950424dfaec15d6c91dc4fe93d`.
Claim contract version 2, sha256 `f768af571f3b762f67a0087267cf55c532508ce86e4cc960f6f3d70567ec64a6` (draft_pending_author_review).

## The claim

> There are published 2×2×2 tables in which one arm has the higher success rate within every group, yet in the combined table the rates are equal (Simpson 1951) or reversed (kidney stones).

Attributed to E. H. Simpson, JRSS B 13 (1951), 238–241, Table 4; and Charig et al., BMJ 292 (1986), 879–882, Tables I and II (open surgery versus percutaneous nephrolithotomy). Simpson's Table 4 counts were read from a scan of the 1951 paper and agree with the Stanford Encyclopedia of Philosophy's table. The kidney-stone counts were checked against the scan of Charig et al. (1986), Tables I and II, p. 880 (P07-SOURCE-CHECK-01): open-surgery denominators 87 and 263 are the sums of Table I's three open procedures, and all seven counts agree. Julious and Mullee (1994) reproduce the same numbers but are no longer the source relied on. The source readings were made by an AI and await an independent human check.

How we read it:

- A rate is successes divided by total, compared exactly as rational numbers; nothing is rounded or sampled.
- Simpson's own example shows the association vanishing (both combined rates are 1/2), not reversing. The common description of it as a reversal is refuted here (P07-P04).
- Kidney stones: arm A is Charig's 'all open procedures', which pools nephrolithotomy/pyelolithotomy, pyelolithotomy and ureterolithotomy; arm B is percutaneous nephrolithotomy. Charig's ESWL arm and combined arm are not part of this comparison.
- Kidney stones: group 1 is stones of mean diameter under 2 cm; group 2 is mean diameter 2 cm or more, or multiple stones. 'Small' and 'large' below are shorthand for these groups. Success means no stones at three months or fragments under 2 mm.
- These are arithmetic facts about the published counts. Nothing here makes a causal claim or says which table a decision should use.

## What was checked

| | Statement | Lean + Mathlib | Rocq | Computation |
| --- | --- | --- | --- | --- |
| P07-P01 | Simpson (1951), men: treated survive at a higher rate (8/13 > 4/7). | accepted | accepted | agrees (Python (exact rational arithmetic)) |
| P07-P02 | Simpson (1951), women: treated survive at a higher rate (12/27 > 2/5). | accepted | accepted | agrees (Python (exact rational arithmetic)) |
| P07-P03 | Simpson (1951), combined: the rates are equal (20/40 = 6/12). | accepted | accepted | agrees (Python (exact rational arithmetic)) |
| P07-P04 | Simpson's own table is not a reversal: the treated combined rate is not below the untreated one. | accepted | accepted | agrees (Python (exact rational arithmetic)) |
| P07-P05 | Kidney stones, group 1 (under 2 cm): open surgery (A) succeeds more often than percutaneous nephrolithotomy (B) (81/87 > 234/270). | accepted | accepted | agrees (Python (exact rational arithmetic)) |
| P07-P06 | Kidney stones, group 2 (2 cm or more, or multiple stones): open surgery (A) succeeds more often (192/263 > 55/80). | accepted | accepted | agrees (Python (exact rational arithmetic)) |
| P07-P07 | Kidney stones, both groups combined: open surgery (A) succeeds less often (273/350 < 289/350): the reversal. | accepted | accepted | agrees (Python (exact rational arithmetic)) |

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
- Anything about statistical significance.
- That the source readings are correct beyond the AI transcription in P07-SOURCE-CHECK-01: an independent human check against the scans is still outstanding.
- Anything about the treatments' clinical merits: the study was not randomised, and arm A pools three different operations.

## Sources

- E. H. Simpson, 'The Interpretation of Interaction in Contingency Tables', Journal of the Royal Statistical Society B 13 (1951), 238–241; Table 4, p. 241. *(counts read from a scan of the paper)*
- C. R. Charig, D. R. Webb, S. R. Payne, J. E. A. Wickham, 'Comparison of treatment of renal calculi by open surgery, percutaneous nephrolithotomy, and extracorporeal shockwave lithotripsy', BMJ 292 (1986), 879–882. *(checked: Tables I and II, p. 880, read from the PubMed Central scan (PMC1339981); see P07-SOURCE-CHECK-01)*
- S. A. Julious, M. A. Mullee, 'Confounding and Simpson's paradox', BMJ 309 (1994), 1480–1481. *(consulted; reproduces Charig's counts; not relied on)*
- J. Sprenger, N. Weinberger, 'Simpson's Paradox', Stanford Encyclopedia of Philosophy (2021), Table 1. *(consulted; agrees with Simpson's counts)*

## Run record

- Toolchain pinned: **yes** (image `sha256:740060851014b4781fe54d8b08aaa5a2d36c35400fd0064d1944aebc3d740bda`)
- Lean: Lean (version 4.35.0, x86_64-unknown-linux-gnu, commit eb6cafb7290e8bd5f2937522d8d804f58f02bafc, Release)
- Rocq: The Rocq Prover, version 9.0.1
- Python 3.13.9, SymPy 1.14.0
- Source commit `b59f0423e178c806123949d0d1af929889652139` (**1 tracked files differ in content from the commit**)
- Checked sources and contract byte-identical to that commit: **yes**

Reproduce with the engine command `math-engine proof simpson`, run inside the math-env image for a pinned result. Check this directory with `math-engine proof simpson --verify <dir>`. The image's own entry point, `docker run --rm math-env proof simpson`, is the intended reader command once it has been smoke-tested in a rebuilt image.
