"""``math-engine proof``: the reader's command for a book investigation."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from math_engine.proofs.runner import (
    ORDER,
    TUTORIALS,
    REGISTRY,
    ProofError,
    investigation_dir,
    load_investigation,
    run_investigation,
    verify_output,
)

SYSTEMS = ("lean", "rocq", "python")
LABEL = {
    "lean": "Lean + Mathlib",
    "rocq": "Rocq",
    "python": "Python (exact)",
    "files": "Pinned inputs",
    "archive": "Historical record",
}
INTRO = {
    "kernel": "Running the kernels, the computation and the failure controls...",
    "computation": "Running the computation and the failure controls (no proof kernel)...",
    "historical": (
        "Verifying the recorded historical evidence against its pinned manifest, then "
        "running the fresh computation and controls (no kernel is run)..."
    ),
}


def add_parser(command: argparse._SubParsersAction) -> None:
    proof = command.add_parser(
        "proof",
        help="run a book investigation and write its evidence-bound notebook",
        description="Run one of the book's investigations end to end: both proof "
        "kernels, the independent computation and every failure control.",
    )
    proof.add_argument("name", nargs="?", help=f"one of: {', '.join(sorted(REGISTRY))}")
    proof.add_argument("--list", action="store_true", help="list the investigations")
    proof.add_argument("--out", type=Path, help="output directory (default: out/proof-NAME)")
    proof.add_argument(
        "--systems",
        help="comma-separated subset of lean,rocq,python (a partial run establishes nothing)",
    )
    proof.add_argument("--verify", type=Path, metavar="DIR", help="check an earlier run's files")
    proof.add_argument("--json", action="store_true", help="print result.json instead of a summary")


def run_proof_command(args: argparse.Namespace, repo: Path) -> int:
    try:
        return _run(args, repo)
    except ProofError as exc:
        print(f"math-engine proof: {exc}")
        return 2


def _run(args: argparse.Namespace, repo: Path) -> int:
    if args.verify:
        problems = verify_output(args.verify, repo)
        print("evidence intact" if not problems else "\n".join(problems))
        return 0 if not problems else 1
    if args.list or not args.name:
        for name in ORDER:
            inv = load_investigation(investigation_dir(repo, name))
            kind = inv.get("evidence_kind", "kernel")
            print(f"{name:14} {inv['id']:18} {kind:11} {inv['title']}")
        print("\nTutorials and reader-added investigations (not among the book's eight):")
        others = [n for n in REGISTRY if n not in ORDER and n not in TUTORIALS]
        for name in [*TUTORIALS, *others]:
            inv = load_investigation(investigation_dir(repo, name))
            kind = inv.get("evidence_kind", "kernel")
            print(f"{name:14} {inv['id']:18} {kind:11} {inv['title']}")
        return 0 if args.list else 2
    systems = None
    if args.systems:
        systems = {s.strip() for s in args.systems.split(",") if s.strip()}
        unknown = systems - set(SYSTEMS)
        if unknown:
            raise ProofError(f"unknown system(s): {', '.join(sorted(unknown))}")
    out = args.out or Path("out") / f"proof-{args.name}"
    inv = load_investigation(investigation_dir(repo, args.name))
    print(f"{inv['title']}  ({inv['id']})")
    if inv.get("tutorial"):
        print("TUTORIAL: a worked example, not one of the book's eight investigations.")
    print(f"Claim: {inv['claim']['mathematical_statement']}")
    print(INTRO[inv.get("evidence_kind", "kernel")])
    result = run_investigation(repo, args.name, out, systems=systems)
    if args.json:
        print(json.dumps(result, indent=2, ensure_ascii=False))
    else:
        print(summary(inv, result, out))
    return 0 if result["status"] not in {"run_failed", "partial_run"} else 1


def _args_tag(check: dict, result: dict) -> str:
    """Name the arguments when a contract runs the same computation more than once,
    so that two lines with the same label are visibly two different checks."""

    same = [
        c
        for c in result["checks"]
        if c["kind"] == "computation" and c.get("label") == check.get("label")
    ]
    if len(same) < 2:
        return ""
    args = " ".join(check.get("command", [])[1:])
    return f" [{args or check['id']}]"


def summary(inv: dict, result: dict, out: Path) -> str:
    lines = [""]
    for check in result["checks"]:
        label = check.get("label") or LABEL[check["system"]]
        if check["kind"] == "kernel":
            ok = sum(d["accepted"] for d in check["declarations"])
            lines.append(
                f"  {label:16} {ok}/{len(check['declarations'])} statements accepted "
                f"as written in the contract   [{check['status']}]"
            )
        elif check["kind"] in {"historical", "pinned_files"}:
            lines.append(f"  {label:16} {check['observed']}   [{check['status']}]")
        else:
            rec = check.get("record") or {}
            verdict = rec.get("verdict", "no record")
            lines.append(
                f"  {check.get('label', label)}{_args_tag(check, result)}: {verdict}   "
                f"[{check['status']}]"
            )
    controls = result["controls"]
    good = sum(c["status"] == "passed" for c in controls)
    lines.append(f"  {'Failure controls':16} {good}/{len(controls)} rejected as expected")
    for c in controls:
        if c["status"] != "passed":
            lines.append(f"      {c['id']}: {c.get('observed', c['status'])}")
    for check in result["checks"]:
        for d in check.get("declarations", []):
            if not d["accepted"]:
                lines.append(f"      {d['declaration']}: {'; '.join(d['reasons'])}")
    lines += [
        "",
        f"Status: {result['status']}",
        f"  {result['status_text']}",
        "",
        f"Notebook: {out / 'notebook.md'}   (also notebook.ipynb, result.json, SHA256SUMS)",
    ]
    return "\n".join(lines)
