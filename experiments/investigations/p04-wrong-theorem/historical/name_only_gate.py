"""HISTORICAL REGRESSION FIXTURE. Do not import from production code.

A deliberately reduced reproduction of the attachment rule that MATH-INV-02E
found defective in the 02D-K ingestor (problem E-TYPE-01): a kernel acceptance
was credited to a registered claim by *declaration name*, with the claim's
statement taken from the registry, never from the kernel.

The rule here:

    the file compiles, a declaration with the requested name exists,
    and its axioms do not include sorryAx  ->  "verified: <registry statement>"

Every condition is something Lean really reports, and every report is true.
The defect is in what the rule concludes from them. It exists only so that
Chapter 4 can show the failure next to the repair; the production gate is the
statement binding in ``math_engine.formal_identity``.
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path


def check(lean: str, source: Path, namespace: str, decl: str, registry_statement: str) -> dict:
    full = f"{namespace}.{decl}"
    probe = source.read_text(encoding="utf-8") + f"\n#print axioms {full}\n"
    scratch = source.with_suffix(".name-only.lean")
    scratch.write_text(probe, encoding="utf-8")
    try:
        run = subprocess.run(
            [lean, str(scratch)], capture_output=True, text=True, timeout=300, check=False
        )
    finally:
        scratch.unlink(missing_ok=True)
    log = run.stdout + run.stderr
    m = re.search(rf"'{re.escape(full)}' depends on axioms: \[([^\]]*)\]", log)
    no_axioms = f"'{full}' does not depend on any axioms" in log
    axioms = [a.strip() for a in m.group(1).split(",")] if m else []
    present = bool(m) or no_axioms
    compiled = run.returncode == 0
    verified = compiled and present and "sorryAx" not in axioms
    return {
        "gate": "name-only (historical)",
        "compiled": compiled,
        "declaration_present": present,
        "axioms": axioms,
        "verdict": "verified" if verified else "rejected",
        "credited_statement": registry_statement if verified else None,
    }
