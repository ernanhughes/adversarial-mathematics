"""Additive CLI; preserves the existing math-engine CLI and all accepted source."""

from __future__ import annotations

import argparse
import json
from pathlib import Path


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    local = commands.add_parser("verify-local")
    local.add_argument("source", type=Path)
    local.add_argument("--timeout", type=int, default=120)
    critic = commands.add_parser("critic")
    critic.add_argument("claim", type=Path)
    adversarial = commands.add_parser("adversarial")
    adversarial.add_argument("output", type=Path)
    adversarial.add_argument("--p7-bundle", type=Path)
    adversarial.add_argument("--live", action="store_true")
    adversarial.add_argument("--rounds", type=int, default=2)
    propose = commands.add_parser("propose-chapter")
    propose.add_argument("campaign", type=Path)
    propose.add_argument("output", type=Path)
    for name in ("investigate", "strategies", "attempts", "verify", "report"):
        command = commands.add_parser(name)
        command.add_argument("output", type=Path)
        if name == "investigate":
            command.add_argument("--config", type=Path, required=True)
            command.add_argument("--resume", action="store_true")
    args = parser.parse_args()
    if args.action == "verify-local":
        from math_engine.ap.verifier import local_verify

        print(json.dumps(local_verify(Path("/source"), args.source, args.timeout)))
        return 0
    if args.action == "critic":
        from math_engine.ap.critic import Critic

        claim = json.loads(args.claim.read_text(encoding="utf-8"))
        claim = claim.get("candidate_claim", claim)
        print(json.dumps(Critic(claim["canonical_formulation"]).report(claim), indent=2))
        return 0
    if args.action == "adversarial":
        from math_engine.ap import adversarial as adv
        from math_engine.ap.records import Budget

        output = args.output.resolve()
        provider = None
        if args.live:
            from math_engine.ap.provider import PiProvider

            output.mkdir(parents=True, exist_ok=False)
            budget = Budget(model_calls=args.rounds, tokens=40000, cost=0.25)
            provider = PiProvider(adv.ROOT, output, budget, "medium")
        result = adv.run(output, bundle=args.p7_bundle, provider=provider, rounds=args.rounds)
        print(json.dumps(result, indent=2))
        return 0
    if args.action == "propose-chapter":
        from math_engine.ap.proposal import build

        print(json.dumps(build(args.campaign, args.output.resolve()), indent=2))
        return 0
    from math_engine.ap.campaign import inspect_bundle, investigate

    if args.action == "investigate":
        result = investigate(args.config, args.output, resume=args.resume)
    else:
        result = inspect_bundle(args.output, args.action)
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
