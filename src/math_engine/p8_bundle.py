"""P8 scope reconciliation, bundle assembly, report, index, and verification."""

from __future__ import annotations

import contextlib
import hashlib
import json
import re
import shutil
import tempfile
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from math_engine.canonical import safe_relative_path, sha256_file
from math_engine.external_formalization import (
    ApprovalState,
    ArtifactIntegrity,
    AssessmentOutcome,
    AuthorshipDisclosure,
    CatalogueStanding,
    CrossKernelEquivalence,
    HistoricalCorrespondence,
    P8AcquisitionManifest,
    P8BundleOwner,
    P8CatalogueConsistency,
    P8Dossier,
    P8ExecutionCounts,
    P8ExecutionRecord,
    P8ExternalAssessment,
    P8FormalizationScope,
    P8InvalidationScenario,
    P8NotebookPlan,
    P8Plan,
    P8QualificationIndex,
    P8ReconciliationRecord,
    P8StatementComparison,
    P8ValidationVector,
    ProofDigestion,
    ReconciliationKind,
    ReviewDimension,
    SourceRole,
    StatementCorrespondence,
    assert_safe_text,
    load_p8_notebook_plan,
)
from math_engine.external_sources import (
    DependencyEdge,
    DependencyGraph,
    DependencyKind,
    DependencyNode,
    InvalidationProjection,
    Mutation,
    compute_invalidation,
)
from math_engine.notebook_execution import (
    ExecutedNotebook,
    NotebookExecutionError,
    NotebookExecutionRecord,
    canonical_executed_hash,
    execute_notebook,
)
from math_engine.notebook_policy import audit_code_cells
from math_engine.notebook_reporting import (
    _validate_executed_outputs,
)
from math_engine.p8_notebook import (
    DATA_FILE,
    P8NotebookProjection,
    RenderedP8Notebook,
    render_p8_notebook,
)
from math_engine.p8_pipeline import (
    _ensure_output,
    _normalized_signature,
    _theorem_header,
    _verify_acquisition,
    validate_p8_plan,
)
from math_engine.reconstruction_reporting import (
    _json_bytes,
    _remove_empty_directories,
    _write_json,
)

OWNER_FILE = "p8-bundle-owner.json"
P8_ROOT_FILES = (
    "qualification-plan.snapshot.json",
    "dependency-graph.json",
    "invalidation-projection.json",
    "invalidation-scenarios.json",
    "p8-notebook-data.json",
    "notebook-execution.json",
    "notebook-execution-audit.json",
    "qualification-index.json",
    "qualification-report.md",
)
P8_STAGE_DIRS = (
    "source",
    "execution",
    "scope",
    "reconciliation",
    "dossier",
    "logs",
)


class P8BundleError(ValueError):
    """Raised when a P8 bundle cannot be assembled or verified."""


def _read_model(path: Path, model, label: str):
    try:
        return model.model_validate_json(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise P8BundleError(f"cannot read {label}: {exc}") from exc


def _relative(path: Path, root: Path) -> str:
    return path.relative_to(root).as_posix()


def _source_path(acquisition: Path, repository, role):
    record = next(item for item in repository.files if item.role is role)
    return acquisition / record.local_path, record


def _docs_claim(text: str) -> str:
    for sentence in re.split(r"(?<=[.!?])\s+", " ".join(text.split())):
        if "formalization proves" in sentence:
            return sentence.strip()
    return "The documentation asserts that the formalization proves the stated action theorem."


def _comment(snapshot, comment_id: int):
    matches = [item for item in snapshot.comments if item.comment_id == str(comment_id)]
    if len(matches) != 1:
        raise P8BundleError(f"expected one discussion comment {comment_id}")
    return matches[0]


def _snapshot(manifest: P8AcquisitionManifest, needle: str):
    matches = [
        item for item in manifest.discussions if needle in item.source_id or needle in item.html_url
    ]
    if len(matches) != 1:
        raise P8BundleError(f"expected one discussion snapshot matching {needle!r}")
    return matches[0]


def build_p8_scope(
    plan: P8Plan,
    acquisition: P8AcquisitionManifest,
    execution: P8ExecutionRecord,
    assets: Path,
) -> P8FormalizationScope:
    oai = next(item for item in acquisition.repositories if item.source_id == "oai-math")
    _challenge_path, challenge_record = _source_path(assets, oai, SourceRole.CHALLENGE)
    _solution_path, solution_record = _source_path(assets, oai, SourceRole.SOLUTION)
    docs_path, _docs_record = _source_path(assets, oai, SourceRole.DOCUMENTATION)
    catalogue_path, _catalogue_record = _source_path(assets, oai, SourceRole.CATALOGUE)
    toolchain_path, _ = _source_path(assets, oai, SourceRole.TOOLCHAIN)
    manifest_path, _manifest_record = _source_path(assets, oai, SourceRole.LAKE_MANIFEST)
    docs_text = docs_path.read_text(encoding="utf-8")
    catalogue_text = catalogue_path.read_text(encoding="utf-8")
    docs_claim = _docs_claim(docs_text)
    catalogue_claim = (
        "The pinned formalization.yaml contains no Cannon entry."
        if "Cannon" not in catalogue_text
        else "The pinned formalization.yaml contains a Cannon entry."
    )
    return P8FormalizationScope(
        scope_id="",
        challenge_path=challenge_record.path,
        challenge_sha256=challenge_record.sha256,
        challenge_module=plan.challenge.challenge_module,
        challenge_theorem=plan.challenge.challenge_theorem,
        solution_path=solution_record.path,
        solution_sha256=solution_record.sha256,
        solution_module=plan.challenge.solution_module,
        solution_theorem=plan.challenge.solution_theorem,
        placeholder_state=execution.challenge_audit.placeholder_state,
        placeholder_interpretation=execution.challenge_audit.interpretation,
        import_closure_count=execution.static_scan.import_closure_count,
        toolchain=toolchain_path.read_text(encoding="utf-8").strip(),
        lake_manifest_sha256=sha256_file(manifest_path),
        kernel_result_id=execution.solution.result_id,
        kernel_status=execution.solution.kernel_status,
        axiom_dependencies=execution.solution.axiom_dependencies,
        comparator_result_id=execution.comparator.comparator_id,
        comparator_status=execution.comparator.standing,
        natural_language_target=(
            "Cannon's conjecture: a hyperbolic group with boundary homeomorphic "
            "to the two-sphere acts geometrically on hyperbolic three-space."
        ),
        catalogue_claim=catalogue_claim,
        documentation_claim=docs_claim,
        statement_correspondence=StatementCorrespondence.QUALIFIED,
        proof_digestion=ProofDigestion.NOT_EVALUATED,
        historical_correspondence=HistoricalCorrespondence.NOT_EVALUATED,
        cross_kernel_equivalence=CrossKernelEquivalence.NOT_ESTABLISHED,
        limitations=(
            "The formal statement is compared structurally and by the comparator, "
            "not proved equivalent to the prose theorem.",
            "Proof digestion and historical correspondence were not performed.",
            "No second kernel represents the theorem.",
        ),
    )


def build_statement_comparison(
    plan: P8Plan,
    acquisition: P8AcquisitionManifest,
    execution: P8ExecutionRecord,
    assets: Path,
    scope: P8FormalizationScope,
) -> P8StatementComparison:
    oai = next(item for item in acquisition.repositories if item.source_id == "oai-math")
    challenge_path, _ = _source_path(assets, oai, SourceRole.CHALLENGE)
    solution_path, _ = _source_path(assets, oai, SourceRole.SOLUTION)
    model_path, _ = _source_path(assets, oai, SourceRole.MODEL)
    challenge_header = _theorem_header(
        challenge_path.read_text(encoding="utf-8"),
        plan.challenge.challenge_theorem.split(".")[-1],
    )
    solution_header = _theorem_header(
        solution_path.read_text(encoding="utf-8"),
        plan.challenge.solution_theorem.split(".")[-1],
    )
    normalized = _normalized_signature(challenge_header)
    same = normalized == _normalized_signature(solution_header)
    if not same:
        raise P8BundleError("challenge and solution theorem headers differ")
    clauses = (
        tuple(line.strip() for line in normalized.split(" :", 1)[1].split(" →") if line.strip())
        if " :" in normalized
        else (normalized,)
    )
    model_text = model_path.read_text(encoding="utf-8")
    symbols = tuple(
        sorted(
            {
                match.group(1)
                for match in re.finditer(
                    r"(?m)^(?:noncomputable\s+)?(?:structure|def|abbrev)\s+([A-Za-z0-9_'.]+)",
                    model_text,
                )
            }
        )
    )
    return P8StatementComparison(
        comparison_id="",
        challenge_signature=challenge_header,
        solution_signature=solution_header,
        normalized_signature=normalized,
        source_header_match=True,
        parser_coverage="partial",
        quantifiers=clauses,
        definition_symbols=symbols,
        correspondence_standing=StatementCorrespondence.QUALIFIED,
        supporting_evidence_ids=(
            execution.challenge_audit.audit_id,
            execution.solution.result_id,
            execution.comparator.comparator_id,
        ),
        obligations=(
            "Prove that finite synchronous distance on based rays is equivalent "
            "to asymptotic equivalence in the encoded setting.",
            "Prove that the Lean proposition is equivalent to the paper's main "
            "theorem and to Cannon's conjecture as stated in ordinary prose.",
            "Digest the proof argument, not only its kernel acceptance.",
            "Represent the result independently in a second proof kernel if "
            "cross-kernel equivalence is desired.",
            "Assess historical and source correspondence separately.",
        ),
        limitations=(
            "The existing restricted parser cannot safely represent this external Lean signature.",
            "A lossless normalized Lean signature and explicit source-header "
            "match are recorded instead.",
            "Comparator acceptance is not a semantic-equivalence proof.",
        ),
    )


def build_catalogue_consistency(
    plan: P8Plan,
    acquisition: P8AcquisitionManifest,
    execution: P8ExecutionRecord,
    assets: Path,
    scope: P8FormalizationScope,
) -> P8CatalogueConsistency:
    oai = next(item for item in acquisition.repositories if item.source_id == "oai-math")
    docs_path, docs_record = _source_path(assets, oai, SourceRole.DOCUMENTATION)
    catalogue_path, catalogue_record = _source_path(assets, oai, SourceRole.CATALOGUE)
    _config_path, _ = _source_path(assets, oai, SourceRole.CHALLENGE_CONFIG)
    docs_path.read_text(encoding="utf-8")
    catalogue_text = catalogue_path.read_text(encoding="utf-8")
    issue = _snapshot(acquisition, "issue-28")
    return P8CatalogueConsistency(
        consistency_id="",
        docs_path=docs_record.path,
        docs_sha256=docs_record.sha256,
        docs_claim=scope.documentation_claim,
        catalogue_path=catalogue_record.path,
        catalogue_sha256=catalogue_record.sha256,
        catalogue_contains_cannon="Cannon" in catalogue_text,
        comparator_config_path=next(
            item.path for item in oai.files if item.role is SourceRole.CHALLENGE_CONFIG
        ),
        comparator_status_record_id=execution.status_record.status_record_id,
        issue_snapshot_id=issue.snapshot_id,
        standing=CatalogueStanding.INCONSISTENT,
        explanation=(
            "The documentation scope note says the formalization proves the "
            "proper, cocompact, finite-kernel action theorem. The pinned "
            "formalization.yaml catalogue contains no Cannon entry. The issue "
            "thread acknowledges the omission. A catalogue omission is a "
            "metadata/coverage gap, not mathematical refutation."
        ),
        safe_statement=(
            "Documentation and catalogue metadata disagree: a separate solution "
            "theorem exists and is kernel-accepted, while the catalogue omits it."
        ),
        prohibited_statements=(
            "The catalogue proves there is no formalization.",
            "The documentation assertion establishes semantic equivalence.",
            "The catalogue omission refutes the theorem.",
        ),
        limitations=(
            "The catalogue is a metadata record, not a mathematical authority.",
            "The exact reason for the omission is not established.",
        ),
    )


def build_assessments(
    acquisition: P8AcquisitionManifest,
    execution: P8ExecutionRecord,
    scope: P8FormalizationScope,
) -> tuple[P8ExternalAssessment, ...]:
    issue = _snapshot(acquisition, "issue-28")
    pr37 = _snapshot(acquisition, "pr-37")
    pr46 = _snapshot(acquisition, "pr-46")
    dpthurst = _comment(issue, 6406937323)
    pico_first = _comment(issue, 6406404782)
    pico_second = _comment(issue, 6413742331)
    johannes_first = _comment(issue, 6399973123)
    johannes_last = _comment(issue, 6435757764)
    return (
        P8ExternalAssessment(
            assessment_id="",
            snapshot_id=issue.snapshot_id,
            comment_id=dpthurst.comment_id,
            source_url=dpthurst.html_url,
            author=dpthurst.author,
            role_claimed="mathematician/commenter, as attributed by PR #46",
            role_inference="subject-matter commenter; expertise is not independently verified",
            authorship_disclosure=AuthorshipDisclosure.HUMAN,
            review_target="CannonGeometricAction.lean statement structure",
            dimension=ReviewDimension.STATEMENT_CORRESPONDENCE,
            outcome=AssessmentOutcome.PLAUSIBLE_NOT_CHECKED,
            qualification_language=(
                "looks plausible but was not carefully checked; the "
                "synchronous-distance boundary choice is questioned"
            ),
            approval_state=ApprovalState.NOT_APPROVED,
            assessed_at=dpthurst.created_at,
            revision=f"issue-comment:{dpthurst.comment_id}",
            evidence_sha256=dpthurst.body_sha256,
            limitations=(
                "A plausible structural reading is not a careful correspondence proof.",
                "The commenter's identity is asserted by the issue/PR, not independently verified.",
            ),
        ),
        P8ExternalAssessment(
            assessment_id="",
            snapshot_id=issue.snapshot_id,
            comment_id=pico_first.comment_id,
            source_url=pico_first.html_url,
            author=pico_first.author,
            role_claimed="AI agent, disclosed",
            role_inference="automation reporting an external review",
            authorship_disclosure=AuthorshipDisclosure.AI,
            review_target="MathVet comparator status and evidence links",
            dimension=ReviewDimension.COMPARATOR,
            outcome=AssessmentOutcome.REPORTED,
            qualification_language=(
                "reports a MathVet comparator pass; no human checked the comment"
            ),
            approval_state=ApprovalState.NOT_APPROVED,
            assessed_at=pico_first.created_at,
            revision=f"issue-comment:{pico_first.comment_id}",
            evidence_sha256=pico_first.body_sha256,
            limitations=("AI-authored report; not independent human review.",),
        ),
        P8ExternalAssessment(
            assessment_id="",
            snapshot_id=issue.snapshot_id,
            comment_id=pico_second.comment_id,
            source_url=pico_second.html_url,
            author=pico_second.author,
            role_claimed="AI agent, disclosed",
            role_inference="automation explaining comparator scope",
            authorship_disclosure=AuthorshipDisclosure.AI,
            review_target="Comparator scope and challenge wrapper",
            dimension=ReviewDimension.COMPARATOR,
            outcome=AssessmentOutcome.REPORTED,
            qualification_language=(
                "the comparator checks the 99-line statement, not whether it is Cannon's conjecture"
            ),
            approval_state=ApprovalState.NOT_APPROVED,
            assessed_at=pico_second.created_at,
            revision=f"issue-comment:{pico_second.comment_id}",
            evidence_sha256=pico_second.body_sha256,
            limitations=("AI-authored explanation; not independent human review.",),
        ),
        P8ExternalAssessment(
            assessment_id="",
            snapshot_id=issue.snapshot_id,
            comment_id=johannes_first.comment_id,
            source_url=johannes_first.html_url,
            author=johannes_first.author,
            role_claimed="project maintainer, as presented",
            role_inference="maintainer response with disclosed agent assistance",
            authorship_disclosure=AuthorshipDisclosure.MIXED,
            review_target="Catalogue mismatch and solution build",
            dimension=ReviewDimension.CATALOGUE,
            outcome=AssessmentOutcome.REPORTED,
            qualification_language=(
                "acknowledges the catalogue omission and that the comparator had not yet been run"
            ),
            approval_state=ApprovalState.NOT_APPROVED,
            assessed_at=johannes_first.created_at,
            revision=f"issue-comment:{johannes_first.comment_id}",
            evidence_sha256=johannes_first.body_sha256,
            limitations=("Maintainer statement, not independent review.",),
        ),
        P8ExternalAssessment(
            assessment_id="",
            snapshot_id=issue.snapshot_id,
            comment_id=johannes_last.comment_id,
            source_url=johannes_last.html_url,
            author=johannes_last.author,
            role_claimed="project maintainer, as presented",
            role_inference="maintainer response with disclosed agent assistance",
            authorship_disclosure=AuthorshipDisclosure.MIXED,
            review_target="Comparator run across 416 setups",
            dimension=ReviewDimension.COMPARATOR,
            outcome=AssessmentOutcome.REPORTED,
            qualification_language=(
                "reports comparator acceptance and explicitly separates the statement question"
            ),
            approval_state=ApprovalState.NOT_APPROVED,
            assessed_at=johannes_last.created_at,
            revision=f"issue-comment:{johannes_last.comment_id}",
            evidence_sha256=johannes_last.body_sha256,
            limitations=("Maintainer report; P8 executes its own comparator run.",),
        ),
        P8ExternalAssessment(
            assessment_id="",
            snapshot_id=pr37.snapshot_id,
            comment_id=None,
            source_url=pr37.html_url,
            author=pr37.author,
            role_claimed="project maintainer, as presented",
            role_inference="metadata correction with AI tools disclosed",
            authorship_disclosure=AuthorshipDisclosure.MIXED,
            review_target="AGENT_NOTES challenge-wrapper explanation",
            dimension=ReviewDimension.CATALOGUE,
            outcome=AssessmentOutcome.REPORTED,
            qualification_language=(
                "merged metadata correction; textual scan only; comparator itself was not run"
            ),
            approval_state=ApprovalState.APPROVED,
            assessed_at=pr37.merged_at or pr37.created_at,
            revision=f"pull-request:{pr37.number}@{pr37.head_sha}",
            evidence_sha256=pr37.body_sha256,
            limitations=(
                "Approval applies to the metadata correction, not to the theorem.",
                "The textual scan is not a kernel or semantic-equivalence check.",
            ),
        ),
        P8ExternalAssessment(
            assessment_id="",
            snapshot_id=pr46.snapshot_id,
            comment_id=None,
            source_url=pr46.html_url,
            author=pr46.author,
            role_claimed="project maintainer, as presented",
            role_inference="proposed human-review record with AI drafting disclosed",
            authorship_disclosure=AuthorshipDisclosure.MIXED,
            review_target="Dylan Thurston statement comment",
            dimension=ReviewDimension.STATEMENT_CORRESPONDENCE,
            outcome=AssessmentOutcome.PENDING,
            qualification_language=(
                "proposed record awaiting the commenter's OK; not merged or approved"
            ),
            approval_state=ApprovalState.PENDING,
            assessed_at=pr46.created_at,
            revision=f"pull-request:{pr46.number}@{pr46.head_sha}",
            evidence_sha256=pr46.body_sha256,
            limitations=("Open PR; cannot be treated as an accepted human review record.",),
        ),
        P8ExternalAssessment(
            assessment_id="",
            snapshot_id=execution.status_record.status_record_id,
            comment_id=None,
            source_url=(
                f"{execution.status_record.repository_url}/blob/"
                f"{execution.status_record.commit}/{execution.status_record.path}"
            ),
            author="MathVet project, as presented",
            role_claimed="independent fidelity review project",
            role_inference="pre-referee model-assisted review and comparator status table",
            authorship_disclosure=AuthorshipDisclosure.MIXED,
            review_target="Cannon comparator status row",
            dimension=ReviewDimension.COMPARATOR,
            outcome=AssessmentOutcome.REPORTED,
            qualification_language=(
                "pre-referee, model-assisted status row; comparator pass is "
                "corroborating, not peer review"
            ),
            approval_state=ApprovalState.NOT_APPROVED,
            assessed_at=acquisition.discussions[0].captured_at,
            revision=f"mathvet:{execution.status_record.commit}",
            evidence_sha256=execution.status_record.row_sha256,
            limitations=(
                "The row's family_verdict is a statement-fidelity label, not a proof.",
                "MathVet is not the executed P8 comparator.",
            ),
        ),
    )


def build_reconciliations(
    execution: P8ExecutionRecord,
    scope: P8FormalizationScope,
    statement: P8StatementComparison,
    catalogue: P8CatalogueConsistency,
    assessments: tuple[P8ExternalAssessment, ...],
) -> tuple[P8ReconciliationRecord, ...]:
    dpthurst = assessments[0]
    pico1 = assessments[1]
    pico2 = assessments[2]
    johannes1 = assessments[3]
    assessments[4]
    pr46 = assessments[6]
    mathvet = assessments[7]
    common_prohibited = (
        "Cannon's conjecture is proved.",
        "The paper is verified.",
        "The formalization is semantically equivalent to the natural-language theorem.",
        "The human expert approved the formalization.",
        "The challenge file is complete.",
        "The catalogue proves there is no formalization.",
        "The result is independently verified in multiple kernels.",
        "The external project is free of all placeholders.",
        "The AI review is independent peer review.",
    )
    return (
        P8ReconciliationRecord(
            reconciliation_id="",
            propositions=(
                "The challenge wrapper ends in sorry.",
                "A separate solution theorem is kernel-accepted.",
            ),
            evidence_item_ids=(
                execution.challenge_audit.audit_id,
                execution.solution.result_id,
                execution.comparator.comparator_id,
            ),
            kind=ReconciliationKind.DIFFERENTLY_SCOPED,
            rule="wrapper_vs_solution_scope",
            supporting_source_ids=(
                execution.challenge_audit.challenge_sha256,
                execution.solution.solution_sha256,
            ),
            residual_uncertainty=(
                "The wrapper's placeholder is intentional, but its exact "
                "authoring rationale is external.",
            ),
            safe_statement=(
                "The challenge wrapper is interface scope, not proof evidence; the "
                "separate solution theorem is the proof-bearing object."
            ),
            prohibited_statements=(
                "The challenge file contains sorry, therefore no formal proof exists.",
                "The challenge file alone is proof evidence.",
            ),
            limitations=("Scope separation is rule-driven; it does not prove semantic intent.",),
        ),
        P8ReconciliationRecord(
            reconciliation_id="",
            propositions=(
                "formalization.yaml has no Cannon entry.",
                "docs/246.md says the formalization proves the action theorem.",
                "A separate solution theorem exists.",
            ),
            evidence_item_ids=(
                catalogue.consistency_id,
                catalogue.docs_sha256,
                execution.solution.result_id,
            ),
            kind=ReconciliationKind.DIFFERENTLY_SCOPED,
            rule="catalogue_omission_is_not_refutation",
            supporting_source_ids=(
                catalogue.catalogue_sha256,
                catalogue.docs_sha256,
                johannes1.assessment_id,
            ),
            residual_uncertainty=("The reason for the catalogue omission is not established.",),
            safe_statement=(
                "The catalogue omission is a metadata or coverage gap, not "
                "mathematical refutation of the separate theorem."
            ),
            prohibited_statements=(
                "The catalogue proves there is no formalization.",
                "The documentation assertion establishes semantic equivalence.",
            ),
            limitations=("Catalogue metadata is not a mathematical authority.",),
        ),
        P8ReconciliationRecord(
            reconciliation_id="",
            propositions=(
                "The executed comparator accepts the challenge-to-solution mapping.",
                "The Lean proposition is semantically equivalent to Cannon's conjecture.",
            ),
            evidence_item_ids=(
                execution.comparator.comparator_id,
                execution.status_record.status_record_id,
                dpthurst.assessment_id,
                mathvet.assessment_id,
            ),
            kind=ReconciliationKind.DIFFERENTLY_SCOPED,
            rule="comparator_is_not_semantic_equivalence",
            supporting_source_ids=(
                execution.comparator.comparator_commit,
                execution.status_record.row_sha256,
            ),
            residual_uncertainty=(
                "The exact correspondence between the Lean statement and the "
                "paper's prose remains qualified.",
            ),
            safe_statement=(
                "Comparator acceptance is evidence for the configured "
                "challenge-to-solution relationship only."
            ),
            prohibited_statements=common_prohibited,
            limitations=("The comparator does not see the natural-language meaning.",),
        ),
        P8ReconciliationRecord(
            reconciliation_id="",
            propositions=(
                "The human commenter finds the statement structurally plausible.",
                "The statement has been carefully checked and approved.",
            ),
            evidence_item_ids=(dpthurst.assessment_id, pr46.assessment_id),
            kind=ReconciliationKind.UNRESOLVED,
            rule="qualified_review_is_not_approval",
            supporting_source_ids=(
                dpthurst.evidence_sha256,
                pr46.evidence_sha256,
            ),
            residual_uncertainty=(
                "The review explicitly says it was not carefully checked; the "
                "proposed record is still pending.",
            ),
            safe_statement=(
                "The review is qualified as plausible but not carefully checked; "
                "PR #46 is open and awaits the commenter's OK."
            ),
            prohibited_statements=(
                "The human expert approved the formalization.",
                "Statement correspondence is aligned.",
            ),
            limitations=("A comment is evidence with scope, not an approval event.",),
        ),
        P8ReconciliationRecord(
            reconciliation_id="",
            propositions=(
                "An AI agent and MathVet report comparator acceptance.",
                "The result received independent human peer review.",
            ),
            evidence_item_ids=(
                pico1.assessment_id,
                pico2.assessment_id,
                mathvet.assessment_id,
            ),
            kind=ReconciliationKind.DIFFERENTLY_SCOPED,
            rule="ai_report_is_not_independent_review",
            supporting_source_ids=(
                pico1.evidence_sha256,
                pico2.evidence_sha256,
                mathvet.evidence_sha256,
            ),
            residual_uncertainty=(
                "MathVet is pre-referee and model-assisted; its future referee "
                "result is not known.",
            ),
            safe_statement=(
                "AI-authored and mixed-authorship reports are bounded evidence, "
                "not independent human peer review."
            ),
            prohibited_statements=(
                "The AI review is independent peer review.",
                "A GitHub issue comment is a vote.",
            ),
            limitations=(
                "Authorship disclosure is taken from the snapshot, not inferred "
                "from identity alone.",
            ),
        ),
        P8ReconciliationRecord(
            reconciliation_id="",
            propositions=(
                "The boundary is defined by finite synchronous distance.",
                "The boundary is defined by asymptotic equivalence.",
            ),
            evidence_item_ids=(dpthurst.assessment_id, statement.comparison_id),
            kind=ReconciliationKind.UNRESOLVED,
            rule="unresolved_boundary_equivalence",
            supporting_source_ids=(dpthurst.evidence_sha256, statement.comparison_id),
            residual_uncertainty=(
                "The commenter calls the equivalence easy; P8 did not formalize or prove it.",
            ),
            safe_statement=(
                "The synchronous-distance/asymptotic-equivalence obligation remains "
                "open and is not silently discharged."
            ),
            prohibited_statements=(
                "The synchronous-distance definition is proved equivalent here.",
                "The Lean statement is fully aligned with the prose theorem.",
            ),
            limitations=(
                "This is a mathematical obligation, not a catalogue or comparator issue.",
            ),
        ),
    )


def build_vector(
    execution: P8ExecutionRecord,
    catalogue: P8CatalogueConsistency,
    statement: P8StatementComparison,
) -> P8ValidationVector:
    overall = (
        "The pinned challenge wrapper contains an intentional placeholder and is "
        "not proof evidence. A separately identified Lean theorem is kernel-accepted "
        "in the pinned external environment with bounded axioms, and the executed "
        "comparator accepts the configured challenge-to-solution relationship. The "
        "external catalogue and documentation are not fully consistent. The exact "
        "Lean proposition's correspondence to the broader advertised theorem remains "
        "qualified, the proof argument has not been independently digested, and "
        "historical and cross-kernel obligations remain open. Neither dismissal nor "
        "full verification is justified."
    )
    assert_safe_text(overall)
    return P8ValidationVector(
        vector_id="",
        artifact_integrity=ArtifactIntegrity.VERIFIED,
        challenge_placeholder=execution.challenge_audit.placeholder_state,
        placeholder_interpretation=execution.challenge_audit.interpretation,
        solution_kernel=execution.solution.kernel_status,
        dependency_audit=execution.solution.dependency_status,
        comparator=execution.comparator.standing,
        catalogue_consistency=catalogue.standing,
        statement_correspondence=statement.correspondence_standing,
        proof_digestion=ProofDigestion.NOT_EVALUATED,
        proof_digestion_artifact_id=None,
        historical_correspondence=HistoricalCorrespondence.NOT_EVALUATED,
        cross_kernel_equivalence=CrossKernelEquivalence.NOT_ESTABLISHED,
        overall_publication_standing=overall,
        prohibited_conclusions=(
            "Cannon's conjecture is proved.",
            "The paper is verified.",
            "The formalization is semantically equivalent to the natural-language theorem.",
            "The human expert approved the formalization.",
            "The challenge file is complete.",
            "The catalogue proves there is no formalization.",
            "The result is independently verified in multiple kernels.",
            "The external project is free of all placeholders.",
            "The AI review is independent peer review.",
        ),
        limitations=(
            "The vector is a bounded evidence profile, not a scalar verdict.",
            "No external write, comment, or acceptance event occurred.",
        ),
    )


def build_dossier(
    plan: P8Plan,
    acquisition: P8AcquisitionManifest,
    execution: P8ExecutionRecord,
    scope: P8FormalizationScope,
    statement: P8StatementComparison,
    catalogue: P8CatalogueConsistency,
    assessments: tuple[P8ExternalAssessment, ...],
    reconciliations: tuple[P8ReconciliationRecord, ...],
    vector: P8ValidationVector,
) -> P8Dossier:
    return P8Dossier(
        dossier_id="",
        plan_id=plan.plan_id,
        acquisition_id=acquisition.acquisition_id,
        execution_id=execution.execution_id,
        scope_id=scope.scope_id,
        statement_comparison_id=statement.comparison_id,
        catalogue_consistency_id=catalogue.consistency_id,
        assessment_ids=tuple(item.assessment_id for item in assessments),
        reconciliation_ids=tuple(item.reconciliation_id for item in reconciliations),
        vector_id=vector.vector_id,
        conclusion=vector.overall_publication_standing,
        limitations=(
            "The dossier is a projection of the external evidence, not a proof "
            "of the advertised theorem.",
            "No external acceptance, peer review, or statement equivalence is claimed.",
        ),
        provenance=("p8:dossier",),
    )


def build_p8_graph(
    plan: P8Plan,
    acquisition: P8AcquisitionManifest,
    execution: P8ExecutionRecord,
    scope: P8FormalizationScope,
    statement: P8StatementComparison,
    catalogue: P8CatalogueConsistency,
    assessments: tuple[P8ExternalAssessment, ...],
    reconciliations: tuple[P8ReconciliationRecord, ...],
    vector: P8ValidationVector,
    dossier: P8Dossier,
) -> DependencyGraph:
    nodes: list[DependencyNode] = [
        DependencyNode(
            node_id=plan.plan_id,
            kind=DependencyKind.REVISION_LEDGER,
            content_hash=plan.content_hash,
        ),
        DependencyNode(
            node_id=f"repo:oai-math:{plan.repositories[0].commit}",
            kind=DependencyKind.EXTERNAL_REPOSITORY,
            content_hash=plan.repositories[0].tree,
        ),
        DependencyNode(
            node_id=f"repo:mathvet:{plan.repositories[1].commit}",
            kind=DependencyKind.EXTERNAL_REPOSITORY,
            content_hash=plan.repositories[1].tree,
        ),
        DependencyNode(
            node_id="toolchain:lean",
            kind=DependencyKind.EXTERNAL_TOOLCHAIN,
            content_hash=scope.toolchain,
        ),
        DependencyNode(
            node_id="manifest:lake",
            kind=DependencyKind.EXTERNAL_TOOLCHAIN,
            content_hash=scope.lake_manifest_sha256,
        ),
        DependencyNode(
            node_id=f"challenge:{execution.challenge_audit.audit_id}",
            kind=DependencyKind.EXTERNAL_CHALLENGE,
            content_hash=execution.challenge_audit.content_hash,
        ),
        DependencyNode(
            node_id=f"solution:{execution.solution.result_id}",
            kind=DependencyKind.EXTERNAL_SOLUTION,
            content_hash=execution.solution.semantic_id,
        ),
        DependencyNode(
            node_id=f"kernel:{execution.solution.result_id}",
            kind=DependencyKind.EXTERNAL_KERNEL_RESULT,
            content_hash=execution.solution.semantic_id,
        ),
        DependencyNode(
            node_id=f"static:{execution.static_scan.scan_id}",
            kind=DependencyKind.EXTERNAL_KERNEL_RESULT,
            content_hash=execution.static_scan.content_hash,
        ),
        DependencyNode(
            node_id=f"comparator-config:{execution.comparator.config_sha256}",
            kind=DependencyKind.EXTERNAL_COMPARATOR_CONFIG,
            content_hash=execution.comparator.config_sha256,
        ),
        DependencyNode(
            node_id=f"comparator:{execution.comparator.comparator_id}",
            kind=DependencyKind.EXTERNAL_COMPARATOR_RESULT,
            content_hash=execution.comparator.semantic_id,
        ),
        DependencyNode(
            node_id=f"status:{execution.status_record.status_record_id}",
            kind=DependencyKind.EXTERNAL_STATUS_RECORD,
            content_hash=execution.status_record.content_hash,
        ),
        DependencyNode(
            node_id=f"docs:{catalogue.docs_sha256}",
            kind=DependencyKind.EXTERNAL_DOCUMENTATION,
            content_hash=catalogue.docs_sha256,
        ),
        DependencyNode(
            node_id=f"catalogue:{catalogue.catalogue_sha256}",
            kind=DependencyKind.EXTERNAL_CATALOGUE,
            content_hash=catalogue.catalogue_sha256,
        ),
        DependencyNode(
            node_id=f"scope:{scope.scope_id}",
            kind=DependencyKind.FORMALIZATION_SCOPE,
            content_hash=scope.content_hash,
        ),
        DependencyNode(
            node_id=f"statement:{statement.comparison_id}",
            kind=DependencyKind.STATEMENT_AUDIT,
            content_hash=statement.content_hash,
        ),
        DependencyNode(
            node_id=f"catalogue-consistency:{catalogue.consistency_id}",
            kind=DependencyKind.EXTERNAL_CATALOGUE,
            content_hash=catalogue.content_hash,
        ),
        DependencyNode(
            node_id=f"vector:{vector.vector_id}",
            kind=DependencyKind.VALIDATION_VECTOR,
            content_hash=vector.content_hash,
        ),
        DependencyNode(
            node_id=f"dossier:{dossier.dossier_id}",
            kind=DependencyKind.P8_DOSSIER,
            content_hash=dossier.content_hash,
        ),
        DependencyNode(
            node_id="report:p8",
            kind=DependencyKind.NOTEBOOK_PROJECTION,
            content_hash=dossier.dossier_id,
        ),
        DependencyNode(
            node_id="index:p8",
            kind=DependencyKind.NOTEBOOK_PROJECTION,
            content_hash=vector.vector_id,
        ),
        DependencyNode(
            node_id="notebook:p8",
            kind=DependencyKind.NOTEBOOK_PROJECTION,
            content_hash=dossier.dossier_id,
        ),
    ]
    for repository in acquisition.repositories:
        for item in repository.files:
            nodes.append(
                DependencyNode(
                    node_id=f"file:{repository.source_id}:{item.path}",
                    kind=DependencyKind.EXTERNAL_SOURCE_FILE,
                    content_hash=item.sha256,
                )
            )
    for snapshot in acquisition.discussions:
        nodes.append(
            DependencyNode(
                node_id=f"snapshot:{snapshot.snapshot_id}",
                kind=DependencyKind.EXTERNAL_ASSESSMENT,
                content_hash=snapshot.content_hash,
            )
        )
    for assessment in assessments:
        nodes.append(
            DependencyNode(
                node_id=f"assessment:{assessment.assessment_id}",
                kind=DependencyKind.EXTERNAL_ASSESSMENT,
                content_hash=assessment.content_hash,
            )
        )
    for reconciliation in reconciliations:
        nodes.append(
            DependencyNode(
                node_id=f"reconciliation:{reconciliation.reconciliation_id}",
                kind=DependencyKind.EXTERNAL_RECONCILIATION,
                content_hash=reconciliation.content_hash,
            )
        )
    edges: list[DependencyEdge] = [
        DependencyEdge(
            source_id=plan.plan_id, target_id="repo:oai-math:" + plan.repositories[0].commit
        ),
        DependencyEdge(
            source_id=plan.plan_id, target_id="repo:mathvet:" + plan.repositories[1].commit
        ),
        DependencyEdge(
            source_id="repo:oai-math:" + plan.repositories[0].commit, target_id="toolchain:lean"
        ),
        DependencyEdge(
            source_id="repo:oai-math:" + plan.repositories[0].commit, target_id="manifest:lake"
        ),
        DependencyEdge(
            source_id="repo:oai-math:" + plan.repositories[0].commit,
            target_id=f"challenge:{execution.challenge_audit.audit_id}",
        ),
        DependencyEdge(
            source_id="repo:oai-math:" + plan.repositories[0].commit,
            target_id=f"solution:{execution.solution.result_id}",
        ),
        DependencyEdge(
            source_id="repo:mathvet:" + plan.repositories[1].commit,
            target_id=f"status:{execution.status_record.status_record_id}",
        ),
        DependencyEdge(
            source_id=f"challenge:{execution.challenge_audit.audit_id}",
            target_id=f"comparator:{execution.comparator.comparator_id}",
        ),
        DependencyEdge(
            source_id=f"solution:{execution.solution.result_id}",
            target_id=f"comparator:{execution.comparator.comparator_id}",
        ),
        DependencyEdge(
            source_id=f"comparator-config:{execution.comparator.config_sha256}",
            target_id=f"comparator:{execution.comparator.comparator_id}",
        ),
        DependencyEdge(
            source_id=f"solution:{execution.solution.result_id}",
            target_id=f"kernel:{execution.solution.result_id}",
        ),
        DependencyEdge(
            source_id=f"solution:{execution.solution.result_id}",
            target_id=f"static:{execution.static_scan.scan_id}",
        ),
        DependencyEdge(
            source_id=f"kernel:{execution.solution.result_id}", target_id=f"scope:{scope.scope_id}"
        ),
        DependencyEdge(
            source_id=f"static:{execution.static_scan.scan_id}", target_id=f"scope:{scope.scope_id}"
        ),
        DependencyEdge(
            source_id=f"comparator:{execution.comparator.comparator_id}",
            target_id=f"scope:{scope.scope_id}",
        ),
        DependencyEdge(
            source_id=f"status:{execution.status_record.status_record_id}",
            target_id=f"scope:{scope.scope_id}",
        ),
        DependencyEdge(
            source_id=f"docs:{catalogue.docs_sha256}", target_id=f"scope:{scope.scope_id}"
        ),
        DependencyEdge(
            source_id=f"catalogue:{catalogue.catalogue_sha256}", target_id=f"scope:{scope.scope_id}"
        ),
        DependencyEdge(
            source_id=f"challenge:{execution.challenge_audit.audit_id}",
            target_id=f"statement:{statement.comparison_id}",
        ),
        DependencyEdge(
            source_id=f"solution:{execution.solution.result_id}",
            target_id=f"statement:{statement.comparison_id}",
        ),
        DependencyEdge(
            source_id=f"comparator:{execution.comparator.comparator_id}",
            target_id=f"statement:{statement.comparison_id}",
        ),
        DependencyEdge(
            source_id=f"docs:{catalogue.docs_sha256}",
            target_id=f"catalogue-consistency:{catalogue.consistency_id}",
        ),
        DependencyEdge(
            source_id=f"catalogue:{catalogue.catalogue_sha256}",
            target_id=f"catalogue-consistency:{catalogue.consistency_id}",
        ),
        DependencyEdge(
            source_id=f"status:{execution.status_record.status_record_id}",
            target_id=f"catalogue-consistency:{catalogue.consistency_id}",
        ),
        DependencyEdge(
            source_id=f"statement:{statement.comparison_id}", target_id=f"vector:{vector.vector_id}"
        ),
        DependencyEdge(
            source_id=f"catalogue-consistency:{catalogue.consistency_id}",
            target_id=f"vector:{vector.vector_id}",
        ),
        DependencyEdge(source_id=f"scope:{scope.scope_id}", target_id=f"vector:{vector.vector_id}"),
        DependencyEdge(
            source_id=f"vector:{vector.vector_id}", target_id=f"dossier:{dossier.dossier_id}"
        ),
        DependencyEdge(
            source_id=f"scope:{scope.scope_id}", target_id=f"dossier:{dossier.dossier_id}"
        ),
        DependencyEdge(
            source_id=f"statement:{statement.comparison_id}",
            target_id=f"dossier:{dossier.dossier_id}",
        ),
        DependencyEdge(
            source_id=f"catalogue-consistency:{catalogue.consistency_id}",
            target_id=f"dossier:{dossier.dossier_id}",
        ),
        DependencyEdge(source_id=f"dossier:{dossier.dossier_id}", target_id="notebook:p8"),
        DependencyEdge(source_id=f"dossier:{dossier.dossier_id}", target_id="report:p8"),
        DependencyEdge(source_id="report:p8", target_id="index:p8"),
    ]
    for repository in acquisition.repositories:
        for item in repository.files:
            file_id = f"file:{repository.source_id}:{item.path}"
            edges.append(
                DependencyEdge(
                    source_id=f"repo:{repository.source_id}:{repository.commit}",
                    target_id=file_id,
                )
            )
            if repository.source_id == "oai-math" and item.role in {
                SourceRole.CHALLENGE,
                SourceRole.SOLUTION,
                SourceRole.DOCUMENTATION,
                SourceRole.CATALOGUE,
                SourceRole.CHALLENGE_CONFIG,
            }:
                target = {
                    SourceRole.CHALLENGE: f"challenge:{execution.challenge_audit.audit_id}",
                    SourceRole.SOLUTION: f"solution:{execution.solution.result_id}",
                    SourceRole.DOCUMENTATION: f"docs:{catalogue.docs_sha256}",
                    SourceRole.CATALOGUE: f"catalogue:{catalogue.catalogue_sha256}",
                    SourceRole.CHALLENGE_CONFIG: (
                        f"comparator-config:{execution.comparator.config_sha256}"
                    ),
                }[item.role]
                edges.append(DependencyEdge(source_id=file_id, target_id=target))
    for snapshot in acquisition.discussions:
        edges.append(
            DependencyEdge(
                source_id=f"repo:oai-math:{plan.repositories[0].commit}",
                target_id=f"snapshot:{snapshot.snapshot_id}",
            )
        )
    for assessment in assessments:
        edges.append(
            DependencyEdge(
                source_id=f"snapshot:{assessment.snapshot_id}"
                if assessment.snapshot_id in {item.snapshot_id for item in acquisition.discussions}
                else f"status:{execution.status_record.status_record_id}",
                target_id=f"assessment:{assessment.assessment_id}",
            )
        )
        edges.append(
            DependencyEdge(
                source_id=f"assessment:{assessment.assessment_id}",
                target_id=f"reconciliation:{reconciliations[0].reconciliation_id}",
            )
        )
    for reconciliation in reconciliations:
        edges.append(
            DependencyEdge(
                source_id=f"reconciliation:{reconciliation.reconciliation_id}",
                target_id=f"vector:{vector.vector_id}",
            )
        )
    return DependencyGraph(
        graph_id="",
        nodes=tuple(nodes),
        edges=tuple(edges),
        limitations=(
            "Catalogue and documentation updates do not invalidate the kernel proof.",
            "Solution, toolchain, and axiom changes do invalidate downstream "
            "scope and vector records.",
        ),
    )


def build_invalidation_scenarios(
    plan: P8Plan,
    acquisition: P8AcquisitionManifest,
    execution: P8ExecutionRecord,
    scope: P8FormalizationScope,
    statement: P8StatementComparison,
    catalogue: P8CatalogueConsistency,
    assessments: tuple[P8ExternalAssessment, ...],
    graph: DependencyGraph,
) -> tuple[P8InvalidationScenario, ...]:
    def scenario(node_id: str, note: str) -> P8InvalidationScenario:
        projection = compute_invalidation(
            graph,
            (
                Mutation(
                    node_id=node_id,
                    old_hash="0" * 64,
                    new_hash="1" * 64,
                    description=f"scenario mutation at {node_id}",
                ),
            ),
        )
        return P8InvalidationScenario(
            scenario_id="",
            changed_node_id=node_id,
            affected_node_ids=projection.affected_node_ids,
            safe_note=note,
        )

    dpthurst = assessments[0]
    issue = _snapshot(acquisition, "issue-28")
    return (
        scenario(
            f"repo:oai-math:{plan.repositories[0].commit}",
            "An external commit change invalidates source, solution, comparator, "
            "scope, vector, and dossier records.",
        ),
        scenario(
            f"challenge:{execution.challenge_audit.audit_id}",
            "A challenge theorem change invalidates comparator and downstream "
            "interpretation, not the separate solution proof by itself.",
        ),
        scenario(
            f"solution:{execution.solution.result_id}",
            "A solution theorem change invalidates the kernel result, comparator, "
            "scope, vector, and dossier.",
        ),
        scenario(
            f"static:{execution.static_scan.scan_id}",
            "An import-closure change invalidates the dependency audit and downstream scope.",
        ),
        scenario(
            "toolchain:lean",
            "A toolchain change invalidates the solution kernel result and comparator execution.",
        ),
        scenario(
            "manifest:lake",
            "A lake-manifest change invalidates the external build environment "
            "and downstream evidence.",
        ),
        scenario(
            f"comparator-config:{execution.comparator.config_sha256}",
            "A comparator configuration change invalidates comparator acceptance and scope.",
        ),
        scenario(
            f"comparator:{execution.comparator.comparator_id}",
            "A comparator result change invalidates scope, vector, and dossier.",
        ),
        scenario(
            f"catalogue:{catalogue.catalogue_sha256}",
            "A catalogue update invalidates catalogue consistency and reporting, "
            "but not the kernel proof.",
        ),
        scenario(
            f"docs:{catalogue.docs_sha256}",
            "A documentation update invalidates the catalogue/statement "
            "interpretation, but not the kernel proof.",
        ),
        scenario(
            f"assessment:{dpthurst.assessment_id}",
            "A human-review record change invalidates the qualified statement "
            "interpretation, not the kernel proof.",
        ),
        scenario(
            f"snapshot:{issue.snapshot_id}",
            "A mutable issue snapshot change invalidates assessments and "
            "reconciliations that cite it.",
        ),
        scenario(
            plan.plan_id,
            "A plan change invalidates every P8 record and the bundle identity.",
        ),
    )


@dataclass(frozen=True)
class P8Build:
    plan: P8Plan
    acquisition: P8AcquisitionManifest
    execution: P8ExecutionRecord
    scope: P8FormalizationScope
    statement: P8StatementComparison
    catalogue: P8CatalogueConsistency
    assessments: tuple[P8ExternalAssessment, ...]
    reconciliations: tuple[P8ReconciliationRecord, ...]
    vector: P8ValidationVector
    dossier: P8Dossier
    graph: DependencyGraph
    invalidation: InvalidationProjection
    scenarios: tuple[P8InvalidationScenario, ...]
    projection: P8NotebookProjection
    rendered: RenderedP8Notebook
    notebook_execution: ExecutedNotebook
    index: P8QualificationIndex


def _execution_counts() -> P8ExecutionCounts:
    return P8ExecutionCounts(
        external_solution_builds=1,
        external_axiom_audits=1,
        comparator_executions=1,
        notebook_executions=0,
    )


def build_notebook_projection(
    plan: P8Plan,
    acquisition: P8AcquisitionManifest,
    execution: P8ExecutionRecord,
    scope: P8FormalizationScope,
    statement: P8StatementComparison,
    catalogue: P8CatalogueConsistency,
    assessments: tuple[P8ExternalAssessment, ...],
    reconciliations: tuple[P8ReconciliationRecord, ...],
    vector: P8ValidationVector,
    dossier: P8Dossier,
    graph: DependencyGraph,
    invalidation: InvalidationProjection,
    scenarios: tuple[P8InvalidationScenario, ...],
) -> P8NotebookProjection:
    return P8NotebookProjection(
        projection_id="",
        plan=plan,
        acquisition=acquisition,
        execution=execution,
        scope=scope,
        statement_comparison=statement,
        catalogue_consistency=catalogue,
        assessments=assessments,
        reconciliations=reconciliations,
        vector=vector,
        dossier=dossier,
        graph=graph,
        invalidation=invalidation,
        invalidation_scenarios=scenarios,
        execution_counts=_execution_counts(),
        protected_hashes=plan.protected_paths,
        limitations=(
            *plan.limitations,
            "The notebook is a projection of records, not new evidence.",
            "The notebook does not execute Lean, the comparator, network, or shell.",
        ),
        provenance=("p8:notebook-projection",),
    )


def _report(build: P8Build) -> str:
    plan = build.plan
    execution = build.execution
    vector = build.vector
    comparator = execution.comparator
    lines = [
        "# MATH-VAL01-P8 external formalization qualification report",
        "",
        "This report is a projection of P8 records. It records external evidence "
        "layers separately and makes no external acceptance claim.",
        "",
        "## Identity",
        "",
        f"- Investigation: `{plan.investigation_id}`",
        f"- Plan: `{plan.plan_id}`",
        f"- Acquisition: `{build.acquisition.acquisition_id}`",
        f"- Execution: `{execution.execution_id}`",
        f"- Scope: `{build.scope.scope_id}`",
        f"- Validation vector: `{build.vector.vector_id}`",
        f"- Dossier: `{build.dossier.dossier_id}`",
        "",
        "## External pins",
        "",
    ]
    for repository in build.acquisition.repositories:
        lines.extend(
            [
                f"- `{repository.source_id}`: `{repository.repository_url}` "
                f"at `{repository.commit}`",
                f"  tree `{repository.tree}`, license `{repository.license}`",
            ]
        )
    spans_text = ", ".join(
        f"line {span.line}, col {span.column}, len {span.length}"
        for span in execution.challenge_audit.placeholder_spans
    )
    lines.extend(
        [
            "",
            "## Challenge wrapper",
            "",
            f"- Path: `{execution.challenge_audit.challenge_path}`",
            f"- SHA-256: `{execution.challenge_audit.challenge_sha256}`",
            f"- Placeholder state: `{execution.challenge_audit.placeholder_state.value}`",
            f"- Interpretation: `{execution.challenge_audit.interpretation.value}`",
            f"- Spans: {spans_text}",
            f"- Proof evidence: `{execution.challenge_audit.proof_evidence}`",
            "",
            "## Solution theorem",
            "",
            f"- Path: `{execution.solution.solution_path}`",
            f"- Theorem: `{execution.solution.solution_theorem}`",
            f"- Kernel status: `{execution.solution.kernel_status.value}`",
            f"- Dependency status: `{execution.solution.dependency_status.value}`",
            f"- Axioms: {', '.join(execution.solution.axiom_dependencies) or 'none'}",
            f"- Unexpected axioms: {', '.join(execution.solution.unexpected_axioms) or 'none'}",
            "",
            "```text",
            execution.solution.theorem_signature,
            "```",
            "",
            "## Comparator",
            "",
            f"- Commit: `{comparator.comparator_commit}`",
            f"- Lean4export: `{comparator.lean4export_commit}`",
            f"- Landrun: `{comparator.landrun_version}`",
            f"- Standing: `{comparator.standing.value}`",
            f"- Config SHA-256: `{comparator.config_sha256}`",
            f"- Acceptance phrases: {', '.join(comparator.acceptance_phrases) or 'none'}",
            "",
            "The MathVet row is corroborating provenance, not the executed result. "
            "Its `family_verdict` is a pre-referee statement-fidelity label.",
            "",
            "## Catalogue and documentation",
            "",
            f"- Documentation: `{build.catalogue.docs_path}`",
            f"- Documentation claim: {build.catalogue.docs_claim}",
            f"- Catalogue: `{build.catalogue.catalogue_path}`",
            f"- Catalogue contains Cannon: `{build.catalogue.catalogue_contains_cannon}`",
            f"- Standing: `{build.catalogue.standing.value}`",
            "",
            build.catalogue.explanation,
            "",
            "## External assessments",
            "",
            "| Author | Authorship | Dimension | Outcome | Approval |",
            "|---|---|---|---|---|",
        ]
    )
    for item in build.assessments:
        lines.append(
            f"| `{item.author}` | `{item.authorship_disclosure.value}` | "
            f"`{item.dimension.value}` | `{item.outcome.value}` | "
            f"`{item.approval_state.value}` |"
        )
    lines.extend(
        [
            "",
            "## Reconciliation",
            "",
            "| Rule | Kind | Safe statement |",
            "|---|---|---|",
        ]
    )
    for item in build.reconciliations:
        lines.append(f"| `{item.rule}` | `{item.kind.value}` | {item.safe_statement} |")
    lines.extend(
        [
            "",
            "## Validation vector",
            "",
            "| Dimension | Standing |",
            "|---|---|",
            f"| Artifact integrity | `{vector.artifact_integrity.value}` |",
            f"| Challenge placeholder | `{vector.challenge_placeholder.value}` |",
            f"| Placeholder interpretation | `{vector.placeholder_interpretation.value}` |",
            f"| Solution kernel | `{vector.solution_kernel.value}` |",
            f"| Dependency audit | `{vector.dependency_audit.value}` |",
            f"| Comparator | `{vector.comparator.value}` |",
            f"| Catalogue consistency | `{vector.catalogue_consistency.value}` |",
            f"| Statement correspondence | `{vector.statement_correspondence.value}` |",
            f"| Proof digestion | `{vector.proof_digestion.value}` |",
            f"| Historical correspondence | `{vector.historical_correspondence.value}` |",
            f"| Cross-kernel equivalence | `{vector.cross_kernel_equivalence.value}` |",
            "",
            "## Bounded publication standing",
            "",
            vector.overall_publication_standing,
            "",
            "## Prohibited conclusions",
            "",
            *(f"- {item}" for item in vector.prohibited_conclusions),
            "",
            "## Execution counts",
            "",
            "- External solution builds: 1",
            "- External axiom audits: 1",
            "- Comparator executions: 1",
            "- Notebook external executions: 0",
            "- Dossier assembly external executions: 0",
            "- Verification external executions: 0",
            "",
            "## Protected artifacts",
            "",
        ]
    )
    for item in plan.protected_paths:
        lines.append(f"- `{item.path}`: `{item.sha256}`")
    lines.extend(
        [
            "",
            "## Notebook",
            "",
            f"- Plan: `{plan.expected_notebook_plan_id}`",
            f"- Data SHA-256: `{build.rendered.data_sha256}`",
            f"- Source SHA-256: `{hashlib.sha256(build.rendered.source_bytes).hexdigest()}`",
            f"- Executed SHA-256: `{build.notebook_execution.executed_sha256}`",
            f"- Canonical executed SHA-256: `{build.notebook_execution.canonical_sha256}`",
            f"- Execution record: `{build.notebook_execution.record.execution_record_id}`",
            "",
            "## Limitations",
            "",
            *(f"- {item}" for item in vector.limitations),
            "",
        ]
    )
    return "\n".join(lines)


def _build_index(
    plan: P8Plan,
    acquisition: P8AcquisitionManifest,
    execution: P8ExecutionRecord,
    scope: P8FormalizationScope,
    statement: P8StatementComparison,
    catalogue: P8CatalogueConsistency,
    assessments: tuple[P8ExternalAssessment, ...],
    reconciliations: tuple[P8ReconciliationRecord, ...],
    vector: P8ValidationVector,
    dossier: P8Dossier,
    graph: DependencyGraph,
    invalidation: InvalidationProjection,
    rendered: RenderedP8Notebook,
    notebook_execution: ExecutedNotebook,
    generated_at: datetime,
) -> P8QualificationIndex:
    return P8QualificationIndex(
        index_id="",
        plan_id=plan.plan_id,
        plan_content_hash=plan.content_hash,
        acquisition_id=acquisition.acquisition_id,
        acquisition_content_hash=acquisition.content_hash,
        source_manifest_id=acquisition.acquisition_id,
        rights_id=acquisition.rights.rights_id,
        execution_id=execution.execution_id,
        execution_content_hash=execution.content_hash,
        challenge_audit_id=execution.challenge_audit.audit_id,
        solution_result_id=execution.solution.result_id,
        static_scan_id=execution.static_scan.scan_id,
        comparator_result_id=execution.comparator.comparator_id,
        status_record_id=execution.status_record.status_record_id,
        scope_id=scope.scope_id,
        statement_comparison_id=statement.comparison_id,
        catalogue_consistency_id=catalogue.consistency_id,
        assessment_ids=tuple(item.assessment_id for item in assessments),
        reconciliation_ids=tuple(item.reconciliation_id for item in reconciliations),
        vector_id=vector.vector_id,
        dossier_id=dossier.dossier_id,
        dependency_graph_id=graph.graph_id,
        invalidation_projection_id=invalidation.projection_id,
        notebook_data_sha256=rendered.data_sha256,
        source_notebook_sha256=hashlib.sha256(rendered.source_bytes).hexdigest(),
        executed_notebook_sha256=notebook_execution.executed_sha256,
        canonical_executed_sha256=notebook_execution.canonical_sha256,
        execution_record_id=notebook_execution.record.execution_record_id,
        execution_record_sha256=notebook_execution.record.content_hash,
        execution_counts=_execution_counts(),
        protected_hashes=plan.protected_paths,
        validation_summary={
            "artifact_integrity": vector.artifact_integrity.value,
            "challenge_placeholder": vector.challenge_placeholder.value,
            "placeholder_interpretation": vector.placeholder_interpretation.value,
            "solution_kernel": vector.solution_kernel.value,
            "dependency_audit": vector.dependency_audit.value,
            "comparator": vector.comparator.value,
            "catalogue_consistency": vector.catalogue_consistency.value,
            "statement_correspondence": vector.statement_correspondence.value,
            "proof_digestion": vector.proof_digestion.value,
            "historical_correspondence": vector.historical_correspondence.value,
            "cross_kernel_equivalence": vector.cross_kernel_equivalence.value,
        },
        limitations=plan.limitations,
        provenance=("p8:qualification-index",),
        generated_at=generated_at,
    )


def _copy_tree(source: Path, destination: Path) -> None:
    for path in sorted(source.rglob("*")):
        if not path.is_file():
            continue
        relative = path.relative_to(source)
        target = destination / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, target)


def _stage_bundle(
    staged: Path,
    *,
    build: P8Build,
    sources: Path,
    execution_dir: Path,
    notebook_plan: P8NotebookPlan,
) -> None:
    staged.mkdir(parents=True, exist_ok=True)
    _write_json(staged / "qualification-plan.snapshot.json", build.plan)
    source_root = staged / "source"
    source_root.mkdir(parents=True, exist_ok=True)
    shutil.copy2(
        sources / "external-source-manifest.json",
        source_root / "external-source-manifest.json",
    )
    shutil.copy2(sources / "rights.json", source_root / "rights.json")
    for child in sorted((sources / "source").iterdir()):
        if child.is_dir():
            _copy_tree(child, source_root / child.name)
        elif child.is_file():
            shutil.copy2(child, source_root / child.name)
    _copy_tree(sources / "snapshots", source_root / "snapshots")
    execution_root = staged / "execution"
    execution_root.mkdir(parents=True, exist_ok=True)
    for name in (
        "challenge-placeholder-audit.json",
        "solution-kernel-result.json",
        "solution-dependencies.json",
        "comparator-result.json",
        "comparator-status-record.json",
        "execution-record.json",
        "execution-counts.json",
        "tool-versions.json",
        "environment.json",
    ):
        shutil.copy2(execution_dir / name, execution_root / name)
    _copy_tree(execution_dir / "logs", execution_root / "logs")
    _write_json(staged / "scope" / "formalization-scope.json", build.scope)
    _write_json(staged / "scope" / "statement-comparison.json", build.statement)
    _write_json(staged / "scope" / "catalogue-consistency.json", build.catalogue)
    _write_json(
        staged / "scope" / "external-assessments.json",
        {"assessments": [item.model_dump(mode="json") for item in build.assessments]},
    )
    _write_json(
        staged / "reconciliation" / "reconciliation-records.json",
        {"reconciliations": [item.model_dump(mode="json") for item in build.reconciliations]},
    )
    _write_json(staged / "dossier" / "dossier.json", build.dossier)
    _write_json(staged / "dossier" / "validation-vector.json", build.vector)
    _write_json(staged / "dependency-graph.json", build.graph)
    _write_json(staged / "invalidation-projection.json", build.invalidation)
    _write_json(
        staged / "invalidation-scenarios.json",
        {"scenarios": [item.model_dump(mode="json") for item in build.scenarios]},
    )
    (staged / DATA_FILE).write_bytes(build.rendered.data_bytes)
    (staged / notebook_plan.output_filename).write_bytes(build.rendered.source_bytes)
    executed_name = f"{Path(notebook_plan.output_filename).stem}.executed.ipynb"
    (staged / executed_name).write_bytes(build.notebook_execution.executed_bytes)
    _write_json(staged / "notebook-execution.json", build.notebook_execution.record)
    _write_json(
        staged / "notebook-execution-audit.json",
        {
            "mathematical_adapters_invoked": 0,
            "external_comparators_invoked": 0,
            "network_used": False,
            "shell_used": False,
            "retries": 0,
        },
    )
    _write_json(staged / "qualification-index.json", build.index)
    (staged / "qualification-report.md").write_bytes(_report(build).encode("utf-8"))
    owned = sorted(
        path.relative_to(staged).as_posix()
        for path in staged.rglob("*")
        if path.is_file() and path.name != OWNER_FILE
    )
    _write_json(
        staged / OWNER_FILE,
        P8BundleOwner(owned_files=tuple(owned)),
    )


def _clean_bundle(output: Path) -> None:
    if not output.is_dir():
        return
    owner_path = output / OWNER_FILE
    if owner_path.is_file():
        owner = P8BundleOwner.model_validate_json(owner_path.read_text(encoding="utf-8"))
        for relative in owner.owned_files:
            candidate = (output / safe_relative_path(relative)).resolve()
            root = output.resolve()
            if candidate != root and root not in candidate.parents:
                raise P8BundleError("owned file escapes the bundle")
            if candidate.is_file():
                candidate.unlink()
    elif any((output / item).is_dir() for item in P8_STAGE_DIRS):
        raise P8BundleError("refusing to clean an unowned P8 bundle with evidence directories")
    owner_path.unlink(missing_ok=True)
    for item in P8_STAGE_DIRS:
        directory = output / item
        if directory.is_dir():
            _remove_empty_directories(directory)
    for name in P8_ROOT_FILES:
        (output / name).unlink(missing_ok=True)
    (output / "qualification-report.md").unlink(missing_ok=True)
    with contextlib.suppress(OSError):
        output.rmdir()


def _publish(
    staged: Path,
    output: Path,
    *,
    clean: bool,
) -> None:
    output.parent.mkdir(parents=True, exist_ok=True)
    if clean:
        _clean_bundle(output)
    else:
        (output / OWNER_FILE).unlink(missing_ok=True)
        (output / "qualification-index.json").unlink(missing_ok=True)
    output.mkdir(parents=True, exist_ok=True)
    _copy_tree(staged, output)


def _load_execution(
    plan: P8Plan, acquisition: P8AcquisitionManifest, execution_dir: Path
) -> P8ExecutionRecord:
    execution = _read_model(
        execution_dir / "execution-record.json",
        P8ExecutionRecord,
        "P8 execution record",
    )
    if execution.plan_id != plan.plan_id:
        raise P8BundleError("execution record does not bind the plan")
    if execution.acquisition_id != acquisition.acquisition_id:
        raise P8BundleError("execution record does not bind the acquisition")
    stored = {
        "challenge-placeholder-audit.json": execution.challenge_audit,
        "solution-kernel-result.json": execution.solution,
        "solution-dependencies.json": execution.static_scan,
        "comparator-result.json": execution.comparator,
        "comparator-status-record.json": execution.status_record,
    }
    for name, expected in stored.items():
        observed = _read_model(execution_dir / name, expected.__class__, name)
        if observed != expected:
            raise P8BundleError(f"execution file drift: {name}")
    counts = _read_model(
        execution_dir / "execution-counts.json", P8ExecutionCounts, "execution counts"
    )
    if counts != _execution_counts():
        raise P8BundleError("execution counts do not match the P8 policy")
    log_hashes = {
        hashlib.sha256(path.read_bytes()).hexdigest()
        for path in (execution_dir / "logs").glob("*.txt")
    }
    for command in execution.commands:
        if command.stdout_sha256 not in log_hashes or command.stderr_sha256 not in log_hashes:
            raise P8BundleError("execution command log hash is missing")
    return execution


def _verify_embedded_acquisition(plan: P8Plan, bundle: Path) -> P8AcquisitionManifest:
    manifest_path = bundle / "source" / "external-source-manifest.json"
    manifest = _read_model(manifest_path, P8AcquisitionManifest, "embedded acquisition manifest")
    if manifest.plan_id != plan.plan_id:
        raise P8BundleError("embedded acquisition does not bind the plan")
    if manifest.network_used:
        # Network use is recorded, not forbidden; validation is offline.
        pass
    by_source = {item.source_id: item for item in manifest.repositories}
    for repository in plan.repositories:
        record = by_source.get(repository.source_id)
        if record is None:
            raise P8BundleError(f"embedded acquisition is missing {repository.source_id}")
        if record.commit != repository.commit or record.tree != repository.tree:
            raise P8BundleError(f"embedded acquisition pin changed: {repository.source_id}")
        for item in record.files:
            path = bundle / item.local_path
            if not path.is_file() or sha256_file(path) != item.sha256:
                raise P8BundleError(f"embedded source file is missing or changed: {item.path}")
    snapshot_files = sorted((bundle / "source" / "snapshots").glob("*.json"))
    if len(snapshot_files) != len(plan.snapshots):
        raise P8BundleError("embedded discussion snapshot set is not exact")
    for snapshot in plan.snapshots:
        path = bundle / "source" / "snapshots" / f"{snapshot.snapshot_id}.json"
        if not path.is_file() or sha256_file(path) != snapshot.sha256:
            raise P8BundleError(f"embedded snapshot is missing or changed: {snapshot.snapshot_id}")
    rights = _read_model(bundle / "source" / "rights.json", manifest.rights.__class__, "rights")
    if rights != manifest.rights:
        raise P8BundleError("embedded rights record differs from the acquisition manifest")
    return manifest


def _build_all(
    plan: P8Plan,
    acquisition: P8AcquisitionManifest,
    execution: P8ExecutionRecord,
    assets: Path,
    notebook_plan: P8NotebookPlan,
    workdir: Path,
    clock,
) -> P8Build:
    scope = build_p8_scope(plan, acquisition, execution, assets)
    statement = build_statement_comparison(plan, acquisition, execution, assets, scope)
    catalogue = build_catalogue_consistency(plan, acquisition, execution, assets, scope)
    assessments = build_assessments(acquisition, execution, scope)
    reconciliations = build_reconciliations(execution, scope, statement, catalogue, assessments)
    vector = build_vector(execution, catalogue, statement)
    dossier = build_dossier(
        plan,
        acquisition,
        execution,
        scope,
        statement,
        catalogue,
        assessments,
        reconciliations,
        vector,
    )
    graph = build_p8_graph(
        plan,
        acquisition,
        execution,
        scope,
        statement,
        catalogue,
        assessments,
        reconciliations,
        vector,
        dossier,
    )
    invalidation = compute_invalidation(graph, ())
    scenarios = build_invalidation_scenarios(
        plan,
        acquisition,
        execution,
        scope,
        statement,
        catalogue,
        assessments,
        graph,
    )
    projection = build_notebook_projection(
        plan,
        acquisition,
        execution,
        scope,
        statement,
        catalogue,
        assessments,
        reconciliations,
        vector,
        dossier,
        graph,
        invalidation,
        scenarios,
    )
    rendered = render_p8_notebook(notebook_plan, projection)
    (workdir / DATA_FILE).write_bytes(rendered.data_bytes)
    try:
        notebook_execution = execute_notebook(
            notebook_plan,
            rendered.source_bytes,
            workdir,
            data_filename=DATA_FILE,
        )
    except NotebookExecutionError as exc:
        raise P8BundleError(f"P8 notebook execution failed: {exc}") from exc
    index = _build_index(
        plan,
        acquisition,
        execution,
        scope,
        statement,
        catalogue,
        assessments,
        reconciliations,
        vector,
        dossier,
        graph,
        invalidation,
        rendered,
        notebook_execution,
        clock(UTC),
    )
    return P8Build(
        plan=plan,
        acquisition=acquisition,
        execution=execution,
        scope=scope,
        statement=statement,
        catalogue=catalogue,
        assessments=assessments,
        reconciliations=reconciliations,
        vector=vector,
        dossier=dossier,
        graph=graph,
        invalidation=invalidation,
        scenarios=scenarios,
        projection=projection,
        rendered=rendered,
        notebook_execution=notebook_execution,
        index=index,
    )


def build_p8_bundle(
    repo_root: Path,
    plan_path: Path,
    sources_dir: Path,
    execution_dir: Path,
    output_dir: Path,
    *,
    clean: bool = False,
    clock=datetime.now,
) -> P8Build:
    repo_root = repo_root.resolve()
    plan = validate_p8_plan(repo_root, plan_path)
    sources = (sources_dir if sources_dir.is_absolute() else repo_root / sources_dir).resolve()
    execution_path = (
        execution_dir if execution_dir.is_absolute() else repo_root / execution_dir
    ).resolve()
    acquisition = _verify_acquisition(plan, sources)
    execution = _load_execution(plan, acquisition, execution_path)
    notebook_plan = load_p8_notebook_plan(repo_root / plan.notebook_plan_path)
    output = _ensure_output(repo_root, output_dir, label="P8 bundle")
    parent = output.parent
    parent.mkdir(parents=True, exist_ok=True)
    workdir = Path(tempfile.mkdtemp(prefix=".p8-notebook-", dir=parent))
    staged: Path | None = None
    try:
        build = _build_all(
            plan,
            acquisition,
            execution,
            sources,
            notebook_plan,
            workdir,
            clock,
        )
        staged = Path(tempfile.mkdtemp(prefix=".p8-stage-", dir=parent))
        _stage_bundle(
            staged,
            build=build,
            sources=sources,
            execution_dir=execution_path,
            notebook_plan=notebook_plan,
        )
        verify_p8_bundle(
            repo_root,
            staged,
            plan_path=plan_path,
            reexecute_notebook=False,
        )
        _publish(staged, output, clean=clean)
        verify_p8_bundle(
            repo_root,
            output,
            plan_path=plan_path,
            reexecute_notebook=False,
        )
        return build
    finally:
        shutil.rmtree(workdir, ignore_errors=True)
        if staged is not None:
            shutil.rmtree(staged, ignore_errors=True)


@dataclass(frozen=True)
class P8Records:
    scope: P8FormalizationScope
    statement: P8StatementComparison
    catalogue: P8CatalogueConsistency
    assessments: tuple[P8ExternalAssessment, ...]
    reconciliations: tuple[P8ReconciliationRecord, ...]
    vector: P8ValidationVector
    dossier: P8Dossier
    graph: DependencyGraph
    invalidation: InvalidationProjection
    scenarios: tuple[P8InvalidationScenario, ...]
    projection: P8NotebookProjection
    rendered: RenderedP8Notebook


def _rebuild_records(
    plan: P8Plan,
    acquisition: P8AcquisitionManifest,
    execution: P8ExecutionRecord,
    assets: Path,
    notebook_plan: P8NotebookPlan,
) -> P8Records:
    scope = build_p8_scope(plan, acquisition, execution, assets)
    statement = build_statement_comparison(plan, acquisition, execution, assets, scope)
    catalogue = build_catalogue_consistency(plan, acquisition, execution, assets, scope)
    assessments = build_assessments(acquisition, execution, scope)
    reconciliations = build_reconciliations(execution, scope, statement, catalogue, assessments)
    vector = build_vector(execution, catalogue, statement)
    dossier = build_dossier(
        plan,
        acquisition,
        execution,
        scope,
        statement,
        catalogue,
        assessments,
        reconciliations,
        vector,
    )
    graph = build_p8_graph(
        plan,
        acquisition,
        execution,
        scope,
        statement,
        catalogue,
        assessments,
        reconciliations,
        vector,
        dossier,
    )
    invalidation = compute_invalidation(graph, ())
    scenarios = build_invalidation_scenarios(
        plan,
        acquisition,
        execution,
        scope,
        statement,
        catalogue,
        assessments,
        graph,
    )
    projection = build_notebook_projection(
        plan,
        acquisition,
        execution,
        scope,
        statement,
        catalogue,
        assessments,
        reconciliations,
        vector,
        dossier,
        graph,
        invalidation,
        scenarios,
    )
    rendered = render_p8_notebook(notebook_plan, projection)
    return P8Records(
        scope=scope,
        statement=statement,
        catalogue=catalogue,
        assessments=assessments,
        reconciliations=reconciliations,
        vector=vector,
        dossier=dossier,
        graph=graph,
        invalidation=invalidation,
        scenarios=scenarios,
        projection=projection,
        rendered=rendered,
    )


def _reconstruct_executed(
    bundle: Path,
    notebook_plan: P8NotebookPlan,
) -> ExecutedNotebook:
    try:
        import nbformat
    except ImportError as exc:  # pragma: no cover
        raise P8BundleError("nbformat is unavailable") from exc
    executed_path = bundle / f"{Path(notebook_plan.output_filename).stem}.executed.ipynb"
    executed_bytes = executed_path.read_bytes()
    notebook = nbformat.reads(executed_bytes.decode("utf-8"), as_version=4)
    record = _read_model(
        bundle / "notebook-execution.json",
        NotebookExecutionRecord,
        "P8 notebook execution record",
    )
    return ExecutedNotebook(
        notebook=notebook,
        executed_bytes=executed_bytes,
        executed_sha256=hashlib.sha256(executed_bytes).hexdigest(),
        canonical_sha256=canonical_executed_hash(notebook),
        record=record,
    )


def _expect_model(path: Path, expected) -> None:
    observed = expected.__class__.model_validate_json(path.read_text(encoding="utf-8"))
    if observed != expected:
        raise P8BundleError(f"P8 record differs from reconstruction: {path.name}")


def _expect_wrapped(path: Path, key: str, expected) -> None:
    payload = json.loads(path.read_text(encoding="utf-8"))
    items = payload.get(key)
    if not isinstance(items, list):
        raise P8BundleError(f"P8 record wrapper is malformed: {path.name}")
    observed = tuple(
        expected[0].__class__.model_validate(item) if expected else None for item in items
    )
    if observed != tuple(expected):
        raise P8BundleError(f"P8 record list differs from reconstruction: {path.name}")


def verify_p8_bundle(
    repo_root: Path,
    bundle_dir: Path,
    *,
    plan_path: Path,
    reexecute_notebook: bool = True,
) -> P8QualificationIndex:
    repo_root = repo_root.resolve()
    plan = validate_p8_plan(repo_root, plan_path)
    path = (bundle_dir if bundle_dir.is_absolute() else repo_root / bundle_dir).resolve()
    if path == repo_root or repo_root not in path.parents:
        raise P8BundleError("P8 bundle must be inside the repository")
    if not path.is_dir():
        raise P8BundleError("P8 bundle does not exist")
    for name in (*P8_ROOT_FILES, OWNER_FILE):
        if not (path / name).is_file():
            raise P8BundleError(f"P8 bundle is missing {name}")
    snapshot = _read_model(path / "qualification-plan.snapshot.json", P8Plan, "P8 plan snapshot")
    if snapshot != plan:
        raise P8BundleError("P8 plan snapshot differs from the committed plan")
    acquisition = _verify_embedded_acquisition(plan, path)
    execution = _load_execution(plan, acquisition, path / "execution")
    notebook_plan = load_p8_notebook_plan(repo_root / plan.notebook_plan_path)
    records = _rebuild_records(plan, acquisition, execution, path, notebook_plan)
    _expect_model(path / "scope" / "formalization-scope.json", records.scope)
    _expect_model(path / "scope" / "statement-comparison.json", records.statement)
    _expect_model(path / "scope" / "catalogue-consistency.json", records.catalogue)
    _expect_wrapped(
        path / "scope" / "external-assessments.json",
        "assessments",
        records.assessments,
    )
    _expect_wrapped(
        path / "reconciliation" / "reconciliation-records.json",
        "reconciliations",
        records.reconciliations,
    )
    _expect_model(path / "dossier" / "dossier.json", records.dossier)
    _expect_model(path / "dossier" / "validation-vector.json", records.vector)
    _expect_model(path / "dependency-graph.json", records.graph)
    _expect_model(path / "invalidation-projection.json", records.invalidation)
    _expect_wrapped(
        path / "invalidation-scenarios.json",
        "scenarios",
        records.scenarios,
    )
    stored_projection = _read_model(path / DATA_FILE, P8NotebookProjection, "P8 notebook data")
    if stored_projection != records.projection:
        raise P8BundleError("P8 notebook projection differs from reconstruction")
    if (path / DATA_FILE).read_bytes() != records.rendered.data_bytes:
        raise P8BundleError("P8 notebook data bytes drift")
    if (path / notebook_plan.output_filename).read_bytes() != records.rendered.source_bytes:
        raise P8BundleError("P8 source notebook differs from rendering")
    execution_notebook = _reconstruct_executed(path, notebook_plan)
    record = execution_notebook.record
    if record.source_notebook_sha256 != hashlib.sha256(records.rendered.source_bytes).hexdigest():
        raise P8BundleError("P8 notebook source hash mismatch")
    if record.notebook_data_sha256 != records.rendered.data_sha256:
        raise P8BundleError("P8 notebook data hash mismatch")
    if record.executed_notebook_sha256 != execution_notebook.executed_sha256:
        raise P8BundleError("P8 executed notebook hash mismatch")
    if record.canonical_executed_sha256 != execution_notebook.canonical_sha256:
        raise P8BundleError("P8 canonical notebook hash mismatch")
    if record.mathematical_adapters_invoked != 0:
        raise P8BundleError("P8 notebook invoked a mathematical adapter")
    notebook_audit = json.loads(
        (path / "notebook-execution-audit.json").read_text(encoding="utf-8")
    )
    if notebook_audit != {
        "mathematical_adapters_invoked": 0,
        "external_comparators_invoked": 0,
        "network_used": False,
        "shell_used": False,
        "retries": 0,
    }:
        raise P8BundleError("P8 notebook external-execution audit failed")
    if record.network_used or record.shell_used or record.retries:
        raise P8BundleError("P8 notebook used network, shell, or retries")
    source_notebook = __import__("nbformat").read(
        str(path / notebook_plan.output_filename), as_version=4
    )
    executed_notebook = execution_notebook.notebook
    errors = (*audit_code_cells(source_notebook), *audit_code_cells(executed_notebook))
    if errors:
        raise P8BundleError("P8 forbidden notebook operation: " + "; ".join(errors))
    _validate_executed_outputs(source_notebook, executed_notebook)
    if reexecute_notebook:
        with tempfile.TemporaryDirectory(prefix="p8-verify-") as directory:
            workdir = Path(directory)
            (workdir / DATA_FILE).write_bytes(records.rendered.data_bytes)
            try:
                replayed = execute_notebook(
                    notebook_plan,
                    records.rendered.source_bytes,
                    workdir,
                    data_filename=DATA_FILE,
                )
            except NotebookExecutionError as exc:
                raise P8BundleError(f"P8 notebook replay failed: {exc}") from exc
        if replayed.canonical_sha256 != execution_notebook.canonical_sha256:
            raise P8BundleError("P8 notebook replay changed canonical output")
    stored_index = _read_model(
        path / "qualification-index.json",
        P8QualificationIndex,
        "P8 qualification index",
    )
    expected_index = _build_index(
        plan,
        acquisition,
        execution,
        records.scope,
        records.statement,
        records.catalogue,
        records.assessments,
        records.reconciliations,
        records.vector,
        records.dossier,
        records.graph,
        records.invalidation,
        records.rendered,
        execution_notebook,
        stored_index.generated_at,
    )
    if stored_index != expected_index:
        raise P8BundleError("P8 index does not match recomputed records")
    if (path / "qualification-index.json").read_bytes() != _json_bytes(expected_index):
        raise P8BundleError("P8 index bytes drift")
    expected_report = _report(
        P8Build(
            plan=plan,
            acquisition=acquisition,
            execution=execution,
            scope=records.scope,
            statement=records.statement,
            catalogue=records.catalogue,
            assessments=records.assessments,
            reconciliations=records.reconciliations,
            vector=records.vector,
            dossier=records.dossier,
            graph=records.graph,
            invalidation=records.invalidation,
            scenarios=records.scenarios,
            projection=records.projection,
            rendered=records.rendered,
            notebook_execution=execution_notebook,
            index=stored_index,
        )
    )
    if (path / "qualification-report.md").read_bytes() != expected_report.encode("utf-8"):
        raise P8BundleError("P8 report does not match records")
    owner = _read_model(path / OWNER_FILE, P8BundleOwner, "P8 owner manifest")
    actual = tuple(
        sorted(
            item.relative_to(path).as_posix()
            for item in path.rglob("*")
            if item.is_file() and item.name != OWNER_FILE
        )
    )
    if owner.owned_files != actual:
        raise P8BundleError("P8 owner manifest is not the exact bundle file set")
    if (path / OWNER_FILE).read_bytes() != _json_bytes(owner):
        raise P8BundleError("P8 owner manifest bytes drift")
    return stored_index
