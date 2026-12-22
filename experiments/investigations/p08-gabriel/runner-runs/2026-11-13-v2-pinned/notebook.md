# Gabriel's horn: a finite volume inside an infinite surface

**Status: kernel_checked_correspondence_pending.** Kernel-checked on the pinned toolchain. The correspondence between the claim and the formal statements awaits the author's approval, so no formal finding is attached yet.

Investigation `P08-GABRIEL-01`, run `20261113T233641Z-bf73f1ee` (2026-11-13T23:37:37Z).
Rendered from `result.json` sha256 `aace58500d0a6c304c53eb771d868a9007264b9a504f667a5e61429ceb063079`.
Claim contract version 2, sha256 `9732bda4749f208ddcc45793502271f1a360aaf8da1a4d179671b39076067e72` (draft_pending_author_review).

## The claim

> Let H be the solid obtained by rotating y = 1/x, x ≥ 1, about the x-axis. Its volume ∫₁^∞ π (1/x)² dx is finite and equals π, while its surface area ∫₁^∞ 2π (1/x) √(1 + ((1/x)′)²) dx diverges.

Attributed to Evangelista Torricelli, De solido hyperbolico acuto (1643), printed in Opera geometrica (Florence, 1644): the infinitely long 'acute hyperbolic solid' has finite volume. The infinite surface area is the later observation that gives the solid its fame; it is not Torricelli's theorem. Torricelli's own figure is the solid made by rotating a branch of a rectangular hyperbola about its asymptote, truncated by a plane, and his theorem equates its volume (with an added cylinder) to a finite cylinder. The contract uses the modern normalisation y = 1/x, x ≥ 1, whose volume is π. The Latin text of Opera geometrica has not yet been transcribed; the attribution rests on secondary sources (MacTutor; Mancosu 1996; Struik 1969; Stedall's translation as cited).

How we read it:

- Volume and area are given by the classical formulas for a solid of revolution: V = ∫ π f² and A = ∫ 2π f √(1 + f′²), with f(x) = 1/x on [1, ∞).
- 'Finite volume' means the improper integral converges (the integrand is Lebesgue-integrable on (1, ∞)) and its value is π.
- 'Infinite area' means the area of the horn cut off at x = b grows without bound as b → ∞.
- Nothing is claimed about painting, physical material or any paradox: only the two integrals.

## What was checked

| | Statement | Lean + Mathlib | Rocq | Computation or record |
| --- | --- | --- | --- | --- |
| P08-P01 | The volume is π: ∫₁^∞ π (1/x)² dx = π. | accepted | — | agrees (Python + SymPy (symbolic integration) and mpmath (numerical check)) |
| P08-P02 | The volume integral converges: π (1/x)² is integrable on (1, ∞). | accepted | — | — |
| P08-P03 | The horn cut off at x = b has volume π (1 − 1/b), always less than π. | accepted | — | agrees (Python + SymPy (symbolic integration) and mpmath (numerical check)) |
| P08-P04 | The area of the horn cut off at x = b is at least 2π log b. | accepted | — | agrees (Python + SymPy (symbolic integration) and mpmath (numerical check)) |
| P08-P05 | The area diverges: the area up to x = b tends to infinity as b → ∞. | accepted | — | agrees (Python + SymPy (symbolic integration) and mpmath (numerical check)) |
| P08-P06 | For f(x) = 1/x, the squared slope f′(x)² is (1/x²)², the term under the root in the area integrand. | accepted | — | — |

"Accepted" means four things together: the file compiled, the declaration exists, the kernel accepted it *as the statement written in the contract* (not merely under the same name), and it uses no axioms beyond the allowed set (no `sorryAx`, no `native_decide`).

## Failure controls

A check that cannot fail proves nothing. Each control changes one thing and must be rejected, at the place that was changed.

| Control | What it tests | Observed | |
| --- | --- | --- | --- |
| `lean-wrong-volume` | The volume is π, not 2π; the kernel must refuse the doubled value. | rejected at the mutation | as expected |
| `lean-wrong-truncation` | The truncated volume is π(1 − 1/b), not π(1 − 1/b²); the kernel must refuse the wrong antiderivative. | rejected at the mutation | as expected |
| `lean-area-bound-too-large` | The area up to b exceeds 2π log b by a bounded amount, so 3π log b is eventually too large; the proof must not go through. | rejected at the mutation | as expected |
| `lean-binding-wrong-statement` | The identity check must refuse to attach the volume theorem to a different value. | binding refused | as expected |
| `compute-wrong-volume` | The symbolic integration must detect the wrong volume. | exit 1, verdict claim_fails | as expected |

## Identity record

| System | Declaration | Type fingerprint (first 16) | Axioms |
| --- | --- | --- | --- |
| Lean + Mathlib | `GabrielHorn.volume_eq_pi` | `2545983e6d34446b` | propext, Classical.choice, Quot.sound |
| Lean + Mathlib | `GabrielHorn.volume_integrable` | `9754efacf85d1070` | propext, Classical.choice, Quot.sound |
| Lean + Mathlib | `GabrielHorn.truncated_volume` | `e961b4a2c84f100a` | propext, Classical.choice, Quot.sound |
| Lean + Mathlib | `GabrielHorn.area_lower_bound` | `10a65c13a103b049` | propext, Classical.choice, Quot.sound |
| Lean + Mathlib | `GabrielHorn.area_unbounded` | `c58c4151bf6bffae` | propext, Classical.choice, Quot.sound |
| Lean + Mathlib | `GabrielHorn.slope_sq` | `ebde658f582dfd81` | propext, Classical.choice, Quot.sound |

## What the formal statement corresponds to

P08-P01 and P08-P02 together state that the volume integral converges to π; P08-P05 states that the area integral diverges. The integrands are π(x⁻¹)² and 2π x⁻¹ √(1 + ((x⁻¹)²)²), written in Lean as `2 * Real.pi * x⁻¹ * Real.sqrt (1 + (x⁻¹ ^ 2) ^ 2)`; P08-P06 checks that the term under the root is the squared derivative of x⁻¹, so the area integrand is the classical formula applied to f(x) = 1/x.

Single kernel (Lean + Mathlib). No Rocq counterpart is claimed: the Rocq standard library has no convenient improper-integral theory, and a stand-in would add a second, weaker statement rather than a second check of the same one.

Correspondence `P08-CORR-01`: **pending_author_approval** (0 valid approvals). Approval is recorded only in approvals.json, only by a 'user' or 'human' reviewer. A machine run never approves.

## What this establishes

- For f(x) = 1/x on [1, ∞): the volume integral ∫ π f² converges and equals π, and the area integral ∫ 2π f √(1 + f′²) diverges, kernel-checked in Lean with Mathlib; the volume confirmed symbolically (SymPy) and the area's growth numerically (mpmath).

## What it does not establish

- That these integrals are the volume and surface area of the solid: that is the classical formula (P08-B01), assumed rather than derived.
- Anything about Torricelli's own figure or proof, until the primary text is transcribed: his solid is truncated and compared with a cylinder, and he did not state the infinite area.
- Any 'painter's paradox': physical paint has thickness, and nothing physical is modelled.
- A Rocq check: this investigation is single-kernel.

## Sources

- E. Torricelli, De solido hyperbolico acuto (1643), in Opera geometrica (Florence, 1644). *(located; Latin text not yet transcribed)*
- J. J. O'Connor and E. F. Robertson, 'Evangelista Torricelli', MacTutor History of Mathematics archive. *(consulted)*
- P. Mancosu, Philosophy of Mathematics and Mathematical Practice in the Seventeenth Century (Oxford, 1996), which translates the passage from Opera geometrica. *(cited via secondary sources; not consulted directly)*

## Run record

- Toolchain pinned: **yes** (image `sha256:740060851014b4781fe54d8b08aaa5a2d36c35400fd0064d1944aebc3d740bda`)
- Lean: Lean (version 4.35.0, x86_64-unknown-linux-gnu, commit eb6cafb7290e8bd5f2937522d8d804f58f02bafc, Release)
- Rocq: The Rocq Prover, version 9.0.1
- Python 3.13.9, SymPy 1.14.0
- Source commit `1f9158ec74d8d594d3075ae47dde43491731dc9b` (1 tracked files reported modified by git, but none differs in content once file modes and line endings are ignored)
- Checked sources and contract byte-identical to that commit: **yes**

Reproduce with the engine command `math-engine proof gabriel`, run inside the math-env image for a pinned result. Check this directory with `math-engine proof gabriel --verify <dir>`. The image's own entry point, `docker run --rm math-env proof gabriel`, is the intended reader command once it has been smoke-tested in a rebuilt image.
