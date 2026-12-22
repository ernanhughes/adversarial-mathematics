+++
title = "Apply the status rules to seven situations"
description = "The runner's fixed order of rules and four conditions on an approval, applied to Fermat before and after approval and five harder cases."
weight = 24
tags = ["mathematics", "status", "approvals", "proof runner"]
draft = false
+++

Two questions have different answerers: did the checks pass (the machine)
and does the formal statement say what the claim means (a person). The runner
decides a status by a fixed order of rules, and counts an approval only if it
is from a human role, approves, names the right correspondence and the exact
contract hash. This program applies those rules to seven situations.

## Run it

Save this as `statuses.py` and run it with Python 3.11 or later. It uses the standard library only.

```python
"""Statuses and approvals: the runner's rules, applied to six situations (standard library only).

The order of the rules and the four conditions on an approval are those of
`math-engine proof`; the situations are made up to exercise them.
"""
APPROVING_ROLES = {"user", "human"}
CONTRACT_SHA = "ef384bbf…"            # the contract a run used (shortened)
CORR = "N1-CORR-01"


def valid_approvals(records):
    return [a for a in records
            if a.get("reviewer_role") in APPROVING_ROLES
            and a.get("decision") == "approve"
            and a.get("correspondence") == CORR
            and a.get("contract_sha256") == CONTRACT_SHA]


def status(all_passed, all_systems, pinned, records, prefix="kernel_checked"):
    if not all_passed:
        return "run_failed"
    if not all_systems:
        return "partial_run"
    if not pinned:
        return "checked_unpinned"
    return f"{prefix}_correspondence_{'approved' if valid_approvals(records) else 'pending'}"


author = {"reviewer_role": "user", "decision": "approve", "correspondence": CORR, "contract_sha256": CONTRACT_SHA}
cases = [
    ("Fermat, before approval", True, True, True, []),
    ("Fermat, after the author approves", True, True, True, [author]),
    ("approval written by an AI assistant", True, True, True, [{**author, "reviewer_role": "assistant"}]),
    ("approval of an older contract", True, True, True, [{**author, "contract_sha256": "0b7c41…"}]),
    ("approved, but a control failed", False, True, True, [author]),
    ("approved, but rehearsed on other tools", True, True, False, [author]),
    ("approved, but only Lean was run", True, False, True, [author]),
]
for name, passed, systems, pinned, records in cases:
    print(f"{name:40} -> {status(passed, systems, pinned, records)}")
print("\nThe first rule that applies wins: an approval never outweighs a failure or upgrades a rehearsal.")
```

## Expected outcome

```text
Fermat, before approval                  -> kernel_checked_correspondence_pending
Fermat, after the author approves        -> kernel_checked_correspondence_approved
approval written by an AI assistant      -> kernel_checked_correspondence_pending
approval of an older contract            -> kernel_checked_correspondence_pending
approved, but a control failed           -> run_failed
approved, but rehearsed on other tools   -> checked_unpinned
approved, but only Lean was run          -> partial_run

The first rule that applies wins: an approval never outweighs a failure or upgrades a rehearsal.
```

Fermat moves from pending to approved when the author approves. An approval
written by an AI assistant, or recorded against an older contract, is ignored.
A failed control gives `run_failed` even with an approval; a rehearsal on
other tools stays `checked_unpinned`; a partial run is `partial_run`. The
first rule that applies wins.

## Mechanism and limitations

**Documented:** [Chapter 24](/books/math/24-chapter/) of the book sets out the mathematics; this program is a self-contained demonstration of it, not one of the laboratory's recorded investigations.

**Observed:** the output above, produced by running the program exactly as shown.

**Not shown:**

- The rules and conditions are those of `math-engine proof`; the situations are constructed to exercise them.
- An approval records that the correspondence was accepted by the author; it is not a mathematical review.

**Related worked example:** [Chapter 2](/examples/math/02-chapter/).

## Challenge this result

Copy this into the AI assistant of your choice, or work through it yourself. Check any finding against the recorded evidence.

```text
Examine the status rules and the four conditions on an approval. Construct a
situation the seven cases miss, and say which status it should get. Argue for
or against the rule that an AI's approval never counts, and explain why the
order of the rules matters.

Chapter: https://programmer.ie/books/math/24-chapter/
Example: https://programmer.ie/examples/math/24-chapter/
Program: https://github.com/ernanhughes/adversarial-mathematics/blob/main/notebooks/math/programs/24-statuses.py
Distinguish what the record shows from what you infer. If you cannot open a link, ask me for the material; do not invent it.
```

[Canonical source](https://github.com/ernanhughes/adversarial-mathematics) and [the program](https://github.com/ernanhughes/adversarial-mathematics/blob/main/notebooks/math/programs/24-statuses.py).
<!-- math-source: notebooks/math/programs/24-statuses.py sha256=fa01a63f5ade9a198e94a3715a504c36d33306c22b4f1e5b207d877ed4c17f97 -->
