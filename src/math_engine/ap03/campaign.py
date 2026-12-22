"""MATH-AP-03 campaign: matched memory arms, strategy contracts, provenance, source guard.

Arms differ in exactly one input: the run-local research memory is either a verified copy
of a frozen snapshot (memory_on) or empty (memory_off). Prompt templates, budgets, model,
checker, analyser and evaluation are identical. Within-run state and verifier feedback are
present in both arms. Evaluation of every run is against the same frozen snapshot.
"""

from __future__ import annotations

import json
import re
import shutil
import time
from pathlib import Path
from typing import Literal

from pydantic import Field, field_validator

from math_engine.ap.campaign import check_protection, checkpoint, load_state, write_json
from math_engine.ap.provider import ModelOutputTruncated, json_response
from math_engine.ap.records import Budget as ApBudget
from math_engine.ap.records import Candidate, identified, sha
from math_engine.ap02.campaign import PROTECTION, SYSTEM, StrategyV2, _goal_and_hyps
from math_engine.ap02.domain import DomainCritic
from math_engine.ap02.memory import ResearchMemory
from math_engine.ap02.provider import Ap02Provider, ProviderTimeout
from math_engine.ap02.routes import features as features_v1
from math_engine.ap02.targets import TARGETS, header, public_statement
from math_engine.ap02.verifier import DockerVerifier, render
from math_engine.ap03 import contracts, provenance
from math_engine.ap03.routes_v2 import compare as compare_v2
from math_engine.ap03.routes_v2 import featurize as featurize_v2
from math_engine.ap03.snapshot import SourceChanged, SourceSnapshot
from math_engine.experiments.lorentz import load_claim
from math_engine.models import FrozenModel

ROOT = Path(__file__).resolve().parents[3]
STRATEGIST = (
    "\n\nPropose exactly {n} mathematically different proof strategies. Each must use a "
    "different representation, lemma structure or principle from each other AND from any "
    "verified routes above. Return JSON {{strategies:[{{family, principle, why_it_proves, "
    "difference_from_known, intermediate_claims:[Lean relations over the theorem variables "
    "that the proof will explicitly establish], assumptions:[], tools:[]}}]}}. assumptions "
    "must be empty: the statement is frozen."
)


class Ap03Budget(FrozenModel):
    strategies_proposed: int = Field(default=4, ge=2, le=6)
    strategies_executed: int = Field(default=3, ge=1, le=4)
    revisions_per_strategy: int = Field(default=1, ge=0, le=3)
    redirects_per_strategy: int = Field(default=1, ge=0, le=2)
    checker_attempts: int = Field(default=10, ge=1, le=30)
    strategy_calls: int = Field(default=2, ge=1, le=4)
    construction_calls: int = Field(default=3, ge=1, le=6)
    revision_calls: int = Field(default=3, ge=0, le=9)
    redirect_calls: int = Field(default=3, ge=0, le=6)
    repair_calls: int = Field(default=2, ge=0, le=6)
    tokens: int = Field(default=250000, ge=1, le=500000)
    output_tokens: int = Field(default=24000, ge=256, le=32000)
    cost: float = Field(default=0.5, gt=0, le=5.0)
    seconds: int = Field(default=2700, ge=1, le=7200)
    checker_seconds: int = Field(default=150, ge=1, le=600)
    request_seconds: int = Field(default=600, ge=30, le=1800)


class Ap03Config(FrozenModel):
    schema_version: Literal["math-ap03-campaign-v1"] = "math-ap03-campaign-v1"
    target: Literal["gamma-bridge", "null-coordinate", "lorentz-factor-bound"]
    arm: Literal["memory_on", "memory_off"]
    redirect_mode: Literal["natural", "contract"] = "contract"
    thinking: Literal["off", "minimal", "low", "medium", "high", "xhigh"] | None = "medium"
    forced_strategy: dict | None = None  # redirection experiment: fixed, model-proposed task
    budget: Ap03Budget = Ap03Budget()


class Correction3(FrozenModel):
    """Proof is the evidence; malformed metadata is recorded, never allowed to drop it."""

    proof: str = Field(min_length=1, max_length=16000)
    explanation: str = Field(default="", max_length=6000)
    correction: str = Field(default="", max_length=6000)
    changes_strategy: bool | None = None
    changes_strategy_raw: str | None = None
    assumptions: tuple[str, ...] = ()

    @field_validator("changes_strategy", mode="before")
    @classmethod
    def _lenient(cls, value):
        if isinstance(value, bool) or value is None:
            return value
        text = str(value).strip().lower()
        return {"true": True, "yes": True, "false": False, "no": False}.get(text)


def _resolve(root: Path, path: str) -> Path:
    p = Path(path)
    if p.is_file():
        return p
    parts = re.split(r"[\\/]", path)
    if ".ci" in parts:
        return root.joinpath(*parts[parts.index(".ci") :])
    return root / path


def _body(source: str) -> str:
    return re.split(r"\nend AP0\d", source.split(":= by\n", 1)[1], maxsplit=1)[0]


def known_routes(root: Path, memory: ResearchMemory, claim_key: str, names, goal, hyps):
    """Verified routes recomputed with analyser v2 from their hashed source evidence."""
    out = []
    for r in memory.verified_routes(claim_key):
        source = next((e for e in r["evidence"] if e["path"].endswith(".lean")), None)
        if source is None:
            continue
        path = _resolve(root, source["path"])
        if not path.is_file() or (source.get("sha256") and sha(path) != source["sha256"]):
            continue
        f2 = featurize_v2(_body(path.read_text(encoding="utf-8")), names, goal, hyps)
        out.append(
            {
                "id": r["record_id"],
                "features_v2": f2,
                "representation": f2["core_expressions"] or f2["comparisons"],
            }
        )
    return out


def lemma_applicable(lemma_claim_formulation: str, target_formulation: str) -> bool:
    """A lemma proved under hypotheses H may be offered only if H is within the target's."""
    try:
        h1 = DomainCritic(lemma_claim_formulation).hyps
        h2 = DomainCritic(target_formulation).hyps
    except ValueError:
        return False

    def key(h):
        return f"{h[0]}:{h[1]}|{h[2]}"

    return {key(h) for h in h1} <= {key(h) for h in h2}


def investigate(
    config_path: Path,
    output: Path,
    *,
    snapshot_dir: Path | None,
    provider=None,
    verifier=None,
    output_root: Path | None = None,
    root: Path = ROOT,
) -> dict:
    config = Ap03Config.model_validate_json(config_path.read_text(encoding="utf-8"))
    target = TARGETS[config.target]
    claim = load_claim(root / target.claim_path)
    if claim.fingerprint != target.fingerprint:
        raise ValueError("Frozen claim fingerprint changed")
    protected = json.loads((root / PROTECTION).read_text(encoding="utf-8"))
    check_protection(root, protected)
    output = output.resolve()
    if not output.is_relative_to((output_root or root / ".ci").resolve()):
        raise ValueError("Campaign output must be under .ci")
    output.mkdir(parents=True, exist_ok=False)
    source = SourceSnapshot(
        root,
        (
            target.claim_path,
            target.reference_file,
            *target.sealed,
            str(config_path.resolve().relative_to(root))
            if config_path.resolve().is_relative_to(root)
            else "",
        ),
    )
    write_json(output / "source-snapshot.json", source.record)
    budget = config.budget
    # -- memory arm: the ONLY difference between arms
    run_memory = output / "memory"
    run_memory.mkdir()
    snapshot_info = {"arm": config.arm, "snapshot": None}
    if snapshot_dir is None:
        raise ValueError("A frozen snapshot is required for both arms (used for evaluation)")
    snap_records = snapshot_dir / "records.jsonl"
    snap_sha = sha(snap_records)
    manifest = json.loads((snapshot_dir / "SNAPSHOT.json").read_text(encoding="utf-8"))
    if manifest["records_sha256"] != snap_sha:
        raise ValueError("Memory snapshot changed since it was frozen")
    snapshot_info["snapshot"] = {"dir": str(snapshot_dir), "records_sha256": snap_sha}
    if config.arm == "memory_on":
        shutil.copyfile(snap_records, run_memory / "records.jsonl")
    memory = ResearchMemory(run_memory)
    snapshot_memory = ResearchMemory(snapshot_dir)  # read-only use: evaluation reference
    names, goal, hyps, _ = _goal_and_hyps(root, target)
    statement = public_statement(root, target)
    state = identified(
        "ap03-campaign",
        target=target.target_id,
        claim=claim.key,
        fingerprint=claim.fingerprint,
        config=config.model_dump(mode="json"),
        source=source.record["tree_fingerprint"],
        memory=snapshot_info,
    )
    state.update(
        strategies=[],
        attempts=[],
        routes=[],
        decisions=[],
        usage={},
        model_failures=[],
        malformed=[],
        source_events=[],
        termination="running",
        generation="live_pi" if provider is None else "simulated_generation",
    )
    write_json(
        output / "intake.json",
        {
            "claim": claim.model_dump(mode="json"),
            "statement": statement,
            "memory": snapshot_info,
            "sealed_reference_hashes": {p: sha(root / p) for p in target.sealed},
        },
    )
    checkpoint(output, state)
    started = time.monotonic()
    model = provider or Ap02Provider(
        root,
        output,
        ApBudget(
            tokens=budget.tokens,
            output_tokens=budget.output_tokens,
            cost=budget.cost,
            model_calls=min(
                60,
                budget.strategy_calls
                + budget.construction_calls
                + budget.revision_calls
                + budget.redirect_calls
                + budget.repair_calls
                + 4,
            ),
            seconds=budget.seconds,
            total_attempts=budget.checker_attempts,
            checker_seconds=budget.checker_seconds,
        ),
        config.thinking,
        request_seconds=budget.request_seconds,
    )
    checker = verifier or DockerVerifier(root, target, budget.checker_seconds)
    caps = {
        "strategy": budget.strategy_calls,
        "construction": budget.construction_calls,
        "revision": budget.revision_calls,
        "redirect": budget.redirect_calls,
        "repair": budget.repair_calls,
    }

    def save():
        state.update(
            tokens=model.tokens,
            cost=model.cost,
            model_calls=model.calls,
            wall_seconds=time.monotonic() - started,
            source_events=source.events,
        )
        check_protection(root, protected)
        checkpoint(output, state)

    def decide(kind, reason, records=(), **extra):
        state["decisions"].append(
            {"decision": kind, "reason": reason, "memory_records": list(records), **extra}
        )

    def call(role: str, segments: list[tuple[str, str]]) -> str:
        source.guard(f"before {role} call")
        if state["usage"].get(role, 0) >= caps[role]:
            raise ValueError(f"{role}_call_budget_exhausted")
        if time.monotonic() - started > budget.seconds:
            raise ValueError("campaign_wall_budget_exhausted")
        state["usage"][role] = state["usage"].get(role, 0) + 1
        prompt, manifest = provenance.assemble(segments)
        model.remaining_seconds = budget.seconds - (time.monotonic() - started)
        try:
            return model.generate(system=SYSTEM, prompt=prompt)
        except ModelOutputTruncated as exc:
            state["model_failures"].append({"role": role, "failure": "output_exhausted"})
            raise ValueError("model_output_exhausted") from exc
        except ProviderTimeout:
            state["model_failures"].append({"role": role, "failure": "provider_timeout"})
            raise
        finally:
            directory = output / f"model-{model.calls:03}"
            if directory.is_dir():
                (directory / "provenance.json").write_text(
                    json.dumps({"role": role, "segments": manifest}, indent=1), encoding="utf-8"
                )
            save()

    def parse(role, raw, schema, segments):
        """Validate; one bounded schema-repair call; malformed output is not evidence."""
        try:
            return schema.model_validate(json_response(raw))
        except (ValueError, TypeError, KeyError) as exc:
            first = f"{type(exc).__name__}: {str(exc)[:500]}"
        try:
            repaired = call(
                "repair",
                [
                    (
                        "template",
                        "Your previous reply did not match the required JSON schema.\n"
                        f"Validation error: {first}\nReturn ONLY the corrected JSON object "
                        "with the same mathematical content.\nPrevious reply:\n",
                    ),
                    ("previous_candidate", raw[-12000:]),
                ],
            )
            return schema.model_validate(json_response(repaired))
        except (ValueError, TypeError, KeyError) as exc:
            state["malformed"].append(
                {
                    "role": role,
                    "first_error": first,
                    "after_repair": f"{type(exc).__name__}: {str(exc)[:300]}",
                }
            )
            return None

    def check(strategy, proof_obj, parent, origin, contract):
        source.guard("before kernel check")
        if len(state["attempts"]) >= budget.checker_attempts:
            raise ValueError("checker_attempt_budget_exhausted")
        ordinal = len(state["attempts"]) + 1
        directory = output / f"attempt-{ordinal:02}"
        directory.mkdir()
        attempt_id = identified(
            "ap03-attempt", campaign=state["id"], ordinal=ordinal, proof=proof_obj.proof
        )["id"]
        write_json(
            directory / "proposal.json",
            {
                "attempt_id": attempt_id,
                "origin": origin,
                "parent": parent,
                "strategy": strategy["id"],
                "candidate": proof_obj.model_dump(mode="json"),
                "contract": contract,
            },
        )
        try:
            src = render(
                header(root, target),
                Candidate(
                    proof=proof_obj.proof, explanation="-", assumptions=proof_obj.assumptions
                ),
            )
            (directory / "Candidate.lean").write_text(src, encoding="utf-8")
            result = checker.verify(directory)
        except ValueError as exc:
            result = {"status": "invalid_specification", "error": str(exc), "checker_seconds": 0}
        write_json(directory / "verification.json", result)
        item = {
            "id": attempt_id,
            "ordinal": ordinal,
            "strategy_id": strategy["id"],
            "family": strategy["family"],
            "parent": parent,
            "origin": origin,
            "status": result["status"],
            "diagnosis": result.get("diagnosis"),
            "checker_seconds": result.get("checker_seconds", 0),
            "seconds_from_start": time.monotonic() - started,
            "source": f"attempt-{ordinal:02}/Candidate.lean"
            if (directory / "Candidate.lean").is_file()
            else None,
            "correspondence": "pending_independent_qualification",
        }
        if result["status"] == "kernel_accepted":
            f1 = features_v1(proof_obj.proof, names, goal, hyps, result.get("dependencies"))
            f2 = featurize_v2(proof_obj.proof, names, goal, hyps)
            prohibited = known_routes(root, memory, claim.key, names, goal, hyps) + [
                {
                    "id": r["id"],
                    "features_v2": r["features_v2"],
                    "representation": r["features_v2"]["core_expressions"],
                }
                for r in state["routes"]
            ]
            item.update(
                adherence=contracts.adherence(
                    strategy["intermediate_claims"], proof_obj.proof, names
                ),
                collapse=contracts.collapse(f2, prohibited),
            )
            state["routes"].append(
                {
                    "id": attempt_id,
                    "strategy_id": strategy["id"],
                    "features_v1": f1,
                    "features_v2": f2,
                }
            )
            evidence = [
                {"path": str(directory / p), "sha256": sha(directory / p)}
                for p in ("Candidate.lean", "verification.json")
            ]
            memory.append(
                "route",
                claim.key,
                "kernel_verified",
                {
                    "features": f1,
                    "features_v2": f2,
                    "family": strategy["family"],
                    "attempt": attempt_id,
                    "toolchain": result.get("image"),
                    "verifier": "lean4 kernel (pinned image)",
                },
                evidence=evidence,
                source=state["id"],
            )
        else:
            memory.append(
                "failure",
                claim.key,
                "structurally_supported",
                {
                    "category": (result.get("diagnosis") or {}).get("category", result["status"]),
                    "family": strategy["family"],
                    "attempt": attempt_id,
                },
                evidence=[
                    {
                        "path": str(directory / "verification.json"),
                        "sha256": sha(directory / "verification.json"),
                    }
                ],
                source=state["id"],
            )
        state["attempts"].append(item)
        save()
        return {**item, "feedback": (result.get("stdout") or result.get("error") or "")[-5000:]}

    try:
        critique = DomainCritic(claim.canonical_formulation).report(target.probes)
        write_json(output / "critic.json", critique)
        ev = [{"path": str(output / "critic.json"), "sha256": sha(output / "critic.json")}]
        for n in critique["necessity"]:
            if n["necessary"]:
                memory.append(
                    "counterexample",
                    claim.key,
                    "solver_supported_counterexample",
                    {
                        "description": f"dropping premise {n['hypothesis']} breaks the "
                        "claim under Lean semantics",
                        "witness": n["without_it"]["witness"],
                    },
                    evidence=ev,
                    source=state["id"],
                )
        for p in critique["probes"]:
            if p["result"]["status"] == "counterexample_validated":
                memory.append(
                    "counterexample",
                    claim.key,
                    "solver_supported_counterexample",
                    {
                        "description": f"probe {p['name']}: {p['formulation']} is false",
                        "witness": p["result"]["witness"],
                    },
                    evidence=ev,
                    source=state["id"],
                )
        context, used = memory.context(claim.key)
        (output / "memory-context.txt").write_text(context, encoding="utf-8")
        decide("memory_context", f"{len(used)} records supplied ({config.arm})", used)
        save()

        if config.forced_strategy is not None:
            raw = json.dumps({"strategies": [config.forced_strategy]})
            decide("forced_strategy", "redirection experiment: fixed model-proposed strategy")
        else:
            raw = call(
                "strategy",
                [
                    ("template", "Frozen theorem (Lean 4):\n"),
                    ("statement", statement),
                    ("template", "\n\nResearch memory for this theorem:\n"),
                    ("memory", context),
                    (
                        "template",
                        STRATEGIST.format(n=budget.strategies_proposed),
                    ),
                ],
            )

        class _Strategies(FrozenModel):
            strategies: tuple[StrategyV2, ...]

        parsed = parse("strategy", raw, _Strategies, None)
        if parsed is None:
            raise ValueError("strategy_output_malformed")
        known = known_routes(root, memory, claim.key, names, goal, hyps)
        screened = []
        for index, s in enumerate(parsed.strategies):
            body = "\n".join(
                f"have d{i} : {contracts.declared_relation(c)} := sorry"
                for i, c in enumerate(s.intermediate_claims)
            )
            planned = featurize_v2(body, names, goal, hyps)
            dup = [
                k["id"]
                for k in known
                if compare_v2(planned, k["features_v2"])["classification"] == "same_route"
            ]
            status = (
                "planned_duplicate_of_memory"
                if dup
                else "unknown"
                if not (planned["core_expressions"] or planned["comparisons"])
                else "novel_plan"
            )
            screened.append(
                {
                    **identified(
                        "ap03-strategy",
                        campaign=state["id"],
                        index=index,
                        **s.model_dump(mode="json"),
                    ),
                    "screening": status,
                    "duplicate_memory_records": dup,
                }
            )
            memory.append(
                "strategy",
                claim.key,
                "proposed_observation",
                {
                    "family": s.family,
                    "intermediate_claims": list(s.intermediate_claims),
                    "screening": status,
                },
                source=state["id"],
            )
        order = {"novel_plan": 0, "unknown": 1, "planned_duplicate_of_memory": 2}
        selected = sorted(screened, key=lambda x: order[x["screening"]])[
            : budget.strategies_executed
        ]
        for s in screened:
            decide(
                "strategy_selected" if s in selected else "strategy_deferred",
                f"screening={s['screening']}",
                s["duplicate_memory_records"],
                strategy=s["family"],
            )
        state["strategies"] = screened
        write_json(output / "strategies.json", {"strategies": screened})
        save()
        attempted = sorted(
            {r["payload"]["family"] for r in memory.query(kind="strategy", claim=claim.key)}
        )
        for strategy in selected:
            prohibited = known_routes(root, memory, claim.key, names, goal, hyps)
            c = contracts.contract(
                target.target_id,
                statement,
                strategy,
                prohibited,
                attempted,
                1 + budget.revisions_per_strategy,
            )
            plan = json.dumps(
                {k: strategy[k] for k in ("family", "principle", "intermediate_claims")}
            )
            if config.redirect_mode == "natural":
                segs = [
                    ("template", "Frozen theorem (Lean 4):\n"),
                    ("statement", statement),
                    (
                        "template",
                        "\n\nImplement THIS strategy faithfully; the proof must "
                        "explicitly establish its intermediate claims with have/calc.\n"
                        "Strategy: ",
                    ),
                    ("strategy", plan),
                    ("template", "\nResearch memory (known routes do not count as new):\n"),
                    ("memory", context),
                ]
            else:
                segs = [
                    ("template", "Frozen theorem (Lean 4):\n"),
                    ("statement", statement),
                    ("template", "\n\nImplement this strategy faithfully.\nStrategy: "),
                    ("strategy", plan),
                    ("template", "\n"),
                    ("contract", contracts.render_contract(c)),
                ]
            raw = call(
                "construction",
                [
                    *segs,
                    (
                        "template",
                        "\nReturn JSON {proof, explanation, assumptions:[]}; proof is the "
                        "tactic body after := by.",
                    ),
                ],
            )
            cand = parse("construction", raw, Correction3, None)
            if cand is None:
                decide("strategy_abandoned", "malformed construction output")
                continue
            outcome = check(strategy, cand, None, "model_generated", c)
            revisions = redirects = 0
            while True:
                if outcome["status"] == "kernel_accepted":
                    col = outcome["collapse"]["status"]
                    if (
                        col not in {"collapsed", "possibly_collapsed"}
                        or redirects >= budget.redirects_per_strategy
                    ):
                        break
                    redirects += 1
                    hit = [
                        v["route"]
                        for v in outcome["collapse"]["verdicts"]
                        if v["classification"] in {"same_route", "possibly_related"}
                    ]
                    decide(
                        "redirect",
                        f"accepted proof {col} onto known routes",
                        hit,
                        attempt=outcome["id"],
                        mode=config.redirect_mode,
                    )
                    prohibited = known_routes(root, memory, claim.key, names, goal, hyps)
                    rep = next(r for r in state["routes"] if r["id"] == outcome["id"])
                    if config.redirect_mode == "natural":
                        segs = [
                            ("template", "Frozen theorem:\n"),
                            ("statement", statement),
                            (
                                "template",
                                "\nYour proof was kernel-accepted but passes "
                                "through an already known representation: ",
                            ),
                            (
                                "template",
                                json.dumps(
                                    rep["features_v2"]["core_expressions"]
                                    or rep["features_v2"]["comparisons"]
                                ),
                            ),
                            (
                                "template",
                                "\nIt does not count as a new route. Write a proof "
                                "that genuinely implements the planned representation: ",
                            ),
                            ("strategy", json.dumps(strategy["intermediate_claims"])),
                            (
                                "template",
                                "\nReturn JSON {proof, explanation, correction, "
                                "changes_strategy (true/false), assumptions:[]}.",
                            ),
                        ]
                    else:
                        c = contracts.contract(
                            target.target_id, statement, strategy, prohibited, attempted, 1
                        )
                        segs = [
                            ("template", "Frozen theorem:\n"),
                            ("statement", statement),
                            (
                                "template",
                                "\nYour accepted proof collapsed onto a prohibited "
                                "route. Write a new proof that satisfies this contract.\n",
                            ),
                            ("contract", contracts.render_contract(c)),
                            (
                                "template",
                                "\nReturn JSON {proof, explanation, correction, "
                                "changes_strategy (true/false), assumptions:[]}.",
                            ),
                        ]
                    try:
                        raw = call("redirect", segs)
                    except ValueError as exc:
                        decide("redirect_skipped", str(exc))
                        break
                    redirected = parse("redirect", raw, Correction3, None)
                    if redirected is None:
                        decide(
                            "redirect_output_malformed",
                            "schema repair failed",
                            attempt=outcome["id"],
                        )
                        break
                    outcome = check(
                        strategy, redirected, outcome["id"], f"redirect_{config.redirect_mode}", c
                    )
                    continue
                if (
                    outcome["status"] not in {"kernel_rejected", "invalid_specification"}
                    or revisions >= budget.revisions_per_strategy
                ):
                    decide("strategy_stopped", f"status={outcome['status']}", attempt=outcome["id"])
                    break
                revisions += 1
                previous = (
                    (output / outcome["source"]).read_text(encoding="utf-8")
                    if outcome["source"]
                    else "(not rendered)"
                )
                raw = call(
                    "revision",
                    [
                        ("template", "Frozen theorem:\n"),
                        ("statement", statement),
                        (
                            "template",
                            f"\nStrategy: {strategy['family']}\nYour previous candidate:\n",
                        ),
                        ("previous_candidate", previous),
                        ("template", "\nREAL Lean checker output (authoritative):\n"),
                        ("checker_output", outcome["feedback"]),
                        (
                            "template",
                            "\nCorrect the proof without changing the statement or adding "
                            "assumptions. Return JSON {proof, explanation, correction, "
                            "changes_strategy (true/false), assumptions:[]}.",
                        ),
                    ],
                )
                fixed = parse("revision", raw, Correction3, None)
                if fixed is None:
                    decide("strategy_abandoned", "malformed revision output")
                    break
                outcome = check(strategy, fixed, outcome["id"], "natural_revision", None)
        state["termination"] = "bounded_exploration_complete"
    except SourceChanged as exc:
        state["termination"] = "source_changed"
        state["termination_detail"] = str(exc)
    except (ValueError, KeyError, TypeError, TimeoutError) as exc:
        message = str(exc)
        state["termination"] = (
            "budget_exhausted"
            if message.endswith("budget_exhausted")
            else "provider_timeout"
            if isinstance(exc, ProviderTimeout)
            else "blocked"
        )
        state["termination_detail"] = f"{type(exc).__name__}: {message[:300]}"
    finally:
        state["evaluation"] = evaluate(
            root, output, state, snapshot_memory, claim, target, names, goal, hyps, statement
        )
        save()
    return summary(output)


def evaluate(root, output, state, snapshot_memory, claim, target, names, goal, hyps, statement):
    """Identical for both arms: routes judged against the same frozen snapshot."""
    snapshot_routes = known_routes(root, snapshot_memory, claim.key, names, goal, hyps)
    accepted = [r for r in state["routes"]]
    new_vs_snapshot, not_same_vs_snapshot = [], []
    for r in accepted:
        kinds = [
            compare_v2(r["features_v2"], s["features_v2"])["classification"]
            for s in snapshot_routes
        ]
        if kinds and all(k == "distinct_route" for k in kinds):
            new_vs_snapshot.append(r["id"])
        if "same_route" not in kinds:
            not_same_vs_snapshot.append(r["id"])
    groups = []
    for r in accepted:  # campaign-internal grouping by v2 same_route
        for g in groups:
            if compare_v2(r["features_v2"], g[0]["features_v2"])["classification"] == "same_route":
                g.append(r)
                break
        else:
            groups.append([r])
    new_groups = [g for g in groups if any(r["id"] in new_vs_snapshot for r in g)]
    attempts = state["attempts"]
    natural_fail = [
        a for a in attempts if a["status"] != "kernel_accepted" and a["origin"] == "model_generated"
    ]
    refinements = [
        a
        for a in attempts
        if a["origin"] == "natural_revision" and a["status"] == "kernel_accepted"
    ]
    redirects = [a for a in attempts if a["origin"].startswith("redirect_")]
    good_redirects = [
        a
        for a in redirects
        if a["status"] == "kernel_accepted"
        and a.get("collapse", {}).get("status") in {"distinct_from_known", "no_known_routes"}
    ]
    first_new = min(
        (a["seconds_from_start"] for a in attempts if a["id"] in new_vs_snapshot), default=None
    )
    return {
        "analyser": "ap03-route-analysis-v2",
        "snapshot_routes": len(snapshot_routes),
        "proposed_strategies": len(state["strategies"]),
        "generated_proofs": len(attempts),
        "valid_structured_outputs": len(attempts),
        "malformed_outputs": len(state["malformed"]),
        "kernel_accepted": len(accepted),
        "campaign_route_groups": len(groups),
        "new_routes_vs_snapshot": len(new_groups),
        "routes_not_same_as_snapshot": len(not_same_vs_snapshot),
        "duplicates_of_snapshot": len(accepted) - len(not_same_vs_snapshot),
        "natural_failures": len(natural_fail),
        "successful_refinements": len(refinements),
        "redirect_attempts": len(redirects),
        "successful_redirects": len(good_redirects),
        "time_to_first_new_route_seconds": first_new,
        "checker_seconds": round(sum(a["checker_seconds"] for a in attempts), 1),
        "leakage": provenance.audit(output, root, target.sealed, statement),
    }


def summary(output: Path) -> dict:
    state = load_state(output)
    return {
        k: state.get(k)
        for k in (
            "id",
            "target",
            "claim",
            "generation",
            "termination",
            "termination_detail",
            "tokens",
            "cost",
            "model_calls",
            "usage",
            "wall_seconds",
            "memory",
            "evaluation",
            "decisions",
            "malformed",
            "source_events",
        )
    } | {
        "attempts": [
            {
                k: a.get(k)
                for k in (
                    "ordinal",
                    "family",
                    "origin",
                    "status",
                    "diagnosis",
                    "adherence",
                    "collapse",
                )
            }
            for a in state["attempts"]
        ],
        "novelty_claims": [],
    }
