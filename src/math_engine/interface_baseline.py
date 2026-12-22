"""Canonical semantic record for the R3 interface evidence.

The fresh evidence contains volatile execution details. Only this semantic
record is compared with the committed baseline. Excluded fields are
``generated_at``, executable paths, commands, durations, return codes,
stdout/stderr, and build details. The semantic record keeps the pins, source
hashes, normalized signatures, exact kernel axioms, and signature checks.
"""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

BASELINE_SCHEMA = "math-interface-baseline-v1"


def _sha256(path: Path) -> str:
    text = path.read_text(encoding="utf-8")
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def signature_checks(
    signatures: dict[str, dict[str, str]]
) -> dict[str, bool]:
    lean = signatures["lean"]
    rocq = signatures["rocq"]
    lean_algebraic = lean["lorentzIntervalInvariantCommRing"]
    rocq_algebraic = rocq["lorentz_interval_invariant_cring"]
    lean_bridge = lean["gammaRelationOfDefinitionAbstract"]
    rocq_bridge = rocq["gamma_relation_of_definition_abstract"]
    return {
        "lean_algebraic_commring_equality": (
            "CommRing F" in lean_algebraic
            and "=" in lean_algebraic
            and "Cring" not in lean_algebraic
        ),
        "rocq_algebraic_cring_setoid_equality": (
            "Cring.Cring" in rocq_algebraic
            and "Algebra_syntax.equality" in rocq_algebraic
            and "forall t x v gamma : A" in rocq_algebraic
        ),
        "lean_bridge_ordered_field_generality": (
            "Field F" in lean_bridge
            and "LinearOrder F" in lean_bridge
            and "IsStrictOrderedRing F" in lean_bridge
            and "sqrt" in lean_bridge
        ),
        "rocq_bridge_specialized_to_R": (
            "forall sqrt' : R -> R" in rocq_bridge
            and "Rabs v" in rocq_bridge
            and "Cring.Cring" not in rocq_bridge
        ),
    }


def build_semantic_record(
    *,
    lean_version: str,
    rocq_version: str,
    source_sha256: dict[str, str],
    lean_signatures: dict[str, str],
    rocq_signatures: dict[str, str],
    lean_axioms: dict[str, list[str]],
    rocq_axioms: dict[str, list[str]],
) -> dict[str, Any]:
    signatures = {
        "lean": dict(sorted(lean_signatures.items())),
        "rocq": dict(sorted(rocq_signatures.items())),
    }
    return {
        "schema_version": BASELINE_SCHEMA,
        "pins": {
            "lean": lean_version,
            "rocq": rocq_version,
        },
        "source_sha256": dict(sorted(source_sha256.items())),
        "lean": {
            "signatures": signatures["lean"],
            "kernel_axioms": {
                theorem: sorted(axioms)
                for theorem, axioms in sorted(lean_axioms.items())
            },
        },
        "rocq": {
            "signatures": signatures["rocq"],
            "kernel_axioms": {
                theorem: sorted(axioms)
                for theorem, axioms in sorted(rocq_axioms.items())
            },
        },
        "signature_checks": signature_checks(signatures),
    }


def compare_semantic_records(
    expected: Any, actual: Any, path: str = "semantic"
) -> list[str]:
    differences: list[str] = []
    if isinstance(expected, dict) and isinstance(actual, dict):
        for key in sorted(set(expected) | set(actual)):
            child = f"{path}.{key}"
            if key not in expected:
                differences.append(f"{child}: unexpected field")
            elif key not in actual:
                differences.append(f"{child}: missing field")
            else:
                differences.extend(
                    compare_semantic_records(expected[key], actual[key], child)
                )
        return differences
    if isinstance(expected, list) and isinstance(actual, list):
        if expected != actual:
            differences.append(f"{path}: expected {expected!r}, found {actual!r}")
        return differences
    if expected != actual:
        differences.append(f"{path}: expected {expected!r}, found {actual!r}")
    return differences


def source_hash_errors(
    repo_root: Path, expected_hashes: dict[str, str]
) -> tuple[str, ...]:
    errors: list[str] = []
    for relative, expected in sorted(expected_hashes.items()):
        path = repo_root / relative
        if not path.is_file():
            errors.append(f"missing interface source {relative}")
        elif _sha256(path) != expected:
            errors.append(f"interface source hash mismatch: {relative}")
    return tuple(errors)
