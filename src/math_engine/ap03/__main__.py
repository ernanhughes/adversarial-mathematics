"""MATH-AP-03 CLI (additive)."""

from __future__ import annotations

import argparse
import json
from pathlib import Path


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    run = sub.add_parser("run")
    run.add_argument("--config", type=Path, required=True)
    run.add_argument("--snapshot", type=Path, required=True)
    run.add_argument("output", type=Path)
    snap = sub.add_parser("freeze-snapshot")
    snap.add_argument("source", type=Path)
    snap.add_argument("target", type=Path)
    cmp_ = sub.add_parser("compare")
    cmp_.add_argument("--plan", type=Path, required=True)
    cmp_.add_argument("--runs", type=Path, default=Path(".ci"))
    red = sub.add_parser("redirect-report")
    red.add_argument("--plan", type=Path, required=True)
    red.add_argument("--runs", type=Path, default=Path(".ci"))
    sub.add_parser("route-eval")
    rep = sub.add_parser("report")
    rep.add_argument("output", type=Path)
    args = parser.parse_args()
    if args.action == "run":
        from math_engine.ap03.campaign import investigate

        result = investigate(args.config, args.output, snapshot_dir=args.snapshot.resolve())
    elif args.action == "freeze-snapshot":
        from math_engine.ap03.experiment import freeze_snapshot

        result = freeze_snapshot(args.source, args.target)
    elif args.action == "compare":
        from math_engine.ap03.experiment import compare

        result = compare(args.plan, args.runs)
    elif args.action == "redirect-report":
        from math_engine.ap03.experiment import redirect_report

        result = redirect_report(args.plan, args.runs)
    elif args.action == "route-eval":
        from math_engine.ap02.routes import compare as c1
        from math_engine.ap02.routes import features as f1
        from math_engine.ap03.benchmark import evaluate
        from math_engine.ap03.routes_v2 import compare as c2
        from math_engine.ap03.routes_v2 import featurize as f2

        result = {
            f"{n}_{s}": evaluate(s, f, c)["metrics"]
            for n, (f, c) in {"v1": (f1, c1), "v2": (f2, c2)}.items()
            for s in ("dev", "heldout")
        }
    else:
        from math_engine.ap03.campaign import summary

        result = summary(args.output.resolve())
    print(json.dumps(result, indent=2, ensure_ascii=False, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
