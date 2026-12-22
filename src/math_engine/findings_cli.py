"""``math-engine finding ...`` commands for structured investigation findings."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from math_engine.findings import (
    ArgumentReconstruction,
    FindingContext,
    FindingStore,
    InvestigationFinding,
    SourceBinding,
    check_finding,
    dossier_json,
    export_dossier,
    supersede,
)
from math_engine.models import Claim, EvidenceResult


def add_finding_parser(command: argparse._SubParsersAction) -> None:  # type: ignore[type-arg]
    finding = command.add_parser(
        "finding", help="create, validate, inspect and export investigation findings"
    )
    action = finding.add_subparsers(dest="action", required=True)

    def with_store(parser: argparse.ArgumentParser) -> None:
        parser.add_argument("--store", type=Path, required=True, help="findings directory")

    def with_context(parser: argparse.ArgumentParser) -> None:
        parser.add_argument(
            "--context", type=Path, required=True, help="finding context JSON (see docs)"
        )

    create = action.add_parser("create", help="validate a proposed finding and store it")
    create.add_argument("file", type=Path)
    with_store(create)
    with_context(create)

    validate = action.add_parser("validate", help="validate findings against their context")
    validate.add_argument("files", type=Path, nargs="+")
    with_context(validate)

    show = action.add_parser("show", help="print one stored finding and its standing")
    show.add_argument("finding_id")
    with_store(show)
    with_context(show)

    list_ = action.add_parser("list", help="list findings for an investigation")
    list_.add_argument("investigation_id")
    with_store(list_)

    obligations = action.add_parser("obligations", help="list unresolved obligations")
    obligations.add_argument("investigation_id")
    with_store(obligations)

    sup = action.add_parser("supersede", help="store a new version replacing a finding")
    sup.add_argument("finding_id")
    sup.add_argument("changes", type=Path, help="JSON object of changed fields")
    with_store(sup)
    with_context(sup)

    export = action.add_parser("export", help="write a reviewable finding dossier")
    export.add_argument("investigation_id")
    export.add_argument("--output", type=Path, default=None)
    with_store(export)
    with_context(export)


def load_context(path: Path, repo_root: Path) -> FindingContext:
    """Load a finding context file.

    Format::

        {"reconstructions": ["path.json", ...],
         "current_revisions": {"reconstruction-id": "r1"},
         "sources": [{"source_id": ..., "version": ..., "content_sha256": ...}],
         "claims": ["claim.json", ...],
         "evidence": ["result.json", ...]}

    Paths are relative to the repository root.
    """

    data = json.loads(path.read_text(encoding="utf-8"))

    def resolve(item: str) -> Path:
        candidate = Path(item)
        return candidate if candidate.is_absolute() else repo_root / candidate

    reconstructions = {}
    for item in data.get("reconstructions", []):
        rec = ArgumentReconstruction.model_validate_json(resolve(item).read_text(encoding="utf-8"))
        reconstructions[rec.key] = rec
    claims = {}
    for item in data.get("claims", []):
        claim = Claim.model_validate_json(resolve(item).read_text(encoding="utf-8"))
        claims[claim.key] = claim
    evidence = {}
    for item in data.get("evidence", []):
        result = EvidenceResult.model_validate_json(resolve(item).read_text(encoding="utf-8"))
        evidence[result.result_id] = result
    sources = {
        binding.source_id: binding
        for binding in (SourceBinding.model_validate(raw) for raw in data.get("sources", []))
    }
    return FindingContext(
        reconstructions=reconstructions,
        sources=sources,
        claims=claims,
        evidence=evidence,
        current_revisions=dict(data.get("current_revisions", {})),
    )


def _print(value: object) -> None:
    print(json.dumps(value, indent=2, sort_keys=True))


def run_finding_command(args: argparse.Namespace, repo_root: Path) -> int:
    def absolute(path: Path) -> Path:
        return path if path.is_absolute() else repo_root / path

    try:
        if args.action in {"list", "obligations"}:
            store = FindingStore(absolute(args.store))
            items = store.for_investigation(args.investigation_id)
            if args.action == "list":
                _print(
                    [
                        {
                            "finding_id": item.finding_id,
                            "version": item.finding_version,
                            "kind": item.kind.value,
                            "statement": item.statement,
                            "supersedes": item.supersedes,
                        }
                        for item in items
                    ]
                )
            else:
                _print(
                    {
                        item.finding_id: list(item.unresolved_obligations)
                        for item in items
                        if item.unresolved_obligations
                    }
                )
            return 0

        context = load_context(absolute(args.context), repo_root)
        if args.action == "validate":
            failures = 0
            for path in args.files:
                finding = InvestigationFinding.model_validate_json(
                    absolute(path).read_text(encoding="utf-8")
                )
                check = check_finding(finding, context)
                _print(check.model_dump(mode="json"))
                failures += check.standing.value == "invalid"
            return 1 if failures else 0

        store = FindingStore(absolute(args.store))
        if args.action == "create":
            finding = InvestigationFinding.model_validate_json(
                absolute(args.file).read_text(encoding="utf-8")
            )
            check = check_finding(finding, context, store.all())
            if check.standing.value == "invalid":
                _print(check.model_dump(mode="json"))
                return 1
            store.save(finding)
            print(finding.finding_id)
            return 0
        if args.action == "show":
            finding = store.load(args.finding_id)
            _print(
                {
                    "finding": finding.model_dump(mode="json"),
                    "check": check_finding(finding, context, store.all()).model_dump(mode="json"),
                }
            )
            return 0
        if args.action == "supersede":
            old = store.load(args.finding_id)
            changes = json.loads(absolute(args.changes).read_text(encoding="utf-8"))
            new = supersede(old, **changes)
            check = check_finding(new, context, store.all())
            if check.standing.value == "invalid":
                _print(check.model_dump(mode="json"))
                return 1
            store.save(new)
            print(new.finding_id)
            return 0
        if args.action == "export":
            text = dossier_json(
                export_dossier(store.for_investigation(args.investigation_id), context)
            )
            if args.output is None:
                sys.stdout.write(text)
            else:
                output = absolute(args.output)
                output.parent.mkdir(parents=True, exist_ok=True)
                output.write_text(text, encoding="utf-8")
            return 0
    except (OSError, ValueError, KeyError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    raise AssertionError("unreachable finding action")
