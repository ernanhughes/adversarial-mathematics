"""Canonical comparison of MATH01 evidence bundles.

Volatile execution facts (timestamps, durations, host paths, platform strings,
stdout/stderr, solver statistics) are excluded. Semantic evidence, source
hashes, statuses, claim fingerprints, obligations, and counterexample
assignments are retained.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from math_engine.models import QualificationReport

REQUIRED_MATH01_RESULT_IDS = frozenset(
    {
        "math01-sympy-physical-invariance-v1",
        "math01-sympy-gamma-relation-v1",
        "math01-sympy-incorrect-transform-counterexample-v1",
        "math01-z3-algebraic-invariance-v1",
        "math01-z3-incorrect-transform-counterexample-v1",
        "math01-lean4-algebraic-kernel-check-v1",
        "math01-lean4-gamma-bridge-kernel-check-v1",
        "math01-rocq-algebraic-kernel-check-v1",
        "math01-rocq-gamma-bridge-kernel-check-v1",
    }
)


def load_report(path: Path) -> QualificationReport:
    return QualificationReport.model_validate_json(path.read_text(encoding="utf-8"))


def _canonical_result(result) -> dict[str, Any]:
    counterexample = None
    if result.counterexample is not None:
        counterexample = {
            "assignment": dict(result.counterexample.assignment),
            "expected_expression": result.counterexample.expected_expression,
            "actual_expression": result.counterexample.actual_expression,
            "residual": result.counterexample.residual,
            "validation": result.counterexample.validation,
        }
    return {
        "result_id": result.result_id,
        "claim_id": result.claim_id,
        "claim_version": result.claim_version,
        "claim_fingerprint": result.claim_fingerprint,
        "system": result.system,
        "status": result.status.value,
        "execution_status": result.execution_status.value,
        "execution_mode": result.execution_mode.value,
        "encoded_domain": result.encoded_domain,
        "assumption_ids": list(result.assumption_ids),
        "tool_version": result.tool_version,
        "artifact_paths": list(result.artifact_paths),
        "unresolved_obligations": list(result.unresolved_obligations),
        "limitations": list(result.limitations),
        "source_sha256": result.inputs.get("source_sha256"),
        "returncode": result.outputs.get("returncode"),
        "solver_outcome": result.outputs.get("solver_outcome"),
        "residual": result.outputs.get("residual"),
        "simplified_to_zero": result.outputs.get("simplified_to_zero"),
        "counterexample": counterexample,
    }


def canonical_report(report: QualificationReport) -> dict[str, Any]:
    return {
        "investigation_id": report.investigation_id,
        "claims": [claim.model_dump(mode="json") for claim in report.claims],
        "results": [_canonical_result(result) for result in report.results],
        "assessments": [
            assessment.model_dump(mode="json") for assessment in report.assessments
        ],
        "capabilities": [
            {
                "system": capability.system,
                "available": capability.available,
                "version": capability.version,
                "reason": capability.reason,
            }
            for capability in report.capabilities
        ],
        "equivalence_findings": [
            finding.model_dump(mode="json") for finding in report.equivalence_findings
        ],
        "limitations": list(report.limitations),
    }


def _diff(left: Any, right: Any, path: str) -> list[str]:
    if type(left) is not type(right):
        return [f"{path}: type {type(left).__name__} != {type(right).__name__}"]
    if isinstance(left, dict):
        differences: list[str] = []
        for key in sorted(set(left) | set(right)):
            if key not in left:
                differences.append(f"{path}.{key}: missing from committed report")
            elif key not in right:
                differences.append(f"{path}.{key}: missing from fresh report")
            else:
                differences.extend(_diff(left[key], right[key], f"{path}.{key}"))
        return differences
    if isinstance(left, list):
        differences = []
        if len(left) != len(right):
            differences.append(f"{path}: length {len(left)} != {len(right)}")
        for index, (left_item, right_item) in enumerate(zip(left, right, strict=False)):
            differences.extend(_diff(left_item, right_item, f"{path}[{index}]"))
        return differences
    if left != right:
        return [f"{path}: {left!r} != {right!r}"]
    return []


def compare_math01_reports(
    committed: QualificationReport, fresh: QualificationReport
) -> tuple[str, ...]:
    errors = _diff(canonical_report(committed), canonical_report(fresh), "report")
    fresh_ids = {result.result_id for result in fresh.results}
    missing = sorted(REQUIRED_MATH01_RESULT_IDS - fresh_ids)
    if missing:
        errors.append(f"fresh report is missing required results: {missing}")
    return tuple(errors)


def canonical_json(report: QualificationReport) -> str:
    return json.dumps(canonical_report(report), indent=2, sort_keys=True)
