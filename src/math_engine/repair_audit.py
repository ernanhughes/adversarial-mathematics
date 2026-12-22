"""P7 kernel-visible statement and axiom audits for repair candidates."""

from __future__ import annotations

import re
from pathlib import Path

from math_engine.models import Claim, EvidenceResult, QualificationReport
from math_engine.reconstruction import KernelDependencyRecord, KernelSystemAudit, normalized_sha256
from math_engine.repairs import (
    RepairFormalAuditBinding,
    RepairKernelDependencies,
    RepairKernelStatementAudit,
    RepairPlan,
)
from math_engine.statement_ast import (
    StatementParseError,
    canonical_dict,
    parse_kernel_signature,
    parse_lean_source,
    parse_rocq_source,
    parse_signature,
    translate,
)


class RepairAuditError(ValueError):
    """Raised when a P7 statement audit cannot complete safely."""


def _result_for_binding(
    report: QualificationReport,
    binding: RepairFormalAuditBinding,
) -> EvidenceResult | None:
    if binding.candidate_key == "candidate-b-conclusion":
        slug = "repair-conclusion"
    elif binding.candidate_key == "candidate-c-vacuous":
        slug = "repair-vacuous"
    else:  # pragma: no cover - model restricts the literal
        raise RepairAuditError(f"unsupported candidate key {binding.candidate_key!r}")
    expected = f"p7-{binding.system}-{slug}-kernel-check-v1"
    matches = [item for item in report.results if item.result_id == expected]
    if len(matches) > 1:
        raise RepairAuditError(f"multiple results for {expected!r}")
    return matches[0] if matches else None


def _lean_kernel_block(stdout: str, proposition: str) -> str:
    lines = stdout.replace("\r\n", "\n").replace("\r", "\n").splitlines()
    start = next(
        (index for index, line in enumerate(lines) if line.strip().startswith(f"{proposition} :")),
        None,
    )
    if start is None:
        raise RepairAuditError(f"Lean kernel type for {proposition!r} was not printed")
    collected = [lines[start]]
    for line in lines[start + 1 :]:
        stripped = line.strip()
        if stripped.startswith("'") or stripped.startswith("Axioms:"):
            break
        if not stripped:
            break
        collected.append(line)
    return "\n".join(collected)


def _rocq_kernel_block(stdout: str, proposition: str) -> str:
    lines = stdout.replace("\r\n", "\n").replace("\r", "\n").splitlines()
    start = next(
        (index for index, line in enumerate(lines) if line.strip() == proposition),
        None,
    )
    if start is None:
        raise RepairAuditError(f"Rocq kernel type for {proposition!r} was not printed")
    collected = [lines[start]]
    for line in lines[start + 1 :]:
        stripped = line.strip()
        if stripped.startswith("Axioms:"):
            break
        if stripped.startswith("Check ") or stripped.startswith("Print "):
            break
        if stripped.startswith("squared_distance_") and not stripped.startswith(":"):
            break
        if stripped.startswith("pythagorean_vacuous_") and not stripped.startswith(":"):
            break
        collected.append(line)
    return "\n".join(collected)


def _lean_axioms(stdout: str, theorem: str) -> tuple[str, ...]:
    pattern = re.compile(re.escape(f"'{theorem}'") + r" depends on axioms: \[(.*?)\]")
    match = pattern.search(stdout)
    if match is None:
        if f"'{theorem}' does not depend on any axioms" in stdout:
            return ()
        raise RepairAuditError(f"Lean axiom output for {theorem!r} was not found")
    return tuple(sorted(item.strip() for item in match.group(1).split(",") if item.strip()))


def _rocq_axioms(stdout: str, theorem: str) -> tuple[str, ...]:
    lines = stdout.replace("\r\n", "\n").replace("\r", "\n").splitlines()
    start = next(
        (index for index, line in enumerate(lines) if line.strip() == theorem),
        None,
    )
    if start is None:
        raise RepairAuditError(f"Rocq theorem output for {theorem!r} was not found")
    axiom_index = next(
        (index for index in range(start, len(lines)) if lines[index].strip() == "Axioms:"),
        None,
    )
    if axiom_index is None:
        if any("Closed under the global context" in line for line in lines[start:]):
            return ()
        raise RepairAuditError(f"Rocq axiom block for {theorem!r} was not found")
    axioms: list[str] = []
    for line in lines[axiom_index + 1 :]:
        stripped = line.strip()
        if stripped.startswith("squared_distance_") or stripped.startswith("pythagorean_vacuous_"):
            break
        if not stripped:
            continue
        match = re.match(r"^([A-Za-z0-9_.]+)\s*:", stripped)
        if match:
            axioms.append(match.group(1))
    return tuple(sorted(set(axioms)))


def _lean_source_for_parser(text: str) -> str:
    """Remove only the declared numeric type-ascription normalization."""

    return re.sub(r"\(\s*(\d+)\s*:\s*\u211d\s*\)", r"\1", text)


def _system_audit(
    repo_root: Path,
    binding: RepairFormalAuditBinding,
    claim: Claim,
    report: QualificationReport,
) -> KernelSystemAudit:
    source_path = repo_root / binding.proof_source_path
    if not source_path.is_file():
        raise RepairAuditError(f"formal proof source is missing: {binding.proof_source_path}")
    observed_source_hash = normalized_sha256(source_path)
    if observed_source_hash != binding.proof_source_sha256:
        raise RepairAuditError(
            f"{binding.candidate_key}/{binding.system} source hash does not match the plan"
        )
    result = _result_for_binding(report, binding)
    if result is None:
        raise RepairAuditError(
            f"no {binding.candidate_key}/{binding.system} execution result is present"
        )
    if result.claim_fingerprint != claim.fingerprint:
        raise RepairAuditError(
            f"{binding.candidate_key}/{binding.system} result does not bind the candidate"
        )
    if result.status.value != "formally_verified":
        raise RepairAuditError(
            f"{binding.candidate_key}/{binding.system} result is not formally verified"
        )
    returncode = result.outputs.get("returncode")
    if returncode != 0:
        raise RepairAuditError(
            f"{binding.candidate_key}/{binding.system} result has no zero return code"
        )
    if result.inputs.get("source_sha256") != observed_source_hash:
        raise RepairAuditError(
            f"{binding.candidate_key}/{binding.system} result source hash is stale"
        )
    stdout = str(result.outputs.get("stdout", ""))
    source_text = source_path.read_text(encoding="utf-8")
    try:
        claim_parsed = parse_signature(claim.canonical_formulation)
        if binding.system == "lean4":
            source_parsed = parse_lean_source(
                _lean_source_for_parser(source_text), binding.proposition
            )
            kernel_text = _lean_kernel_block(stdout, binding.proposition)
            kernel_parsed = parse_kernel_signature(kernel_text)
            axioms = _lean_axioms(stdout, binding.theorem)
        else:
            source_parsed = parse_rocq_source(source_text, binding.proposition)
            kernel_text = _rocq_kernel_block(stdout, binding.proposition)
            kernel_parsed = parse_kernel_signature(kernel_text)
            axioms = _rocq_axioms(stdout, binding.proposition)
    except (OSError, StatementParseError) as exc:
        raise RepairAuditError(
            f"{binding.candidate_key}/{binding.system} statement audit failed closed: "
            f"{type(exc).__name__}: {exc}"
        ) from exc

    claim_theorem = translate(claim_parsed.theorem)
    source_theorem = translate(source_parsed.theorem)
    kernel_theorem = translate(kernel_parsed.theorem)
    details: list[str] = []
    if canonical_dict(source_theorem) != canonical_dict(claim_theorem):
        details.append("formal source header does not match the claim formulation")
    if canonical_dict(kernel_theorem) != canonical_dict(claim_theorem):
        details.append("kernel type does not match the claim formulation")
    if canonical_dict(source_theorem) != canonical_dict(kernel_theorem):
        details.append("formal source header does not match the kernel type")
    axiom_status = "verified" if axioms == binding.expected_axioms else "failed"
    if axiom_status == "failed":
        details.append(
            f"kernel axiom dependencies {list(axioms)!r} do not match expected "
            f"{list(binding.expected_axioms)!r}"
        )
    status = "structurally_aligned" if not details else "mismatch"
    return KernelSystemAudit(
        system=binding.system,
        proof_source_path=binding.proof_source_path,
        proof_source_sha256=observed_source_hash,
        theorem=binding.theorem,
        proposition=binding.proposition,
        result_id=result.result_id,
        execution_status=result.execution_status,
        evidence_status=result.status,
        returncode=returncode,
        duration_seconds=float(result.outputs.get("duration_seconds", 0.0)),
        command=result.command,
        kernel_type=kernel_text,
        source_header=source_text,
        axioms=axioms,
        expected_axioms=binding.expected_axioms,
        axiom_status=axiom_status,
        status=status,
        details=tuple(details),
        limitations=(
            "Structural comparison does not establish semantic equivalence.",
            "Kernel acceptance is specific to the formal tool, encoding, and assumptions.",
            "Lean numeric type ascriptions are normalized only for header parsing.",
        ),
    )


def build_candidate_kernel_audit(
    repo_root: Path,
    plan: RepairPlan,
    claim: Claim,
    report: QualificationReport,
    candidate_key: str,
) -> tuple[RepairKernelStatementAudit, RepairKernelDependencies]:
    bindings = tuple(item for item in plan.formal_audits if item.candidate_key == candidate_key)
    if not bindings:
        raise RepairAuditError(f"no formal audits for {candidate_key!r}")
    systems = tuple(_system_audit(repo_root, binding, claim, report) for binding in bindings)
    status = (
        "mismatch"
        if any(item.status == "mismatch" for item in systems)
        else "structurally_aligned"
        if all(item.status == "structurally_aligned" for item in systems)
        else "unresolved"
    )
    audit = RepairKernelStatementAudit(
        audit_id="",
        claim_fingerprint=claim.fingerprint,
        systems=systems,
        status=status,
        semantic_equivalence="not_established",
        limitations=(
            "The audit compares source headers, kernel types, and recorded axioms.",
            "It does not establish cross-kernel semantic equivalence or repair acceptance.",
        ),
        provenance=("audit:p7-kernel-statement-and-axioms",),
    )
    dependencies = RepairKernelDependencies(
        dependencies_id="",
        claim_fingerprint=claim.fingerprint,
        systems=tuple(
            KernelDependencyRecord(
                system=item.system,
                theorem=item.theorem,
                proof_source_sha256=item.proof_source_sha256,
                axioms=item.axioms,
                expected_axioms=item.expected_axioms,
                status=item.axiom_status,
            )
            for item in systems
        ),
        limitations=(
            "Kernel dependencies are observed standard axioms, not a claim of axiom-free proof.",
        ),
    )
    return audit, dependencies
