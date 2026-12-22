+++
title = "Run an investigation in miniature, from contract to record"
description = "One computation check, one failure control, the status rules, and a record with a SHA256SUMS manifest that can be verified later."
weight = 21
tags = ["mathematics", "proof runner", "reproducibility", "evidence"]
draft = false
+++

`math-engine proof <name>` reads a contract, runs its checks and controls,
decides a status and writes a record. This program does the same in
miniature with the standard library: one exact computation, one control that
must be rejected, the status rules, and a record with a manifest.

## Run it

Save this as `mini_run.py` and run it with Python 3.11 or later. It uses the standard library only.

```python
"""Running an investigation, in miniature: contract -> checks -> controls -> status -> record.

A standard-library model of what `math-engine proof <name>` does, for one computation
check. The real runner adds kernels, binding, pinned images and many more checks.
"""
import hashlib
import json
import pathlib
import tempfile


def compute(divisor):                       # the check: exact integer arithmetic
    f5 = 2 ** 32 + 1
    return "refuted" if f5 % divisor == 0 and 1 < divisor < f5 else "not refuted"


contract = {"id": "MINI-01", "check": {"divisor": 641, "expect": "refuted"},
            "controls": [{"id": "wrong-divisor", "divisor": 643, "expect": "not refuted"}],
            "evidence_kind": "computation"}

checks = [{"id": "compute", "observed": compute(contract["check"]["divisor"])}]
checks[0]["status"] = "passed" if checks[0]["observed"] == contract["check"]["expect"] else "failed"
controls = [{"id": c["id"], "observed": compute(c["divisor"])} for c in contract["controls"]]
for c, spec in zip(controls, contract["controls"]):
    c["status"] = "passed" if c["observed"] == spec["expect"] else "failed"


def status(checks, controls, all_systems, pinned, approvals, kind):
    prefix = {"kernel": "kernel_checked", "computation": "computed", "historical": "historical_verified"}[kind]
    if not all(c["status"] == "passed" for c in checks + controls):
        return "run_failed"
    if not all_systems:
        return "partial_run"
    if not pinned:
        return "checked_unpinned"
    return f"{prefix}_correspondence_{'approved' if approvals else 'pending'}"


for c in checks + controls:
    print(f"{c['id']:14} observed {c['observed']!r:15} {c['status']}")
print()
for pinned in (False, True):
    print(f"pinned toolchain {pinned!s:5} -> {status(checks, controls, True, pinned, [], contract['evidence_kind'])}")

with tempfile.TemporaryDirectory() as d:
    out = pathlib.Path(d)
    result = {"investigation": contract["id"], "checks": checks, "controls": controls,
              "status": status(checks, controls, True, True, [], contract["evidence_kind"])}
    (out / "result.json").write_text(json.dumps(result, indent=2) + "\n", newline="\n")
    (out / "notebook.md").write_text(f"# {contract['id']}\n\nStatus: {result['status']}\n", newline="\n")
    sums = "".join(f"{hashlib.sha256(p.read_bytes()).hexdigest()}  {p.name}\n" for p in sorted(out.iterdir()))
    (out / "SHA256SUMS").write_text(sums, newline="\n")
    print("\nthe record:")
    for line in sums.splitlines():
        print(f"  {line[:16]}…  {line.split('  ')[1]}")
    ok = all(hashlib.sha256((out / n).read_bytes()).hexdigest() == h
             for h, n in (l.split("  ") for l in (out / "SHA256SUMS").read_text().splitlines()))
    print(f"checking the run later (--verify): evidence intact {ok}")
```

## Expected outcome

```text
compute        observed 'refuted'       passed
wrong-divisor  observed 'not refuted'   passed

pinned toolchain False -> checked_unpinned
pinned toolchain True  -> computed_correspondence_pending

the record:
  7d51e0fcf573cd5a…  notebook.md
  ca6f10f39fe7ee3d…  result.json
checking the run later (--verify): evidence intact True
```

The check and the control both behave as the contract expects, but the
status depends on where the run happened: on unpinned tools it is only a
rehearsal (`checked_unpinned`); on the pinned toolchain, with no approval yet,
it is `computed_correspondence_pending`. The record's manifest lets the run be
checked later without re-running it.

## Mechanism and limitations

**Documented:** [Chapter 21](/books/math/21-chapter/) of the book sets out the mathematics; this program is a self-contained demonstration of it, not one of the laboratory's recorded investigations.

**Observed:** the output above, produced by running the program exactly as shown.

**Not shown:**

- A model of the runner for one computation; the real runner also runs kernels, binds declarations to statements and records the toolchain.
- 'pinned' is a flag here; the real runner checks the image identity and tool versions.

**Related worked example:** [Chapter 2](/examples/math/02-chapter/).

## Challenge this result

Copy this into the AI assistant of your choice, or work through it yourself. Check any finding against the recorded evidence.

```text
Examine the miniature run. Change the contract so that the control would pass
when it should fail, and see which status results. Then compare the program
with what `math-engine proof fermat` records in its `result.json` (Part I,
chapter 1), and list everything the real runner checks that this model does
not.

Chapter: https://programmer.ie/books/math/21-chapter/
Example: https://programmer.ie/examples/math/21-chapter/
Program: https://github.com/ernanhughes/adversarial-mathematics/blob/main/notebooks/math/programs/21-running.py
Distinguish what the record shows from what you infer. If you cannot open a link, ask me for the material; do not invent it.
```

[Canonical source](https://github.com/ernanhughes/adversarial-mathematics) and [the program](https://github.com/ernanhughes/adversarial-mathematics/blob/main/notebooks/math/programs/21-running.py).
<!-- math-source: notebooks/math/programs/21-running.py sha256=0a810be241cb9a21ee645460fce0208ad2e9a3f71c4090f543e76dc26ff9fbf0 -->
