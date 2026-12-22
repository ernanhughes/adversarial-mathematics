"""Deterministic P5 notebook projection over external-source records."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass

from math_engine.external_sources import (
    ExternalNotebookPlan,
    ExternalNotebookProjection,
    external_projection_bytes,
)
from math_engine.notebook_policy import audit_code_cells
from math_engine.notebook_rendering import _fence, _safe_inline, _table

DATA_FILE = "p5-notebook-data.json"


class ExternalNotebookError(ValueError):
    """Raised when a P5 notebook cannot be rendered safely."""


@dataclass(frozen=True)
class RenderedExternalNotebook:
    notebook: object
    source_bytes: bytes
    data_bytes: bytes
    data_sha256: str
    cell_roles: tuple[tuple[str, str], ...]


def _title(plan: ExternalNotebookPlan, projection: ExternalNotebookProjection) -> str:
    return "\n".join(
        [
            f"# {_safe_inline(plan.title)}",
            "",
            f"> {_safe_inline(plan.subtitle)}",
            "",
            f"- Classification: `{projection.classification}`",
            f"- Pilot: `{projection.pilot_id}`",
            f"- External pilot plan: `{projection.plan_id}`",
            f"- Notebook plan: `{plan.notebook_plan_id}`",
            f"- Source manifest: `{projection.source.source_manifest_id}`",
            f"- Source span: `{projection.span.external_span_id}`",
            f"- Claim: `{projection.claim.claim_id}@{projection.claim.version}`",
            f"- Claim fingerprint: `{projection.claim.fingerprint}`",
            f"- Dossier: `{projection.dossier_id}`",
            f"- Dossier content hash: `{projection.dossier_content_hash}`",
            f"- Mathematical conclusion: `{projection.conclusion.status.value}`",
            f"- Source processing: `{projection.source_processing_status.value}`",
            f"- Capture integrity: `{projection.integrity.capture_integrity.value}`",
            f"- Transcription integrity: `{projection.integrity.transcription_integrity.value}`",
            f"- Upstream source fidelity: `{projection.integrity.upstream_source_fidelity.value}`",
            f"- Statement correspondence: `{projection.integrity.statement_correspondence.value}`",
            "",
            "This notebook is a deterministic projection of external-source and "
            "validation records. It is not a proof, a peer-review record, an "
            "author approval, or new mathematical evidence.",
        ]
    )


def _reading_guide() -> str:
    return "\n".join(
        [
            "## How to read this notebook",
            "",
            "The following are distinct and are never collapsed into one score:",
            "",
            "- **Capture integrity**: the committed page image matches its hash.",
            "- **Transcription integrity**: the committed transcription and "
            "normalized text match their hashes.",
            "- **Transcription fidelity / upstream fidelity**: separate dimensions; "
            "neither is established by hash replay of committed local files.",
            "- **Source correspondence**: the canonical formulation is a "
            "project-authored interpretation anchored in an exact source span; this "
            "is not semantic equivalence.",
            "- **Formalization scope**: what a formal artifact would cover, or the "
            "absence of a formal artifact.",
            "- **Review records**: recorded review activity by named or automated "
            "reviewers; they do not authenticate identity and are not peer review "
            "unless actual peer review is recorded.",
            "- **Revision ledger**: append-only history; withdrawal or supersession "
            "does not rewrite earlier records.",
            "- **Repair proposal**: a separately versioned proposal, not the "
            "original claim and not author or publisher acceptance.",
            "- **Mathematical conclusion**: copied from the validated dossier; "
            "source anchoring alone cannot upgrade it.",
            "",
            "There is no majority vote, confidence score, or AI semantic approval.",
            "An automated source-integrity review is not an independent human review.",
        ]
    )


def _source_markdown(projection: ExternalNotebookProjection) -> str:
    source = projection.source
    span = projection.span
    rights = source.upstream.rights
    translation = source.transcription.translation_standing
    integrity = projection.integrity
    lines = [
        "## External source capture",
        "",
        f"- Source: `{source.source_id}`",
        f"- Classification: `{source.classification.value}`",
        f"- Title: {_safe_inline(source.artifact.title)}",
        "",
        "### Upstream artifact",
        "",
        f"- Authority: {_safe_inline(source.upstream.authority)}",
        f"- File page: {_safe_inline(source.upstream.file_page_url)}",
        f"- File-page revision: `{source.upstream.file_page_revision_id}` "
        f"({source.upstream.file_page_revision_timestamp.isoformat()})",
        f"- File revision timestamp: {source.upstream.file_revision_timestamp.isoformat()}",
        f"- Internet Archive item: `{source.upstream.ia_identifier}`",
        f"- Revision kind: `{source.upstream.revision.kind.value}`",
        f"- File SHA-1: `{source.upstream.file_sha1}`",
        f"- File SHA-256: `{source.upstream.file_sha256}`",
        f"- File bytes / pages: {source.upstream.file_byte_length} / {source.upstream.page_count}",
        f"- Exact page: printed p. {source.upstream.printed_page}; "
        f"PDF page {source.upstream.page_index}",
        f"- Parent bytes committed: {source.upstream.parent_bytes_committed}",
        f"- Filename note: {_safe_inline(source.upstream.filename_note)}",
        "",
        "### Rights assessment",
        "",
        f"- Work: {_safe_inline(rights.work_title)}",
        f"- Translator: {_safe_inline(rights.translator)} "
        f"(died {_safe_inline(rights.translator_death_date)})",
        f"- Publication date: {_safe_inline(rights.publication_date)}",
        f"- Public-domain basis: {_safe_inline(rights.public_domain_basis)}",
        f"- Scan rights basis: {_safe_inline(rights.scan_rights_basis)}",
        f"- Transcription rights basis: {_safe_inline(rights.transcription_rights_basis)}",
        f"- Project redistribution decision: `{rights.project_redistribution_decision.value}`",
        f"- Redistribution scope: {_safe_inline(rights.redistribution_scope)}",
        f"- Jurisdiction: {_safe_inline(rights.jurisdiction)}",
        f"- Disclaimer: {_safe_inline(rights.disclaimer)}",
        "",
        "Jurisdictional limitations:",
        *(f"- {_safe_inline(item)}" for item in rights.jurisdictional_limitations),
        "",
        "### Committed page capture",
        "",
        f"- Capture kind: `{source.capture.capture_kind}`",
        f"- Path: `{source.artifact.snapshot_path}`",
        f"- Media type: `{source.capture.media_type}`",
        f"- Bytes: {source.capture.byte_length}",
        f"- Page capture SHA-256: `{source.capture.page_capture_sha256}`",
        f"- Capture method: `{source.capture.acquisition_method}` "
        f"({_safe_inline(source.capture.tool)} {_safe_inline(source.capture.tool_version)})",
        f"- Capture bytes stored: {source.capture.capture_bytes_stored}",
        f"- Licence: {_safe_inline(source.capture.license)}",
        f"- Redistribution: `{source.capture.redistribution.value}`",
        f"- Retrieved at: {source.capture.retrieved_at.isoformat()}",
        "",
        "### Transcription and normalized text",
        "",
        f"- Transcription: `{source.transcription.transcription_path}`",
        f"- Transcription SHA-256: `{source.transcription.transcription_sha256}`",
        f"- Transcription bytes: {source.transcription.transcription_byte_length}",
        f"- Transcription method: `{source.transcription.transcription_method}`",
        f"- Text origin: `{source.transcription.text_origin.value}`",
        f"- OCR standing: `{source.transcription.ocr_standing.value}`",
        f"- Normalized source: `{source.normalized.normalized_text_path}`",
        f"- Normalized SHA-256: `{source.normalized.normalized_sha256}`",
        f"- Normalization policy: {_safe_inline(source.normalized.normalization_policy)}",
        f"- Line endings: `{source.normalized.line_ending_treatment}`",
        f"- Unicode normalization: `{source.normalized.unicode_normalization}`",
        f"- Page mapping: {_safe_inline(source.normalized.page_mapping)}",
        f"- Translation used: {translation.used}",
        f"- Translation: `{translation.original_language}` -> "
        f"`{translation.translation_language or 'not applicable'}`",
        f"- Translator: {_safe_inline(translation.translator or 'not applicable')}",
        f"- Translation method: `{translation.method.value}`",
        f"- Translation review standing: `{translation.review_standing.value}`",
        f"- Translation SHA-256: `{translation.translation_sha256 or 'not applicable'}`",
        "",
        "### Integrity dimensions",
        "",
        _table(
            ["Dimension", "Standing"],
            [
                ["Capture integrity", integrity.capture_integrity.value],
                ["Transcription integrity", integrity.transcription_integrity.value],
                [
                    "Transcription fidelity to capture",
                    integrity.transcription_fidelity_to_capture.value,
                ],
                ["Upstream source fidelity", integrity.upstream_source_fidelity.value],
                ["Statement correspondence", integrity.statement_correspondence.value],
                ["Semantic equivalence", integrity.semantic_equivalence],
            ],
        ),
        "",
        "### Source span",
        "",
        f"- Span: `{span.external_span_id}`",
        f"- Page: {_safe_inline(span.page)}",
        f"- PDF page index: {span.pdf_page_index}",
        f"- Section: {_safe_inline(span.section)}",
        f"- Locator: {_safe_inline(span.theorem_locator)}",
        f"- Character offsets: `{span.start_offset}..{span.end_offset}`",
        f"- Parent file SHA-256: `{span.parent_file_sha256}`",
        f"- Page capture SHA-256: `{span.page_capture_sha256}`",
        f"- Transcription SHA-256: `{span.transcription_sha256}`",
        f"- Text SHA-256: `{span.normalized_sha256}`",
        "",
        _fence(span.span.text, "text"),
        "",
        "### Extraction lineage",
        "",
        _table(
            ["Step", "Operation", "Input SHA-256", "Output SHA-256", "Tool", "Locator"],
            [
                [
                    str(step.sequence),
                    step.operation.value,
                    step.input_sha256 or "external input",
                    step.output_sha256,
                    f"{step.tool} {step.tool_version}",
                    step.locator or "none",
                ]
                for step in source.lineage.steps
            ],
        ),
        "",
    ]
    if source.transcription.warnings:
        lines.append("Transcription warnings:")
        lines.extend(f"- {_safe_inline(item)}" for item in source.transcription.warnings)
        lines.append("")
    if source.normalized.warnings:
        lines.append("Normalization warnings:")
        lines.extend(f"- {_safe_inline(item)}" for item in source.normalized.warnings)
        lines.append("")
    if source.limitations:
        lines.append("Source limitations:")
        lines.extend(f"- {_safe_inline(item)}" for item in source.limitations)
        lines.append("")
    if translation.limitations:
        lines.append("Translation limitations:")
        lines.extend(f"- {_safe_inline(item)}" for item in translation.limitations)
        lines.append("")
    return "\n".join(lines)


def _claim_markdown(projection: ExternalNotebookProjection) -> str:
    claim = projection.claim
    lines = [
        "## Reconstructed claim",
        "",
        f"- Claim: `{claim.claim_id}@{claim.version}`",
        f"- Fingerprint: `{claim.fingerprint}`",
        f"- Domain: {_safe_inline(claim.domain)}",
        "",
        _fence(claim.human_statement, "text"),
        "",
        "Canonical formulation:",
        "",
        _fence(claim.canonical_formulation, "text"),
        "",
        "Definitions:",
        "",
        _table(
            ["Name", "Definition"],
            [[key, value] for key, value in sorted(claim.definitions.items())],
        ),
        "",
        "Assumptions:",
        "",
        _table(
            ["ID", "Statement", "Canonical", "Role", "Sources"],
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
    selected = projection.selected_interpretation
    if selected is not None:
        lines.extend(
            [
                "Selected interpretation:",
                "",
                f"- ID: `{selected.interpretation_id}`",
                f"- Standing: `{selected.standing.value}`",
                f"- Rationale: {_safe_inline(selected.rationale)}",
                "",
                _fence(selected.statement, "text"),
                "",
            ]
        )
    if projection.normalizations:
        lines.append("Recorded normalizations:")
        lines.extend(
            f"- `{_safe_inline(item.field)}`: "
            f"{_safe_inline(item.source_value)} -> "
            f"{_safe_inline(item.claim_value)}: {_safe_inline(item.explanation)}"
            for item in projection.normalizations
        )
        lines.append("")
    if claim.unresolved_obligations:
        lines.append("Claim unresolved obligations:")
        lines.extend(f"- {_safe_inline(item)}" for item in claim.unresolved_obligations)
        lines.append("")
    return "\n".join(lines)


def _scope_markdown(projection: ExternalNotebookProjection) -> str:
    scope = projection.formalization_scope
    lines = [
        "## Formalization scope",
        "",
        f"- Scope record: `{scope.formalization_scope_id}`",
        f"- Intended scope: `{scope.scope.value}`",
        f"- Formal claim kind: "
        f"`{scope.formal_claim_kind.value if scope.formal_claim_kind else 'none'}`",
        f"- Proof status: `{scope.proof_status.value}`",
        f"- Proof system: {_safe_inline(scope.proof_system or 'none')}",
        f"- Formal claim: {_safe_inline(scope.formal_claim_id or 'none')}",
        f"- Formal source SHA-256: `{scope.formal_source_sha256 or 'none'}`",
        f"- Relationship to external claim: {_safe_inline(scope.relationship_to_external_claim)}",
        "",
        "Included assumptions:",
        *(f"- {_safe_inline(item)}" for item in scope.included_assumptions),
        "",
        "Excluded assumptions:",
        *(f"- {_safe_inline(item)}" for item in scope.excluded_assumptions),
        "",
        "Side conditions:",
        *(f"- {_safe_inline(item)}" for item in scope.side_conditions),
        "",
    ]
    if scope.unresolved_equivalence_obligations:
        lines.append("Unresolved equivalence obligations:")
        lines.extend(f"- {_safe_inline(item)}" for item in scope.unresolved_equivalence_obligations)
        lines.append("")
    if scope.limitations:
        lines.append("Scope limitations:")
        lines.extend(f"- {_safe_inline(item)}" for item in scope.limitations)
        lines.append("")
    lines.extend(
        [
            "Kernel acceptance cannot be inferred from this record. The proof "
            "status and the declared scope are independent of source truth.",
        ]
    )
    return "\n".join(lines)


def _reviews_markdown(projection: ExternalNotebookProjection) -> str:
    rows = [
        [
            review.dimension.value,
            review.outcome.value,
            review.method,
            review.reviewer,
            review.reviewer_type.value,
            review.automation_assistance.value,
            review.human_inspected,
            review.identity_evidence.value,
            "; ".join(review.limitations) or "none",
        ]
        for review in projection.review_records.reviews
    ]
    return "\n".join(
        [
            "## Review records",
            "",
            "Review records describe recorded review activity. They do not "
            "authenticate reviewer identity, and automated reviews are not "
            "independent human review. No review vote upgrades the mathematical "
            "evidence.",
            "",
            _table(
                [
                    "Dimension",
                    "Outcome",
                    "Method",
                    "Reviewer",
                    "Type",
                    "Automation",
                    "Human inspected",
                    "Identity evidence",
                    "Limitations",
                ],
                rows,
            ),
            "",
        ]
    )


def _revision_markdown(projection: ExternalNotebookProjection) -> str:
    rows = [
        [
            event.sequence,
            event.event_type.value,
            event.event_id,
            event.predecessor_event_id or "none",
            event.rationale,
            "; ".join(event.affected_dependents) or "none",
        ]
        for event in projection.revision_ledger.events
    ]
    return "\n".join(
        [
            "## Revision ledger",
            "",
            f"- Ledger: `{projection.revision_ledger.ledger_id}`",
            f"- Current status: `{projection.revision_ledger.current_status}`",
            "",
            _table(
                [
                    "Sequence",
                    "Event",
                    "Event ID",
                    "Predecessor",
                    "Rationale",
                    "Affected dependents",
                ],
                rows,
            ),
            "",
            "History is append-only. Withdrawal or supersession preserves earlier "
            "records and makes dependent qualifications stale until a new qualified "
            "build is completed. Restoration requires a new event.",
            "",
        ]
    )


def _repairs_markdown(projection: ExternalNotebookProjection) -> str:
    lines = [
        "## Repair proposals",
        "",
        "A repair proposal is a separately versioned claim, not the original source "
        "claim. Project acceptance does not mean author, publisher, or peer review "
        "acceptance.",
        "",
    ]
    if not projection.repair_plan.proposals:
        lines.extend(
            [
                "No repair is proposed for this pilot. The source states a classical "
                "theorem; P5 does not invent a defect.",
                "",
            ]
        )
        return "\n".join(lines)
    for proposal in projection.repair_plan.proposals:
        lines.extend(
            [
                f"### `{proposal.proposal_id}`",
                "",
                f"- Status: `{proposal.status.value}`",
                f"- Review standing: `{proposal.review_standing.value}`",
                f"- Defect classification: {_safe_inline(proposal.defect_classification)}",
                f"- Rationale: {_safe_inline(proposal.rationale)}",
                f"- Delta direction: `{proposal.delta.direction}`",
                f"- Changed fields: "
                f"{_safe_inline(', '.join(proposal.delta.changed_fields) or 'none')}",
                f"- Quantifiers added/removed/changed: "
                f"{_safe_inline(', '.join(proposal.delta.quantifiers_added) or 'none')} / "
                f"{_safe_inline(', '.join(proposal.delta.quantifiers_removed) or 'none')} / "
                f"{_safe_inline(', '.join(proposal.delta.quantifiers_changed) or 'none')}",
                f"- Assumptions added/removed/changed: "
                f"{_safe_inline(', '.join(proposal.delta.assumptions_added) or 'none')} / "
                f"{_safe_inline(', '.join(proposal.delta.assumptions_removed) or 'none')} / "
                f"{_safe_inline(', '.join(proposal.delta.assumptions_changed) or 'none')}",
                f"- Definitions added/removed/changed: "
                f"{_safe_inline(', '.join(proposal.delta.definitions_added) or 'none')} / "
                f"{_safe_inline(', '.join(proposal.delta.definitions_removed) or 'none')} / "
                f"{_safe_inline(', '.join(proposal.delta.definitions_changed) or 'none')}",
                f"- Original claim fingerprint: `{proposal.original_claim_fingerprint}`",
                f"- Proposed claim fingerprint: `{proposal.proposed_claim.fingerprint}`",
                "",
            ]
        )
    return "\n".join(lines)


def _conclusion_markdown(projection: ExternalNotebookProjection) -> str:
    conclusion = projection.conclusion
    lines = [
        "## Source integrity and mathematical conclusion",
        "",
        f"- Source processing: `{projection.source_processing_status.value}`",
        f"- Capture integrity: `{projection.integrity.capture_integrity.value}`",
        f"- Transcription integrity: `{projection.integrity.transcription_integrity.value}`",
        f"- Transcription fidelity to capture: "
        f"`{projection.integrity.transcription_fidelity_to_capture.value}`",
        f"- Upstream source fidelity: `{projection.integrity.upstream_source_fidelity.value}`",
        f"- Statement correspondence: `{projection.integrity.statement_correspondence.value}`",
        f"- Semantic equivalence: `{projection.integrity.semantic_equivalence}`",
        f"- Mathematical conclusion: `{conclusion.status.value}`",
        f"- Supporting results: "
        f"{_safe_inline(', '.join(conclusion.supporting_result_ids) or 'none')}",
        f"- Supporting audits: "
        f"{_safe_inline(', '.join(conclusion.supporting_audit_ids) or 'none')}",
        "",
        "Capture and transcription integrity establish only that the committed "
        "page image, transcription, normalized text, and span identity are "
        "internally consistent. They do not establish upstream source fidelity, "
        "transcription-to-capture fidelity, source correspondence, semantic "
        "equivalence, the mathematical claim, or empirical adequacy.",
        "",
        "The mathematical conclusion is copied from the P5 validation dossier. "
        "P5 does not upgrade it from source anchoring, review records, or a repair "
        "proposal.",
        "",
    ]
    if conclusion.unresolved_obligations:
        lines.append("Unresolved obligations:")
        lines.extend(f"- {_safe_inline(item)}" for item in conclusion.unresolved_obligations)
        lines.append("")
    if conclusion.limitations:
        lines.append("Conclusion limitations:")
        lines.extend(f"- {_safe_inline(item)}" for item in conclusion.limitations)
        lines.append("")
    if conclusion.prohibited_inferences:
        lines.append("Prohibited inferences:")
        lines.extend(f"- {_safe_inline(item)}" for item in conclusion.prohibited_inferences)
        lines.append("")
    lines.extend(
        [
            "### Dependency status",
            "",
            f"- Dependency graph: `{projection.dependency_graph.graph_id}`",
            f"- Graph nodes: {len(projection.dependency_graph.nodes)}",
            f"- Graph edges: {len(projection.dependency_graph.edges)}",
            f"- Invalidation status: `{projection.invalidation.status}`",
            "",
        ]
    )
    return "\n".join(lines)


def _summary_markdown(projection: ExternalNotebookProjection) -> str:
    return "\n".join(
        [
            "## Investigation summary",
            "",
            _table(
                [
                    "Item",
                    "Recorded value",
                ],
                [
                    ["External source", projection.source.source_id],
                    ["Source processing", projection.source_processing_status.value],
                    ["Capture integrity", projection.integrity.capture_integrity.value],
                    [
                        "Transcription integrity",
                        projection.integrity.transcription_integrity.value,
                    ],
                    [
                        "Transcription fidelity to capture",
                        projection.integrity.transcription_fidelity_to_capture.value,
                    ],
                    [
                        "Upstream source fidelity",
                        projection.integrity.upstream_source_fidelity.value,
                    ],
                    [
                        "Statement correspondence",
                        projection.integrity.statement_correspondence.value,
                    ],
                    ["Semantic equivalence", projection.integrity.semantic_equivalence],
                    ["Claim", f"{projection.claim.claim_id}@{projection.claim.version}"],
                    ["Claim fingerprint", projection.claim.fingerprint],
                    ["Formalization scope", projection.formalization_scope.scope.value],
                    ["Formal proof status", projection.formalization_scope.proof_status.value],
                    ["Review records", str(len(projection.review_records.reviews))],
                    ["Revision status", projection.revision_ledger.current_status],
                    ["Repair proposals", str(len(projection.repair_plan.proposals))],
                    ["Mathematical conclusion", projection.conclusion.status.value],
                    ["Dossier", projection.dossier_id],
                ],
            ),
            "",
            "The summary cell prints the same recorded values from the data snapshot.",
        ]
    )


def _provenance_markdown(projection: ExternalNotebookProjection) -> str:
    return "\n".join(
        [
            "## Provenance and reproduction",
            "",
            f"- External pilot plan: `{projection.plan_id}`",
            f"- Source manifest: `{projection.source.source_manifest_id}`",
            f"- Parent file SHA-256: `{projection.source.upstream.file_sha256}`",
            f"- Page capture SHA-256: `{projection.source.capture.page_capture_sha256}`",
            f"- Transcription SHA-256: `{projection.source.transcription.transcription_sha256}`",
            f"- Source span: `{projection.span.external_span_id}`",
            f"- Claim fingerprint: `{projection.claim.fingerprint}`",
            f"- Formalization scope: `{projection.formalization_scope.formalization_scope_id}`",
            f"- Review set: `{projection.review_records.review_set_id}`",
            f"- Revision ledger: `{projection.revision_ledger.ledger_id}`",
            f"- Repair plan: `{projection.repair_plan.repair_plan_id}`",
            f"- Dossier: `{projection.dossier_id}`",
            "",
            "P5 executes no Lean, Rocq, SymPy, Z3, Isabelle, or SageMath process. "
            "The notebook execution verifies the data snapshot and prints bounded "
            "recorded values.",
            "",
            _fence(
                "uv run python scripts/generate_math_val01_p5_fixtures.py --check\n"
                "uv run math-engine external validate "
                "experiments/external/euclid-i47/pilot-plan.json\n"
                "uv run math-engine external build "
                "experiments/external/euclid-i47/pilot-plan.json --clean "
                "--output .ci/math-val01-p5\n"
                "uv run math-engine external verify .ci/math-val01-p5 "
                "--plan experiments/external/euclid-i47/pilot-plan.json",
                "bash",
            ),
        ]
    )


def _integrity_source(
    plan: ExternalNotebookPlan,
    projection: ExternalNotebookProjection,
    data_sha256: str,
) -> str:
    return (
        "from hashlib import sha256\n"
        "from pathlib import Path\n"
        "from math_engine.external_sources import ExternalNotebookProjection\n\n"
        f"EXPECTED_DATA_SHA256 = {data_sha256!r}\n"
        f"EXPECTED_PLAN_ID = {projection.plan_id!r}\n"
        f"EXPECTED_NOTEBOOK_PLAN_ID = {plan.notebook_plan_id!r}\n"
        f"EXPECTED_SOURCE_ID = {projection.source.source_manifest_id!r}\n"
        f"EXPECTED_PARENT_SHA256 = {projection.source.upstream.file_sha256!r}\n"
        f"EXPECTED_PAGE_SHA256 = {projection.source.capture.page_capture_sha256!r}\n"
        f"EXPECTED_TRANSCRIPTION_SHA256 = "
        f"{projection.source.transcription.transcription_sha256!r}\n"
        f"EXPECTED_SPAN_ID = {projection.span.external_span_id!r}\n"
        f"EXPECTED_CLAIM_FINGERPRINT = {projection.claim.fingerprint!r}\n"
        f"EXPECTED_DOSSIER_ID = {projection.dossier_id!r}\n"
        f"EXPECTED_CONCLUSION = {projection.conclusion.status.value!r}\n\n"
        f"raw = Path({DATA_FILE!r}).read_bytes()\n"
        "if sha256(raw).hexdigest() != EXPECTED_DATA_SHA256:\n"
        "    raise ValueError('P5 notebook data hash mismatch')\n"
        "projection = ExternalNotebookProjection.model_validate_json(raw)\n"
        "if projection.plan_id != EXPECTED_PLAN_ID:\n"
        "    raise ValueError('P5 pilot plan identity mismatch')\n"
        "if projection.source.source_manifest_id != EXPECTED_SOURCE_ID:\n"
        "    raise ValueError('P5 source identity mismatch')\n"
        "if projection.source.upstream.file_sha256 != EXPECTED_PARENT_SHA256:\n"
        "    raise ValueError('P5 parent file identity mismatch')\n"
        "if projection.source.capture.page_capture_sha256 != EXPECTED_PAGE_SHA256:\n"
        "    raise ValueError('P5 page capture identity mismatch')\n"
        "if not (\n"
        "    projection.source.transcription.transcription_sha256\n"
        "    == EXPECTED_TRANSCRIPTION_SHA256\n"
        "):\n"
        "    raise ValueError('P5 transcription identity mismatch')\n"
        "if projection.span.external_span_id != EXPECTED_SPAN_ID:\n"
        "    raise ValueError('P5 source span identity mismatch')\n"
        "if projection.claim.fingerprint != EXPECTED_CLAIM_FINGERPRINT:\n"
        "    raise ValueError('P5 claim fingerprint mismatch')\n"
        "if projection.dossier_id != EXPECTED_DOSSIER_ID:\n"
        "    raise ValueError('P5 dossier identity mismatch')\n"
        "if projection.conclusion.status.value != EXPECTED_CONCLUSION:\n"
        "    raise ValueError('P5 mathematical conclusion mismatch')\n"
        "if projection.revision_ledger.current_status != 'active':\n"
        "    raise ValueError('P5 source revision is not active')\n"
        "print('integrity: local records verified')\n"
        "print(f'plan: {projection.plan_id}')\n"
        "print(f'source: {projection.source.source_manifest_id}')\n"
        "print(f'parent: {projection.source.upstream.file_sha256}')\n"
        "print(f'page-capture: {projection.source.capture.page_capture_sha256}')\n"
        "print(f'transcription: {projection.source.transcription.transcription_sha256}')\n"
        "print(f'claim: {projection.claim.fingerprint}')\n"
        "print(f'dossier: {projection.dossier_id}')\n"
        "print(f'mathematical-conclusion: {projection.conclusion.status.value}')\n"
    )


def _summary_source() -> str:
    return (
        "print(f'source: {projection.source.source_id}')\n"
        "print(f'source-processing: {projection.source_processing_status.value}')\n"
        "print(f'capture-integrity: {projection.integrity.capture_integrity.value}')\n"
        "print(f'transcription-integrity: "
        "{projection.integrity.transcription_integrity.value}')\n"
        "print(f'transcription-fidelity-to-capture: "
        "{projection.integrity.transcription_fidelity_to_capture.value}')\n"
        "print(f'upstream-source-fidelity: "
        "{projection.integrity.upstream_source_fidelity.value}')\n"
        "print(f'statement-correspondence: "
        "{projection.integrity.statement_correspondence.value}')\n"
        "print(f'semantic-equivalence: {projection.integrity.semantic_equivalence}')\n"
        "print(f'claim: {projection.claim.claim_id}@{projection.claim.version}')\n"
        "print(f'claim-fingerprint: {projection.claim.fingerprint}')\n"
        "print(f'formalization-scope: {projection.formalization_scope.scope.value}')\n"
        "print(f'formal-proof-status: {projection.formalization_scope.proof_status.value}')\n"
        "for review in projection.review_records.reviews:\n"
        "    print(\n"
        "        f'review: {review.dimension.value} | {review.outcome.value} | '\n"
        "        f'{review.reviewer_type.value} | {review.automation_assistance.value}'\n"
        "    )\n"
        "print(f'revision-status: {projection.revision_ledger.current_status}')\n"
        "print(f'repair-proposals: {len(projection.repair_plan.proposals)}')\n"
        "print(f'mathematical-conclusion: {projection.conclusion.status.value}')\n"
    )


def render_external_notebook(
    plan: ExternalNotebookPlan, projection: ExternalNotebookProjection
) -> RenderedExternalNotebook:
    try:
        import nbformat
        from nbformat.v4 import new_code_cell, new_markdown_cell, new_notebook
    except ImportError as exc:  # pragma: no cover
        raise ExternalNotebookError(
            "notebook tooling is unavailable; install the notebook dependency group"
        ) from exc

    data = external_projection_bytes(projection)
    data_sha256 = hashlib.sha256(data).hexdigest()
    cells = []
    roles: list[tuple[str, str]] = []

    def markdown(source: str, role: str) -> None:
        cell_id = f"p5-{len(cells) + 1:04d}"
        cells.append(new_markdown_cell(source=source, id=cell_id))
        roles.append((cell_id, role))

    def code(source: str, role: str) -> None:
        cell_id = f"p5-{len(cells) + 1:04d}"
        cell = new_code_cell(source=source, id=cell_id)
        cell.execution_count = None
        cell.outputs = []
        cell.metadata["p4_role"] = role
        cells.append(cell)
        roles.append((cell_id, role))

    markdown(_title(plan, projection), "title")
    markdown(_reading_guide(), "reading_guide")
    markdown(
        "## Integrity verification\n\n"
        "The following engine-owned cell verifies the adjacent P5 data snapshot "
        "and the recorded identities. It does not execute a proof, solver, "
        "symbolic engine, or source fetch.",
        "integrity_intro",
    )
    code(_integrity_source(plan, projection, data_sha256), "integrity")
    markdown(_source_markdown(projection), "source")
    markdown(_claim_markdown(projection), "claim")
    markdown(_scope_markdown(projection), "formalization_scope")
    markdown(_reviews_markdown(projection), "reviews")
    markdown(_revision_markdown(projection), "revision_ledger")
    markdown(_repairs_markdown(projection), "repair_proposals")
    markdown(_conclusion_markdown(projection), "conclusion")
    markdown(_summary_markdown(projection), "summary")
    code(_summary_source(), "summary")
    markdown(_provenance_markdown(projection), "provenance")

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
        raise ExternalNotebookError("; ".join(errors))
    return RenderedExternalNotebook(
        notebook=notebook,
        source_bytes=nbformat.writes(notebook, version=4).encode("utf-8"),
        data_bytes=data,
        data_sha256=data_sha256,
        cell_roles=tuple(roles),
    )
