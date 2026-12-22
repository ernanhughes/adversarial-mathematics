"""Deterministic notebook rendering from a reader-safe P4 projection."""

from __future__ import annotations

import hashlib
import html
import json
from dataclasses import dataclass

from math_engine.notebook_plans import NotebookPlan
from math_engine.notebook_policy import audit_code_cells
from math_engine.notebook_projection import (
    NotebookProjection,
    p3_r1_scoping_violations,
    projection_bytes,
)


class NotebookRenderError(ValueError):
    """Raised when safe deterministic rendering cannot be guaranteed."""


@dataclass(frozen=True)
class RenderedNotebook:
    notebook: object
    source_bytes: bytes
    data_bytes: bytes
    data_sha256: str
    cell_roles: tuple[tuple[str, str], ...]


_MARKDOWN_ESCAPE = "`*_[]|"


def _normalize_text(value: object) -> str:
    text = str(value).replace("\r\n", "\n").replace("\r", "\n")
    return text.replace("\x00", "\ufffd")


def _safe_inline(value: object) -> str:
    """Render arbitrary data as inert inline Markdown text."""

    text = _normalize_text(value)
    text = " ".join(text.splitlines())
    text = text.replace("\\", "\\\\")
    text = html.escape(text, quote=False)
    for character in _MARKDOWN_ESCAPE:
        text = text.replace(character, "\\" + character)
    return text


def _fence(value: object, language: str = "text") -> str:
    """Fence arbitrary data with a fence longer than any run it contains."""

    text = _normalize_text(value).rstrip("\n")
    longest = 0
    current = 0
    for character in text:
        if character == "`":
            current += 1
            longest = max(longest, current)
        else:
            current = 0
    fence = "`" * max(3, longest + 1)
    return f"{fence}{language}\n{text}\n{fence}"


def _code(value: object) -> str:
    """Render arbitrary data as an inert Markdown code span."""

    text = _normalize_text(value)
    text = " ".join(text.splitlines()).replace("|", "\\|")
    longest = 0
    current = 0
    for character in text:
        if character == "`":
            current += 1
            longest = max(longest, current)
        else:
            current = 0
    if longest:
        fence = "`" * (longest + 1)
        if text.startswith("`") or text.endswith("`"):
            text = f" {text} "
        return f"{fence}{text}{fence}"
    return f"`{text}`"


def _table(headers: list[str], rows: list[list[object]]) -> str:
    lines = [
        "| " + " | ".join(_safe_inline(item) for item in headers) + " |",
        "| " + " | ".join("---" for _ in headers) + " |",
    ]
    for row in rows:
        lines.append(
            "| " + " | ".join(_safe_inline(item) for item in row) + " |"
        )
    return "\n".join(lines)


def _supporting_systems(projection_case) -> str:
    by_id = {item.result_id: item for item in projection_case.evidence}
    systems = sorted(
        {
            by_id[result_id].system
            for result_id in projection_case.conclusion.supporting_result_ids
        }
    )
    return ", ".join(systems) if systems else "none"


def _correspondence_summary(projection_case) -> str:
    if not projection_case.correspondence_audits:
        return "none declared"
    return ", ".join(
        audit.status.value for audit in projection_case.correspondence_audits
    )


def _counterexample_lines(counterexample) -> list[str]:
    assignment = ", ".join(
        f"{name}={value}" for name, value in sorted(counterexample.assignment.items())
    )
    return [
        f"- Assignment: {_safe_inline(assignment)}",
        f"- Expected expression: {_code(counterexample.expected_expression)}",
        f"- Actual expression: {_code(counterexample.actual_expression)}",
        f"- Residual: {_code(counterexample.residual)}",
        f"- Validation: {_safe_inline(counterexample.validation)}",
    ]


def _claim_contract_lines(claim) -> list[str]:
    lines = [
        f"- Domain: {_safe_inline(claim.domain)}",
        f"- Structures: {_safe_inline(', '.join(claim.structures) or 'none')}",
        f"- Dependencies: {_safe_inline(', '.join(claim.dependencies) or 'none')}",
        f"- Applicable systems: "
        f"{_safe_inline(', '.join(claim.applicable_systems) or 'none')}",
        "",
        "Canonical formulation:",
        "",
        _fence(claim.canonical_formulation, "text"),
        "",
    ]
    if claim.definitions:
        lines.extend(
            [
                "Definitions:",
                "",
                _table(
                    ["Name", "Definition"],
                    [
                        [name, value]
                        for name, value in sorted(claim.definitions.items())
                    ],
                ),
                "",
            ]
        )
    lines.extend(
        [
            "Assumptions:",
            "",
            _table(
                ["ID", "Statement", "Canonical formulation", "Role", "Sources"],
                [
                    [
                        item.assumption_id,
                        item.statement,
                        item.canonical_formulation,
                        item.role.value,
                        ", ".join(item.source_ids) or "none",
                    ]
                    for item in claim.assumptions
                ],
            ),
            "",
            "Quantifiers:",
            "",
            _table(
                ["Variable", "Kind", "Domain", "Restrictions"],
                [
                    [
                        item.variable,
                        item.kind,
                        item.domain,
                        "; ".join(item.restrictions) or "none",
                    ]
                    for item in claim.quantifiers
                ],
            ),
            "",
        ]
    )
    if claim.formalizations:
        lines.extend(["Formalization bindings:", ""])
        for binding in claim.formalizations:
            lines.extend(
                [
                    f"#### Binding {_code(binding.binding_id)}",
                    "",
                    f"- System: {_code(binding.system)}",
                    f"- Artifact path: {_code(binding.artifact_path)}",
                    f"- Proposition: {_safe_inline(binding.proposition)}",
                    f"- Units: {_safe_inline(binding.units)}",
                    f"- Assumption IDs: "
                    f"{_safe_inline(', '.join(binding.assumption_ids) or 'none')}",
                    f"- Conventions: "
                    f"{_safe_inline('; '.join(binding.conventions) or 'none')}",
                    f"- Equivalence obligations: "
                    f"{_safe_inline('; '.join(binding.equivalence_obligations) or 'none')}",
                    "",
                ]
            )
            lines.extend(
                [
                    "Binding quantifiers:",
                    "",
                    _table(
                        ["Variable", "Kind", "Domain", "Restrictions"],
                        [
                            [
                                item.variable,
                                item.kind,
                                item.domain,
                                "; ".join(item.restrictions) or "none",
                            ]
                            for item in binding.quantifiers
                        ],
                    ),
                    "",
                ]
            )
            if binding.introduced_assumptions:
                lines.extend(
                    [
                        "Introduced assumptions:",
                        "",
                        _table(
                            [
                                "ID",
                                "Statement",
                                "Canonical formulation",
                                "Role",
                            ],
                            [
                                [
                                    item.assumption_id,
                                    item.statement,
                                    item.canonical_formulation,
                                    item.role.value,
                                ]
                                for item in binding.introduced_assumptions
                            ],
                        ),
                        "",
                    ]
                )
    else:
        lines.extend(["Formalization bindings: none declared.", ""])
    if claim.unresolved_obligations:
        lines.append("Claim-level unresolved obligations:")
        lines.extend(
            f"- {_safe_inline(item)}" for item in claim.unresolved_obligations
        )
        lines.append("")
    if claim.limitations:
        lines.append("Claim-level limitations:")
        lines.extend(f"- {_safe_inline(item)}" for item in claim.limitations)
        lines.append("")
    return lines


def _case_markdown(projection_case) -> str:
    claim = projection_case.claim
    lines = [
        f"## {_safe_inline(projection_case.case_id)}",
        "",
        f"This section is a projection of dossier "
        f"{_code(projection_case.dossier_id)}. It is not a second proof or a new "
        "mathematical claim.",
        "",
        "### Source statement",
        "",
        _fence(claim.human_statement, "text"),
        "",
        "### Claim identity",
        "",
        f"- Claim: {_code(claim.claim_id + '@' + claim.version)}",
        f"- Claim fingerprint: {_code(claim.fingerprint)}",
        f"- Claim role: {_code(projection_case.claim_role.value)}",
        f"- Communication standing: "
        f"{_code(projection_case.communication_standing.value)}",
        f"- Communication: {_code(projection_case.communication_id)}",
        f"- Profile: {_code(projection_case.profile_id)}",
        f"- Dossier: {_code(projection_case.dossier_id)}",
        f"- Dossier content hash: {_code(projection_case.dossier_content_hash)}",
        f"- Dossier path: {_code(projection_case.dossier_path)}",
        f"- Communication path: {_code(projection_case.communication_path)}",
        f"- Profile path: {_code(projection_case.profile_path)}",
        f"- Claim report path: {_code(projection_case.claim_report_path)}",
        f"- Bounded conclusion: "
        f"{_code(projection_case.conclusion.status.value)}",
        "",
        "### Source material",
        "",
    ]
    if not projection_case.source_artifacts:
        lines.extend(["No source artifact is recorded.", ""])
    for artifact in projection_case.source_artifacts:
        lines.extend(
            [
                f"#### {_safe_inline(artifact.title)}",
                "",
                f"- Artifact: {_code(artifact.artifact_id)}",
                f"- Source type: {_code(artifact.source_type)}",
                f"- Version: {_safe_inline(artifact.version or 'not recorded')}",
                f"- Authors: {_safe_inline(', '.join(artifact.authors) or 'not recorded')}",
                f"- Locator: {_safe_inline(artifact.locator)}",
                f"- Snapshot path: {_code(artifact.snapshot_path)}",
                f"- Content SHA-256: {_code(artifact.content_sha256)}",
                f"- Media type: {_code(artifact.media_type)}",
                f"- Licence: {_safe_inline(artifact.license or 'not recorded')}",
                f"- Redistribution: {_code(artifact.redistribution)}",
                f"- Canonical URL: "
                f"{_safe_inline(artifact.canonical_url or 'not recorded')}",
                f"- Provenance: "
                f"{_safe_inline('; '.join(artifact.provenance) or 'not recorded')}",
            ]
        )
        if artifact.limitations:
            lines.append("- Source limitations:")
            lines.extend(
                f"  - {_safe_inline(item)}" for item in artifact.limitations
            )
        lines.append("")
    for span in projection_case.source_spans:
        lines.extend(
            [
                f"#### Source span {_code(span.span_id)}",
                "",
                f"- Artifact: {_code(span.artifact_id)}",
                f"- Locator: {_safe_inline(span.locator)}",
                f"- Normalization: {_safe_inline(span.normalization or 'not recorded')}",
                f"- Text SHA-256: {_code(span.text_sha256)}",
            ]
        )
        if span.limitations:
            lines.append("- Span limitations:")
            lines.extend(f"  - {_safe_inline(item)}" for item in span.limitations)
        lines.extend(["", _fence(span.text, "text"), ""])
    lines.extend(["### Selected interpretation", ""])
    interpretation = projection_case.selected_interpretation
    if interpretation is None:
        lines.extend(["No selected interpretation is recorded.", ""])
    else:
        lines.extend(
            [
                f"- Interpretation: {_code(interpretation.interpretation_id)}",
                f"- Span: {_code(interpretation.span_id)}",
                f"- Standing: {_code(interpretation.standing.value)}",
                f"- Rationale: {_safe_inline(interpretation.rationale)}",
                "",
                "Interpretation statement:",
                "",
                _fence(interpretation.statement, "text"),
                "",
            ]
        )
        if interpretation.definitions:
            lines.extend(
                [
                    "Interpretation definitions:",
                    "",
                    _table(
                        ["Name", "Definition"],
                        [
                            [name, value]
                            for name, value in sorted(
                                interpretation.definitions.items()
                            )
                        ],
                    ),
                    "",
                ]
            )
        if interpretation.assumptions:
            lines.extend(
                [
                    "Interpretation assumptions:",
                    "",
                    *(
                        f"- {_safe_inline(item)}"
                        for item in interpretation.assumptions
                    ),
                    "",
                ]
            )
        if interpretation.quantifiers:
            lines.extend(
                [
                    "Interpretation quantifiers:",
                    "",
                    _table(
                        ["Variable", "Kind", "Domain", "Restrictions"],
                        [
                            [
                                item.variable,
                                item.kind,
                                item.domain,
                                "; ".join(item.restrictions) or "none",
                            ]
                            for item in interpretation.quantifiers
                        ],
                    ),
                    "",
                ]
            )
        if interpretation.provenance:
            lines.extend(
                [
                    "Interpretation provenance:",
                    "",
                    *(
                        f"- {_safe_inline(item)}"
                        for item in interpretation.provenance
                    ),
                    "",
                ]
            )
        if interpretation.unresolved_obligations:
            lines.append("Interpretation unresolved obligations:")
            lines.extend(
                f"- {_safe_inline(item)}"
                for item in interpretation.unresolved_obligations
            )
            lines.append("")
    lines.extend(["### Normalizations", ""])
    if projection_case.normalizations:
        lines.extend(
            [
                _table(
                    ["Field", "Source value", "Claim value", "Explanation"],
                    [
                        [
                            item.field,
                            item.source_value,
                            item.claim_value,
                            item.explanation,
                        ]
                        for item in projection_case.normalizations
                    ],
                ),
                "",
            ]
        )
    else:
        lines.extend(
            [
                "No normalization is recorded; the selected statement is exact.",
                "",
            ]
        )
    lines.extend(
        [
            "### Claim contract",
            "",
            *_claim_contract_lines(claim),
            "### Validation requirements and coverage",
            "",
        ]
    )
    checks = {item.check_id: item for item in projection_case.checks}
    coverage = {item.check_id: item for item in projection_case.coverage}
    check_rows = []
    for check_id in [item.check_id for item in projection_case.checks]:
        check = checks[check_id]
        check_rows.append(
            [
                check_id,
                check.purpose.value,
                check.classification.value,
                check.applicability.value,
                check.dependency_family.value,
                check.system.value,
                check.expected_outcome.value,
                ", ".join(item.value for item in check.expected_statuses) or "any",
                check.formalization_binding_id or "none",
                "; ".join(check.limitations) or "none",
            ]
        )
    lines.extend(
        [
            _table(
                [
                    "Check",
                    "Purpose",
                    "Class",
                    "Applicability",
                    "Dependency family",
                    "System",
                    "Expected outcome",
                    "Expected statuses",
                    "Binding",
                    "Check limitations",
                ],
                check_rows,
            ),
            "",
        ]
    )
    coverage_rows = []
    for check_id in [item.check_id for item in projection_case.checks]:
        item = coverage[check_id]
        coverage_rows.append(
            [
                check_id,
                item.outcome.value,
                ", ".join(item.result_ids) or "none",
                ", ".join(item.audit_ids) or "none",
                item.notes,
            ]
        )
    lines.extend(
        [
            _table(
                ["Check", "Outcome", "Result IDs", "Audit IDs", "Notes"],
                coverage_rows,
            ),
            "",
            "### Evidence records",
            "",
        ]
    )
    if not projection_case.evidence:
        lines.extend(["No evidence result is recorded.", ""])
    for result in projection_case.evidence:
        lines.extend(
            [
                f"#### {_code(result.result_id)}",
                "",
                f"- System: {_code(result.system)}",
                f"- Evidence status: {_code(result.status.value)}",
                f"- Execution status: {_code(result.execution_status.value)}",
                f"- Execution mode: {_code(result.execution_mode.value)}",
                f"- Tool version: {_safe_inline(result.tool_version or 'not reported')}",
                f"- Summary: {_safe_inline(result.summary)}",
                f"- Encoded domain: {_safe_inline(result.encoded_domain)}",
                f"- Formal source SHA-256: "
                f"{_code(result.source_sha256 or 'not recorded')}",
                f"- Assumption IDs: "
                f"{_safe_inline(', '.join(result.assumption_ids) or 'none')}",
                f"- Result content hash: {_code(result.result_content_hash)}",
                f"- Artifact paths: "
                f"{_safe_inline(', '.join(result.artifact_paths) or 'none')}",
            ]
        )
        if result.counterexample is not None:
            lines.extend(
                [
                    "",
                    "Counterexample:",
                    "",
                    *_counterexample_lines(result.counterexample),
                ]
            )
        if result.limitations:
            lines.append("- Result-scoped limitations:")
            lines.extend(
                f"  - {_safe_inline(item)}" for item in result.limitations
            )
        if result.unresolved_obligations:
            lines.append("- Result-scoped unresolved obligations:")
            lines.extend(
                f"  - {_safe_inline(item)}"
                for item in result.unresolved_obligations
            )
        lines.append("")
    lines.extend(["### Correspondence", ""])
    if not projection_case.correspondence_audits:
        lines.extend(
            [
                "No correspondence audit is declared for this communication.",
                "",
            ]
        )
    else:
        for audit in projection_case.correspondence_audits:
            lines.extend(
                [
                    f"#### Audit {_code(audit.audit_id)}",
                    "",
                    f"- Method: {_code(audit.method.value)}",
                    f"- Status: {_code(audit.status.value)}",
                    f"- Semantic equivalence: {_code(audit.semantic_equivalence)}",
                    f"- Limitations: "
                    f"{_safe_inline('; '.join(audit.limitations) or 'none')}",
                    f"- Unresolved obligations: "
                    f"{_safe_inline('; '.join(audit.unresolved_obligations) or 'none')}",
                    "",
                ]
            )
            for check in audit.checks:
                lines.extend(
                    [
                        f"##### Check {_code(check.check_id)}",
                        "",
                        f"- Method: {_code(check.method.value)}",
                        f"- Status: {_code(check.status.value)}",
                        f"- Formalization binding: "
                        f"{_code(check.formalization_binding_id or 'none')}",
                        f"- Source spans: "
                        f"{_safe_inline(', '.join(check.source_span_ids) or 'none')}",
                        f"- Source hashes: "
                        f"{_safe_inline(json.dumps(check.source_hashes, sort_keys=True))}",
                        f"- Details: {_safe_inline(check.details)}",
                        f"- Limitations: "
                        f"{_safe_inline('; '.join(check.limitations) or 'none')}",
                        "",
                    ]
                )
            attestation = audit.reviewer_attestation
            if attestation is None:
                lines.extend(
                    ["- Reviewer attestation: none recorded.", ""]
                )
            else:
                lines.extend(
                    [
                        "- Reviewer attestation: present as a recorded claim; "
                        "P4 does not authenticate the reviewer or infer approval.",
                        f"  - Reviewer: {_safe_inline(attestation.reviewer)}",
                        f"  - Reviewer role: "
                        f"{_safe_inline(attestation.reviewer_role)}",
                        f"  - Statement: {_safe_inline(attestation.statement)}",
                        f"  - Formalization binding: "
                        f"{_code(attestation.formalization_binding_id)}",
                        f"  - Source spans: "
                        f"{_safe_inline(', '.join(attestation.source_span_ids) or 'none')}",
                        f"  - Attested at: "
                        f"{_safe_inline(attestation.attested_at.isoformat())}",
                        f"  - Signature: {_safe_inline(attestation.signature)}",
                        "",
                    ]
                )
    conclusion = projection_case.conclusion
    lines.extend(
        [
            "### Bounded conclusion",
            "",
            f"- Status: {_code(conclusion.status.value)}",
            f"- Supporting results: "
            f"{_safe_inline(', '.join(conclusion.supporting_result_ids) or 'none')}",
            f"- Supporting audits: "
            f"{_safe_inline(', '.join(conclusion.supporting_audit_ids) or 'none')}",
            f"- Required checks: "
            f"{_safe_inline(', '.join(conclusion.required_check_ids) or 'none')}",
            "",
            "This bounded conclusion is copied from the P3 dossier. P4 does not "
            "recompute, extend, or upgrade it.",
            "",
        ]
    )
    if conclusion.unresolved_obligations:
        lines.append("Unresolved obligations:")
        lines.extend(
            f"- {_safe_inline(item)}"
            for item in conclusion.unresolved_obligations
        )
        lines.append("")
    if conclusion.limitations:
        lines.append("Conclusion limitations:")
        lines.extend(
            f"- {_safe_inline(item)}" for item in conclusion.limitations
        )
        lines.append("")
    if conclusion.prohibited_inferences:
        lines.append("Prohibited inferences:")
        lines.extend(
            f"- {_safe_inline(item)}"
            for item in conclusion.prohibited_inferences
        )
        lines.append("")
    lines.extend(["### Case-level limitations and provenance", ""])
    if projection_case.limitations:
        lines.append("Dossier limitations:")
        lines.extend(
            f"- {_safe_inline(item)}" for item in projection_case.limitations
        )
        lines.append("")
    if projection_case.communication_limitations:
        lines.append("Communication limitations:")
        lines.extend(
            f"- {_safe_inline(item)}"
            for item in projection_case.communication_limitations
        )
        lines.append("")
    if projection_case.profile_limitations:
        lines.append("Profile limitations:")
        lines.extend(
            f"- {_safe_inline(item)}"
            for item in projection_case.profile_limitations
        )
        lines.append("")
    if projection_case.communication_unresolved_obligations:
        lines.append("Communication unresolved obligations:")
        lines.extend(
            f"- {_safe_inline(item)}"
            for item in projection_case.communication_unresolved_obligations
        )
        lines.append("")
    if projection_case.comparator_result_ids:
        lines.extend(
            [
                f"- Comparator result IDs (not primary support): "
                f"{_safe_inline(', '.join(projection_case.comparator_result_ids))}",
                "",
            ]
        )
    lines.extend(["### Artifacts", ""])
    if projection_case.artifact_refs:
        lines.extend(
            [
                _table(
                    ["Path", "Role", "SHA-256", "Verification"],
                    [
                        [
                            item.path,
                            item.role.value,
                            item.sha256,
                            item.verification_mode.value,
                        ]
                        for item in projection_case.artifact_refs
                    ],
                ),
                "",
            ]
        )
    else:
        lines.extend(["No artifact reference is recorded.", ""])
    return "\n".join(lines)


def _manuscript_reference_markdown(reference) -> str:
    formal_rows = [
        [
            item.system,
            item.declaration,
            item.source_path,
            item.source_sha256,
            item.toolchain,
        ]
        for item in reference.formal
    ]
    lines = [
        "## Manuscript reference and canonical derivation",
        "",
        "This section is imported manuscript metadata. It is not a P3 evidence "
        "result, not a new proof, and not a mathematical execution by the "
        "notebook. The reference is validated against the exact claim file, "
        "formal source hashes, statement excerpts and P3 plan before rendering.",
        "",
        f"- Chapter: {_safe_inline(str(reference.chapter))}",
        f"- Chapter path: {_code(reference.chapter_path)}",
        f"- Chapter SHA-256: {_code(reference.chapter_sha256)}",
        f"- Canonical derivation ID: {_code(reference.derivation_id)}",
        f"- Canonical derivation SHA-256: {_code(reference.derivation_sha256)}",
        f"- Derivation source: {_code(reference.derivation_source_path)}",
        f"- Derivation source SHA-256: {_code(reference.derivation_source_sha256)}",
        f"- Claim: {_code(reference.claim_id + '@' + reference.claim_version)}",
        f"- Claim fingerprint: {_code(reference.claim_fingerprint)}",
        f"- Claim path: {_code(reference.claim_path)}",
        f"- P3 case: {_code(reference.p3_case_id)}",
        f"- P3 plan: {_code(reference.p3_plan_id)}",
        f"- P3 plan content hash: {_code(reference.p3_plan_content_hash)}",
        f"- Assumption IDs: "
        f"{_safe_inline(', '.join(reference.assumption_ids) or 'none')}",
        f"- Publication display: {_code(reference.publication.display)}",
        f"- Expose assumptions: "
        f"{_code(str(reference.publication.expose_assumptions).lower())}",
        f"- Expose dependencies: "
        f"{_code(str(reference.publication.expose_dependencies).lower())}",
        "",
        "### Canonical derivation",
        "",
        "The Stage 01 derivation is reproduced verbatim below. The notebook "
        "does not re-derive it and does not treat its text as kernel evidence.",
        "",
        _fence(reference.derivation_text, "text"),
        "",
        "### Formal declarations",
        "",
        _table(
            ["System", "Declaration", "Source", "Source SHA-256", "Toolchain"],
            formal_rows,
        ),
        "",
    ]
    for item in reference.formal:
        lines.extend(
            [
                f"#### {_safe_inline(item.system)} statement",
                "",
                f"{_code(item.declaration)} in {_code(item.source_path)}:",
                "",
                _fence(item.statement, "lean" if item.system == "lean4" else "coq"),
                "",
            ]
        )
    lines.extend(["### Boundaries", ""])
    if reference.limitations:
        lines.extend(f"- {_safe_inline(item)}" for item in reference.limitations)
    else:
        lines.append("- No additional manuscript-level limitation is recorded.")
    lines.extend(["", "### Reference provenance", ""])
    if reference.provenance:
        lines.extend(f"- {_safe_inline(item)}" for item in reference.provenance)
    else:
        lines.append("- No reference provenance is recorded.")
    lines.append("")
    return "\n".join(lines)


def _integrity_source(
    plan: NotebookPlan, projection: NotebookProjection, data_sha256: str
) -> str:
    expected_cases = [case.case_id for case in projection.cases]
    return (
        "from hashlib import sha256\n"
        "from pathlib import Path\n"
        "from math_engine.notebook_projection import NotebookProjection\n\n"
        f"EXPECTED_DATA_SHA256 = {data_sha256!r}\n"
        f"EXPECTED_PLAN_ID = {plan.plan_id!r}\n"
        f"EXPECTED_P3_PLAN_ID = {projection.p3_plan_id!r}\n"
        f"EXPECTED_P3_INDEX_ID = {projection.p3_index_id!r}\n"
        f"EXPECTED_P2_MANIFEST_ID = {projection.p2_manifest_id!r}\n"
        f"EXPECTED_P2_EXECUTION_MAP_ID = {projection.p2_execution_map_id!r}\n"
        f"EXPECTED_P2_REPORT_SHA256 = {projection.p2_report_sha256!r}\n"
        f"EXPECTED_PROJECTION_ID = {projection.projection_id!r}\n"
        f"EXPECTED_CASES = {expected_cases!r}\n\n"
        "raw = Path('notebook-data.json').read_bytes()\n"
        "if sha256(raw).hexdigest() != EXPECTED_DATA_SHA256:\n"
        "    raise ValueError('notebook data snapshot hash mismatch')\n"
        "projection = NotebookProjection.model_validate_json(raw)\n"
        "if projection.classification != 'reader-facing-projection-not-new-evidence':\n"
        "    raise ValueError('notebook classification mismatch')\n"
        "if projection.plan_id != EXPECTED_PLAN_ID:\n"
        "    raise ValueError('notebook plan identity mismatch')\n"
        "if projection.p3_plan_id != EXPECTED_P3_PLAN_ID:\n"
        "    raise ValueError('P3 plan identity mismatch')\n"
        "if projection.p3_index_id != EXPECTED_P3_INDEX_ID:\n"
        "    raise ValueError('P3 index identity mismatch')\n"
        "if projection.p2_manifest_id != EXPECTED_P2_MANIFEST_ID:\n"
        "    raise ValueError('P2 manifest identity mismatch')\n"
        "if projection.p2_execution_map_id != EXPECTED_P2_EXECUTION_MAP_ID:\n"
        "    raise ValueError('P2 execution-map identity mismatch')\n"
        "if projection.p2_report_sha256 != EXPECTED_P2_REPORT_SHA256:\n"
        "    raise ValueError('P2 report hash mismatch')\n"
        "if projection.projection_id != EXPECTED_PROJECTION_ID:\n"
        "    raise ValueError('projection identity mismatch')\n"
        "if [case.case_id for case in projection.cases] != EXPECTED_CASES:\n"
        "    raise ValueError('projected case order mismatch')\n"
        "print('integrity: verified')\n"
        "print(f'plan: {projection.plan_id}')\n"
        "print(f'p3-index: {projection.p3_index_id}')\n"
        "print(f'projection: {projection.projection_id}')\n"
        "print(f'cases: {len(projection.cases)}')\n"
    )


def _summary_source() -> str:
    return (
        "for case in projection.cases:\n"
        "    systems = sorted({item.system for item in case.evidence})\n"
        "    correspondence = ', '.join(\n"
        "        audit.status.value for audit in case.correspondence_audits\n"
        "    ) or 'none'\n"
        "    supporting_results = ', '.join(\n"
        "        case.conclusion.supporting_result_ids\n"
        "    ) or 'none'\n"
        "    supporting_audits = ', '.join(\n"
        "        case.conclusion.supporting_audit_ids\n"
        "    ) or 'none'\n"
        "    print(\n"
        "        f'{case.case_id} | {case.claim_role.value} | '\n"
        "        f'{case.conclusion.status.value} | {case.dossier_id} | '\n"
        "        f'{supporting_results} | {supporting_audits} | '\n"
        "        f'{systems} | {correspondence} | '\n"
        "        f'{len(case.conclusion.unresolved_obligations)}'\n"
        "    )\n"
    )


def _title_markdown(plan: NotebookPlan, projection: NotebookProjection) -> str:
    return "\n".join(
        [
            f"# {_safe_inline(plan.title)}",
            "",
            f"> {_safe_inline(plan.subtitle)}",
            "",
            f"- Classification: {_code(projection.classification)}",
            f"- Notebook plan: {_code(plan.plan_id)}",
            f"- Notebook plan content hash: {_code(plan.content_hash)}",
            f"- Notebook template: {_code(plan.template_version)}",
            f"- Section policy: {_code(plan.section_policy)}",
            f"- P3 dossier-plan: {_code(projection.p3_plan_id)}",
            f"- P3 dossier-plan content hash: {_code(projection.p3_plan_content_hash)}",
            f"- P3 dossier index: {_code(projection.p3_index_id)}",
            f"- P3 dossier index content hash: "
            f"{_code(projection.p3_index_content_hash)}",
            f"- P2 case manifest: {_code(projection.p2_manifest_id)}",
            f"- P2 execution map: {_code(projection.p2_execution_map_id)}",
            f"- P2 source report SHA-256: {_code(projection.p2_report_sha256)}",
            f"- Notebook projection: {_code(projection.projection_id)}",
            f"- Projection content hash: {_code(projection.content_hash)}",
            f"- Generator: {_code(projection.generator_version)}",
            "",
            "This notebook is a deterministic, reader-facing projection of a "
            "verified P3 validation dossier bundle. It is not new mathematical "
            "evidence. Its executed cells verify the adjacent data snapshot and "
            "print the projected summary; they do not execute a theorem prover, "
            "solver, symbolic adapter, or mathematical experiment.",
            "",
            "## Reproduction",
            "",
            _fence(
                "uv run math-engine case run "
                "experiments/relativity/math01.case.json --clean "
                "--output .ci/math-val01-p2\n"
                "uv run math-engine dossier build "
                "experiments/relativity/dossiers/math01.dossier-plan.json "
                "--case-bundle .ci/math-val01-p2 --clean "
                "--output .ci/math-val01-p3\n"
                "uv run math-engine dossier verify .ci/math-val01-p3\n"
                "uv run math-engine notebook build "
                "experiments/relativity/notebooks/math01.notebook-plan.json "
                "--dossier-bundle .ci/math-val01-p3 --clean "
                "--output .ci/math-val01-p4\n"
                "uv run math-engine notebook verify .ci/math-val01-p4 "
                "--dossier-bundle .ci/math-val01-p3\n"
                "uv run python scripts/ci_math_val01_p4_consistency.py "
                "--dossier-bundle .ci/math-val01-p3 "
                "--notebook-bundle .ci/math-val01-p4",
                "bash",
            ),
        ]
    )


def _reading_guide_markdown() -> str:
    return "\n".join(
        [
            "## How to read this notebook",
            "",
            "The notebook keeps distinct evidence kinds distinct:",
            "",
            "- **Proof-kernel acceptance** applies only to the exact encoded "
            "proposition and the recorded assumptions accepted by that kernel.",
            "- **Symbolic computation** is bounded by the encoded expression and "
            "the stated domain.",
            "- **Solver results** are bounded by the exact solver encoding.",
            "- **Counterexample refutation** applies only to the exact claim and "
            "assumptions it targets.",
            "- **Source correspondence** is a separate structural audit. It is "
            "not a second proof and does not establish semantic equivalence.",
            "- **Empirical evidence** is not established by any mathematical "
            "result in this notebook.",
            "- **Unresolved obligations** remain visible even when other evidence "
            "is strong.",
            "",
            "There is no majority vote, confidence score, or AI semantic approval. "
            "A stronger status in one system never silently upgrades a different "
            "system or a different claim.",
            "",
            "A per-result limitation is scoped to that result. When a local P3 run "
            "has no Rocq or Isabelle installation, its unavailable-tool "
            "limitations appear only inside the corresponding evidence records. "
            "They are never promoted into a bounded conclusion or a global "
            "notebook summary.",
        ]
    )


def _summary_markdown(projection: NotebookProjection) -> str:
    rows = [
        [
            case.case_id,
            case.claim_role.value,
            case.conclusion.status.value,
            _supporting_systems(case),
            _correspondence_summary(case),
            "; ".join(case.conclusion.unresolved_obligations) or "none",
        ]
        for case in projection.cases
    ]
    identity_rows = [
        [
            case.case_id,
            case.dossier_id,
            case.dossier_content_hash,
            ", ".join(case.conclusion.supporting_result_ids) or "none",
            ", ".join(case.conclusion.supporting_audit_ids) or "none",
        ]
        for case in projection.cases
    ]
    return "\n".join(
        [
            "## Investigation summary",
            "",
            _table(
                [
                    "Case",
                    "Claim role",
                    "Conclusion",
                    "Supporting systems",
                    "Correspondence",
                    "Unresolved obligations",
                ],
                rows,
            ),
            "",
            "### Dossier identities",
            "",
            _table(
                [
                    "Case",
                    "Dossier",
                    "Dossier content hash",
                    "Supporting results",
                    "Supporting audits",
                ],
                identity_rows,
            ),
            "",
            "The following engine-owned summary cell prints the same recorded "
            "conclusions from the data snapshot. Its output is not a new "
            "assessment.",
        ]
    )


def _cross_system_markdown(projection: NotebookProjection) -> str:
    rows = [
        [
            case.case_id,
            result.result_id,
            result.system,
            result.status.value,
            result.execution_status.value,
            result.execution_mode.value,
            result.tool_version or "not reported",
        ]
        for case in projection.cases
        for result in case.evidence
    ]
    return "\n".join(
        [
            "## Cross-system comparison",
            "",
            "This table records exact evidence statuses. It does not assert that "
            "different proof-system models are equivalent.",
            "",
            _table(
                [
                    "Case",
                    "Result",
                    "System",
                    "Evidence status",
                    "Execution status",
                    "Execution mode",
                    "Tool version",
                ],
                rows,
            ),
            "",
            "Known differences retained:",
            "",
            "- Lean and Rocq use different real-number, square-root, and library "
            "encodings. Their accepted propositions are not shown to be "
            "semantically equivalent.",
            "- Z3 operates on a nonlinear real-arithmetic encoding, not on a "
            "proof-kernel proposition.",
            "- SymPy simplifies an encoded expression; it does not certify every "
            "domain side condition in a proof kernel.",
            "- Isabelle is displayed only through its recorded evidence status. "
            "An unavailable Isabelle run remains `not_installed` / "
            "`not_evaluated`; no simulated success is created.",
            "- SageMath is probe-only in the P2 manifest and produces no evidence "
            "result. P4 does not execute SageMath.",
            "",
            "Every correspondence audit retains "
            f"{_code('semantic_equivalence = not_established')}. Structural "
            "alignment is not model equivalence.",
        ]
    )


def _negative_control_markdown(projection: NotebookProjection) -> str:
    lines = [
        "## Negative control",
        "",
        "The deliberately false transformation is refuted only by the exact "
        "counterexample recorded for that claim. The counterexample applies to "
        "the exact target claim and its assumptions. It is not a counterexample "
        "to the actual Lorentz transformation, which is a different claim.",
    ]
    negative_cases = [
        case
        for case in projection.cases
        if case.claim_role.value == "negative_control"
    ]
    if not negative_cases:
        lines.extend(["", "No negative-control case is present in this projection."])
    for case in negative_cases:
        lines.extend(
            [
                "",
                f"### {_safe_inline(case.case_id)}",
                "",
                f"- Dossier: {_code(case.dossier_id)}",
                f"- Bounded conclusion: {_code(case.conclusion.status.value)}",
            ]
        )
        counterexamples = [
            result
            for result in case.evidence
            if result.counterexample is not None
        ]
        if not counterexamples:
            lines.extend(["", "No counterexample record is present.", ""])
            continue
        for result in counterexamples:
            lines.extend(
                [
                    "",
                    f"- Result: {_code(result.result_id)}",
                    f"- Evidence status: {_code(result.status.value)}",
                    *_counterexample_lines(result.counterexample),
                ]
            )
    return "\n".join(lines)


def _open_obligations_markdown(projection: NotebookProjection) -> str:
    lines = [
        "## What remains open",
        "",
        "- Physical theorem composition in an accepted report.",
        "- Cross-kernel model equivalence.",
        "- Empirical adequacy of any physical interpretation.",
        "- Isabelle integration.",
        "- SageMath integration.",
        "- External-source investigation and qualification.",
        "- Authentic reviewer attestation.",
        "- External-paper repair.",
        "- General-relativity expansion.",
        "",
        "Case-specific unresolved obligations remain in each bounded conclusion:",
        "",
    ]
    for case in projection.cases:
        lines.append(f"### {_safe_inline(case.case_id)}")
        lines.append("")
        if case.conclusion.unresolved_obligations:
            lines.extend(
                f"- {_safe_inline(item)}"
                for item in case.conclusion.unresolved_obligations
            )
        else:
            lines.append("- No unresolved obligation is recorded.")
        lines.append("")
    return "\n".join(lines)


def _provenance_markdown(
    plan: NotebookPlan, projection: NotebookProjection
) -> str:
    return "\n".join(
        [
            "## Provenance and reproduction",
            "",
            f"- Notebook plan: {_code(plan.plan_id)}",
            f"- Notebook plan content hash: {_code(plan.content_hash)}",
            f"- Notebook projection: {_code(projection.projection_id)}",
            f"- Projection content hash: {_code(projection.content_hash)}",
            f"- P3 dossier-plan: {_code(projection.p3_plan_id)}",
            f"- P3 dossier index: {_code(projection.p3_index_id)}",
            f"- P2 case manifest: {_code(projection.p2_manifest_id)}",
            f"- P2 execution map: {_code(projection.p2_execution_map_id)}",
            f"- P2 source report SHA-256: {_code(projection.p2_report_sha256)}",
            "",
            "P4 performs zero Lean, Rocq, SymPy, Z3, Isabelle, or SageMath "
            "executions. It reads the verified P3 bundle and executes only the "
            "trusted integrity and summary cells in this notebook.",
            "",
            "Use these exact commands to reproduce the projection:",
            "",
            _fence(
                "uv run math-engine case run "
                "experiments/relativity/math01.case.json --clean "
                "--output .ci/math-val01-p2\n"
                "uv run math-engine dossier build "
                "experiments/relativity/dossiers/math01.dossier-plan.json "
                "--case-bundle .ci/math-val01-p2 --clean "
                "--output .ci/math-val01-p3\n"
                "uv run math-engine dossier verify .ci/math-val01-p3\n"
                "uv run math-engine notebook validate "
                "experiments/relativity/notebooks/math01.notebook-plan.json\n"
                "uv run math-engine notebook build "
                "experiments/relativity/notebooks/math01.notebook-plan.json "
                "--dossier-bundle .ci/math-val01-p3 --clean "
                "--output .ci/math-val01-p4\n"
                "uv run math-engine notebook verify .ci/math-val01-p4 "
                "--dossier-bundle .ci/math-val01-p3\n"
                "uv run python scripts/ci_math_val01_p4_consistency.py "
                "--dossier-bundle .ci/math-val01-p3 "
                "--notebook-bundle .ci/math-val01-p4",
                "bash",
            ),
        ]
    )


def render_notebook(
    plan: NotebookPlan, projection: NotebookProjection
) -> RenderedNotebook:
    """Render the source notebook without executing it."""

    try:
        import nbformat
        from nbformat.v4 import new_code_cell, new_markdown_cell, new_notebook
    except ImportError as exc:  # pragma: no cover - exercised without tooling
        raise NotebookRenderError(
            "notebook tooling is unavailable; install the 'notebook' dependency "
            "group"
        ) from exc

    violations = p3_r1_scoping_violations(projection)
    if violations:
        raise NotebookRenderError(
            "P3-R1 limitation scoping violation: " + "; ".join(violations)
        )
    data = projection_bytes(projection)
    data_sha256 = hashlib.sha256(data).hexdigest()
    cells = []
    cell_roles: list[tuple[str, str]] = []

    def markdown(source: str, role: str) -> None:
        cell_id = f"p4-{len(cells) + 1:04d}"
        cells.append(new_markdown_cell(source=source, id=cell_id))
        cell_roles.append((cell_id, role))

    def code(source: str, role: str) -> None:
        cell_id = f"p4-{len(cells) + 1:04d}"
        cell = new_code_cell(source=source, id=cell_id)
        cell.execution_count = None
        cell.outputs = []
        cell.metadata["p4_role"] = role
        cells.append(cell)
        cell_roles.append((cell_id, role))

    markdown(_title_markdown(plan, projection), "title")
    if projection.manuscript_reference is not None:
        markdown(
            _manuscript_reference_markdown(projection.manuscript_reference),
            "manuscript_reference",
        )
    markdown(_reading_guide_markdown(), "reading_guide")
    markdown(
        "## Integrity verification\n\n"
        "The following engine-owned cell reads the adjacent data snapshot, "
        "computes its SHA-256, validates the strict projection schema, and checks "
        "the expected P3 identities and projected case order. It does not invoke "
        "a mathematical tool.",
        "integrity_intro",
    )
    code(
        _integrity_source(plan, projection, data_sha256),
        "integrity",
    )
    markdown(_summary_markdown(projection), "summary")
    code(_summary_source(), "summary")
    for case in projection.cases:
        markdown(_case_markdown(case), f"case:{case.case_id}")
    markdown(_cross_system_markdown(projection), "cross_system")
    markdown(_negative_control_markdown(projection), "negative_control")
    markdown(_open_obligations_markdown(projection), "open_obligations")
    markdown(_provenance_markdown(plan, projection), "provenance")

    notebook = new_notebook(
        cells=cells,
        metadata={
            "kernelspec": {
                "display_name": "Python 3",
                "language": "python",
                "name": "python3",
            },
            "language_info": {"name": "python"},
        },
    )
    notebook.nbformat = 4
    notebook.nbformat_minor = 5
    errors = audit_code_cells(notebook)
    if errors:
        raise NotebookRenderError("; ".join(errors))
    source_bytes = nbformat.writes(notebook, version=4).encode("utf-8")
    return RenderedNotebook(
        notebook=notebook,
        source_bytes=source_bytes,
        data_bytes=data,
        data_sha256=data_sha256,
        cell_roles=tuple(cell_roles),
    )
