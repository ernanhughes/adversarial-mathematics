"""Generic trusted Lean verification for AP02 targets.

Reuses Stage 01's body-only rendering guard, ExternalProofAdapter and the pinned image.
The trusted header is built from the reference theorem; the kernel-printed type must
translate to the same statement AST, and axioms must lie in the target's allow-list.
"""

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
from math_engine.ap.verifier import IMAGE, PROHIBITED
from math_engine.ap02.targets import TARGETS, Target, header
from math_engine.canonical import content_hash
from math_engine.experiments.lorentz import load_claim
from math_engine.statement_ast import (
    canonical_dict,
    parse_kernel_signature,
    parse_lean_source,
    translate,
)

AUDIT = """
end AP02
#check @AP02.candidate
#print axioms AP02.candidate
run_meta do
  let info ← Lean.getConstInfo `AP02.candidate
  let names := (info.value! (allowOpaque := true)).getUsedConstants.toList.map Lean.Name.toString
  Lean.logInfo m!"AP02_DEPS:{String.intercalate "|" names}"
"""

# Ordered: first match wins. Patterns are matched against real Lean output only.
FAILURES = (
    (r"unknown (identifier|constant)", "missing_theorem"),
    (r"unexpected token|expected token|invalid syntax|unknown tactic", "syntax_error"),
    (
        r"function expected|invalid field|invalid argument|too many arguments",
        "incorrect_theorem_application",
    ),
    (r"application type mismatch|type mismatch", "type_mismatch"),
    (r"failed to prove positivity|not a positivity goal", "missing_positivity"),
    (r"linarith failed|nlinarith failed|polyrith failed", "failed_nonlinear_arithmetic"),
    (r"ring(_nf)? failed|ring failed to prove|Try this: ring_nf", "failed_normalization"),
    (
        r"motive is not type correct|did not find instance of the pattern|rewrite failed",
        "invalid_rewrite",
    ),
    (r"unsolved goals", "unsolved_obligation"),
    (r"object file.*does not exist|unknown module|unknown package", "missing_dependency"),
)
SIDE_CONDITION = re.compile(r"⊢\s*(0\s*[<≤]|.*≠\s*0|.*[<≤]\s*\S)", re.M)


def render(target_header: str, candidate: Candidate) -> str:
    if candidate.assumptions:
        raise ValueError("unexpected_additional_assumptions")
    if PROHIBITED.search(candidate.proof):
        raise ValueError("unsupported_or_unsafe_candidate_syntax")
    body = "\n".join("  " + line for line in candidate.proof.splitlines())
    return target_header + body + "\n" + AUDIT


def classify_failure(stdout: str, status: str) -> dict:
    """Deterministic diagnosis from real checker text. Never model-supplied."""
    if status == "timed_out":
        return {"category": "timeout", "certain": True}
    if status == "not_installed":
        return {"category": "infrastructure_failure", "certain": True}
    errors = [line for line in stdout.splitlines() if ": error" in line or "error:" in line]
    for pattern, category in FAILURES:
        if re.search(pattern, stdout, re.I):
            result = {"category": category, "certain": True, "errors": errors[:6]}
            if category == "unsolved_obligation" and SIDE_CONDITION.search(stdout):
                result.update(
                    category="unresolved_side_condition",
                    certain=False,
                    note="remaining goal is an order or nonzero condition",
                )
            return result
    return {"category": "uncertain", "certain": False, "errors": errors[:6]}


def audit_kernel_output(
    stdout: str, expected, allowed: frozenset, constant: str, marker: str
) -> dict:
    """Kernel type must equal the frozen statement; axioms must be allow-listed."""
    try:
        type_text = stdout.split(f"{constant} :", 1)[1].split(f"'{constant}'", 1)[0]
        kernel = translate(parse_kernel_signature(f"{constant} :" + type_text).theorem)
        if kernel != expected:
            return {"status": "invalid_specification", "audit_error": "kernel type differs"}
        axioms_match = re.search(r"depends on axioms: \[([^\]]*)\]", stdout)
        if not axioms_match:
            return {"status": "qualification_incomplete", "audit_error": "axioms missing"}
        axioms = sorted(a.strip() for a in axioms_match[1].split(",") if a.strip())
        if not set(axioms) <= allowed:
            return {
                "status": "unexpected_axiom_or_placeholder",
                "axioms": axioms,
                "unexpected_axioms": sorted(set(axioms) - allowed),
            }
        deps = re.search(rf"{marker}:([^\n]*)", stdout)
        if deps is None:
            return {"status": "qualification_incomplete", "audit_error": "deps missing"}
        return {
            "status": "kernel_accepted",
            "axioms": axioms,
            "dependencies": sorted(set(deps[1].split("|"))),
            "kernel_type_match": True,
            "formal_statement_fingerprint": content_hash(canonical_dict(kernel)),
        }
    except (ValueError, IndexError) as exc:
        return {"status": "qualification_incomplete", "audit_error": str(exc)}


def local_verify(root: Path, target_id: str, source: Path, timeout: int = 120) -> dict:
    """Runs inside the pinned container."""
    target = TARGETS[target_id]
    claim = load_claim(root / target.claim_path)
    text = source.read_text(encoding="utf-8")
    reference = (root / target.reference_file).read_text(encoding="utf-8")
    try:
        expected = translate(parse_lean_source(reference, target.reference_theorem).theorem)
        if translate(parse_lean_source(text, "candidate").theorem) != expected:
            raise ValueError("modified_specification")
    except ValueError as exc:
        return {
            "status": "invalid_specification",
            "error": str(exc),
            "mathematical_refutation": False,
        }
    full: dict = {}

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
        result_prefix="ap02",
        result_slug=sha(source)[:16],
    )
    result = ExternalProofAdapter(spec, timeout_seconds=timeout, runner=runner).verify(claim, root)
    record = {
        "target": target_id,
        "adapter": result.model_dump(mode="json"),
        "source_sha256": sha(source),
        "claim_fingerprint": claim.fingerprint,
        "correspondence": "pending_independent_qualification",
        "mathematical_refutation": False,
        **full,
    }
    if result.execution_status.value != "succeeded":
        if result.outputs.get("matched_patterns"):
            record["status"] = "unexpected_axiom_or_placeholder"
            return record
        diagnosis = classify_failure(full.get("stdout", ""), result.execution_status.value)
        record.update(status="kernel_rejected", diagnosis=diagnosis)
        return record
    record.update(
        audit_kernel_output(
            full["stdout"], expected, target.allowed_axioms, "AP02.candidate", "AP02_DEPS"
        )
    )
    return record


class DockerVerifier:
    def __init__(self, root: Path, target: Target, timeout: int = 120):
        self.root, self.target, self.timeout = root.resolve(), target, timeout
        self.header = header(self.root, target)

    def verify(self, directory: Path) -> dict:
        if shutil.which("docker") is None:
            return {
                "status": "missing_toolchain",
                "mathematical_refutation": False,
                "diagnosis": {"category": "infrastructure_failure", "certain": True},
            }
        container = f"math-ap02-check-{uuid4().hex}"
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
            "math_engine.ap02",
            "verify-local",
            self.target.target_id,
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
                    "diagnosis": {"category": "infrastructure_failure", "certain": True},
                }
        except subprocess.TimeoutExpired:
            subprocess.run(["docker", "rm", "-f", container], capture_output=True, check=False)
            record = {
                "status": "resource_timeout",
                "diagnosis": {"category": "timeout", "certain": True},
            }
        return {
            **record,
            "image": IMAGE,
            "command": command,
            "checker_seconds": time.monotonic() - started,
            "mathematical_refutation": False,
        }
