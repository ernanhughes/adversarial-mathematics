"""Pre-registered matched experiments: snapshot freezing, run plan, paired comparison."""

from __future__ import annotations

import json
import shutil
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

from math_engine.ap.records import sha
from math_engine.ap02.memory import ResearchMemory

ROOT = Path(__file__).resolve().parents[3]
EXP = ROOT / "experiments/investigations/math-ap-03"


def freeze_snapshot(source: Path, target: Path) -> dict:
    memory = ResearchMemory(source)  # validates the hash chain before freezing
    target.mkdir(parents=True, exist_ok=False)
    shutil.copyfile(source / "records.jsonl", target / "records.jsonl")
    manifest = {
        "frozen_at": datetime.now(UTC).isoformat(),
        "source": str(source),
        "records": len(memory.records),
        "records_sha256": sha(target / "records.jsonl"),
        "by_kind": dict(Counter(r["kind"] for r in memory.records)),
        "use": "read-only reference for both arms; memory_on runs work on a per-run copy",
    }
    (target / "SNAPSHOT.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return manifest


def _load(run: Path) -> dict:
    from math_engine.ap03.campaign import summary

    return summary(run.resolve())


def compare(plan_path: Path, runs_root: Path) -> dict:
    """Apply the decision rule frozen in the plan; never re-specified after results."""
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    rows = []
    for item in plan["memory_runs"]:
        run = runs_root / item["output"]
        if not (run / "state.json").is_file():
            rows.append({**item, "status": "missing"})
            continue
        s = _load(run)
        e = s["evaluation"] or {}
        rows.append(
            {
                **item,
                "status": "valid" if s["termination"] in plan["valid_terminations"] else "invalid",
                "termination": s["termination"],
                **{k: e.get(k) for k in plan["metrics"]},
                "tokens": s["tokens"],
                "cost": s["cost"],
                "model_calls": s["model_calls"],
                "wall_seconds": s["wall_seconds"],
                "decisions": Counter(d["decision"] for d in s["decisions"]),
                "memory_records_used": next(
                    (
                        len(d["memory_records"])
                        for d in s["decisions"]
                        if d["decision"] == "memory_context"
                    ),
                    None,
                ),
            }
        )
    primary = plan["primary_outcome"]
    verdicts = {}
    for target in plan["targets"]:
        pairs = []
        for rep in range(1, plan["reps"][target] + 1):
            on = next(
                (
                    r
                    for r in rows
                    if r["target"] == target and r["arm"] == "memory_on" and r["rep"] == rep
                ),
                None,
            )
            off = next(
                (
                    r
                    for r in rows
                    if r["target"] == target and r["arm"] == "memory_off" and r["rep"] == rep
                ),
                None,
            )
            if on and off and on["status"] == off["status"] == "valid":
                pairs.append((on[primary], off[primary]))
        on_total, off_total = sum(p[0] for p in pairs), sum(p[1] for p in pairs)
        wins = sum(a > b for a, b in pairs)
        losses = sum(a < b for a, b in pairs)
        if len(pairs) < plan["minimum_valid_pairs"][target]:
            verdict = "inconclusive_insufficient_valid_pairs"
        elif on_total > off_total and losses == 0 and wins >= plan["minimum_wins"][target]:
            verdict = "memory_improves"
        elif off_total > on_total and wins == 0 and losses >= plan["minimum_wins"][target]:
            verdict = "memory_harms"
        else:
            verdict = "inconclusive"
        verdicts[target] = {
            "valid_pairs": pairs,
            "on_total": on_total,
            "off_total": off_total,
            "wins": wins,
            "losses": losses,
            "verdict": verdict,
        }
    arms = {}
    for arm in ("memory_on", "memory_off"):
        valid = [r for r in rows if r["arm"] == arm and r["status"] == "valid"]
        arms[arm] = {
            m: sum((r.get(m) or 0) for r in valid)
            for m in [*plan["metrics"], "tokens", "model_calls"]
        }
        arms[arm]["cost"] = round(sum(r["cost"] or 0 for r in valid), 4)
        arms[arm]["wall_seconds"] = round(sum(r["wall_seconds"] or 0 for r in valid))
        arms[arm]["runs"] = len(valid)
        new = arms[arm].get(primary) or 0
        arms[arm]["tokens_per_new_route"] = round(arms[arm]["tokens"] / new) if new else None
    return {
        "plan": plan["plan_id"],
        "plan_sha256": sha(plan_path),
        "rows": rows,
        "verdicts": verdicts,
        "arms": arms,
        "rule": plan["decision_rule"],
    }


def redirect_report(plan_path: Path, runs_root: Path) -> dict:
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    rows = []
    for item in plan["redirect_runs"]:
        run = runs_root / item["output"]
        if not (run / "state.json").is_file():
            rows.append({**item, "status": "missing"})
            continue
        s = _load(run)
        first = next((a for a in s["attempts"] if a["origin"] == "model_generated"), None)
        accepted = [a for a in s["attempts"] if a["status"] == "kernel_accepted"]
        rows.append(
            {
                **item,
                "termination": s["termination"],
                "malformed": len(s["malformed"]),
                "valid_structured_output": first is not None,
                "first_attempt_status": first and first["status"],
                "accepted": bool(accepted),
                "needed_revision": bool(accepted) and accepted[0]["origin"] != "model_generated",
                "adherence": [a["adherence"]["status"] for a in accepted],
                "collapse": [a["collapse"]["status"] for a in accepted],
                "usable_alternative": any(
                    a["collapse"]["status"] in {"distinct_from_known", "no_known_routes"}
                    for a in accepted
                ),
                "tokens": s["tokens"],
                "cost": s["cost"],
            }
        )
    by_mode = {}
    for mode in ("natural", "contract"):
        rs = [r for r in rows if r.get("mode") == mode and "accepted" in r]
        by_mode[mode] = {
            "trials": len(rs),
            "valid_output": sum(r["valid_structured_output"] for r in rs),
            "kernel_accepted": sum(r["accepted"] for r in rs),
            "adherence_implemented": sum("implemented" in r["adherence"] for r in rs),
            "collapsed_or_possibly": sum(
                any(c in {"collapsed", "possibly_collapsed"} for c in r["collapse"]) for r in rs
            ),
            "usable_alternative": sum(r["usable_alternative"] for r in rs),
            "malformed": sum(r["malformed"] for r in rs),
        }
    return {"plan": plan["plan_id"], "rows": rows, "by_mode": by_mode}
