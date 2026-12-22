"""Trusted body-only Lean verification, using the existing external proof adapter."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import time
from pathlib import Path
from uuid import uuid4

from math_engine.adapters.external import ExternalProofAdapter, ExternalToolSpec
from math_engine.ap.records import Candidate, sha
from math_engine.canonical import content_hash
from math_engine.experiments.lorentz import load_claim
from math_engine.formal_dependencies import EXPECTED_LEAN_DEPENDENCIES
from math_engine.statement_ast import (
    canonical_dict,
    parse_kernel_signature,
    parse_lean_source,
    translate,
)

IMAGE = "sha256:a285bfae04340e2a9395d783bd146561dc4680a000d19e28478e7f9343da9158"
CLAIM = "experiments/relativity/special/lorentz-algebraic.claim.json"
HEADER = """import Mathlib
namespace AP01
theorem candidate (t x v gamma : \u211d)
    (hgamma : gamma ^ 2 * (1 - v ^ 2) = 1) :
    (gamma * (t - v * x)) ^ 2 - (gamma * (x - v * t)) ^ 2 = t ^ 2 - x ^ 2 := by
"""
AUDIT = """
end AP01
#check @AP01.candidate
#print axioms AP01.candidate
run_meta do
  let info ← Lean.getConstInfo `AP01.candidate
  let names := (info.value! (allowOpaque := true)).getUsedConstants.toList.map Lean.Name.toString
  Lean.logInfo m!"AP01_DEPS:{String.intercalate "|" names}"
"""
PROHIBITED = re.compile(
    r"\b(sorry|admit|Admitted|sorryAx|axiom|constant|theorem|example|def|opaque|"
    r"namespace|end|import|open|export|unsafe|initialize|elab|macro|syntax|"
    r"run_tac|run_elab|native_decide|IO|Lean|attribute|set_option|instance|"
    r"class|structure|notation|local|section|variable)\b|[#`\"]|/\*|/\-|--"
)


def render(candidate: Candidate) -> str:
    if candidate.assumptions:
        raise ValueError("unexpected_additional_assumptions")
    if PROHIBITED.search(candidate.proof):
        raise ValueError("unsupported_or_unsafe_candidate_syntax")
    return HEADER + "\n".join("  " + line for line in candidate.proof.splitlines()) + "\n" + AUDIT


def failure_category(stdout: str, status: str) -> str:
    if status == "timed_out":
        return "resource_timeout"
    if status == "not_installed":
        return "missing_toolchain"
    for pattern, category in (
        (r"unknown (identifier|constant)", "unknown_identifier"),
        (r"unexpected token|expected token|invalid syntax", "syntax_error"),
        (r"type mismatch|application type mismatch", "type_mismatch"),
        (r"unsolved goals|tactic.*failed", "unsolved_obligation"),
        (r"object file.*does not exist|unknown module|unknown package", "missing_dependency"),
    ):
        if re.search(pattern, stdout, re.I):
            return category
    return "elaboration_or_infrastructure_error_uncertain"


def local_verify(root: Path, source: Path, timeout: int = 120) -> dict:
    """Runs only inside the pinned container (also exercised by Docker tests)."""
    claim = load_claim(root / CLAIM)
    text = source.read_text(encoding="utf-8")
    reference = (root / "formal/lean/LorentzInterval.lean").read_text(encoding="utf-8")
    try:
        actual = translate(parse_lean_source(text, "candidate").theorem)
        expected = translate(
            parse_lean_source(reference, "lorentzIntervalInvariantAlgebraic").theorem
        )
        if actual != expected:
            raise ValueError("modified_specification")
    except ValueError as exc:
        return {"status": "invalid_specification", "error": str(exc)}
    full = {}

    def runner(argv, **kwargs):
        result = subprocess.run(argv, **kwargs)
        full.update(stdout=result.stdout, stderr=result.stderr)
        return result

    spec = ExternalToolSpec(
        system="lean4",
        candidates=("lake",),
        version_args=("--version",),
        source_path=str(source),
        working_directory="/opt/mathlib",
        commands={"lake": ("env", "lean", str(source))},
        placeholder_patterns=(r"\bsorry\b", r"\badmit\b", r"\baxiom\b"),
        version_pattern=r"\bLean\b",
        claim_id=claim.claim_id,
        result_prefix="ap01",
        result_slug=sha(source)[:16],
    )
    result = ExternalProofAdapter(spec, timeout_seconds=timeout, runner=runner).verify(claim, root)
    record = {
        "adapter": result.model_dump(mode="json"),
        "source_sha256": sha(source),
        "claim_fingerprint": claim.fingerprint,
        "imports": ["Mathlib"],
        "correspondence": "pending_independent_qualification",
        "mathematical_refutation": False,
        **full,
    }
    if result.execution_status.value != "succeeded":
        if result.outputs.get("matched_patterns"):
            record["status"] = "unexpected_axiom_or_placeholder"
            return record
        record["status"] = failure_category(full.get("stdout", ""), result.execution_status.value)
        return record
    stdout = full["stdout"]
    try:
        type_text = stdout.split("AP01.candidate :", 1)[1].split("'AP01.candidate'", 1)[0]
        kernel = translate(parse_kernel_signature("AP01.candidate :" + type_text).theorem)
        if kernel != expected:
            raise ValueError("Kernel type differs from reference")
        axioms_match = re.search(r"depends on axioms: \[([^\]]*)\]", stdout)
        if not axioms_match:
            raise ValueError("Axiom inventory missing")
        axioms = sorted(a.strip() for a in axioms_match[1].split(",") if a.strip())
        allowed = EXPECTED_LEAN_DEPENDENCIES["lorentzIntervalInvariantAlgebraic"]
        if not set(axioms).issubset(allowed):
            raise ValueError("Unexpected transitive axiom")
        deps = re.search(r"AP01_DEPS:([^\n]*)", stdout)
        if deps is None:
            raise ValueError("Kernel dependency inventory missing")
        record.update(
            status="kernel_accepted",
            axioms=axioms,
            dependencies=sorted(set(deps[1].split("|"))),
            kernel_type_match=True,
            formal_statement_fingerprint=content_hash(canonical_dict(kernel)),
        )
    except (ValueError, IndexError) as exc:
        record.update(status="qualification_incomplete", audit_error=str(exc))
    return record


class DockerVerifier:
    def __init__(self, root: Path, timeout: int = 120):
        self.root, self.timeout = root.resolve(), timeout

    def verify(self, directory: Path) -> dict:
        if shutil.which("docker") is None:
            return {"status": "missing_toolchain", "mathematical_refutation": False}
        container = f"math-ap01-check-{uuid4().hex}"
        command = [
            "docker",
            "run",
            "--rm",
            "--name",
            container,
            "--network",
            "none",
            "--read-only",
            "--tmpfs",
            "/tmp:rw,size=128m",
            "--cpus",
            "2",
            "--memory",
            "8g",
            "--pids-limit",
            "128",
            "--mount",
            f"type=bind,source={self.root},target=/source,readonly",
            "--mount",
            f"type=bind,source={directory.resolve()},target=/attempt,readonly",
            "--env",
            "PYTHONPATH=/source/src",
            "--env",
            "LEAN_NUM_THREADS=2",
            "--workdir",
            "/opt/mathlib",
            IMAGE,
            "/opt/ap00-python/bin/python",
            "-m",
            "math_engine.ap",
            "verify-local",
            "/attempt/Candidate.lean",
            "--timeout",
            str(self.timeout),
        ]
        started = time.monotonic()
        try:
            result = subprocess.run(
                command,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=self.timeout + 20,
                check=False,
            )
            (directory / "docker.stdout").write_text(result.stdout, encoding="utf-8")
            (directory / "docker.stderr").write_text(result.stderr, encoding="utf-8")
            try:
                record = json.loads(result.stdout)
            except json.JSONDecodeError:
                record = {
                    "status": "verification_infrastructure_failure",
                    "returncode": result.returncode,
                    "stderr": result.stderr[-2000:],
                }
        except subprocess.TimeoutExpired:
            subprocess.run(["docker", "rm", "-f", container], capture_output=True, check=False)
            record = {"status": "resource_timeout", "mathematical_refutation": False}
        return {
            **record,
            "image": IMAGE,
            "command": command,
            "checker_seconds": time.monotonic() - started,
            "mathematical_refutation": False,
        }
