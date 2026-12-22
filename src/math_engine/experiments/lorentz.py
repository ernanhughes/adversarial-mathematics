"""MATH01 qualification runner for Lorentz interval invariance."""

from __future__ import annotations

import json
import platform
import sys
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

from math_engine.adapters.external import ExternalProofAdapter, default_tool_specs
from math_engine.adapters.sympy_adapter import SymPyAdapter
from math_engine.adapters.z3_adapter import Z3Adapter
from math_engine.equivalence import audit_claim_bindings
from math_engine.models import Claim, QualificationReport, ToolCapability, assess_claim
from math_engine.reporting import write_report_bundle
from math_engine.validation import assert_report_semantics
from math_engine.validation_profiles import (
    DEFAULT_EXTERNAL_TIMEOUT_SECONDS,
    MAX_EXTERNAL_TIMEOUT_SECONDS,
)

CLAIM_PATHS = (
    "experiments/relativity/special/lorentz-physical.claim.json",
    "experiments/relativity/special/gamma-relation.claim.json",
    "experiments/relativity/special/lorentz-algebraic.claim.json",
    "experiments/relativity/special/incorrect-transform.claim.json",
)


def load_claim(path: Path) -> Claim:
    return Claim.model_validate_json(path.read_text(encoding="utf-8"))


def load_math01_claims(repo_root: Path) -> tuple[Claim, ...]:
    return tuple(load_claim(repo_root / relative) for relative in CLAIM_PATHS)


def run_math01(
    repo_root: Path,
    output_dir: Path,
    *,
    clean_output: bool = False,
    clock: Callable[[], datetime] | None = None,
    external_timeout_seconds: int = DEFAULT_EXTERNAL_TIMEOUT_SECONDS,
) -> QualificationReport:
    """Execute every installed MATH01 path and preserve unavailable outcomes."""

    repo_root = repo_root.resolve()
    clock = clock or (lambda: datetime.now(UTC))
    if (
        isinstance(external_timeout_seconds, bool)
        or not isinstance(external_timeout_seconds, int)
        or external_timeout_seconds <= 0
        or external_timeout_seconds > MAX_EXTERNAL_TIMEOUT_SECONDS
    ):
        raise ValueError(
            "external_timeout_seconds must be a positive integer no greater than "
            f"{MAX_EXTERNAL_TIMEOUT_SECONDS}"
        )
    physical, gamma_bridge, algebraic, incorrect = load_math01_claims(repo_root)

    sympy_adapter = SymPyAdapter(clock=clock)
    z3_adapter = Z3Adapter(clock=clock)
    results = [
        sympy_adapter.verify_physical_lorentz_claim(physical),
        sympy_adapter.verify_gamma_relation(gamma_bridge),
        sympy_adapter.refute_incorrect_transform(incorrect),
        z3_adapter.verify_algebraic_lorentz_claim(algebraic),
        z3_adapter.discover_incorrect_transform_counterexample(incorrect),
    ]
    capabilities = [sympy_adapter.probe(), z3_adapter.probe()]
    claims = (physical, gamma_bridge, algebraic, incorrect)
    claims_by_id = {claim.claim_id: claim for claim in claims}

    capabilities_by_system: dict[str, ToolCapability] = {}
    for spec in default_tool_specs():
        adapter = ExternalProofAdapter(
            spec,
            clock=clock,
            timeout_seconds=external_timeout_seconds,
        )
        capability = capabilities_by_system.get(spec.system)
        if capability is None:
            capability = adapter.probe()
            capabilities_by_system[spec.system] = capability
            capabilities.append(capability)
        if spec.claim_id is not None:
            results.append(
                adapter.verify(
                    claims_by_id[spec.claim_id],
                    repo_root,
                    capability=capability,
                )
            )

    assessments = tuple(assess_claim(claim, results) for claim in claims)
    equivalence_findings = tuple(
        finding for claim in claims for finding in audit_claim_bindings(claim)
    )
    report = QualificationReport(
        investigation_id="MATH01-lorentz-interval-invariance",
        generated_at=clock(),
        claims=claims,
        results=tuple(results),
        assessments=assessments,
        capabilities=tuple(capabilities),
        equivalence_findings=equivalence_findings,
        environment={
            "python": sys.version.replace("\n", " "),
            "platform": platform.platform(),
            "implementation": platform.python_implementation(),
        },
        limitations=(
            "The qualification covers 1+1-dimensional interval algebra only.",
            "No mathematical result in this report constitutes empirical validation of relativity.",
            "Cross-system metadata alignment is not semantic equivalence.",
            "Unavailable tools remain not evaluated; they receive no simulated success.",
        ),
    )
    assert_report_semantics(report)
    write_report_bundle(report, output_dir, clean=clean_output)
    return report


def validate_claim_files(repo_root: Path) -> list[dict[str, str]]:
    rows = []
    for relative in CLAIM_PATHS:
        claim = load_claim(repo_root / relative)
        rows.append(
            {
                "path": relative,
                "claim": claim.key,
                "fingerprint": claim.fingerprint,
            }
        )
    return rows


def claims_as_json(repo_root: Path) -> str:
    return json.dumps(validate_claim_files(repo_root), indent=2, sort_keys=True)
