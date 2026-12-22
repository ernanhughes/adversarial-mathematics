"""MATH01 cross-system statement-alignment audit.

This is an executable L1 audit, not a proof of semantic equivalence. It parses
the kernel-elaborated type, the formal source header, and the claim
formulation into a restricted canonical AST, applies the documented
Lean-to-Rocq translation, and compares the resulting structures. The optional
``kernel=True`` mode re-runs the Lean and Rocq statement printers.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
from pathlib import Path
from typing import Any

from math_engine.models import Claim
from math_engine.statement_ast import (
    ParsedStatement,
    StatementParseError,
    normalize_domain,
    parse_kernel_signature,
    parse_lean_source,
    parse_rocq_source,
    parse_signature,
    translate,
)

MANIFEST_SCHEMA = "math-statement-alignment-v1"
ALLOWED_STATUS = "statement_aligned_under_documented_translation"
REQUIRED_TRANSLATIONS = {
    ("\u211d", "R"),
    ("Real.sqrt", "sqrt"),
    ("|v|", "Rabs v"),
}
LEAN_THEOREMS = frozenset(
    {
        "AdversarialMath.lorentzIntervalInvariantAlgebraic",
        "AdversarialMath.gammaRelationOfDefinition",
        "AdversarialMath.lorentzIntervalInvariantPhysical",
    }
)
ROCQ_THEOREMS = frozenset(
    {
        "lorentz_interval_invariant_algebraic",
        "gamma_relation_of_definition",
        "lorentz_interval_invariant_physical",
    }
)


def _sha256(path: Path) -> str:
    text = path.read_text(encoding="utf-8")
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def _normalize_space(text: str) -> str:
    return " ".join(text.split())


def _run(
    command: list[str], cwd: Path, timeout: int = 300
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        command,
        cwd=cwd,
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )


def _find_tool(candidates: tuple[str, ...]) -> tuple[str, str] | None:
    for candidate in candidates:
        path = shutil.which(candidate)
        if path:
            return candidate, path
    return None


def _extract_blocks(output: str, names: frozenset[str]) -> dict[str, str]:
    """Split kernel output into theorem blocks and normalize whitespace."""

    blocks: dict[str, list[str]] = {}
    current: str | None = None
    for line in output.splitlines():
        stripped = line.strip()
        matched = next(
            (
                name
                for name in names
                if stripped == name or stripped.startswith(f"{name} :")
            ),
            None,
        )
        if matched is not None and (not line or not line[0].isspace()):
            current = matched
            blocks[current] = [line]
            continue
        if current is not None:
            blocks[current].append(line)
    return {name: _normalize_space("\n".join(lines)) for name, lines in blocks.items()}


def _parse(
    label: str,
    parser: Any,
    *args: Any,
    errors: list[str],
) -> ParsedStatement | None:
    try:
        return parser(*args)
    except StatementParseError as exc:
        errors.append(f"{label}: {exc}")
        return None


def _r2_preservation_errors(
    repo_root: Path, manifest: dict[str, Any], errors: list[str]
) -> None:
    preservation = manifest.get("r2_preservation")
    if not isinstance(preservation, dict):
        errors.append("missing r2_preservation section")
        return
    report_path = repo_root / preservation.get("report_path", "")
    if not report_path.is_file():
        errors.append("r2_preservation: missing accepted R2 report")
    elif _sha256(report_path) != preservation.get("report_sha256"):
        errors.append("r2_preservation: accepted R2 report hash mismatch")
    else:
        report = json.loads(report_path.read_text(encoding="utf-8"))
        assessments = report.get("assessments", [])
        for preserved in preservation.get("claims", []):
            assessment = next(
                (
                    item
                    for item in assessments
                    if item.get("claim_id") == preserved.get("claim_id")
                    and item.get("claim_version") == preserved.get("version")
                ),
                None,
            )
            if assessment is None:
                errors.append(
                    "r2_preservation: preserved claim "
                    f"{preserved.get('claim_id')}@{preserved.get('version')} missing"
                )
            elif assessment.get("claim_fingerprint") != preserved.get("fingerprint"):
                errors.append(
                    "r2_preservation: preserved claim fingerprint mismatch"
                )
            claim_path = repo_root / preserved.get("claim_path", "")
            if not claim_path.is_file():
                errors.append("r2_preservation: missing preserved claim file")
            elif _sha256(claim_path) != preserved.get("claim_sha256"):
                errors.append("r2_preservation: preserved claim file hash mismatch")


def _translation_errors(manifest: dict[str, Any], errors: list[str]) -> None:
    entries = manifest.get("translation", [])
    pairs = [(item.get("from"), item.get("to")) for item in entries]
    if len(pairs) != len(set(pairs)):
        errors.append("translation contains duplicate entries")
    for pair in REQUIRED_TRANSLATIONS:
        if pair not in pairs:
            errors.append(f"missing translation entry {pair!r}")


def _translation_usage_errors(
    manifest: dict[str, Any],
    lean_statements: list[ParsedStatement],
    rocq_statements: list[ParsedStatement],
    errors: list[str],
) -> None:
    lean_domains = {domain for item in lean_statements for domain in item.domains}
    lean_functions = {
        function for item in lean_statements for function in item.functions
    }
    lean_abs = any(item.abs_delimiters for item in lean_statements)
    rocq_domains = {domain for item in rocq_statements for domain in item.domains}
    rocq_functions = {
        function for item in rocq_statements for function in item.functions
    }

    for item in manifest.get("translation", []):
        pair = (item.get("from"), item.get("to"))
        if pair == ("\u211d", "R"):
            if "\u211d" not in lean_domains:
                errors.append("Lean real-domain translation is not used")
            if "R" not in rocq_domains:
                errors.append("Rocq real-domain translation is not used")
        elif pair == ("Real.sqrt", "sqrt"):
            if not (lean_functions & {"\u221a", "Real.sqrt"}):
                errors.append(
                    "translation Real.sqrt→sqrt is not used by any Lean statement"
                )
            if "sqrt" not in rocq_functions:
                errors.append(
                    "translation Real.sqrt→sqrt is not used by any Rocq statement"
                )
        elif pair == ("|v|", "Rabs v"):
            if not lean_abs:
                errors.append(
                    "translation |v|→Rabs v is not used by any Lean statement"
                )
            if "Rabs" not in rocq_functions:
                errors.append(
                    "translation |v|→Rabs v is not used by any Rocq statement"
                )
        else:
            errors.append(f"unsupported translation entry {pair!r}")


def _claim_errors(
    repo_root: Path,
    entry: dict[str, Any],
    manifest: dict[str, Any],
    lean_statements: list[ParsedStatement],
    rocq_statements: list[ParsedStatement],
    errors: list[str],
) -> None:
    claim_path = repo_root / entry["claim_path"]
    if not claim_path.is_file():
        errors.append(f"{entry['claim_id']}: missing claim {entry['claim_path']}")
        return
    claim = Claim.model_validate_json(claim_path.read_text(encoding="utf-8"))
    if claim.claim_id != entry["claim_id"]:
        errors.append(f"{entry['claim_id']}: claim_id mismatch in {entry['claim_path']}")
    if claim.version != entry["claim_version"]:
        errors.append(f"{entry['claim_id']}: claim_version mismatch")
    if claim.fingerprint != entry["claim_fingerprint"]:
        errors.append(f"{entry['claim_id']}: claim fingerprint mismatch")

    expected_claim_quantifiers = [
        quantifier.model_dump(mode="json") for quantifier in claim.quantifiers
    ]
    if entry["quantifiers"] != expected_claim_quantifiers:
        errors.append(f"{entry['claim_id']}: claim quantifier metadata mismatch")

    claim_parsed = _parse(
        f"{entry['claim_id']} claim",
        parse_signature,
        claim.canonical_formulation,
        errors=errors,
    )
    claim_theorem = None
    if claim_parsed is not None:
        claim_theorem = translate(claim_parsed.theorem)
        parsed_binders = [
            (binder.name, binder.domain) for binder in claim_parsed.theorem.binders
        ]
        metadata_binders = [
            (quantifier.variable, normalize_domain(quantifier.domain))
            for quantifier in claim.quantifiers
        ]
        if parsed_binders != metadata_binders:
            errors.append(
                f"{entry['claim_id']}: parsed binders do not match claim quantifiers"
            )

    bindings = {binding.binding_id: binding for binding in claim.formalizations}
    systems = [binding["system"] for binding in entry["bindings"]]
    kernel_systems = [system for system in systems if system in {"lean4", "rocq"}]
    if sorted(kernel_systems) != ["lean4", "rocq"]:
        errors.append(f"{entry['claim_id']}: expected one lean4 and one rocq binding")

    for binding_entry in entry["bindings"]:
        binding_id = binding_entry["binding_id"]
        binding = bindings.get(binding_id)
        if binding is None:
            errors.append(f"{entry['claim_id']}: unknown binding {binding_id!r}")
            continue
        if binding.system != binding_entry["system"]:
            errors.append(f"{binding_id}: system mismatch")
        if binding.artifact_path != binding_entry["source"]:
            errors.append(f"{binding_id}: artifact_path mismatch")
        if binding.proposition != binding_entry["proposition"]:
            errors.append(f"{binding_id}: proposition mismatch")
        theorem = binding_entry["theorem"]
        if theorem != binding.proposition and not theorem.endswith(
            f".{binding.proposition}"
        ):
            errors.append(f"{binding_id}: theorem {theorem!r} does not name proposition")
        expected_quantifiers = [
            quantifier.model_dump(mode="json") for quantifier in binding.quantifiers
        ]
        if binding_entry["quantifiers"] != expected_quantifiers:
            errors.append(f"{binding_id}: quantifier contract mismatch")
        if sorted(binding_entry["assumption_ids"]) != sorted(binding.assumption_ids):
            errors.append(f"{binding_id}: assumption_ids mismatch")
        if binding_entry["units"] != binding.units:
            errors.append(f"{binding_id}: units mismatch")
        if sorted(binding_entry["conventions"]) != sorted(binding.conventions):
            errors.append(f"{binding_id}: conventions mismatch")

        source = repo_root / binding_entry["source"]
        if not source.is_file():
            errors.append(f"{binding_id}: missing source {binding_entry['source']}")
            continue
        text = source.read_text(encoding="utf-8")
        if _sha256(source) != binding_entry["source_sha256"]:
            errors.append(f"{binding_id}: source SHA-256 mismatch")
        if binding_entry["statement_anchor"] not in text:
            errors.append(f"{binding_id}: statement anchor not found")
        for anchor in binding_entry["proof_dependency_anchors"]:
            if anchor not in text:
                errors.append(
                    f"{binding_id}: proof dependency anchor not found: {anchor!r}"
                )
        if not binding_entry["kernel_check_output"].strip():
            errors.append(f"{binding_id}: empty kernel check output")
        axioms = binding_entry["axioms"]
        if not isinstance(axioms, list) or axioms != sorted(axioms):
            errors.append(f"{binding_id}: axioms must be a sorted list")

        source_parser = (
            parse_lean_source
            if binding_entry["system"] == "lean4"
            else parse_rocq_source
        )
        source_parsed = _parse(
            f"{binding_id} source",
            source_parser,
            text,
            binding_entry["proposition"],
            errors=errors,
        )
        kernel_parsed = _parse(
            f"{binding_id} kernel",
            parse_kernel_signature,
            binding_entry["kernel_check_output"],
            errors=errors,
        )
        if source_parsed is None or kernel_parsed is None:
            continue
        source_theorem = translate(source_parsed.theorem)
        kernel_theorem = translate(kernel_parsed.theorem)
        if source_theorem != kernel_theorem:
            errors.append(
                f"{binding_id}: source header does not match kernel signature"
            )
        if claim_theorem is not None and kernel_theorem != claim_theorem:
            errors.append(
                f"{binding_id}: kernel signature does not match claim formulation"
            )
        if binding_entry["system"] == "lean4":
            lean_statements.append(kernel_parsed)
        else:
            rocq_statements.append(kernel_parsed)


def _dependency_errors(
    repo_root: Path, manifest: dict[str, Any], errors: list[str]
) -> None:
    dependency_record = manifest.get(
        "dependency_record", "artifacts/math01/formal-dependencies.json"
    )
    path = repo_root / dependency_record
    if not path.is_file():
        errors.append("missing artifacts/math01/formal-dependencies.json")
        return
    dependencies = json.loads(path.read_text(encoding="utf-8"))
    hashes = dependencies.get("source_sha256", {})
    lean_theorems = dependencies.get("lean", {}).get("theorems", {})
    rocq_theorems = dependencies.get("rocq", {}).get("theorems", {})

    for entry in manifest["claims"]:
        for binding in entry["bindings"]:
            source = binding["source"]
            if hashes.get(source) != binding["source_sha256"]:
                errors.append(f"{binding['binding_id']}: dependency source hash mismatch")
            if binding["system"] == "lean4":
                observed = lean_theorems.get(binding["theorem"])
                short_name = binding["theorem"].rsplit(".", 1)[-1]
                if observed is None:
                    observed = lean_theorems.get(short_name)
                if observed is None:
                    observed = next(
                        (
                            value
                            for name, value in lean_theorems.items()
                            if name.endswith(f".{short_name}")
                        ),
                        None,
                    )
                if observed is None:
                    errors.append(
                        f"{binding['binding_id']}: no Lean dependency record"
                    )
                elif sorted(observed) != binding["axioms"]:
                    errors.append(
                        f"{binding['binding_id']}: Lean dependency set mismatch"
                    )
            else:
                record = rocq_theorems.get(binding["theorem"])
                if record is None:
                    errors.append(
                        f"{binding['binding_id']}: no Rocq dependency record"
                    )
                elif sorted(record.get("axioms", [])) != binding["axioms"]:
                    errors.append(
                        f"{binding['binding_id']}: Rocq dependency set mismatch"
                    )


def _kernel_errors(
    repo_root: Path, manifest: dict[str, Any], errors: list[str]
) -> dict[str, Any]:
    results: dict[str, Any] = {}

    found = _find_tool(("lake", "lean"))
    if found is None:
        errors.append("Lean/Lake is unavailable for kernel statement audit")
    else:
        name, executable = found
        cwd = repo_root / "formal" / "lean"
        if name == "lake":
            build = _run([executable, "build"], cwd, timeout=900)
            results["lean_build"] = {
                "command": [executable, "build"],
                "returncode": build.returncode,
            }
            if build.returncode != 0:
                errors.append(f"lake build failed with exit code {build.returncode}")
        command = (
            [executable, "env", "lean", "StatementAudit.lean"]
            if name == "lake"
            else [executable, "StatementAudit.lean"]
        )
        completed = _run(command, cwd)
        if completed.returncode != 0:
            errors.append(
                f"Lean statement audit failed with exit code {completed.returncode}"
            )
        blocks = _extract_blocks(completed.stdout + completed.stderr, LEAN_THEOREMS)
        results["lean"] = {
            "command": command,
            "returncode": completed.returncode,
            "blocks": blocks,
        }
        for entry in manifest["claims"]:
            for binding in entry["bindings"]:
                if binding["system"] != "lean4":
                    continue
                expected = _normalize_space(binding["kernel_check_output"])
                if blocks.get(binding["theorem"]) != expected:
                    errors.append(
                        f"{binding['binding_id']}: Lean kernel statement mismatch"
                    )

    found = _find_tool(("rocq", "coqc"))
    if found is None:
        errors.append("Rocq/coqc is unavailable for kernel statement audit")
    else:
        name, executable = found
        cwd = repo_root / "formal" / "rocq"
        for proof in ("LorentzInterval.v", "GammaBridge.v", "PhysicalComposition.v"):
            command = (
                [executable, "compile", proof]
                if name == "rocq"
                else [executable, proof]
            )
            prepared = _run(command, cwd)
            if prepared.returncode != 0:
                errors.append(
                    f"Rocq preparation {proof} failed with exit code "
                    f"{prepared.returncode}"
                )
        command = (
            [executable, "compile", "StatementAudit.v"]
            if name == "rocq"
            else [executable, "StatementAudit.v"]
        )
        completed = _run(command, cwd)
        if completed.returncode != 0:
            errors.append(
                f"Rocq statement audit failed with exit code {completed.returncode}"
            )
        blocks = _extract_blocks(completed.stdout + completed.stderr, ROCQ_THEOREMS)
        results["rocq"] = {
            "command": command,
            "returncode": completed.returncode,
            "blocks": blocks,
        }
        for entry in manifest["claims"]:
            for binding in entry["bindings"]:
                if binding["system"] != "rocq":
                    continue
                expected = _normalize_space(binding["kernel_check_output"])
                if blocks.get(binding["theorem"]) != expected:
                    errors.append(
                        f"{binding['binding_id']}: Rocq kernel statement mismatch"
                    )

    return results


def validate_manifest(
    repo_root: Path,
    manifest: dict[str, Any],
    *,
    kernel: bool = False,
) -> list[str]:
    errors: list[str] = []
    if manifest.get("schema_version") != MANIFEST_SCHEMA:
        errors.append(f"manifest schema must be {MANIFEST_SCHEMA!r}")
    if not isinstance(manifest.get("claims"), list) or not manifest["claims"]:
        errors.append("manifest contains no claims")
        return errors
    _translation_errors(manifest, errors)
    _r2_preservation_errors(repo_root, manifest, errors)
    lean_statements: list[ParsedStatement] = []
    rocq_statements: list[ParsedStatement] = []
    for entry in manifest["claims"]:
        if entry.get("alignment_status") != ALLOWED_STATUS:
            errors.append(
                f"{entry.get('claim_id')}: unsupported alignment status "
                f"{entry.get('alignment_status')!r}"
            )
        if entry.get("semantic_equivalence") != "not_established":
            errors.append(
                f"{entry.get('claim_id')}: semantic equivalence must remain "
                "not_established"
            )
        _claim_errors(
            repo_root,
            entry,
            manifest,
            lean_statements,
            rocq_statements,
            errors,
        )
    _translation_usage_errors(
        manifest, lean_statements, rocq_statements, errors
    )
    _dependency_errors(repo_root, manifest, errors)
    if kernel:
        _kernel_errors(repo_root, manifest, errors)
    return errors
