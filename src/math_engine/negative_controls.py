"""Deterministic negative controls shared by CI and the test suite."""

from __future__ import annotations

import subprocess
from pathlib import Path

from math_engine.adapters.external import ExternalProofAdapter, ExternalToolSpec
from math_engine.adapters.sympy_adapter import SymPyAdapter
from math_engine.adapters.z3_adapter import Z3Adapter
from math_engine.experiments.lorentz import load_math01_claims
from math_engine.models import EvidenceStatus


def _fake_success(command, **kwargs):
    return subprocess.CompletedProcess(command, 0, stdout="fixture tool\n", stderr="")


def run_negative_controls(repo_root: Path) -> dict[str, str]:
    """Execute the MATH01 negative controls and return their statuses."""

    claims = {claim.claim_id: claim for claim in load_math01_claims(repo_root)}
    incorrect = claims["incorrect-transform-preserves-interval"]
    algebraic = claims["lorentz-interval-invariance-1d-algebraic"]

    sympy = SymPyAdapter()
    z3 = Z3Adapter()
    sympy_refutation = sympy.refute_incorrect_transform(incorrect)
    z3_refutation = z3.discover_incorrect_transform_counterexample(incorrect)

    lean_spec = ExternalToolSpec(
        system="lean4-fixture",
        candidates=("lean",),
        version_args=("--version",),
        source_path="formal/lean/fixtures/Incomplete.lean",
        working_directory="formal/lean",
        commands={"lean": ("fixtures/Incomplete.lean",)},
        placeholder_patterns=(r"\bsorry\b", r"\badmit\b", r"^\s*axiom\b"),
    )
    rocq_spec = ExternalToolSpec(
        system="rocq-fixture",
        candidates=("rocq",),
        version_args=("--version",),
        source_path="formal/rocq/fixtures/Incomplete.v",
        working_directory="formal/rocq",
        commands={"rocq": ("compile", "fixtures/Incomplete.v")},
        placeholder_patterns=(r"\bAdmitted\s*\.", r"\badmit\b", r"\bAxiom\b"),
    )
    lean_rejection = ExternalProofAdapter(
        lean_spec, which=lambda _: "/fake/lean", runner=_fake_success
    ).verify(algebraic, repo_root)
    rocq_rejection = ExternalProofAdapter(
        rocq_spec, which=lambda _: "/fake/rocq", runner=_fake_success
    ).verify(algebraic, repo_root)

    expected = {
        "incorrect-transform-sympy": (
            sympy_refutation.status,
            EvidenceStatus.REFUTED_BY_VALID_COUNTEREXAMPLE,
        ),
        "incorrect-transform-z3": (
            z3_refutation.status,
            EvidenceStatus.REFUTED_BY_VALID_COUNTEREXAMPLE,
        ),
        "lean-placeholder-rejected": (
            lean_rejection.status,
            EvidenceStatus.UNSUPPORTED,
        ),
        "rocq-placeholder-rejected": (
            rocq_rejection.status,
            EvidenceStatus.UNSUPPORTED,
        ),
    }
    failures = [
        f"{name}: expected {want.value}, got {got.value}"
        for name, (got, want) in expected.items()
        if got is not want
    ]
    for name in ("incorrect-transform-sympy", "incorrect-transform-z3"):
        result = sympy_refutation if name.endswith("sympy") else z3_refutation
        if result.counterexample is None or result.counterexample.residual != "-1/4":
            failures.append(f"{name}: missing residual -1/4")
    if failures:
        raise AssertionError("negative controls failed:\n- " + "\n- ".join(failures))

    return {name: got.value for name, (got, _) in expected.items()}
