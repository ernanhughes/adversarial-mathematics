"""Deterministic reader-facing notebook for P8 external qualification."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Literal

from pydantic import field_validator, model_validator

from math_engine.canonical import content_hash, derived_id
from math_engine.external_formalization import (
    P8AcquisitionManifest,
    P8CatalogueConsistency,
    P8Dossier,
    P8ExecutionCounts,
    P8ExecutionRecord,
    P8ExternalAssessment,
    P8FormalizationScope,
    P8InvalidationScenario,
    P8NotebookPlan,
    P8Plan,
    P8ProtectedPath,
    P8ReconciliationRecord,
    P8StatementComparison,
    P8ValidationVector,
    assert_safe_text,
)
from math_engine.external_sources import DependencyGraph, InvalidationProjection
from math_engine.models import FrozenModel
from math_engine.notebook_policy import audit_code_cells
from math_engine.notebook_rendering import _fence, _safe_inline, _table

DATA_FILE = "p8-notebook-data.json"


class P8NotebookError(ValueError):
    """Raised when the P8 notebook cannot be rendered safely."""


class P8NotebookProjection(FrozenModel):
    schema_version: Literal["math-p8-notebook-projection-v1"] = "math-p8-notebook-projection-v1"
    projection_id: str = ""
    classification: Literal["external-formalization-projection-not-new-evidence"] = (
        "external-formalization-projection-not-new-evidence"
    )
    plan: P8Plan
    acquisition: P8AcquisitionManifest
    execution: P8ExecutionRecord
    scope: P8FormalizationScope
    statement_comparison: P8StatementComparison
    catalogue_consistency: P8CatalogueConsistency
    assessments: tuple[P8ExternalAssessment, ...]
    reconciliations: tuple[P8ReconciliationRecord, ...]
    vector: P8ValidationVector
    dossier: P8Dossier
    graph: DependencyGraph
    invalidation: InvalidationProjection
    invalidation_scenarios: tuple[P8InvalidationScenario, ...]
    execution_counts: P8ExecutionCounts
    protected_hashes: tuple[P8ProtectedPath, ...]
    limitations: tuple[str, ...] = ()
    provenance: tuple[str, ...] = ()

    @field_validator("projection_id")
    @classmethod
    def _projection_id(cls, value: str) -> str:
        return value

    @model_validator(mode="after")
    def _closure(self) -> P8NotebookProjection:
        if self.plan.plan_id != self.acquisition.plan_id:
            raise ValueError("P8 projection plan/acquisition mismatch")
        if self.plan.plan_id != self.execution.plan_id:
            raise ValueError("P8 projection plan/execution mismatch")
        if self.acquisition.acquisition_id != self.execution.acquisition_id:
            raise ValueError("P8 projection acquisition/execution mismatch")
        if self.scope.kernel_result_id != self.execution.solution.result_id:
            raise ValueError("P8 projection scope does not bind the solution result")
        if self.scope.comparator_result_id != self.execution.comparator.comparator_id:
            raise ValueError("P8 projection scope does not bind the comparator")
        if self.dossier.scope_id != self.scope.scope_id:
            raise ValueError("P8 projection dossier does not bind the scope")
        if self.dossier.vector_id != self.vector.vector_id:
            raise ValueError("P8 projection dossier does not bind the vector")
        if self.dossier.statement_comparison_id != self.statement_comparison.comparison_id:
            raise ValueError("P8 projection dossier does not bind the statement comparison")
        if self.dossier.catalogue_consistency_id != self.catalogue_consistency.consistency_id:
            raise ValueError("P8 projection dossier does not bind the catalogue record")
        if tuple(item.assessment_id for item in self.assessments) != self.dossier.assessment_ids:
            raise ValueError("P8 projection assessments differ from the dossier")
        if tuple(item.reconciliation_id for item in self.reconciliations) != (
            self.dossier.reconciliation_ids
        ):
            raise ValueError("P8 projection reconciliations differ from the dossier")
        if self.vector.statement_correspondence.value == "aligned":
            raise ValueError("P8 projection cannot claim aligned correspondence")
        if self.execution_counts.notebook_executions != 0:
            raise ValueError("P8 projection records a notebook execution")
        if self.execution_counts.verification_external_executions != 0:
            raise ValueError("P8 projection records verification external executions")
        for text in (self.vector.overall_publication_standing, self.dossier.conclusion):
            assert_safe_text(text)
        expected = self.semantic_id
        if self.projection_id and self.projection_id != expected:
            raise ValueError("projection_id does not match semantic identity")
        object.__setattr__(self, "projection_id", expected)
        return self

    def semantic_payload(self) -> dict[str, object]:
        return {
            "schema_version": self.schema_version,
            "classification": self.classification,
            "plan_id": self.plan.plan_id,
            "acquisition_id": self.acquisition.acquisition_id,
            "execution_id": self.execution.execution_id,
            "scope_id": self.scope.scope_id,
            "statement_comparison_id": self.statement_comparison.comparison_id,
            "catalogue_consistency_id": self.catalogue_consistency.consistency_id,
            "assessment_ids": [item.assessment_id for item in self.assessments],
            "reconciliation_ids": [item.reconciliation_id for item in self.reconciliations],
            "vector_id": self.vector.vector_id,
            "dossier_id": self.dossier.dossier_id,
            "graph_id": self.graph.graph_id,
            "invalidation_id": self.invalidation.projection_id,
            "execution_counts": self.execution_counts.model_dump(mode="json"),
            "protected_hashes": [item.model_dump(mode="json") for item in self.protected_hashes],
            "limitations": list(self.limitations),
        }

    @property
    def semantic_id(self) -> str:
        return derived_id("p8-notebook-projection", self.semantic_payload())

    @property
    def content_hash(self) -> str:
        return content_hash(self)


@dataclass(frozen=True)
class RenderedP8Notebook:
    notebook: object
    source_bytes: bytes
    data_bytes: bytes
    data_sha256: str
    cell_roles: tuple[tuple[str, str], ...]


def projection_bytes(projection: P8NotebookProjection) -> bytes:
    return (
        json.dumps(
            projection.model_dump(mode="json"),
            indent=2,
            sort_keys=True,
            ensure_ascii=False,
        )
        + "\n"
    ).encode("utf-8")


def _title(plan: P8NotebookPlan, projection: P8NotebookProjection) -> str:
    return "\n".join(
        [
            f"# {_safe_inline(plan.title)}",
            "",
            f"> {_safe_inline(plan.subtitle)}",
            "",
            f"- Classification: `{projection.classification}`",
            f"- P8 plan: `{projection.plan.plan_id}`",
            f"- Acquisition: `{projection.acquisition.acquisition_id}`",
            f"- Execution: `{projection.execution.execution_id}`",
            f"- Scope: `{projection.scope.scope_id}`",
            f"- Validation vector: `{projection.vector.vector_id}`",
            f"- Dossier: `{projection.dossier.dossier_id}`",
            "",
            "This notebook is a deterministic projection of P8 records. It is "
            "not a proof of the advertised theorem, a statement-equivalence "
            "proof, or an external approval.",
        ]
    )


def _reading_guide() -> str:
    return "\n".join(
        [
            "## How to read this notebook",
            "",
            "- The pinned challenge wrapper contains `sorry`; it is interface "
            "scope, not proof evidence.",
            "- A separate `OAI.Geometry.Cannon.Main` theorem is kernel-checked in Lean 4.34.1.",
            "- The executed comparator accepts the configured challenge-to-solution relationship.",
            "- Comparator acceptance is not semantic equivalence with the advertised theorem.",
            "- The external catalogue and documentation disagree; an omission is not refutation.",
            "- The qualified human review says the statement looks plausible but "
            "was not carefully checked.",
            "- Proof digestion, historical correspondence, and cross-kernel "
            "equivalence remain open.",
            "- No external write, comment, or project acceptance occurred.",
        ]
    )


def _source_markdown(projection: P8NotebookProjection) -> str:
    rows = []
    for repository in projection.acquisition.repositories:
        rows.append(
            [
                repository.source_id,
                repository.commit,
                repository.tree,
                repository.license,
                len(repository.files),
            ]
        )
    files = []
    for repository in projection.acquisition.repositories:
        for item in repository.files:
            files.append(
                [
                    repository.source_id,
                    item.path,
                    item.role.value,
                    item.git_blob[:12],
                    item.sha256[:16],
                ]
            )
    return "\n".join(
        [
            "## Pinned external sources",
            "",
            _table(["Source", "Commit", "Tree", "License", "Files"], rows),
            "",
            "### Acquired files",
            "",
            _table(["Source", "Path", "Role", "Git blob", "SHA-256"], files),
            "",
            "The external checkout is verified at the pinned commit and Git tree. "
            "Only the declared files are stored in the bundle.",
            "",
        ]
    )


def _challenge_markdown(projection: P8NotebookProjection) -> str:
    audit = projection.execution.challenge_audit
    spans = ", ".join(
        f"line {item.line}, column {item.column}, length {item.length}"
        for item in audit.placeholder_spans
    )
    return "\n".join(
        [
            "## Challenge wrapper and placeholder scope",
            "",
            f"- Challenge module: `{audit.challenge_module}`",
            f"- Challenge theorem: `{audit.challenge_theorem}`",
            f"- Challenge SHA-256: `{audit.challenge_sha256}`",
            f"- Placeholder state: `{audit.placeholder_state.value}`",
            f"- Placeholder interpretation: `{audit.interpretation.value}`",
            f"- Placeholder spans: {_safe_inline(spans)}",
            f"- Proof evidence: `{audit.proof_evidence}`",
            f"- Compilation warning: {_safe_inline(audit.compilation_warning or 'none')}",
            "",
            "Theorem header:",
            "",
            _fence(audit.theorem_header, "lean"),
            "",
            "A wrapper containing `sorry` can compile while introducing `sorryAx`. "
            "It is therefore not proof evidence and is not used as the solution audit.",
            "",
        ]
    )


def _solution_markdown(projection: P8NotebookProjection) -> str:
    solution = projection.execution.solution
    return "\n".join(
        [
            "## Separate solution theorem",
            "",
            f"- Solution module: `{solution.solution_module}`",
            f"- Solution theorem: `{solution.solution_theorem}`",
            f"- Solution SHA-256: `{solution.solution_sha256}`",
            f"- Kernel status: `{solution.kernel_status.value}`",
            f"- Dependency status: `{solution.dependency_status.value}`",
            f"- Axiom dependencies: "
            f"{_safe_inline(', '.join(solution.axiom_dependencies) or 'none')}",
            f"- Unexpected axioms: {_safe_inline(', '.join(solution.unexpected_axioms) or 'none')}",
            f"- Static closure files: {projection.execution.static_scan.scanned_count}",
            "",
            "Kernel-visible signature:",
            "",
            _fence(solution.theorem_signature, "text"),
            "",
            "The kernel checks the exact Lean proposition. It does not check that "
            "the proposition matches the paper or Cannon's conjecture as stated in "
            "ordinary mathematical prose.",
            "",
        ]
    )


def _comparator_markdown(projection: P8NotebookProjection) -> str:
    comparator = projection.execution.comparator
    status = projection.execution.status_record
    phrases = "; ".join(comparator.acceptance_phrases) or "none"
    return "\n".join(
        [
            "## Comparator execution",
            "",
            f"- Comparator commit: `{comparator.comparator_commit}`",
            f"- Lean4export commit: `{comparator.lean4export_commit}`",
            f"- Landrun: `{comparator.landrun_version}`",
            f"- Config SHA-256: `{comparator.config_sha256}`",
            f"- Challenge module: `{comparator.challenge_module}`",
            f"- Solution module: `{comparator.solution_module}`",
            f"- Theorem names: {_safe_inline(', '.join(comparator.theorem_names))}",
            f"- Standing: `{comparator.standing.value}`",
            f"- Acceptance phrases: {_safe_inline(phrases)}",
            "",
            "The MathVet status row is retained only as corroborating provenance:",
            "",
            _table(
                ["Field", "Value"],
                [
                    ["MathVet commit", status.commit],
                    ["CSV path", status.path],
                    ["CSV SHA-256", status.file_sha256],
                    ["Row SHA-256", status.row_sha256],
                    ["Machine check", status.row_fields.get("machine_check", "")],
                    ["Comparator", status.row_fields.get("comparator", "")],
                    ["Cloud comparator", status.row_fields.get("cloud_comparator", "")],
                    ["Family verdict", status.row_fields.get("family_verdict", "")],
                    ["Pre-referee", str(status.pre_referee)],
                ],
            ),
            "",
            "The status row is not a substitute for the executed comparator. The "
            "row's `family_verdict` is a pre-referee statement-fidelity label, not "
            "a proof of semantic equivalence.",
            "",
        ]
    )


def _catalogue_markdown(projection: P8NotebookProjection) -> str:
    catalogue = projection.catalogue_consistency
    return "\n".join(
        [
            "## Catalogue and documentation",
            "",
            f"- Documentation: `{catalogue.docs_path}`",
            f"- Documentation SHA-256: `{catalogue.docs_sha256}`",
            f"- Documentation claim: {_safe_inline(catalogue.docs_claim)}",
            f"- Catalogue: `{catalogue.catalogue_path}`",
            f"- Catalogue SHA-256: `{catalogue.catalogue_sha256}`",
            f"- Catalogue contains Cannon: `{catalogue.catalogue_contains_cannon}`",
            f"- Standing: `{catalogue.standing.value}`",
            "",
            _safe_inline(catalogue.explanation),
            "",
            "Safe statement:",
            "",
            _fence(catalogue.safe_statement, "text"),
            "",
            "Prohibited statements:",
            "",
            *(f"- {_safe_inline(item)}" for item in catalogue.prohibited_statements),
            "",
        ]
    )


def _assessments_markdown(projection: P8NotebookProjection) -> str:
    return "\n".join(
        [
            "## External assessments",
            "",
            _table(
                [
                    "Author",
                    "Authorship",
                    "Dimension",
                    "Outcome",
                    "Approval",
                    "Qualification",
                ],
                [
                    [
                        item.author,
                        item.authorship_disclosure.value,
                        item.dimension.value,
                        item.outcome.value,
                        item.approval_state.value,
                        item.qualification_language,
                    ]
                    for item in projection.assessments
                ],
            ),
            "",
            "A comment is evidence with scope, not a vote or an approval. The "
            "`plausible_not_checked` outcome is deliberately weaker than `qualified`.",
            "",
        ]
    )


def _reconciliations_markdown(projection: P8NotebookProjection) -> str:
    return "\n".join(
        [
            "## Scope-aware reconciliation",
            "",
            *(
                "\n".join(
                    [
                        f"### `{item.rule}`",
                        "",
                        f"- Kind: `{item.kind.value}`",
                        f"- Propositions: {_safe_inline(' | '.join(item.propositions))}",
                        f"- Safe statement: {_safe_inline(item.safe_statement)}",
                        f"- Residual uncertainty: "
                        f"{_safe_inline('; '.join(item.residual_uncertainty) or 'none')}",
                        "",
                        "Prohibited:",
                        "",
                        *(f"- {_safe_inline(text)}" for text in item.prohibited_statements),
                        "",
                    ]
                )
                for item in projection.reconciliations
            ),
        ]
    )


def _vector_markdown(projection: P8NotebookProjection) -> str:
    vector = projection.vector
    return "\n".join(
        [
            "## Validation vector",
            "",
            _table(
                ["Dimension", "Standing"],
                [
                    ["artifact integrity", vector.artifact_integrity.value],
                    ["challenge placeholder", vector.challenge_placeholder.value],
                    ["placeholder interpretation", vector.placeholder_interpretation.value],
                    ["solution kernel", vector.solution_kernel.value],
                    ["dependency audit", vector.dependency_audit.value],
                    ["comparator", vector.comparator.value],
                    ["catalogue consistency", vector.catalogue_consistency.value],
                    ["statement correspondence", vector.statement_correspondence.value],
                    ["proof digestion", vector.proof_digestion.value],
                    ["historical correspondence", vector.historical_correspondence.value],
                    ["cross-kernel equivalence", vector.cross_kernel_equivalence.value],
                ],
            ),
            "",
            "### Bounded publication standing",
            "",
            _safe_inline(vector.overall_publication_standing),
            "",
            "### Prohibited conclusions",
            "",
            *(f"- {_safe_inline(item)}" for item in vector.prohibited_conclusions),
            "",
        ]
    )


def _limitations_markdown(projection: P8NotebookProjection) -> str:
    return "\n".join(
        [
            "## Limitations and unresolved obligations",
            "",
            *(f"- {_safe_inline(item)}" for item in projection.limitations),
            "",
        ]
    )


def _provenance_markdown(projection: P8NotebookProjection) -> str:
    return "\n".join(
        [
            "## Provenance",
            "",
            f"- Plan: `{projection.plan.plan_id}`",
            f"- Acquisition: `{projection.acquisition.acquisition_id}`",
            f"- Execution: `{projection.execution.execution_id}`",
            f"- Scope: `{projection.scope.scope_id}`",
            f"- Statement comparison: `{projection.statement_comparison.comparison_id}`",
            f"- Catalogue consistency: `{projection.catalogue_consistency.consistency_id}`",
            f"- Vector: `{projection.vector.vector_id}`",
            f"- Dossier: `{projection.dossier.dossier_id}`",
            f"- Dependency graph: `{projection.graph.graph_id}`",
            f"- Invalidation: `{projection.invalidation.projection_id}`",
            "",
            "The notebook executes no Lean build, comparator, network, shell, or model.",
        ]
    )


def _integrity_source(plan: P8NotebookPlan, projection: P8NotebookProjection) -> str:
    return (
        "from pathlib import Path\n"
        "from math_engine.p8_notebook import P8NotebookProjection\n\n"
        f"EXPECTED_PROJECTION_ID = {projection.projection_id!r}\n"
        f"EXPECTED_PLAN_ID = {projection.plan.plan_id!r}\n"
        f"EXPECTED_ACQUISITION_ID = {projection.acquisition.acquisition_id!r}\n"
        f"EXPECTED_EXECUTION_ID = {projection.execution.execution_id!r}\n"
        f"EXPECTED_VECTOR_ID = {projection.vector.vector_id!r}\n"
        f"raw = Path({DATA_FILE!r}).read_bytes()\n"
        "projection = P8NotebookProjection.model_validate_json(raw)\n"
        "if projection.projection_id != EXPECTED_PROJECTION_ID:\n"
        "    raise ValueError('P8 projection identity mismatch')\n"
        "if projection.plan.plan_id != EXPECTED_PLAN_ID:\n"
        "    raise ValueError('P8 plan identity mismatch')\n"
        "if projection.acquisition.acquisition_id != EXPECTED_ACQUISITION_ID:\n"
        "    raise ValueError('P8 acquisition identity mismatch')\n"
        "if projection.execution.execution_id != EXPECTED_EXECUTION_ID:\n"
        "    raise ValueError('P8 execution identity mismatch')\n"
        "if projection.vector.vector_id != EXPECTED_VECTOR_ID:\n"
        "    raise ValueError('P8 vector identity mismatch')\n"
        "print('integrity: verified')\n"
        "print(f'plan: {projection.plan.plan_id}')\n"
        "print(f'acquisition: {projection.acquisition.acquisition_id}')\n"
        "print(f'execution: {projection.execution.execution_id}')\n"
    )


def _summary_source() -> str:
    return (
        "print(f'challenge-placeholder: {projection.vector.challenge_placeholder.value}')\n"
        "print(f'placeholder-interpretation: "
        "{projection.vector.placeholder_interpretation.value}')\n"
        "print(f'solution-kernel: {projection.vector.solution_kernel.value}')\n"
        "print(f'dependency-audit: {projection.vector.dependency_audit.value}')\n"
        "print(f'comparator: {projection.vector.comparator.value}')\n"
        "print(f'catalogue-consistency: {projection.vector.catalogue_consistency.value}')\n"
        "print(f'statement-correspondence: {projection.vector.statement_correspondence.value}')\n"
        "print(f'proof-digestion: {projection.vector.proof_digestion.value}')\n"
        "print(f'cross-kernel-equivalence: {projection.vector.cross_kernel_equivalence.value}')\n"
        "print(f'notebook-external-executions: "
        "{projection.execution_counts.notebook_executions}')\n"
    )


def render_p8_notebook(
    plan: P8NotebookPlan,
    projection: P8NotebookProjection,
) -> RenderedP8Notebook:
    try:
        import nbformat
        from nbformat.v4 import new_code_cell, new_markdown_cell, new_notebook
    except ImportError as exc:  # pragma: no cover
        raise P8NotebookError(
            "notebook tooling is unavailable; install the notebook dependency group"
        ) from exc

    data = projection_bytes(projection)
    data_sha256 = hashlib.sha256(data).hexdigest()
    cells = []
    roles: list[tuple[str, str]] = []

    def markdown(source: str, role: str) -> None:
        cell_id = f"p8-{len(cells) + 1:04d}"
        cells.append(new_markdown_cell(source=source, id=cell_id))
        roles.append((cell_id, role))

    def code(source: str, role: str) -> None:
        cell_id = f"p8-{len(cells) + 1:04d}"
        cell = new_code_cell(source=source, id=cell_id)
        cell.execution_count = None
        cell.outputs = []
        cell.metadata["p4_role"] = role
        cells.append(cell)
        roles.append((cell_id, role))

    markdown(_title(plan, projection), "title")
    markdown(_reading_guide(), "reading_guide")
    markdown(
        "## Integrity verification\n\nThe following engine-owned cell verifies "
        "the adjacent P8 data snapshot and identities. It does not execute Lean, "
        "the comparator, a shell, or the network.",
        "integrity_intro",
    )
    code(_integrity_source(plan, projection), "integrity")
    markdown(_source_markdown(projection), "sources")
    markdown(_challenge_markdown(projection), "challenge")
    markdown(_solution_markdown(projection), "solution")
    markdown(_comparator_markdown(projection), "comparator")
    markdown(_catalogue_markdown(projection), "catalogue")
    markdown(_assessments_markdown(projection), "assessments")
    markdown(_reconciliations_markdown(projection), "reconciliations")
    markdown(_vector_markdown(projection), "vector")
    markdown(_limitations_markdown(projection), "limitations")
    markdown(_provenance_markdown(projection), "provenance")
    markdown("## Recorded summary\n\nThe next cell prints recorded values only.", "summary_intro")
    code(_summary_source(), "summary")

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
        raise P8NotebookError("; ".join(errors))
    return RenderedP8Notebook(
        notebook=notebook,
        source_bytes=nbformat.writes(notebook, version=4).encode("utf-8"),
        data_bytes=data,
        data_sha256=data_sha256,
        cell_roles=tuple(roles),
    )
