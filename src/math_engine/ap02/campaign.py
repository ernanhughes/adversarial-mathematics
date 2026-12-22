"""MATH-AP-02 exploration campaign: memory-guided, route-aware, refinement-capable.

The model proposes; deterministic policy selects, budgets and classifies. Route
classification is computed from the executed proof, never from the strategy text.
"""

from __future__ import annotations

import json
import re
import subprocess
import time
from pathlib import Path
from typing import Literal

from pydantic import Field

from math_engine.ap.campaign import check_protection, checkpoint, load_state, write_json
from math_engine.ap.provider import ModelOutputTruncated, json_response
from math_engine.ap.records import Budget as ApBudget
from math_engine.ap.records import Candidate, identified, sha, unseal
from math_engine.ap02.domain import DomainCritic
from math_engine.ap02.memory import ResearchMemory
from math_engine.ap02.provider import Ap02Provider, ProviderTimeout
from math_engine.ap02.routes import adherence, compare, features, group
from math_engine.ap02.targets import TARGETS, header, public_statement
from math_engine.ap02.verifier import DockerVerifier, render
from math_engine.canonical import content_hash
from math_engine.experiments.lorentz import load_claim
from math_engine.models import FrozenModel
from math_engine.statement_ast import parse_lean_source

ROOT = Path(__file__).resolve().parents[3]
PROTECTION = "experiments/investigations/math-ap-01/protection.json"
SYSTEM = (
    "You are a mathematical proof researcher working in Lean 4 with Mathlib. Return only "
    "the requested JSON. Never assert that a proof is verified; the kernel decides. The "
    "theorem statement is frozen: no new assumptions, axioms, placeholders, comments, "
    "commands or metaprogramming. Proofs are tactic bodies only."
)


PLAN_KEYS = ("family", "principle", "intermediate_claims", "tools")


class Ap02Budget(FrozenModel):
    strategies_proposed: int = Field(default=4, ge=2, le=6)
    strategies_executed: int = Field(default=3, ge=1, le=4)
    revisions_per_strategy: int = Field(default=2, ge=0, le=4)
    diversify_per_strategy: int = Field(default=1, ge=0, le=2)
    checker_attempts: int = Field(default=12, ge=1, le=30)
    strategy_calls: int = Field(default=2, ge=1, le=4)
    construction_calls: int = Field(default=4, ge=1, le=8)
    revision_calls: int = Field(default=6, ge=0, le=12)
    diversify_calls: int = Field(default=3, ge=0, le=6)
    tokens: int = Field(default=150000, ge=1, le=500000)
    output_tokens: int = Field(default=12000, ge=256, le=32000)
    cost: float = Field(default=0.5, gt=0, le=5.0)
    seconds: int = Field(default=2400, ge=1, le=7200)
    checker_seconds: int = Field(default=150, ge=1, le=600)
    request_seconds: int = Field(default=600, ge=30, le=1800)
    truncation_retries: int = Field(default=1, ge=0, le=2)


class Ap02Config(FrozenModel):
    schema_version: Literal["math-ap02-campaign-v1"] = "math-ap02-campaign-v1"
    target: Literal["gamma-bridge", "null-coordinate", "lorentz-factor-bound"]
    memory_dir: str = ".ci/math-research-memory"
    related_claims: tuple[str, ...] = ()
    thinking: Literal["off", "minimal", "low", "medium", "high", "xhigh"] | None = "medium"
    budget: Ap02Budget = Ap02Budget()


class StrategyV2(FrozenModel):
    family: str = Field(min_length=3, max_length=80)
    principle: str = Field(min_length=20, max_length=2000)
    why_it_proves: str = Field(min_length=10, max_length=2000)
    difference_from_known: str = Field(min_length=10, max_length=2000)
    intermediate_claims: tuple[str, ...] = Field(min_length=1, max_length=8)
    assumptions: tuple[str, ...] = ()
    tools: tuple[str, ...] = ()


class Correction(FrozenModel):
    proof: str = Field(min_length=1, max_length=16000)
    explanation: str = Field(min_length=1, max_length=4000)
    correction: str = Field(default="", max_length=4000)
    changes_strategy: bool = False
    assumptions: tuple[str, ...] = ()


def _goal_and_hyps(root: Path, target) -> tuple[list[str], tuple[str, str], list[str], str]:
    head = header(root, target)
    sig = head.split("theorem candidate", 1)[1].rsplit(":= by", 1)[0]
    names = [n for b in re.findall("\\(([^():]+):\\s*\u211d\\)", sig) for n in b.split()]
    hyps = re.findall(r"\(h\w*\s*:\s*(.+?)\)\s*(?=\(|:)", sig)
    goal_text = sig.rsplit(") :", 1)[1].strip()
    for rel in ("≤", "<", "="):
        if rel in goal_text:
            left, right = goal_text.split(rel, 1)
            return names, (left.strip(), right.strip()), hyps, rel
    raise ValueError("unsupported goal")


def _declared_relation(claim: str) -> str:
    """Accept a bare relation or a full 'have name : R := proof' line."""
    text = " ".join(claim.split())
    m = re.match(r"^(?:have|show)\s+(?:\w+\s*)?:(?!=)\s*(.+?)(?:\s*:=.*)?$", text)
    return m[1] if m else text.split(":=", 1)[0].strip()


def _pseudo_body(claims) -> str:
    return "\n".join(
        f"have hdeclared{i} : {_declared_relation(c)} := sorry" for i, c in enumerate(claims)
    )


def investigate(
    config_path: Path,
    output: Path,
    *,
    provider=None,
    verifier=None,
    output_root: Path | None = None,
    root: Path = ROOT,
) -> dict:
    config = Ap02Config.model_validate_json(config_path.read_text(encoding="utf-8"))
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
    budget = config.budget
    memory = ResearchMemory(
        (output_root or root) / config.memory_dir if output_root else root / config.memory_dir
    )
    names, goal, hyps, _goal_rel = _goal_and_hyps(root, target)
    state = identified(
        "ap02-campaign",
        target=target.target_id,
        claim=claim.key,
        fingerprint=claim.fingerprint,
        memory_head=len(memory.records),
        config=config.model_dump(mode="json"),
    )
    state.update(
        strategies=[],
        attempts=[],
        routes=[],
        decisions=[],
        usage={},
        termination="running",
        model_failures=[],
        generation="live_pi" if provider is None else "simulated_generation",
    )
    write_json(
        output / "intake.json",
        {
            "claim": claim.model_dump(mode="json"),
            "statement": public_statement(root, target),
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
            model_calls=budget.strategy_calls
            + budget.construction_calls
            + budget.revision_calls
            + budget.diversify_calls
            + budget.truncation_retries * 4,
            seconds=budget.seconds,
            total_attempts=budget.checker_attempts,
            checker_seconds=min(budget.checker_seconds, 600),
        ),
        config.thinking,
        request_seconds=budget.request_seconds,
    )
    checker = verifier or DockerVerifier(root, target, budget.checker_seconds)
    role_caps = {
        "strategy": budget.strategy_calls,
        "construction": budget.construction_calls,
        "revision": budget.revision_calls,
        "diversify": budget.diversify_calls,
    }

    def save():
        state.update(
            tokens=model.tokens,
            cost=model.cost,
            model_calls=model.calls,
            wall_seconds=time.monotonic() - started,
        )
        check_protection(root, protected)
        checkpoint(output, state)

    def decide(kind: str, reason: str, memory_ids=(), **extra):
        item = {
            "decision": kind,
            "reason": reason,
            "memory_records": list(memory_ids),
            **extra,
            "at_attempts": len(state["attempts"]),
        }
        state["decisions"].append(item)
        memory.append(
            "decision",
            claim.key,
            "structurally_supported",
            item,
            evidence=[{"path": str(output / "state.json")}],
            source=state["id"],
        )

    def call(role: str, prompt: str) -> str:
        if state["usage"].get(role, 0) >= role_caps[role]:
            raise ValueError(f"{role}_call_budget_exhausted")
        if time.monotonic() - started > budget.seconds:
            raise ValueError("campaign_wall_budget_exhausted")
        state["usage"][role] = state["usage"].get(role, 0) + 1
        save()
        for retry in range(budget.truncation_retries + 1):
            model.remaining_seconds = budget.seconds - (time.monotonic() - started)
            text = (
                prompt
                if not retry
                else (
                    prompt + "\n\nYour previous answer ran out of output budget before the JSON. "
                    "Reason briefly and return the JSON promptly."
                )
            )
            try:
                return model.generate(system=SYSTEM, prompt=text)
            except ModelOutputTruncated as exc:
                state["model_failures"].append({"role": role, "failure": str(exc), "retry": retry})
                save()
            except ProviderTimeout as exc:
                state["model_failures"].append({"role": role, "failure": str(exc)})
                save()
                raise
        raise ValueError("model_output_truncated_after_retry")

    def check(strategy: dict, candidate: Candidate | Correction, parent, origin: str) -> dict:
        if len(state["attempts"]) >= budget.checker_attempts:
            raise ValueError("checker_attempt_budget_exhausted")
        if time.monotonic() - started > budget.seconds - 30:
            raise ValueError("campaign_wall_budget_exhausted")
        ordinal = len(state["attempts"]) + 1
        directory = output / f"attempt-{ordinal:02}"
        directory.mkdir()
        attempt_id = identified(
            "ap02-attempt", campaign=state["id"], ordinal=ordinal, proof=candidate.proof
        )["id"]
        write_json(
            directory / "proposal.json",
            {
                "attempt_id": attempt_id,
                "strategy_id": strategy["id"],
                "parent": parent,
                "origin": origin,
                "candidate": candidate.model_dump(mode="json"),
                "model_call": model.calls,
                "provider": model.provider_name,
                "model": model.model,
            },
        )
        try:
            source = render(
                header(root, target),
                Candidate(
                    proof=candidate.proof,
                    explanation=candidate.explanation,
                    assumptions=candidate.assumptions,
                ),
            )
            (directory / "Candidate.lean").write_text(source, encoding="utf-8")
            parse_lean_source(source, "candidate")
            result = checker.verify(directory)
        except ValueError as exc:
            result = {
                "status": "invalid_specification",
                "error": str(exc),
                "checker_seconds": 0,
                "mathematical_refutation": False,
            }
        write_json(directory / "verification.json", result)
        item = {
            "id": attempt_id,
            "ordinal": ordinal,
            "strategy_id": strategy["id"],
            "parent": parent,
            "origin": origin,
            "status": result["status"],
            "diagnosis": result.get("diagnosis"),
            "source": f"attempt-{ordinal:02}/Candidate.lean"
            if (directory / "Candidate.lean").is_file()
            else None,
            "proof_lines": len(candidate.proof.splitlines()),
            "checker_seconds": result.get("checker_seconds", 0),
            "axioms": result.get("axioms", []),
            "correspondence": "pending_independent_qualification",
            "seconds_from_start": time.monotonic() - started,
        }
        if isinstance(candidate, Correction):
            item.update(
                correction=candidate.correction, changes_strategy=candidate.changes_strategy
            )
        state["attempts"].append(item)
        save()
        evidence = [
            {
                "path": str(directory / "verification.json"),
                "sha256": sha(directory / "verification.json"),
            }
        ]
        if result["status"] == "kernel_accepted":
            body = candidate.proof
            route = features(body, names, goal, hyps, result.get("dependencies"))
            declared = adherence(
                [_declared_relation(c) for c in strategy["intermediate_claims"]],
                route,
                names,
                goal,
                hyps,
            )
            known = memory.duplicates_of(claim.key, route)
            in_campaign = [
                r["id"]
                for r in state["routes"]
                if compare(route, r["features"])["classification"] == "same_route"
            ]
            record = {
                "id": attempt_id,
                "strategy_id": strategy["id"],
                "family": strategy["family"],
                "features": route,
                "adherence": declared,
                "same_as_memory": known,
                "same_as_campaign": in_campaign,
            }
            state["routes"].append(record)
            evidence.append(
                {
                    "path": str(directory / "Candidate.lean"),
                    "sha256": sha(directory / "Candidate.lean"),
                }
            )
            memory.append(
                "route",
                claim.key,
                "kernel_verified",
                {
                    "features": route,
                    "family": strategy["family"],
                    "adherence": declared["status"],
                    "attempt": attempt_id,
                },
                evidence=evidence,
                source=state["id"],
            )
            for stmt in re.findall(r"have\s+\w*\s*:(?!=)\s*(.+?)\s*:=", " ".join(body.split())):
                memory.append(
                    "lemma",
                    claim.key,
                    "kernel_verified",
                    {
                        "statement": stmt,
                        "role": "checked inside accepted proof",
                        "attempt": attempt_id,
                    },
                    evidence=evidence,
                    source=state["id"],
                )
            save()
            return {**item, "route": record}
        diagnosis = result.get("diagnosis") or {"category": result["status"], "certain": True}
        memory.append(
            "failure",
            claim.key,
            "structurally_supported",
            {
                "category": diagnosis.get("category"),
                "family": strategy["family"],
                "summary": " | ".join(diagnosis.get("errors", []))[:400]
                or result.get("error", result["status"]),
                "attempt": attempt_id,
                "origin": origin,
            },
            evidence=evidence,
            source=state["id"],
        )
        save()
        feedback = (result.get("stdout") or result.get("error") or "")[-5000:]
        return {**item, "feedback": feedback}

    try:
        # 1. Deterministic criticism of the frozen claim; validated findings enter memory.
        critique = DomainCritic(claim.canonical_formulation).report(target.probes)
        write_json(output / "critic.json", critique)
        crit_ev = [{"path": str(output / "critic.json"), "sha256": sha(output / "critic.json")}]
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
                    evidence=crit_ev,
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
                    evidence=crit_ev,
                    source=state["id"],
                )
        for ob in critique["domain_obligations"]:
            if ob["status"] != "discharged_by_preceding_hypotheses":
                memory.append(
                    "open_question",
                    claim.key,
                    "structurally_supported",
                    {"question": f"{ob['kind']} for {ob['term']}: {ob['status']}"},
                    evidence=crit_ev,
                    source=state["id"],
                )
        save()

        # 2. Retrieve memory; record exactly which records shaped the prompt.
        context, used = memory.context(claim.key)
        related = []
        for other in config.related_claims:
            for lemma in memory.lemmas(other)[:8]:
                related.append(lemma["payload"]["statement"])
                used.append(lemma["record_id"])
        if related:
            context += "\n- VERIFIED LEMMAS ON RELATED CLAIMS: " + "; ".join(related)
        (output / "memory-context.txt").write_text(context, encoding="utf-8")
        decide("memory_context", "records supplied to the strategist", used)

        # 3. Strategy proposals.
        statement = public_statement(root, target)
        response = call(
            "strategy",
            f"Frozen theorem (Lean 4):\n{statement}\n\nResearch memory for this theorem:\n"
            f"{context}\n\nPropose exactly {budget.strategies_proposed} mathematically different "
            "proof strategies. Each must use a different representation, lemma structure or "
            "principle from each other AND from the verified routes above. Return JSON "
            "{strategies:[{family, principle, why_it_proves, difference_from_known, "
            "intermediate_claims:[Lean relations over the theorem variables that the proof "
            "will explicitly establish with have or calc], assumptions:[], tools:[]}]}. "
            "assumptions must be empty: the statement is frozen.",
        )
        try:
            proposals = [
                StrategyV2.model_validate(s) for s in json_response(response)["strategies"]
            ]
        except (ValueError, KeyError, TypeError) as exc:
            write_json(output / "strategies-rejected.json", {"error": str(exc)})
            response = call(
                "strategy",
                "Your previous answer was not valid for the schema: "
                f"{str(exc)[:800]}\nReturn only the JSON object. Theorem:\n{statement}",
            )
            proposals = [
                StrategyV2.model_validate(s) for s in json_response(response)["strategies"]
            ]
        screened = []
        for index, proposal in enumerate(proposals):
            planned = features(_pseudo_body(proposal.intermediate_claims), names, goal, hyps)
            dup_memory = memory.duplicates_of(claim.key, planned)
            dup_peer = [
                p["family"]
                for p in screened
                if compare(planned, p["planned_features"])["classification"] == "same_route"
            ]
            status = (
                "planned_duplicate_of_memory"
                if dup_memory
                else "planned_duplicate_of_proposal"
                if dup_peer
                else "unknown"
                if not planned["intermediate_expressions"]
                else "novel_plan"
            )
            screened.append(
                {
                    **identified(
                        "ap02-strategy",
                        campaign=state["id"],
                        index=index,
                        **proposal.model_dump(mode="json"),
                    ),
                    "planned_features": planned,
                    "screening": status,
                    "duplicate_memory_records": [d["record_id"] for d in dup_memory],
                    "duplicate_peers": dup_peer,
                }
            )
            memory.append(
                "strategy",
                claim.key,
                "proposed_observation",
                {
                    "family": proposal.family,
                    "principle": proposal.principle,
                    "intermediate_claims": list(proposal.intermediate_claims),
                    "screening": status,
                },
                source=state["id"],
            )
        priority = {
            "novel_plan": 0,
            "unknown": 1,
            "planned_duplicate_of_proposal": 2,
            "planned_duplicate_of_memory": 3,
        }
        ordered = sorted(screened, key=lambda s: priority[s["screening"]])
        selected = ordered[: budget.strategies_executed]
        for s in screened:
            chosen = s in selected
            decide(
                "strategy_selected" if chosen else "strategy_deferred",
                f"screening={s['screening']}",
                s["duplicate_memory_records"],
                strategy=s["family"],
            )
        state["strategies"] = screened
        write_json(output / "strategies.json", {"strategies": screened})
        save()

        # 4. Construct, verify, refine, diversify.
        for strategy in selected:
            prompt = (
                f"Frozen theorem (Lean 4):\n{statement}\n\nImplement THIS strategy faithfully; "
                "the proof must explicitly establish its intermediate claims with have/calc.\n"
                "Strategy: " + json.dumps({k: strategy[k] for k in PLAN_KEYS}) + "\n"
                f"Research memory:\n{context}\n\nReturn JSON {{proof, explanation, "
                "assumptions:[]}}; proof is the tactic body after := by."
            )
            try:
                candidate = Candidate.model_validate(json_response(call("construction", prompt)))
            except (TypeError, KeyError) as exc:
                decide("strategy_abandoned", f"unusable construction output: {exc}")
                continue
            except ProviderTimeout as exc:
                decide("strategy_abandoned", f"provider timeout: {exc}")
                continue
            except ValueError as exc:
                if "budget_exhausted" in str(exc):
                    raise
                decide("strategy_abandoned", f"unusable construction output: {str(exc)[:200]}")
                continue
            outcome = check(strategy, candidate, None, "model_generated")
            revisions = diversified = 0
            while True:
                if outcome["status"] == "kernel_accepted":
                    route = outcome["route"]
                    collapsed = route["same_as_memory"] or route["same_as_campaign"]
                    if collapsed:
                        summary = (
                            f"strategy '{strategy['family']}' (planned "
                            f"{strategy['intermediate_claims']}) executed the known "
                            f"representation {route['features']['intermediate_expressions']}"
                        )
                        memory.append(
                            "observation",
                            claim.key,
                            "structurally_supported",
                            {
                                "type": "route_collapse",
                                "summary": summary,
                                "attempt": outcome["id"],
                            },
                            evidence=[{"path": str(output / outcome["source"])}],
                            source=state["id"],
                        )
                    if not collapsed or diversified >= budget.diversify_per_strategy:
                        break
                    diversified += 1
                    ids = [d["record_id"] for d in route["same_as_memory"]]
                    decide(
                        "diversify",
                        "accepted proof collapsed onto a known route",
                        ids,
                        attempt=outcome["id"],
                    )
                    prompt = (
                        f"Frozen theorem:\n{statement}\nYour proof was kernel-accepted but it "
                        "passes through the same intermediate representation as an already "
                        f"verified route: {route['features']['intermediate_expressions']} "
                        f"(factor basis {route['features']['factor_basis']}). It therefore does "
                        "not count as a new route. Write a proof that genuinely implements the "
                        f"planned representation: {strategy['intermediate_claims']}. Establish "
                        "those intermediate claims explicitly. Return JSON {proof, explanation, "
                        "correction, changes_strategy, assumptions:[]}."
                    )
                    try:
                        revision = Correction.model_validate(
                            json_response(call("diversify", prompt))
                        )
                    except (TypeError, KeyError, ValueError) as exc:
                        # Unusable or unaffordable diversify output is evidence, never silent.
                        kind = (
                            "diversify_skipped"
                            if "budget_exhausted" in str(exc)
                            else "diversify_output_unusable"
                        )
                        decide(
                            kind, f"{type(exc).__name__}: {str(exc)[:300]}", attempt=outcome["id"]
                        )
                        break
                    outcome = check(strategy, revision, outcome["id"], "diversify_revision")
                    continue
                if outcome["status"] not in {"kernel_rejected", "invalid_specification"}:
                    decide("strategy_stopped", f"non-mathematical failure {outcome['status']}")
                    break
                if revisions >= budget.revisions_per_strategy:
                    decide(
                        "strategy_abandoned",
                        "revision budget for strategy exhausted",
                        attempt=outcome["id"],
                    )
                    break
                revisions += 1
                previous = (
                    (output / outcome["source"]).read_text(encoding="utf-8")
                    if outcome["source"]
                    else "(not rendered)"
                )
                diagnosis = outcome.get("diagnosis") or {}
                prompt = (
                    f"Frozen theorem:\n{statement}\nStrategy: {strategy['family']} - "
                    f"{strategy['principle']}\nYour previous candidate:\n{previous}\n\n"
                    f"REAL Lean checker output (authoritative):\n{outcome['feedback']}\n"
                    f"Deterministic diagnosis: {json.dumps(diagnosis)}\n"
                    "Correct the proof. Do not change the statement or add assumptions. "
                    "Return JSON {proof, explanation, correction (what you changed and why), "
                    "changes_strategy (boolean), assumptions:[]}."
                )
                try:
                    revision = Correction.model_validate(json_response(call("revision", prompt)))
                except (TypeError, KeyError) as exc:
                    decide("strategy_abandoned", f"unusable revision output: {exc}")
                    break
                except ValueError as exc:
                    if "budget_exhausted" in str(exc) or "truncated" in str(exc):
                        decide("strategy_abandoned", str(exc))
                        break
                    decide("strategy_abandoned", f"unusable revision output: {str(exc)[:200]}")
                    break
                outcome = check(strategy, revision, outcome["id"], "natural_revision")
        state["termination"] = "bounded_exploration_complete"
    except (ValueError, KeyError, TypeError, TimeoutError, subprocess.TimeoutExpired) as exc:
        message = str(exc) if isinstance(exc, ValueError) else ""
        state["termination"] = (
            "budget_exhausted"
            if message.endswith("budget_exhausted")
            else "provider_timeout"
            if isinstance(exc, (ProviderTimeout, subprocess.TimeoutExpired))
            else "blocked"
        )
        state["termination_detail"] = f"{type(exc).__name__}: {exc}"
    finally:
        finish(root, output, target, claim, memory, state, names, goal, hyps)
        save()
    return report(output)


def finish(root, output, target, claim, memory, state, names, goal, hyps) -> None:
    """Route evaluation, sealed-reference comparison and leakage audit (evaluation only)."""
    routes = [{"id": r["id"], "features": r["features"]} for r in state["routes"]]
    for r in memory.verified_routes(claim.key):
        if r["source"] != state["id"]:
            routes.append({"id": f"memory:{r['record_id']}", "features": r["payload"]["features"]})
    evaluation = group(routes)
    sealed = []
    for path in target.sealed:
        if not path.endswith(".lean"):
            continue
        text = (root / path).read_text(encoding="utf-8")
        body = text.split(":= by\n", 1)[1].split("\nend ", 1)[0] if ":= by\n" in text else ""
        ref = features(body, names, goal, hyps)
        sealed.append(
            {
                "reference": path,
                "sha256": sha(root / path),
                "features": ref,
                "vs_campaign": [
                    {"attempt": r["id"], **compare(r["features"], ref)} for r in state["routes"]
                ],
            }
        )
    leakage = []
    prompts = sorted(output.glob("model-*/prompt.txt"))
    # Statement text is public; only proof-body lines that are not part of it count.
    public = " ".join(public_statement(root, target).split())
    for path in target.sealed:
        text = (root / path).read_text(encoding="utf-8")
        lines = []
        for ln in text.split(":= by", 1)[-1].splitlines():
            core = " ".join(ln.strip().rstrip("=").split()).strip()
            if (
                len(core) > 25
                and not core.startswith(("--", "/-", "end", "#"))
                and core not in public
            ):
                lines.append(core)
        for prompt in prompts:
            content = " ".join(prompt.read_text(encoding="utf-8").split())
            hits = [ln for ln in lines if ln in content]
            if not hits:
                continue
            # Origin: text the model itself produced earlier is convergence, not leakage.
            number = int(prompt.parent.name.split("-")[1])
            earlier = " ".join(
                " ".join(r.read_text(encoding="utf-8").split())
                for r in sorted(output.glob("model-*/response.txt"))
                if int(r.parent.name.split("-")[1]) < number
            )
            for ln in hits:
                leakage.append(
                    {
                        "reference": path,
                        "prompt": prompt.parent.name,
                        "line": ln,
                        "origin": "model_generated_earlier" if ln in earlier else "system_inserted",
                    }
                )
    natural = [
        a
        for a in state["attempts"]
        if a["origin"] == "natural_revision" and a["status"] == "kernel_accepted"
    ]
    state["evaluation"] = {
        "route_evaluation": evaluation,
        "sealed_reference_comparison": sealed,
        "leakage": {
            "prompts_checked": len(prompts),
            "hits": leakage,
            "status": "LEAK"
            if any(h["origin"] == "system_inserted" for h in leakage)
            else "model_convergence_only"
            if leakage
            else "none_detected",
        },
        "natural_refinements": [
            {
                "accepted": a["id"],
                "parent": a["parent"],
                "parent_diagnosis": next(
                    (p["diagnosis"] for p in state["attempts"] if p["id"] == a["parent"]), None
                ),
                "changes_strategy": a.get("changes_strategy"),
                "correction": a.get("correction"),
            }
            for a in natural
        ],
    }


def report(output: Path) -> dict:
    state = load_state(output)
    ev = state.get("evaluation", {})
    per_strategy = []
    for s in state["strategies"]:
        attempts = [a for a in state["attempts"] if a["strategy_id"] == s["id"]]
        routes = [r for r in state["routes"] if r["strategy_id"] == s["id"]]
        per_strategy.append(
            {
                "family": s["family"],
                "screening": s["screening"],
                "executed": bool(attempts),
                "attempts": len(attempts),
                "accepted": sum(a["status"] == "kernel_accepted" for a in attempts),
                "failures": [a["diagnosis"] for a in attempts if a["status"] != "kernel_accepted"],
                "revisions": sum(a["origin"] != "model_generated" for a in attempts),
                "adherence": [r["adherence"]["status"] for r in routes],
                "route_representations": [
                    r["features"]["intermediate_expressions"] for r in routes
                ],
                "checker_seconds": round(sum(a["checker_seconds"] for a in attempts), 1),
            }
        )
    return {
        "campaign": state["id"],
        "target": state["target"],
        "claim": state["claim"],
        "generation": state["generation"],
        "termination": state["termination"],
        "termination_detail": state.get("termination_detail"),
        "tokens": state.get("tokens"),
        "cost": state.get("cost"),
        "model_calls": state.get("model_calls"),
        "usage_by_role": state["usage"],
        "wall_seconds": state.get("wall_seconds"),
        "strategies": per_strategy,
        "decisions": state["decisions"],
        "certified_distinct_routes": ev.get("route_evaluation", {}).get(
            "certified_distinct_routes"
        ),
        "route_groups": ev.get("route_evaluation", {}).get("groups"),
        "uncertain_pairs": ev.get("route_evaluation", {}).get("uncertain_pairs"),
        "natural_refinements": ev.get("natural_refinements"),
        "leakage": ev.get("leakage"),
        "sealed_reference_comparison": [
            {
                "reference": s["reference"],
                "vs_campaign": [(v["attempt"][:28], v["classification"]) for v in s["vs_campaign"]],
            }
            for s in ev.get("sealed_reference_comparison", [])
        ],
        "correspondence": "pending_independent_qualification",
        "novelty_claims": [],
    }


def seed_from_stage01(campaign_dir: Path, memory_dir: Path) -> dict:
    """Import Stage 01's verified routes and its observed collapse into memory."""
    state = load_state(campaign_dir.resolve())
    memory = ResearchMemory(memory_dir)
    target = TARGETS["null-coordinate"]
    names, goal, hyps, _ = _goal_and_hyps(ROOT, target)
    fam = {s["id"]: s["family"] for s in state["strategies"]}
    added = []
    for a in state["attempts"]:
        if a["status"] != "kernel_accepted" or a["origin"] != "model_generated":
            continue
        source = campaign_dir / a["source"]
        verification = campaign_dir / Path(a["source"]).parent / "verification.json"
        v = unseal(json.loads(verification.read_text(encoding="utf-8")))
        body = source.read_text(encoding="utf-8").split(":= by\n", 1)[1].split("\nend AP01", 1)[0]
        route = features(body, names, goal, hyps, v.get("dependencies"))
        added.append(
            memory.append(
                "route",
                state["claim"],
                "kernel_verified",
                {
                    "features": route,
                    "family": fam[a["strategy_id"]],
                    "attempt": a["id"],
                    "stage": "MATH-AP-01",
                },
                evidence=[
                    {"path": str(source), "sha256": sha(source)},
                    {"path": str(verification), "sha256": sha(verification)},
                ],
                source=state["id"],
            )["record_id"]
        )
    families = sorted(fam.values())
    memory.append(
        "observation",
        state["claim"],
        "structurally_supported",
        {
            "type": "route_collapse",
            "summary": f"Stage 01 strategies {families} all executed one representation; "
            "planned diversity did not survive implementation.",
        },
        evidence=[{"path": str(campaign_dir / "state.json")}],
        source=state["id"],
    )
    return {"imported_routes": added, "memory": str(memory.path)}


def stage01_regression() -> dict:
    """Mandatory: Stage 01's three accepted proofs must not certify three routes."""
    fx = json.loads(
        (ROOT / "experiments/investigations/math-ap-02/fixtures/route-regression.json").read_text(
            encoding="utf-8"
        )
    )
    target = TARGETS["null-coordinate"]
    names, goal, hyps, _ = _goal_and_hyps(ROOT, target)
    routes = [
        {
            "id": f"stage01:{a['family']}",
            "features": features(a["body"], names, goal, hyps, a["kernel_dependencies"]),
        }
        for a in fx["stage01_accepted"]
    ]
    stage01 = group(routes)
    with_stage00 = group(
        [
            *routes,
            {
                "id": "stage00:light-cone",
                "features": features(fx["stage00_light_cone"]["body"], names, goal, hyps),
            },
        ]
    )
    return {
        "stage01_apparent_routes": len(routes),
        "stage01": stage01,
        "with_stage00_sealed_reference": with_stage00,
        "fixture_sha256": content_hash(fx),
    }
