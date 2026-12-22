"""Canonical legacy/generic MATH01 parity comparison."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from math_engine.canonical import semantic_identity, semantic_projection
from math_engine.models import QualificationReport
from math_engine.validation_profiles import (
    DEFAULT_EXTERNAL_TIMEOUT_SECONDS,
    MAX_EXTERNAL_TIMEOUT_SECONDS,
)

PARITY_TIMEOUT_SECONDS = 600
if PARITY_TIMEOUT_SECONDS > MAX_EXTERNAL_TIMEOUT_SECONDS:
    raise RuntimeError("parity timeout exceeds the engine maximum")

_MAX_ERRORS = 200


def _short(value: Any) -> str:
    text = repr(value)
    return text if len(text) <= 300 else text[:297] + "..."


def _diff(left: Any, right: Any, path: str, errors: list[str]) -> None:
    if len(errors) >= _MAX_ERRORS:
        return
    if type(left) is not type(right):
        errors.append(
            f"{path}: type changed from {type(left).__name__} to {type(right).__name__}"
        )
        return
    if isinstance(left, dict):
        left_keys = set(left)
        right_keys = set(right)
        for key in sorted(left_keys - right_keys):
            errors.append(f"{path}.{key}: missing from generic report")
        for key in sorted(right_keys - left_keys):
            errors.append(f"{path}.{key}: extra in generic report")
        for key in sorted(left_keys & right_keys):
            _diff(left[key], right[key], f"{path}.{key}", errors)
        return
    if isinstance(left, list):
        if len(left) != len(right):
            errors.append(
                f"{path}: list length changed from {len(left)} to {len(right)}"
            )
        for index in range(min(len(left), len(right))):
            _diff(left[index], right[index], f"{path}[{index}]", errors)
        return
    if left != right:
        errors.append(f"{path}: {_short(left)} != {_short(right)}")


def parity_errors(
    legacy: QualificationReport, generic: QualificationReport
) -> tuple[str, ...]:
    """Compare semantic payloads without normalizing mathematical content."""

    errors: list[str] = []
    legacy_ids = {result.result_id for result in legacy.results}
    generic_ids = {result.result_id for result in generic.results}
    if legacy_ids - generic_ids:
        errors.append(
            f"generic report is missing results: {sorted(legacy_ids - generic_ids)}"
        )
    if generic_ids - legacy_ids:
        errors.append(
            f"generic report has extra results: {sorted(generic_ids - legacy_ids)}"
        )
    legacy_claims = {(claim.claim_id, claim.version) for claim in legacy.claims}
    generic_claims = {(claim.claim_id, claim.version) for claim in generic.claims}
    if legacy_claims != generic_claims:
        errors.append(
            "claim key sets differ: "
            f"legacy={sorted(legacy_claims)} generic={sorted(generic_claims)}"
        )
    for legacy_claim in legacy.claims:
        matches = [
            claim
            for claim in generic.claims
            if claim.claim_id == legacy_claim.claim_id
            and claim.version == legacy_claim.version
        ]
        if len(matches) != 1:
            continue
        if matches[0].fingerprint != legacy_claim.fingerprint:
            errors.append(
                f"claim fingerprint changed for "
                f"{legacy_claim.claim_id}@{legacy_claim.version}"
            )

    _diff(
        semantic_projection(legacy.model_dump(mode="json")),
        semantic_projection(generic.model_dump(mode="json")),
        "report",
        errors,
    )
    return tuple(errors[:_MAX_ERRORS])


def parity_snapshot(
    legacy: QualificationReport,
    generic: QualificationReport,
    *,
    manifest_id: str,
    legacy_timeout_seconds: int = PARITY_TIMEOUT_SECONDS,
    generic_timeout_seconds: int = PARITY_TIMEOUT_SECONDS,
    legacy_source: str = "fresh local legacy run",
) -> dict[str, object]:
    errors = parity_errors(legacy, generic)
    if legacy_timeout_seconds != PARITY_TIMEOUT_SECONDS:
        raise ValueError(
            f"legacy parity timeout must be {PARITY_TIMEOUT_SECONDS} seconds"
        )
    if generic_timeout_seconds != PARITY_TIMEOUT_SECONDS:
        raise ValueError(
            f"generic parity timeout must be {PARITY_TIMEOUT_SECONDS} seconds"
        )
    return {
        "schema_version": "math-val01-p2-parity-v1",
        "status": "passed" if not errors else "failed",
        "manifest_id": manifest_id,
        "legacy_source": legacy_source,
        "legacy_semantic_sha256": semantic_identity(
            legacy.model_dump(mode="json")
        ),
        "generic_semantic_sha256": semantic_identity(
            generic.model_dump(mode="json")
        ),
        "timeout_policy": {
            "legacy_cli_default_seconds": DEFAULT_EXTERNAL_TIMEOUT_SECONDS,
            "legacy_parity_seconds": legacy_timeout_seconds,
            "generic_parity_seconds": generic_timeout_seconds,
            "shared_qualification_seconds": PARITY_TIMEOUT_SECONDS,
            "interpretation": (
                "Parity compares semantic evidence equality under the shared "
                f"{PARITY_TIMEOUT_SECONDS}-second qualification policy. It does "
                "not claim identical behavior under different timeout policies."
            ),
        },
        "errors": list(errors),
        "limitations": [
            "Parity compares the legacy and generic MATH01 execution plans only.",
            "It does not establish source correspondence, model equivalence, or "
            "empirical adequacy.",
            "Volatile execution details are normalized; mathematical values, "
            "statuses, hashes, counterexamples, assumptions, and limitations "
            "are not.",
            "Timeouts, execution statuses, and result IDs are not normalized.",
        ],
    }


def write_parity_report(
    path: Path,
    legacy: QualificationReport,
    generic: QualificationReport,
    *,
    manifest_id: str,
    legacy_timeout_seconds: int = PARITY_TIMEOUT_SECONDS,
    generic_timeout_seconds: int = PARITY_TIMEOUT_SECONDS,
    legacy_source: str = "fresh local legacy run",
) -> dict[str, object]:
    snapshot = parity_snapshot(
        legacy,
        generic,
        manifest_id=manifest_id,
        legacy_timeout_seconds=legacy_timeout_seconds,
        generic_timeout_seconds=generic_timeout_seconds,
        legacy_source=legacy_source,
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(
        json.dumps(snapshot, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    temporary.replace(path)
    return snapshot
