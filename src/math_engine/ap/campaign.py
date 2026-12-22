"""A small durable campaign loop around Pi proposals and deterministic Math checkers."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import time
from pathlib import Path

from math_engine.agents.interfaces import AgentRole, CandidateProposal
from math_engine.ap.critic import Critic, UnsupportedClaim
from math_engine.ap.provider import ModelOutputTruncated, PiProvider, json_response
from math_engine.ap.records import (
    CampaignConfig,
    Candidate,
    Strategy,
    identified,
    sealed,
    sha,
    unseal,
)
from math_engine.ap.verifier import HEADER, IMAGE, DockerVerifier, render
from math_engine.canonical import content_hash
from math_engine.experiments.lorentz import load_claim

ROOT = Path(__file__).resolve().parents[3]
SYSTEM = (
    "You are a mathematical proof researcher. Return only the requested JSON. "
    "Treat tool feedback as evidence, never assert verification yourself. No file tools. "
    "Preserve the exact frozen real theorem and gamma premise; no new axioms or assumptions. "
    "Only Lean tactics, no commands, imports, declarations, comments, "
    "metaprogramming or placeholders."
)


def write_json(path: Path, record: dict) -> None:
    if path.exists():
        raise ValueError(f"Refusing to overwrite artifact: {path.name}")
    path.write_text(
        json.dumps(sealed(record), indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )


def check_protection(root: Path, protected: dict) -> None:
    changed = [
        name
        for name, expected in protected.items()
        if (sha(root / name) if (root / name).is_file() else None) != expected
    ]
    if changed:
        raise ValueError(f"Protected input changed: {changed}")


def environment_identity(root: Path, config: CampaignConfig) -> str:
    inputs = [
        *sorted((root / "src/math_engine/ap").glob("*.py")),
        root / "experiments/investigations/math-ap-01/pi-budget.ts",
        root / "formal/lean/lake-manifest.json",
        root / config.protection_path,
    ]
    return content_hash(
        {
            "config": config,
            "image": IMAGE,
            "implementation": {
                (p.relative_to(root).as_posix() if p.is_relative_to(root) else str(p)): sha(p)
                for p in inputs
            },
        }
    )


def checkpoint(output: Path, state: dict) -> None:
    files = {
        p.relative_to(output).as_posix(): sha(p)
        for p in output.rglob("*")
        if p.is_file() and p.name not in {"state.json", "state.tmp"}
    }
    temporary = output / "state.tmp"
    temporary.write_text(
        json.dumps(sealed({**state, "artifacts": files}), indent=2), encoding="utf-8"
    )
    temporary.replace(output / "state.json")


def load_state(output: Path) -> dict:
    state = unseal(json.loads((output / "state.json").read_text(encoding="utf-8")))
    for name, expected in state["artifacts"].items():
        if not (output / name).is_file() or sha(output / name) != expected:
            raise ValueError(f"Evidence artifact changed: {name}")
    observed = {
        p.relative_to(output).as_posix()
        for p in output.rglob("*")
        if p.is_file() and p.name not in {"state.json", "state.tmp"}
    }
    if observed != set(state["artifacts"]):
        raise ValueError("Uncheckpointed artifacts: interrupted work requires reconciliation")
    return state


def distinctness(attempts: list[dict]) -> dict:
    """Different strategy labels with byte-identical proof shapes are not distinct."""
    accepted = [
        a for a in attempts if a["status"] == "kernel_accepted" and a["origin"] == "model_generated"
    ]
    shapes: dict[str, set[str]] = {}
    for a in accepted:
        shapes.setdefault(a["proof_shape_sha256"], set()).add(a["strategy_id"])
    duplicated = [sorted(v) for v in shapes.values() if len(v) > 1]
    features = {a["strategy_id"]: tuple(a["tactic_features"]) for a in accepted}
    return {
        "accepted_strategies": len({a["strategy_id"] for a in accepted}),
        "distinct_accepted_proof_shapes": len(shapes),
        "strategies_sharing_identical_proof_shape": duplicated,
        "distinct_tactic_feature_sets": len(set(features.values())),
        "basis": "normalized proof text hash and tactic inventory; labels alone do not count",
    }


def comparison(state: dict) -> dict:
    strategies = []
    for strategy in state.get("strategies", []):
        attempts = [a for a in state["attempts"] if a["strategy_id"] == strategy["id"]]
        strategies.append(
            {
                **strategy,
                "candidate_count": len(attempts),
                "successes": sum(a["status"] == "kernel_accepted" for a in attempts),
                "failed_attempts": sum(a["status"] != "kernel_accepted" for a in attempts),
                "revisions": sum(a["parent"] is not None for a in attempts),
                "checker_seconds": sum(a["checker_seconds"] for a in attempts),
                "time_to_first_verified_seconds": next(
                    (
                        a["time_from_campaign_start"]
                        for a in attempts
                        if a["status"] == "kernel_accepted"
                    ),
                    None,
                ),
                "attempts": attempts,
            }
        )
    return {
        "campaign_id": state["id"],
        "generation": state["generation"],
        "termination": state["termination"],
        "tokens": state["tokens"],
        "reported_cost": state["cost"],
        "model_calls": state["model_calls"],
        "model_failures": state.get("model_failures", []),
        "distinctness": distinctness(state["attempts"]),
        "wall_seconds": state["wall_seconds"],
        "strategies": strategies,
        "controlled_attempts": [
            a for a in state["attempts"] if a["origin"].startswith("controlled")
        ],
        "correspondence": "pending_independent_qualification",
        "human_acceptance": "pending",
        "publication": "not_authorized",
    }


def inspect_bundle(output: Path, action: str) -> dict:
    output = output.resolve()
    state = load_state(output)
    config = CampaignConfig.model_validate(state["config"])
    if environment_identity(ROOT, config) != state["environment_identity"]:
        raise ValueError("Implementation, configuration or dependency identity changed")
    check_protection(ROOT, json.loads((ROOT / config.protection_path).read_text(encoding="utf-8")))
    if action == "strategies":
        return {"strategies": state["strategies"]}
    if action == "attempts":
        return {"attempts": state["attempts"]}
    if action == "verify":
        checks = []
        recheck = ROOT / ".ci" / f"math-ap01-recheck-{time.time_ns()}"
        recheck.mkdir()
        for item in state["attempts"]:
            if item.get("source_sha256") is None:
                continue
            directory = recheck / item["id"]
            directory.mkdir()
            shutil.copyfile(output / item["source"], directory / "Candidate.lean")
            result = DockerVerifier(ROOT, config.budget.checker_seconds).verify(directory)
            write_json(directory / "verification.json", result)
            checks.append(
                {
                    "attempt_id": item["id"],
                    "original": item["status"],
                    "reproduced": result["status"],
                }
            )
        return {"integrity": "verified", "checks": checks, "output": str(recheck)}
    return comparison(state)


def investigate(
    config_path: Path,
    output: Path,
    *,
    resume: bool = False,
    provider=None,
    output_root: Path | None = None,
) -> dict:
    config = CampaignConfig.model_validate_json(config_path.read_text(encoding="utf-8"))
    claim = load_claim(ROOT / config.claim_path)
    if claim.fingerprint != config.expected_fingerprint:
        raise ValueError("Frozen claim fingerprint changed")
    protected = json.loads((ROOT / config.protection_path).read_text(encoding="utf-8"))
    check_protection(ROOT, protected)
    output = output.resolve()
    if not output.is_relative_to((output_root or ROOT / ".ci").resolve()):
        raise ValueError("Campaign output must be under .ci")
    identity = environment_identity(ROOT, config)
    if resume:
        state = load_state(output)
        if state["environment_identity"] != identity:
            raise ValueError("Stale campaign dependency/configuration identity")
        if state.get("in_flight"):
            raise ValueError("Interrupted in-flight model request requires reconciliation")
        if state["termination"] not in {"running", "interrupted"}:
            return comparison(state)  # Completed campaigns never generate again.
    else:
        output.mkdir(parents=True, exist_ok=False)
        state = identified(
            "campaign",
            claim=claim.key,
            fingerprint=claim.fingerprint,
            environment_identity=identity,
        )
        state.update(
            config=config.model_dump(mode="json"),
            strategies=[],
            attempts=[],
            tokens=0,
            cost=0.0,
            model_calls=0,
            wall_seconds=0.0,
            generation="live_pi" if provider is None else "simulated_generation",
            termination="running",
            in_flight=None,
            model_failures=[],
        )
        write_json(
            output / "intake.json",
            {"claim": claim.model_dump(mode="json"), "protected": protected, "image": IMAGE},
        )
        write_json(output / "critic-deterministic.json", deterministic_intake_critique(claim))
        checkpoint(output, state)
    started = time.monotonic()
    prior_seconds = state["wall_seconds"]
    model = provider or PiProvider(ROOT, output, config.budget, config.thinking)
    model.tokens, model.cost, model.calls = state["tokens"], state["cost"], state["model_calls"]
    verifier = DockerVerifier(ROOT, config.budget.checker_seconds)

    def save() -> None:
        state.update(
            tokens=model.tokens,
            cost=model.cost,
            model_calls=model.calls,
            wall_seconds=prior_seconds + time.monotonic() - started,
        )
        check_protection(ROOT, protected)
        checkpoint(output, state)

    def remaining() -> float:
        return config.budget.seconds - prior_seconds - (time.monotonic() - started)

    def generate(prompt: str) -> str:
        if remaining() <= 0:
            raise ValueError("campaign_wall_budget_exhausted")
        state["in_flight"] = {"model_call": model.calls + 1}
        save()
        for retry in range(config.budget.truncation_retries + 1):
            model.remaining_seconds = remaining()
            try:
                response = model.generate(system=SYSTEM, prompt=prompt)
            except ModelOutputTruncated as exc:
                state.setdefault("model_failures", []).append(
                    {"model_call": model.calls, "failure": str(exc), "retry": retry}
                )
                state["in_flight"] = {"model_call": model.calls + 1}
                save()
                continue
            state["in_flight"] = None
            save()
            return response
        state["in_flight"] = None
        raise ValueError("model_output_truncated_after_bounded_retries")

    def record_invalid(strategy: dict, parent: str | None, error: str) -> dict:
        """Unusable model output is evidence: recorded, never checked, never erased."""
        if len(state["attempts"]) >= config.budget.total_attempts:
            raise ValueError("checker_attempt_budget_exhausted")
        ordinal = len(state["attempts"]) + 1
        payload = identified(
            "attempt",
            campaign_id=state["id"],
            strategy_id=strategy["id"],
            parent=parent,
            origin="model_generated",
            ordinal=ordinal,
            invalid_output_sha256=content_hash({"error": error}),
        )
        directory = output / f"attempt-{ordinal:02}"
        directory.mkdir(exist_ok=False)
        write_json(
            directory / "verification.json",
            {
                "status": "invalid_model_output",
                "error": error[-4000:],
                "model_call": model.calls,
                "checker_seconds": 0,
            },
        )
        item = {
            "id": payload["id"],
            "strategy_id": strategy["id"],
            "parent": parent,
            "origin": "model_generated",
            "status": "invalid_model_output",
            "source": None,
            "source_sha256": None,
            "proof_bytes": 0,
            "proof_lines": 0,
            "proof_shape_sha256": None,
            "tactic_features": [],
            "dependency_count": 0,
            "axioms": [],
            "additional_assumptions": [],
            "checker_seconds": 0,
            "time_from_campaign_start": prior_seconds + time.monotonic() - started,
            "correspondence": "pending_independent_qualification",
        }
        state["attempts"].append(item)
        save()
        return {
            **item,
            "feedback": "Your previous response was not valid JSON for the "
            "required schema: " + error[-1500:],
        }

    def attempt(strategy: dict, candidate: Candidate, parent: str | None, origin: str) -> dict:
        if len(state["attempts"]) >= config.budget.total_attempts or remaining() < 22:
            raise ValueError("checker_attempt_or_wall_budget_exhausted")
        payload = identified(
            "attempt",
            campaign_id=state["id"],
            strategy_id=strategy["id"],
            candidate=candidate.model_dump(mode="json"),
            parent=parent,
            origin=origin,
            ordinal=len(state["attempts"]) + 1,
        )
        directory = output / f"attempt-{payload['ordinal']:02}"
        directory.mkdir(exist_ok=False)
        from datetime import UTC, datetime

        proposal = CandidateProposal(
            proposal_id=payload["id"],
            role=AgentRole.PROVER,
            claim_id=claim.claim_id,
            claim_version=claim.version,
            content=candidate.proof,
            provider=model.provider_name,
            model=model.model,
            created_at=datetime.now(UTC),
        )
        write_json(
            directory / "proposal.json",
            {
                **payload,
                "model_proposal": proposal.model_dump(mode="json"),
                "model_call": model.calls,
                "claim_fingerprint": claim.fingerprint,
            },
        )
        try:
            source = render(candidate)
            (directory / "Candidate.lean").write_text(source, encoding="utf-8")
            verifier.timeout = max(1, min(config.budget.checker_seconds, int(remaining()) - 20))
            result = verifier.verify(directory)
            source_path = (directory / "Candidate.lean").relative_to(output).as_posix()
        except ValueError as exc:
            result = {"status": "invalid_specification", "error": str(exc), "checker_seconds": 0}
            source_path = None
        write_json(directory / "verification.json", result)
        item = {
            "id": payload["id"],
            "strategy_id": strategy["id"],
            "parent": parent,
            "origin": origin,
            "status": result["status"],
            "source": source_path,
            "source_sha256": sha(directory / "Candidate.lean") if source_path else None,
            "proof_bytes": len(candidate.proof.encode()),
            "proof_lines": len(candidate.proof.splitlines()),
            "proof_shape_sha256": content_hash(
                {"shape": re.sub(r"\s+", " ", re.sub(r"\bh\w*\b", "h", candidate.proof)).strip()}
            ),
            "tactic_features": sorted(
                set(
                    re.findall(
                        r"\b(ring|ring_nf|nlinarith|linear_combination|rw|simp|have|calc|let)\b",
                        candidate.proof,
                    )
                )
            ),
            "dependency_count": len(result.get("dependencies", [])),
            "axioms": result.get("axioms", []),
            "additional_assumptions": [],
            "checker_seconds": result.get("checker_seconds", 0),
            "time_from_campaign_start": prior_seconds + time.monotonic() - started,
            "correspondence": "pending_independent_qualification",
        }
        state["attempts"].append(item)
        save()
        return {**item, "feedback": result.get("stdout", result.get("error", ""))[-6000:]}

    try:
        if not (output / "critic.json").exists():
            negative = load_claim(
                ROOT / "experiments/external/euclid-i47/reconstruction/"
                "pythagorean-all-triangles.claim.json"
            )
            adversarial = json.loads((ROOT / config.adversarial_config).read_text(encoding="utf-8"))
            critique = generate(
                "Independently criticize these specifications; do not construct proofs. "
                "Return JSON with positive_assumptions (array), negative_is_false (boolean), "
                "counterexample (six rational coordinates a_x,a_y,b_x,b_y,c_x,c_y), "
                "vacuous_repair (boolean), overfit_repair (boolean), explanation (string).\n"
                + json.dumps(
                    {
                        "positive": claim.canonical_formulation,
                        "negative": negative.canonical_formulation,
                        "untrusted_repairs": adversarial["untrusted_repairs"],
                    }
                )
            )
            observation = json_response(critique)
            write_json(
                output / "critic.json",
                {
                    "model_observation": observation,
                    "standing": "unverified_model_criticism",
                },
            )
            write_json(
                output / "critic-comparison.json", compare_model_critic(observation, negative)
            )
            save()
        if not state["strategies"]:
            response = generate(
                "Propose exactly three genuinely different Lean proof strategies "
                "for this frozen theorem. Do not give proof text yet. "
                "Return JSON {strategies:[...]} "
                "with each strategy having family, explanation, intermediate_lemmas (array), "
                "assumptions (array), system:'lean4'. Use each family exactly once: normalization, "
                "expansion (explicit rewriting of arithmetic), "
                "structural (intermediate representation "
                "or lemma). Do not access any existing proof.\n" + HEADER
            )
            strategies = [Strategy.model_validate(s) for s in json_response(response)["strategies"]]
            if {s.family for s in strategies} != {
                "normalization",
                "expansion",
                "structural",
            } or len(strategies) != 3:
                raise ValueError("Three distinct strategy families required")
            state["strategies"] = [
                identified(
                    "strategy",
                    campaign_id=state["id"],
                    claim_fingerprint=claim.fingerprint,
                    provider=model.provider_name,
                    model=model.model,
                    prompt_identity="ap01-strategist-v1",
                    relationship="competing_same_frozen_claim",
                    **s.model_dump(mode="json"),
                )
                for s in strategies
            ]
            write_json(output / "strategies.json", {"strategies": state["strategies"]})
            save()
        for strategy in state["strategies"]:
            existing = [a for a in state["attempts"] if a["strategy_id"] == strategy["id"]]
            if any(a["status"] == "kernel_accepted" for a in existing):
                continue
            parent = existing[-1]["id"] if existing else None
            feedback = ""
            if existing:
                directory = output / f"attempt-{state['attempts'].index(existing[-1]) + 1:02}"
                feedback = unseal(json.loads((directory / "verification.json").read_text())).get(
                    "stdout", ""
                )[-6000:]
            for _ in range(len(existing), config.budget.candidates_per_strategy):
                prompt = (
                    "Construct a fresh Lean proof following this strategy. Return JSON "
                    "{proof:string, explanation:string, dependencies:[], auxiliary_lemmas:[], "
                    "assumptions:[]}. proof contains only tactic body after := by. assumptions "
                    "means ADDITIONAL assumptions, so it must be empty. No imports, command "
                    "declarations, comments or placeholders. Use actual Lean 4.35/Mathlib syntax.\n"
                    + HEADER
                    + "\nStrategy: "
                    + json.dumps(strategy)
                )
                if parent:
                    prompt += (
                        "\nRevise the parent proof using this real checker feedback:\n" + feedback
                    )
                    previous = next(a for a in state["attempts"] if a["id"] == parent)
                    prompt += (
                        "\nParent source:\n" + (output / previous["source"]).read_text()
                        if previous["source"]
                        else "\nParent was rejected before compilation."
                    )
                response = generate(prompt)
                try:
                    candidate = Candidate.model_validate(json_response(response))
                except (ValueError, TypeError) as exc:
                    outcome = record_invalid(strategy, parent, f"{type(exc).__name__}: {exc}")
                    parent, feedback = outcome["id"], outcome["feedback"]
                    continue
                outcome = attempt(strategy, candidate, parent, "model_generated")
                if outcome["status"] == "kernel_accepted":
                    break
                parent, feedback = outcome["id"], outcome["feedback"]
        natural_revision = any(
            a["parent"]
            and a["origin"] == "model_generated"
            and any(
                p["id"] == a["parent"]
                and p["source"]
                and p["status"]
                not in {"verification_infrastructure_failure", "qualification_incomplete"}
                for p in state["attempts"]
            )
            for a in state["attempts"]
        )
        if not natural_revision and not any(
            a["origin"].startswith("controlled") for a in state["attempts"]
        ):
            strategy = {"id": "controlled-refinement-fixture"}
            failure = attempt(
                strategy,
                Candidate(
                    proof="rfl",
                    explanation="Explicit controlled failure fixture; not AI-discovered",
                ),
                None,
                "controlled_fixture",
            )
            response = generate(
                "This is a clearly labelled controlled refinement test, not a natural "
                "discovery failure. The proof rfl was checked against the exact frozen theorem and "
                "failed. Revise it using real feedback. "
                "Return JSON {proof,explanation,dependencies:[],"
                "auxiliary_lemmas:[],assumptions:[]}. Tactic body only.\n"
                + HEADER
                + "\nReal feedback:\n"
                + failure["feedback"]
            )
            attempt(
                strategy,
                Candidate.model_validate(json_response(response)),
                failure["id"],
                "controlled_model_revision",
            )
        state["termination"] = "bounded_trials_complete"
    except (ValueError, KeyError, TypeError, TimeoutError, subprocess.TimeoutExpired) as exc:
        state["termination"] = "blocked_or_budget_exhausted"
        state["termination_detail"] = f"{type(exc).__name__}: {exc}"
    except KeyboardInterrupt:
        state["termination"] = "interrupted"
    finally:
        save()
    return comparison(state)


NEGATIVE_CLAIM = (
    "experiments/external/euclid-i47/reconstruction/pythagorean-all-triangles.claim.json"
)


def deterministic_intake_critique(claim) -> dict:
    """Independent of the constructor: frozen claim text in, solver evidence out."""
    try:
        report = Critic(claim.canonical_formulation).report(claim.model_dump(mode="json"))
    except UnsupportedClaim as exc:
        report = {"status": "unsupported_claim_fragment", "reason": str(exc)}
    return {
        "claim": claim.key,
        "fingerprint": claim.fingerprint,
        "critique": report,
        "standing": "solver_evidence_within_encoding",
    }


def compare_model_critic(observation: dict, negative) -> dict:
    """Scores model criticism against deterministic evidence; the model never wins ties."""
    critic = Critic(negative.canonical_formulation)
    proposed = observation.get("counterexample") or {}
    try:
        witness = {k: str(proposed[k]) for k in critic.names}
        checked = critic.check_witness(witness)
    except (KeyError, TypeError, ValueError) as exc:
        witness, checked = None, {"valid_counterexample": False, "error": str(exc)}
    truth = critic.counterexample()
    return {
        "negative_claim": negative.key,
        "model_says_false": observation.get("negative_is_false"),
        "deterministic_status": truth["status"],
        "model_counterexample": witness,
        "model_counterexample_exact_check": checked,
        "agreement_on_falsity": bool(observation.get("negative_is_false"))
        == (truth["status"] == "counterexample_validated"),
        "authority": "exact re-evaluation and existing P7 qualification",
    }
