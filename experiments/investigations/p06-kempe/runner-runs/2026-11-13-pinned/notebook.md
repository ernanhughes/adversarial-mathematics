# Kempe's step on Heawood's map

**Status: computed_correspondence_pending.** Computed exactly on the pinned toolchain; no proof kernel is involved. The correspondence between the claim and what was computed (including the fidelity of any transcribed source) awaits the author's approval.

Investigation `P06-KEMPE-HEAWOOD`, run `20261113T233009Z-4b4a1765` (2026-11-13T23:30:10Z).
Rendered from `result.json` sha256 `c73111f9c81e38303a96c9056348114dfc6ac18ca08cd787c7baa04b73d3c330`.
Claim contract version 2, sha256 `095c94b9c41040847c6bee45b750aad17f51bc5a89550b9f61dfdd1bcc1f619d` (draft_pending_author_review).

## The claim

> On the graph of Heawood's Fig. 18, with Heawood's printed colouring, Kempe's five-neighbour step fails as Heawood says: each of the two Kempe-chain swaps is safe alone, neither frees a colour, and made together they give two neighbouring regions the same colour; the map is nevertheless four-colourable.

Attributed to P. J. Heawood, 'Map-colour theorem', Quart. J. Pure Appl. Math. 24 (1890), 332–338, plate Fig. 18 and pp. 337–338, refuting one step of A. B. Kempe (1879). The map was transcribed from the Göttingen scan of Heawood's plate into 25 regions and 69 boundaries by an AI (Claude), 2026-11-13. Kempe's 1879 paper has not been transcribed; the step tested is the one Heawood states on pp. 337–338.

How we read it:

- A region is a vertex; two regions sharing a stretch of boundary are joined by an edge; regions meeting at a point are not neighbours.
- Heawood's 1 to 5 are the five neighbours of the uncoloured region X, in order round it, coloured red, blue, red, green, yellow.
- A Kempe chain of two colours is a connected component of the subgraph on regions of those two colours.
- This is an exact computation on a frozen transcription. Whether the transcription is Heawood's map is the correspondence question, and it depends on a human reading of the scan.

## Pinned inputs

The transcription and the program are frozen; any edit changes the evidence and must show.

| File | sha256 (first 16) | Pin |
| --- | --- | --- |
| `experiments/investigations/p06-kempe/heawood-fig18.json` | `7607854b40d72989` | matches |
| `src/math_engine/proofs/kempe_compute.py` | `1daeea086fa84ec6` | matches |

## What was checked

| | Statement | Computation or record |
| --- | --- | --- |
| P06-P01 | Heawood's printed colouring is proper, X has five neighbours coloured r, b, r, g, y, and both of Kempe's simpler swaps (blue-yellow at 2/5, blue-green at 2/4) are blocked. | agrees (Python (graph search on the transcribed map)) |
| P06-P02 | Neither single swap frees a colour; both swaps from the original colouring clash at the boundary Gout–Yout; recomputing the second chain after the first frees nothing. | agrees (Python (graph search on the transcribed map)) |
| P06-P03 | The whole map, X included, has a proper four-colouring. | agrees (Python (graph search on the transcribed map)) |

No proof kernel is involved in this investigation.

## Failure controls

A check that cannot fail proves nothing. Each control changes one thing and must be rejected, at the place that was changed.

| Control | What it tests | Observed | |
| --- | --- | --- | --- |
| `drop-B3-Gout` | Remove the one boundary on which Heawood's premise 2–4 depends: the computation must report that the map is no longer a counterexample to the step. | exit 1, verdict not_as_heawood_says | as expected |

## What the evidence corresponds to

The frozen file heawood-fig18.json is Heawood's Fig. 18: the same regions, the same printed colours and the same shared boundaries. One boundary, B3–Gout, decides the outcome (see the control).

There is no formal statement here: the evidence is an exact computation, and its correspondence is to a historical drawing. The checklist for a human reading is in docs/research/book-proofs/P06-KEMPE-01.md §4.

Correspondence `P06-CORR-01`: **pending_author_approval** (0 valid approvals). Approval is recorded only in approvals.json, only by a 'user' or 'human' reviewer. A machine run never approves.

## What this establishes

- On the frozen transcription, every step of Heawood's account holds: Kempe's double swap fails there, and the map is still four-colourable.

## What it does not establish

- That the transcription is Heawood's map: that awaits a human reading of the scan.
- What Kempe himself wrote: his 1879 paper has not been transcribed.
- Anything kernel-checked: no proof assistant is involved.
- Anything about the four-colour theorem, which is cited, not checked.

## Sources

- P. J. Heawood, 'Map-colour theorem', Quart. J. Pure Appl. Math. 24 (1890), 332–338, Fig. 18 (GDZ PPN600494829_0024, image 405) *(read from scan)*
- A. B. Kempe, 'On the geographical problem of the four colours', Amer. J. Math. 2 (1879), 193–200 *(not yet read)*

## Run record

- Toolchain pinned: **yes** (image `sha256:740060851014b4781fe54d8b08aaa5a2d36c35400fd0064d1944aebc3d740bda`)
- Python 3.13.9, SymPy 1.14.0
- Source commit `1f9158ec74d8d594d3075ae47dde43491731dc9b` (1 tracked files reported modified by git, but none differs in content once file modes and line endings are ignored)
- Checked sources and contract byte-identical to that commit: **yes**

Reproduce with the engine command `math-engine proof kempe`, run inside the math-env image for a pinned result. Check this directory with `math-engine proof kempe --verify <dir>`. The image's own entry point, `docker run --rm math-env proof kempe`, is the intended reader command once it has been smoke-tested in a rebuilt image.
