"""MATH-AP-02 CLI (additive; does not touch the Stage 01 `math_engine.ap` identity)."""

from __future__ import annotations

import argparse
import json
from pathlib import Path


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    local = sub.add_parser("verify-local")
    local.add_argument("target")
    local.add_argument("source", type=Path)
    local.add_argument("--timeout", type=int, default=150)
    inv = sub.add_parser("investigate")
    inv.add_argument("--config", type=Path, required=True)
    inv.add_argument("output", type=Path)
    rep = sub.add_parser("report")
    rep.add_argument("output", type=Path)
    seed = sub.add_parser("seed-memory")
    seed.add_argument("stage01_campaign", type=Path)
    seed.add_argument("--memory", type=Path, default=Path(".ci/math-research-memory"))
    sub.add_parser("regression")
    crit = sub.add_parser("critic")
    crit.add_argument("target")
    query = sub.add_parser("memory-query")
    query.add_argument("--memory", type=Path, default=Path(".ci/math-research-memory"))
    query.add_argument("--claim")
    query.add_argument("--kind")
    query.add_argument("--category")
    query.add_argument("--verified-only", action="store_true")
    refs = sub.add_parser("qualify-references")
    refs.add_argument("output", type=Path)
    opp = sub.add_parser("chapter20-opportunity")
    opp.add_argument("campaign", type=Path)
    opp.add_argument("output", type=Path)
    args = parser.parse_args()

    if args.action == "verify-local":
        from math_engine.ap02.verifier import local_verify

        print(json.dumps(local_verify(Path("/source"), args.target, args.source, args.timeout)))
        return 0
    from math_engine.ap02 import campaign

    if args.action == "investigate":
        result = campaign.investigate(args.config, args.output)
    elif args.action == "report":
        result = campaign.report(args.output.resolve())
    elif args.action == "seed-memory":
        result = campaign.seed_from_stage01(args.stage01_campaign, args.memory)
    elif args.action == "regression":
        result = campaign.stage01_regression()
    elif args.action == "critic":
        from math_engine.ap02.domain import DomainCritic
        from math_engine.ap02.targets import TARGETS
        from math_engine.experiments.lorentz import load_claim

        target = TARGETS[args.target]
        claim = load_claim(campaign.ROOT / target.claim_path)
        result = DomainCritic(claim.canonical_formulation).report(target.probes)
    elif args.action == "memory-query":
        from math_engine.ap02.memory import ResearchMemory

        memory = ResearchMemory(args.memory)
        if args.category:
            records = memory.failures(args.claim, args.category)
        else:
            records = memory.query(
                kind=args.kind, claim=args.claim, verified_only=args.verified_only
            )
        result = {"count": len(records), "records": records}
    elif args.action == "qualify-references":
        result = qualify_references(args.output.resolve())
    else:
        from math_engine.ap02.report import chapter20_opportunity

        result = chapter20_opportunity(args.campaign.resolve(), args.output.resolve())
    print(json.dumps(result, indent=2, ensure_ascii=False, default=str))
    return 0


def qualify_references(output: Path) -> dict:
    """Kernel-check every sealed Lean reference through the same trusted verifier."""
    import re

    from math_engine.ap.records import Candidate, sha
    from math_engine.ap02.campaign import ROOT
    from math_engine.ap02.targets import TARGETS, header
    from math_engine.ap02.verifier import DockerVerifier, render

    output.mkdir(parents=True, exist_ok=False)
    results = {}
    for target in TARGETS.values():
        checker = DockerVerifier(ROOT, target)
        for index, path in enumerate(p for p in target.sealed if p.endswith(".lean")):
            text = (ROOT / path).read_text(encoding="utf-8")
            body = text.split(":= by\n", 1)[1]
            body = re.split(r"\n\s*\n|\nend ", body, maxsplit=1)[0]
            body = "\n".join(
                line[2:] if line.startswith("  ") else line for line in body.splitlines()
            )
            directory = output / target.target_id / f"ref-{index}"
            directory.mkdir(parents=True)
            source = render(header(ROOT, target), Candidate(proof=body, explanation="sealed"))
            (directory / "Candidate.lean").write_text(source, encoding="utf-8")
            result = checker.verify(directory)
            (directory / "verification.json").write_text(
                json.dumps(result, indent=2), encoding="utf-8"
            )
            results[f"{target.target_id}:{path}"] = {
                "sha256": sha(ROOT / path),
                "status": result["status"],
                "diagnosis": result.get("diagnosis"),
                "axioms": result.get("axioms"),
            }
    return results


if __name__ == "__main__":
    raise SystemExit(main())
