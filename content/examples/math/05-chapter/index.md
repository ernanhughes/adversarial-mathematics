+++
title = "Catch a correct proof of the wrong theorem"
description = "Four Lean declarations share one name; all four are accepted, and only binding each one to the pinned claim tells them apart."
weight = 5
tags = ["mathematics", "lean", "statement binding", "proof assistant", "kernel-check"]
draft = false
+++

A proof assistant checks that a declaration proves *its own* statement. If a
tool then credits that declaration with a claim by its name alone, a proof of
something else can be reported as a proof of the claim. This file declares
`zero_add_left` four times: the claim, the claim proved differently, `True`,
and a weakened version. Lean accepts all four, correctly.

## Run it

Save this as `wrong_theorem.lean` and run `lean wrong_theorem.lean` with Lean 4.35.0 (core Lean only, no Mathlib), or paste it into the Lean 4 web editor at [live.lean-lang.org](https://live.lean-lang.org/).

```lean
-- The wrong theorem, in core Lean 4 (no Mathlib). Paste into a Lean 4 editor.
-- Four declarations share one name. Lean accepts all four, correctly:
-- each proves its own statement. Only two of them prove the requested claim.

namespace Honest      -- the claim, by induction
theorem zero_add_left : ∀ n : Nat, 0 + n = n := by
  intro n
  induction n with
  | zero => rfl
  | succ n ih => rw [Nat.add_succ, ih]
end Honest

namespace Revised     -- the same claim: renamed variable, different proof
theorem zero_add_left : ∀ m : Nat, 0 + m = m := fun m => Nat.zero_add m
end Revised

namespace Substituted -- same name, a different statement
theorem zero_add_left : True := trivial
end Substituted

namespace Weakened    -- same name, only up to 10
theorem zero_add_left : ∀ n : Nat, n ≤ 10 → 0 + n = n := by
  intro n _
  exact Nat.zero_add n
end Weakened

-- A name-only gate sees four declarations called `zero_add_left` and credits all four.
-- The statement gate asks Lean to accept each one AS A PROOF OF THE PINNED CLAIM:
example : ∀ n : Nat, 0 + n = n := Honest.zero_add_left       -- accepted
example : ∀ n : Nat, 0 + n = n := Revised.zero_add_left      -- accepted
example : ∀ n : Nat, 0 + n = n := Substituted.zero_add_left  -- refused
example : ∀ n : Nat, 0 + n = n := Weakened.zero_add_left     -- refused

#print axioms Honest.zero_add_left
```

## Expected outcome

```text
wrong_theorem.lean:31:34: error: Type mismatch
  Substituted.zero_add_left
has type
  True
but is expected to have type
  ∀ (n : Nat), 0 + n = n
wrong_theorem.lean:32:34: error: Type mismatch
  Weakened.zero_add_left
has type
  ∀ (n : Nat), n ≤ 10 → 0 + n = n
but is expected to have type
  ∀ (n : Nat), 0 + n = n
'Honest.zero_add_left' does not depend on any axioms
```

The two type mismatches are the point. Asked to accept each declaration *as a
proof of the pinned statement*, Lean refuses the substituted and weakened ones,
while the honest and revised proofs pass; a gate that looked only at the name
would have credited all four. This was a real defect in this project's own
earlier tooling, found by adversarial review; Lean was never wrong.

## What the laboratory checked

The recorded run `20261113T232811Z-24153376` ([evidence](https://github.com/ernanhughes/adversarial-mathematics/tree/main/experiments/investigations/p04-wrong-theorem/runner-runs/2026-11-13-pinned)) is the book's result; the program above is a reader-sized demonstration of the same mathematics. **Evidence:** Fresh kernel check in core Lean: statement-attachment tests on four cases. **Status:** `kernel_checked_correspondence_pending`.

> A kernel can correctly accept a declaration whose statement is not the claim it is credited with, and a gate that attaches evidence by declaration name then reports the wrong claim verified; binding the declaration to an independently pinned statement, checked by the kernel, refuses the substitution and the weakening while accepting a genuine proof with a renamed variable or a different proof.

| Check | System | Recorded outcome |
| --- | --- | --- |
| `inputs` | Pinned inputs | all inputs match their pins |
| `demo` | Python driving core Lean (both attachment gates on four cases) | exit 0, verdict attribution_defect_shown_and_repaired |

Failure controls: **1 of 1** rejected or refused as required (`tampered-claim`).
Correspondence `P04-CORR-01` (does the formal statement say what the claim means?): **pending the author's approval**.
Contract `P04-WRONG-THEOREM` version 2, sha256 `cda883e7b96e99e5…`; `result.json` sha256 `7ac90a591a982521…`.

To reproduce the laboratory's run, build the `math-env` image from a clone of the repository ([Getting Started](/books/math/29-chapter/)) and run:

```bash
img=$(docker image inspect math-env --format '{{.Id}}')
docker run --rm --network none -e UV_OFFLINE=1 -e MATHENV_IMAGE_ID=$img -v "${PWD}:/source:ro" -v "${PWD}/out:/out" math-env uv run --offline math-engine proof wrong-theorem --out /out/proof-wrong-theorem
```

This Docker form was tested for `fermat`, `kempe` and `simpson`, not separately for `wrong-theorem`. To re-verify the recorded run itself without Docker, `math-engine proof --verify experiments/investigations/p04-wrong-theorem/runner-runs/2026-11-13-pinned` (R-V04).

## Mechanism and limitations

**Documented:** the claim contract `experiments/investigations/p04-wrong-theorem/investigation.json` (version 2) pins the statements, checks and controls before anything runs; the recorded run directory holds `result.json`, the runner's notebook and a `SHA256SUMS` manifest of every file.

**Observed:** the program's output above, and the recorded run `20261113T232811Z-24153376`: Kernel-checked on the pinned toolchain. The correspondence between the claim and the formal statements awaits the author's approval, so no formal finding is attached yet.

**Not shown**, as the laboratory's own record states:

- That the statement gate refuses every possible attack: only the registered cases are tested.
- That the pinned statement says what the English claim means: that is the correspondence, which only a person can approve.
- Anything about MATH-INV-02's own 84 declarations, whose repaired identity check is recorded separately (see the Haraux investigation).

## Challenge this result

Copy this into the AI assistant of your choice, or work through it yourself. Check any finding against the recorded evidence.

```text
Examine the statement gate. Construct a declaration that both the name-only
gate and the statement gate would accept but that still does not establish the
intended claim (consider definitional tricks, extra axioms and changed
notation). Say whether the four registered cases cover the attacks that matter,
and propose additional cases.

Chapter: https://programmer.ie/books/math/05-chapter/
Example: https://programmer.ie/examples/math/05-chapter/
Recorded run: P04-WRONG-THEOREM 20261113T232811Z-24153376, status kernel_checked_correspondence_pending; evidence: Fresh kernel check in core Lean: statement-attachment tests on four cases
Source and evidence: https://github.com/ernanhughes/adversarial-mathematics/tree/main/experiments/investigations/p04-wrong-theorem/runner-runs/2026-11-13-pinned
Distinguish what the record shows from what you infer. If you cannot open a link, ask me for the material; do not invent it.
```

[Canonical source](https://github.com/ernanhughes/adversarial-mathematics), [the recorded run](https://github.com/ernanhughes/adversarial-mathematics/tree/main/experiments/investigations/p04-wrong-theorem/runner-runs/2026-11-13-pinned) and [the program](https://github.com/ernanhughes/adversarial-mathematics/blob/main/notebooks/math/programs/05-wrong-theorem.lean).
<!-- math-source: notebooks/math/programs/05-wrong-theorem.lean sha256=df11819a0dd9cc39fc2b36b78c6c430f594d94340a3f63746218a60198840869 -->
<!-- math-source: experiments/investigations/p04-wrong-theorem/runner-runs/2026-11-13-pinned/result.json sha256=7ac90a591a982521464e7f0f5841fcef8dac236a398c2e3f96c67d32ed6bdc3a -->
