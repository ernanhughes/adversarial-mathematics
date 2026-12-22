"""Semantic validation for qualification reports.

The Pydantic models prevent some forms of evidence inflation at construction
time.  This module checks cross-record invariants that only become visible when
the whole report is assembled: claim fingerprints, assessment recomputation,
capability/result agreement, and kernel-only formal verification.
"""

from __future__ import annotations

from collections import Counter

from math_engine.models import (
    EvidenceStatus,
    ExecutionMode,
    ExecutionStatus,
    QualificationReport,
    assess_claim,
)

FORMAL_SYSTEMS = frozenset({"lean4", "rocq", "isabelle"})
COMPUTATIONAL_SYSTEMS = frozenset({"sympy", "z3", "sagemath"})
STRONG_STATUSES = frozenset(
    {
        EvidenceStatus.FORMALLY_VERIFIED,
        EvidenceStatus.COMPUTATION_VERIFIED_WITHIN_DOMAIN,
        EvidenceStatus.REFUTED_BY_VALID_COUNTEREXAMPLE,
    }
)


def validate_report_semantics(report: QualificationReport) -> tuple[str, ...]:
    """Return human-readable semantic errors; an empty tuple means valid."""

    errors: list[str] = []
    claims = {(claim.claim_id, claim.version): claim for claim in report.claims}
    if len(claims) != len(report.claims):
        errors.append("duplicate claim id/version in report")
    if not report.claims:
        errors.append("report contains no claims")
    if not report.results:
        errors.append("report contains no evidence results")

    duplicated = [
        result_id
        for result_id, count in Counter(result.result_id for result in report.results).items()
        if count > 1
    ]
    if duplicated:
        errors.append(f"duplicate result ids: {sorted(duplicated)}")

    capabilities = {item.system: item for item in report.capabilities}
    if len(capabilities) != len(report.capabilities):
        errors.append("duplicate capability entries")
    for result in report.results:
        claim = claims.get((result.claim_id, result.claim_version))
        if claim is None:
            errors.append(
                f"{result.result_id}: references unknown claim "
                f"{result.claim_id}@{result.claim_version}"
            )
            continue
        if result.claim_fingerprint != claim.fingerprint:
            errors.append(
                f"{result.result_id}: claim fingerprint does not match "
                f"{result.claim_id}@{result.claim_version}"
            )
        capability = capabilities.get(result.system)
        if capability is None:
            errors.append(
                f"{result.result_id}: system {result.system!r} has no capability record"
            )
        elif not capability.available and result.status in STRONG_STATUSES:
            errors.append(
                f"{result.result_id}: strong evidence from unavailable system "
                f"{result.system!r}"
            )

        if result.status in STRONG_STATUSES:
            if result.execution_mode is not ExecutionMode.ACTUAL:
                errors.append(f"{result.result_id}: strong evidence is not actual execution")
            if result.execution_status is not ExecutionStatus.SUCCEEDED:
                errors.append(f"{result.result_id}: strong evidence did not succeed")

        if result.status is EvidenceStatus.FORMALLY_VERIFIED:
            if result.system not in FORMAL_SYSTEMS:
                errors.append(
                    f"{result.result_id}: formal verification attributed to "
                    f"non-kernel system {result.system!r}"
                )
            if result.outputs.get("returncode") != 0:
                errors.append(f"{result.result_id}: formal evidence lacks returncode 0")

        if (
            result.status is EvidenceStatus.COMPUTATION_VERIFIED_WITHIN_DOMAIN
            and result.system not in COMPUTATIONAL_SYSTEMS
        ):
            errors.append(
                f"{result.result_id}: computation evidence attributed to "
                f"non-computational system {result.system!r}"
            )

        if (
            result.status is EvidenceStatus.REFUTED_BY_VALID_COUNTEREXAMPLE
            and result.counterexample is None
        ):
            errors.append(f"{result.result_id}: refutation lacks a counterexample")

        if (
            result.execution_status is ExecutionStatus.NOT_INSTALLED
            and capability is not None
            and capability.available
        ):
            errors.append(
                f"{result.result_id}: not_installed result for available system "
                f"{result.system!r}"
            )

    assessments = {
        (item.claim_id, item.claim_version): item for item in report.assessments
    }
    if len(assessments) != len(report.assessments):
        errors.append("duplicate claim assessments")
    for claim in report.claims:
        key = (claim.claim_id, claim.version)
        assessment = assessments.get(key)
        if assessment is None:
            errors.append(f"missing assessment for {claim.claim_id}@{claim.version}")
            continue
        if assessment.claim_fingerprint != claim.fingerprint:
            errors.append(
                f"assessment fingerprint mismatch for {claim.claim_id}@{claim.version}"
            )
        expected = assess_claim(claim, list(report.results))
        if assessment != expected:
            errors.append(
                f"assessment for {claim.claim_id}@{claim.version} does not match "
                "conservative recomputation"
            )
        known_results = {result.result_id for result in report.results}
        for result_id in (
            *assessment.supporting_result_ids,
            *assessment.conflicting_result_ids,
        ):
            if result_id not in known_results:
                errors.append(
                    f"assessment for {claim.claim_id}@{claim.version} references "
                    f"unknown result {result_id!r}"
                )

    binding_ids = {
        binding.binding_id
        for claim in report.claims
        for binding in claim.formalizations
    }
    for finding in report.equivalence_findings:
        for binding_id in (finding.left_binding, finding.right_binding):
            if binding_id not in binding_ids:
                errors.append(f"equivalence finding references unknown binding {binding_id!r}")

    return tuple(errors)


def assert_report_semantics(report: QualificationReport) -> None:
    """Raise ``ValueError`` if the report violates cross-record invariants."""

    errors = validate_report_semantics(report)
    if errors:
        joined = "\n- ".join(errors)
        raise ValueError(f"report failed semantic validation:\n- {joined}")
