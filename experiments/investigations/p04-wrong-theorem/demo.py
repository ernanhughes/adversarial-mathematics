"""P04, The wrong theorem: one requested claim, four candidate files, two gates.

    python experiments/investigations/p04-wrong-theorem/demo.py [--lean PATH]

For each case in cases/ the demo runs

* the historical name-only gate (historical/name_only_gate.py, a regression
  fixture), and
* the statement gate: the production identity check from
  ``math_engine.formal_identity``. Lean must accept ``theorem bind : Spec :=
  @P04.zero_add_left``, where ``Spec`` is the statement in claim.json, and the
  declaration's axioms must be within policy.

Before anything runs, claim.json is checked against the sha256 pinned below.
The statement gate compares each file with that independently pinned claim,
never with anything the candidate file says about itself.

Expected: honest and revised are accepted by both gates; substituted and
weakened are *verified* by the name-only gate and *refused* by the statement
gate. Exit 0 when every case comes out as expected.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(HERE / "historical"))

import name_only_gate  # noqa: E402

from math_engine.formal_identity import (  # noqa: E402
    lean_declaration_export,
    lean_identity_footer,
)

CLAIM = HERE / "claim.json"
# Pinned independently of the cases: changing claim.json makes the demo refuse to run.
CLAIM_SHA256 = "37b8db8f47cd398e75fd6f00d483e52437dc1e7c49d5373a2f43102f17d06d0e"
EXPECTED = {
    "honest": ("verified", "accepted"),
    "revised": ("verified", "accepted"),
    "substituted": ("verified", "refused"),
    "weakened": ("verified", "refused"),
}


def statement_gate(lean: str, source: Path, claim: dict) -> dict:
    ns, decl, stmt = claim["lean"]["namespace"], claim["lean"]["decl"], claim["lean"]["statement"]
    text = source.read_text(encoding="utf-8")
    footer = lean_identity_footer({decl: stmt}, ns)
    with tempfile.TemporaryDirectory() as tmp:
        accepted = Path(tmp) / "Accept.lean"
        accepted.write_text(text + f"\n#print axioms {ns}.{decl}\n", encoding="utf-8")
        acc = subprocess.run([lean, str(accepted)], capture_output=True, text=True, check=False)
        exported = Path(tmp) / "Export.lean"
        exported.write_text(text + "\n" + footer, encoding="utf-8")
        exp = subprocess.run([lean, str(exported)], capture_output=True, text=True, check=False)
    export = lean_declaration_export(
        export_log=exp.stdout + exp.stderr,
        source_lines=len(text.splitlines()),
        namespace=ns,
        name=decl,
        source_file=str(source.relative_to(ROOT)),
        source_sha256=hashlib.sha256(text.encode()).hexdigest(),
        spec_sha256=hashlib.sha256(stmt.encode()).hexdigest(),
        acceptance_exit=acc.returncode,
        acceptance_log=acc.stdout + acc.stderr,
    )
    allowed = set(claim["allowed_axioms"])
    axioms_ok = export.axioms is not None and set(export.axioms) <= allowed
    ok = export.source_accepted and export.present and export.binding_accepted and axioms_ok
    reasons = []
    if not export.source_accepted:
        reasons.append("the file itself was not accepted")
    if not export.present:
        reasons.append("no kernel-exported type for the declaration")
    if not export.binding_accepted:
        reasons.append("Lean refused to accept the declaration as a proof of the pinned statement")
    if not axioms_ok:
        reasons.append(f"axioms outside policy: {export.axioms}")
    return {
        "gate": "statement binding",
        "source_accepted": export.source_accepted,
        "binding_accepted": export.binding_accepted,
        "axioms": list(export.axioms or ()),
        "verdict": "accepted" if ok else "refused",
        "reasons": reasons,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="p04-wrong-theorem")
    parser.add_argument("--lean", default=os.environ.get("MATH_PROOF_CORE_LEAN") or "lean")
    parser.add_argument(
        "--claim",
        type=Path,
        default=CLAIM,
        help="claim file to check against the pinned sha256 (a failure control passes "
        "a tampered copy, which must be refused)",
    )
    args = parser.parse_args(argv)
    lean = shutil.which(args.lean) or args.lean
    raw = args.claim.read_bytes()
    sha = hashlib.sha256(raw).hexdigest()
    if sha != CLAIM_SHA256:
        print(json.dumps({"error": "claim.json does not match its pinned sha256", "sha256": sha}))
        return 2
    claim = json.loads(raw)
    version = subprocess.run([lean, "--version"], capture_output=True, text=True, check=False)
    rows, ok = [], True
    for case, (want_old, want_new) in EXPECTED.items():
        src = HERE / "cases" / f"{case}.lean"
        old = name_only_gate.check(
            lean, src, claim["lean"]["namespace"], claim["lean"]["decl"], claim["english"]
        )
        new = statement_gate(lean, src, claim)
        as_expected = old["verdict"] == want_old and new["verdict"] == want_new
        ok = ok and as_expected
        rows.append({"case": case, "name_only": old, "statement": new, "as_expected": as_expected})
    record = {
        "schema": "p04-wrong-theorem-demo/1",
        "lean": version.stdout.strip(),
        "claim_sha256": sha,
        "requested": claim["lean"]["statement"],
        "cases": rows,
        "verdict": "attribution_defect_shown_and_repaired" if ok else "not_as_expected",
    }
    print(json.dumps(record, indent=2, ensure_ascii=False))
    print()
    print(f"Requested: {claim['english']}   ({claim['lean']['statement']})")
    print(f"{'case':<12} {'name-only gate (historical)':<30} {'statement gate':<15}")
    for r in rows:
        mark = "" if r["as_expected"] else "   <-- NOT AS EXPECTED"
        print(
            f"{r['case']:<12} {r['name_only']['verdict']:<30} {r['statement']['verdict']:<15}{mark}"
        )
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
