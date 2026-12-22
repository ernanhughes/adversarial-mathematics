"""Deterministic P7 reader-facing notebook over repair qualification records."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Literal

from pydantic import field_validator, model_validator

from math_engine.canonical import content_hash, derived_id
from math_engine.dossiers import ConclusionStatus, ValidationDossier
from math_engine.external_sources import DependencyGraph, InvalidationProjection
from math_engine.models import FrozenModel, QualificationReport
from math_engine.notebook_policy import audit_code_cells
from math_engine.notebook_rendering import _fence, _safe_inline, _table
from math_engine.repairs import (
    CANDIDATE_A_KEY,
    CANDIDATE_B_KEY,
    CANDIDATE_C_KEY,
    ClaimRepairProposal,
    PremiseSatisfiability,
    RepairComparison,
    RepairDecision,
    RepairEvaluation,
    RepairKernelDependenciesIndex,
    RepairKernelStatementAudit,
    RepairNotebookPlan,
    RepairOverfitControl,
    RepairTargetReference,
)

DATA_FILE = "p7-notebook-data.json"


class RepairNotebookError(ValueError):
    """Raised when the P7 notebook cannot be rendered safely."""


class P7ExecutionCounts(FrozenModel):
    p2_adapter_executions: int
    p2_sympy_executions: int = 0
    p2_z3_executions: int = 0
    p2_lean_executions: int = 0
    p2_rocq_executions: int = 0
    dossier_adapter_executions: int = 0
    notebook_adapter_executions: int = 0
    kernel_audit_executions: int = 0

    @field_validator(
        "p2_adapter_executions",
        "p2_sympy_executions",
        "p2_z3_executions",
        "p2_lean_executions",
        "p2_rocq_executions",
        "dossier_adapter_executions",
        "notebook_adapter_executions",
        "kernel_audit_executions",
    )
    @classmethod
    def _non_negative(cls, value: int) -> int:
        if isinstance(value, bool) or value < 0:
            raise ValueError("P7 execution counts must be non-negative")
        return value

    @model_validator(mode="after")
    def _reconciled(self) -> P7ExecutionCounts:
        if self.p2_adapter_executions != (
            self.p2_sympy_executions
            + self.p2_z3_executions
            + self.p2_lean_executions
            + self.p2_rocq_executions
        ):
            raise ValueError("P7 P2 execution counts do not reconcile")
        if (
            self.dossier_adapter_executions
            or self.notebook_adapter_executions
            or self.kernel_audit_executions
        ):
            raise ValueError("P7 projection phases must not invoke adapters")
        return self


class RepairNotebookProjection(FrozenModel):
    schema_version: Literal["math-p7-notebook-projection-v1"] = "math-p7-notebook-projection-v1"
    projection_id: str = ""
    classification: Literal["repair-projection-not-new-evidence"] = (
        "repair-projection-not-new-evidence"
    )
    plan_id: str
    notebook_plan_id: str
    investigation_id: str
    target: RepairTargetReference
    proposals: tuple[ClaimRepairProposal, ...]
    premises: tuple[PremiseSatisfiability, ...]
    p6_target_dossier: ValidationDossier
    p6_modern_dossier: ValidationDossier
    candidate_b_dossier: ValidationDossier
    candidate_c_dossier: ValidationDossier
    kernel_audits: tuple[RepairKernelStatementAudit, ...]
    kernel_dependencies: RepairKernelDependenciesIndex
    overfit_control: RepairOverfitControl
    evaluations: tuple[RepairEvaluation, ...]
    comparison: RepairComparison
    decision: RepairDecision
    p7_report: QualificationReport
    dependency_graph: DependencyGraph
    invalidation: InvalidationProjection
    execution_counts: P7ExecutionCounts
    limitations: tuple[str, ...] = ()
    provenance: tuple[str, ...] = ()

    @field_validator("plan_id", "notebook_plan_id", "investigation_id")
    @classmethod
    def _non_empty(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("P7 projection identity fields must be non-empty")
        return value

    @model_validator(mode="after")
    def _closure(self) -> RepairNotebookProjection:
        keys = [item.candidate_key for item in self.proposals]
        if keys != [CANDIDATE_A_KEY, CANDIDATE_B_KEY, CANDIDATE_C_KEY]:
            raise ValueError("P7 projection must contain A, B, C proposals in order")
        if len(self.premises) != 3:
            raise ValueError("P7 projection must contain three premise records")
        if self.p6_target_dossier.conclusion.status is not (
            ConclusionStatus.REFUTED_BY_VALID_COUNTEREXAMPLE
        ):
            raise ValueError("P6 target dossier must remain refuted")
        if self.p6_modern_dossier.conclusion.status is not (
            ConclusionStatus.FORMAL_STATEMENT_VERIFIED
        ):
            raise ValueError("P6 modern dossier must remain formally verified")
        for dossier in (self.candidate_b_dossier, self.candidate_c_dossier):
            if dossier.conclusion.status is not ConclusionStatus.FORMAL_STATEMENT_VERIFIED:
                raise ValueError("P7 candidate dossier must be formally verified")
        if self.target.target_claim_fingerprint != (
            self.p6_target_dossier.conclusion.claim_fingerprint
        ):
            raise ValueError("P7 target does not bind the P6 target dossier")
        if len(self.evaluations) != 3:
            raise ValueError("P7 projection must contain three evaluations")
        evaluation_keys = [item.candidate_key for item in self.evaluations]
        if evaluation_keys != [CANDIDATE_A_KEY, CANDIDATE_B_KEY, CANDIDATE_C_KEY]:
            raise ValueError("P7 evaluations must be A, B, C in order")
        if self.decision.status != "not_decided":
            raise ValueError("P7 decision must remain not_decided")
        if self.decision.selected_proposal_id is not None:
            raise ValueError("P7 may not select a proposal")
        expected = self.semantic_id
        if self.projection_id and self.projection_id != expected:
            raise ValueError("projection_id does not match semantic identity")
        object.__setattr__(self, "projection_id", expected)
        return self

    def semantic_payload(self) -> dict[str, object]:
        """Return a stable identity payload; full content_hash covers the whole record."""

        return {
            "schema_version": self.schema_version,
            "classification": self.classification,
            "plan_id": self.plan_id,
            "notebook_plan_id": self.notebook_plan_id,
            "investigation_id": self.investigation_id,
            "target_reference_id": self.target.target_reference_id,
            "proposal_ids": [item.proposal_id for item in self.proposals],
            "premise_ids": [item.premise_id for item in self.premises],
            "p6_target_dossier_id": self.p6_target_dossier.dossier_id,
            "p6_modern_dossier_id": self.p6_modern_dossier.dossier_id,
            "candidate_b_dossier_id": self.candidate_b_dossier.dossier_id,
            "candidate_c_dossier_id": self.candidate_c_dossier.dossier_id,
            "kernel_audit_ids": [item.audit_id for item in self.kernel_audits],
            "kernel_dependencies_index_id": (self.kernel_dependencies.dependencies_index_id),
            "overfit_control_id": self.overfit_control.control_id,
            "evaluation_ids": [item.evaluation_id for item in self.evaluations],
            "comparison_id": self.comparison.comparison_id,
            "decision_id": self.decision.decision_id,
            "dependency_graph_id": self.dependency_graph.graph_id,
            "invalidation_projection_id": self.invalidation.projection_id,
            "execution_counts": self.execution_counts.model_dump(mode="json"),
            "limitations": list(self.limitations),
            "provenance": list(self.provenance),
        }

    @property
    def semantic_id(self) -> str:
        return derived_id("p7-notebook-projection", self.semantic_payload())

    @property
    def content_hash(self) -> str:
        return content_hash(self)


@dataclass(frozen=True)
class RenderedRepairNotebook:
    notebook: object
    source_bytes: bytes
    data_bytes: bytes
    data_sha256: str
    cell_roles: tuple[tuple[str, str], ...]


def projection_bytes(projection: RepairNotebookProjection) -> bytes:
    return (
        json.dumps(
            projection.model_dump(mode="json"),
            indent=2,
            sort_keys=True,
            ensure_ascii=False,
        )
        + "\n"
    ).encode("utf-8")


def _title(plan: RepairNotebookPlan, projection: RepairNotebookProjection) -> str:
    return "\n".join(
        [
            f"# {_safe_inline(plan.title)}",
            "",
            f"> {_safe_inline(plan.subtitle)}",
            "",
            f"- Classification: `{projection.classification}`",
            f"- P7 plan: `{projection.plan_id}`",
            f"- Target reference: `{projection.target.target_reference_id}`",
            f"- Historical claim: `{projection.target.historical_claim_id}`",
            f"- P6 target dossier: `{projection.p6_target_dossier.dossier_id}`",
            f"- P6 modern dossier: `{projection.p6_modern_dossier.dossier_id}`",
            f"- Candidate B dossier: `{projection.candidate_b_dossier.dossier_id}`",
            f"- Candidate C dossier: `{projection.candidate_c_dossier.dossier_id}`",
            f"- Decision: `{projection.decision.status}`",
            "",
            "This notebook is a deterministic projection of P7 records. It is "
            "not a proof, a repair selection, or an acceptance record.",
        ]
    )


def _reading_guide() -> str:
    return "\n".join(
        [
            "## How to read this notebook",
            "",
            "- The original P6 false claim remains refuted and immutable.",
            "- Candidate A narrows the domain by adding orthogonality.",
            "- Candidate B preserves the domain and corrects the conclusion.",
            "- Candidate C is kernel-provable from an inconsistent premise and "
            "is rejected as vacuous.",
            "- The overfitting control removes one witness but remains false elsewhere.",
            "- Mathematical qualification is not project, author, or publisher acceptance.",
            "- No automatic ranking or selection is performed.",
        ]
    )


def _target_markdown(projection: RepairNotebookProjection) -> str:
    target = projection.target
    assignment = _safe_inline(
        ", ".join(
            f"{key}={value}" for key, value in target.counterexample.assignment.items()
        )
    )
    return "\n".join(
        [
            "## Immutable target and P6 counterexample",
            "",
            f"- Target claim: `{target.target_claim_id}@{target.target_claim_version}`",
            f"- Fingerprint: `{target.target_claim_fingerprint}`",
            f"- Dossier: `{target.target_dossier_id}`",
            f"- Refutation results: {_safe_inline(', '.join(target.refutation_result_ids))}",
            f"- Historical claim: `{target.historical_claim_id}`",
            f"- Historical claim fingerprint: `{target.historical_claim_fingerprint}`",
            "",
            _fence(target.target_claim.canonical_formulation, "text"),
            "",
            "### Seed counterexample",
            "",
            f"- Assignment: {assignment}",
            f"- Dot product: `{target.counterexample.dot}`",
            f"- Residual convention: `{target.counterexample.residual_convention}`",
            f"- Residual: `{target.counterexample.residual}`",
            "",
            "The diagnostic identity is:",
            "",
            "```text\nd2(B,C)-d2(A,B)-d2(A,C) = -2*dot\n```",
            "",
            "The omitted cross term vanishes only when the vectors are orthogonal.",
            "",
        ]
    )


def _proposal_markdown(proposal: ClaimRepairProposal, evaluation: RepairEvaluation) -> str:
    delta = proposal.semantic_delta
    return "\n".join(
        [
            f"## {proposal.candidate_key}",
            "",
            f"- Candidate claim: "
            f"`{proposal.candidate_claim_id}@{proposal.candidate_claim_version}`",
            f"- Fingerprint: `{proposal.candidate_claim_fingerprint}`",
            f"- Repair kind: `{proposal.repair_kind}`",
            f"- Statement relationship: `{delta.statement_relationship}`",
            f"- Domain changed: {delta.domain_changed}",
            f"- Conclusion changed: {delta.conclusion_changed}",
            f"- Added hypotheses: {len(delta.assumptions_added)}",
            f"- Repaired eligibility: `{evaluation.repair_eligibility}`",
            f"- Mathematical conclusion: `{evaluation.mathematical_conclusion.value}`",
            f"- Premise standing: `{evaluation.premise_satisfiability}`",
            f"- Non-vacuity standing: `{evaluation.non_vacuity_standing}`",
            f"- Seed disposition: `{evaluation.seed_counterexample_disposition}`",
            "",
            f"Rationale: {_safe_inline(proposal.repair_rationale)}",
            "",
            "Candidate statement:",
            "",
            _fence(proposal.candidate_claim.canonical_formulation, "text"),
            "",
            "### Unresolved obligations",
            "",
            *(f"- {_safe_inline(item)}" for item in proposal.evidence_obligations),
            "",
        ]
    )


def _evidence_markdown(projection: RepairNotebookProjection) -> str:
    results = projection.p7_report.results
    return "\n".join(
        [
            "## P7 evidence",
            "",
            _table(
                ["Result", "System", "Status", "Execution", "Summary"],
                [
                    [
                        item.result_id,
                        item.system,
                        item.status.value,
                        item.execution_status.value,
                        item.summary,
                    ]
                    for item in results
                ],
            ),
            "",
        ]
    )


def _residual_markdown(projection: RepairNotebookProjection) -> str:
    return "\n".join(
        [
            "## Repairs and trade-offs",
            "",
            _table(
                [
                    "Candidate",
                    "Domain",
                    "Conclusion",
                    "Premise",
                    "Seed",
                    "Eligibility",
                    "Governance",
                ],
                [
                    [
                        entry.candidate_key,
                        entry.domain,
                        entry.conclusion,
                        entry.premise_satisfiable,
                        entry.seed_witness,
                        entry.repair_eligibility,
                        entry.governance_acceptance,
                    ]
                    for entry in projection.comparison.entries
                ],
            ),
            "",
            "### Overfitting control",
            "",
            f"- Excluded condition: `{projection.overfit_control.excluded_condition}`",
            f"- Excluded witness dot: `{projection.overfit_control.excluded_witness.dot}`",
            f"- Excluded witness residual: "
            f"`{projection.overfit_control.excluded_witness.residual}`",
            f"- Second witness dot: `{projection.overfit_control.second_witness.dot}`",
            f"- Second witness residual: `{projection.overfit_control.second_witness.residual}`",
            f"- Status: `{projection.overfit_control.status}`",
            "",
            "Removing one known witness is not a general repair.",
            "",
        ]
    )


def _audit_markdown(projection: RepairNotebookProjection) -> str:
    lines = [
        "## Statement and axiom audits",
        "",
        _table(
            ["Candidate", "Audit", "System", "Status", "Axioms", "Return code"],
            [
                [
                    audit.claim_fingerprint[:16],
                    audit.audit_id,
                    system.system,
                    f"{system.status}/{system.axiom_status}",
                    ", ".join(system.axioms) or "none",
                    str(system.returncode),
                ]
                for audit in projection.kernel_audits
                for system in audit.systems
            ],
        ),
        "",
    ]
    for audit in projection.kernel_audits:
        for system in audit.systems:
            lines.extend(
                [
                    f"### {system.system} kernel type",
                    "",
                    _fence(system.kernel_type, "text"),
                    "",
                    f"- Proof source: `{system.proof_source_path}`",
                    f"- Proof source SHA-256: `{system.proof_source_sha256}`",
                    "",
                ]
            )
    return "\n".join(lines)


def _decision_markdown(projection: RepairNotebookProjection) -> str:
    return "\n".join(
        [
            "## Decision and governance",
            "",
            f"- Decision status: `{projection.decision.status}`",
            f"- Selected proposal: `{projection.decision.selected_proposal_id}`",
            f"- Project acceptance: `{projection.decision.project_acceptance}`",
            f"- Author acceptance: `{projection.decision.author_acceptance}`",
            f"- Publisher acceptance: `{projection.decision.publisher_acceptance}`",
            "",
            _safe_inline(projection.decision.rationale),
            "",
            "Mathematical qualification is not acceptance. Both viable repairs may coexist.",
            "",
        ]
    )


def _limitations_markdown(projection: RepairNotebookProjection) -> str:
    return "\n".join(
        [
            "## Limitations and prohibited inferences",
            "",
            *(f"- {_safe_inline(item)}" for item in projection.limitations),
            "",
        ]
    )


def _provenance_markdown(projection: RepairNotebookProjection) -> str:
    return "\n".join(
        [
            "## Provenance",
            "",
            f"- P7 plan: `{projection.plan_id}`",
            f"- Notebook plan: `{projection.notebook_plan_id}`",
            f"- Target reference: `{projection.target.target_reference_id}`",
            f"- Comparison: `{projection.comparison.comparison_id}`",
            f"- Decision: `{projection.decision.decision_id}`",
            f"- Dependency graph: `{projection.dependency_graph.graph_id}`",
            f"- Invalidation: `{projection.invalidation.projection_id}`",
            "",
            "The notebook does not invoke a solver, proof kernel, network, shell, or model.",
        ]
    )


def _integrity_source(plan: RepairNotebookPlan, projection: RepairNotebookProjection) -> str:
    return (
        "from pathlib import Path\n"
        "from math_engine.repair_notebook import RepairNotebookProjection\n\n"
        f"EXPECTED_PROJECTION_ID = {projection.projection_id!r}\n"
        f"EXPECTED_PLAN_ID = {projection.plan_id!r}\n"
        f"EXPECTED_NOTEBOOK_PLAN_ID = {plan.notebook_plan_id!r}\n"
        f"EXPECTED_TARGET_REFERENCE = {projection.target.target_reference_id!r}\n"
        f"EXPECTED_DECISION = {projection.decision.status!r}\n"
        f"raw = Path({DATA_FILE!r}).read_bytes()\n"
        "projection = RepairNotebookProjection.model_validate_json(raw)\n"
        "if projection.projection_id != EXPECTED_PROJECTION_ID:\n"
        "    raise ValueError('P7 projection identity mismatch')\n"
        "if projection.plan_id != EXPECTED_PLAN_ID:\n"
        "    raise ValueError('P7 plan identity mismatch')\n"
        "if projection.notebook_plan_id != EXPECTED_NOTEBOOK_PLAN_ID:\n"
        "    raise ValueError('P7 notebook plan identity mismatch')\n"
        "if projection.target.target_reference_id != EXPECTED_TARGET_REFERENCE:\n"
        "    raise ValueError('P7 target reference mismatch')\n"
        "if projection.decision.status != EXPECTED_DECISION:\n"
        "    raise ValueError('P7 decision mismatch')\n"
        "print('integrity: verified')\n"
        "print(f'plan: {projection.plan_id}')\n"
        "print(f'target: {projection.target.target_reference_id}')\n"
        "print(f'decision: {projection.decision.status}')\n"
    )


def _summary_source() -> str:
    return (
        "for evaluation in projection.evaluations:\n"
        "    print(\n"
        "        f'candidate: {evaluation.candidate_key} | '\n"
        "        f'{evaluation.mathematical_conclusion.value} | '\n"
        "        f'{evaluation.premise_satisfiability} | '\n"
        "        f'{evaluation.non_vacuity_standing} | '\n"
        "        f'{evaluation.repair_eligibility}'\n"
        "    )\n"
        "print(f'decision: {projection.decision.status}')\n"
        "print(f'selected: {projection.decision.selected_proposal_id}')\n"
        "print(f'p2-adapter-executions: {projection.execution_counts.p2_adapter_executions}')\n"
        "print(f'dossier-adapter-executions: "
        "{projection.execution_counts.dossier_adapter_executions}')\n"
        "print(f'notebook-adapter-executions: "
        "{projection.execution_counts.notebook_adapter_executions}')\n"
    )


def render_repair_notebook(
    plan: RepairNotebookPlan,
    projection: RepairNotebookProjection,
) -> RenderedRepairNotebook:
    try:
        import nbformat
        from nbformat.v4 import new_code_cell, new_markdown_cell, new_notebook
    except ImportError as exc:  # pragma: no cover
        raise RepairNotebookError(
            "notebook tooling is unavailable; install the notebook dependency group"
        ) from exc

    data = projection_bytes(projection)
    data_sha256 = hashlib.sha256(data).hexdigest()
    cells = []
    roles: list[tuple[str, str]] = []

    def markdown(source: str, role: str) -> None:
        cell_id = f"p7-{len(cells) + 1:04d}"
        cells.append(new_markdown_cell(source=source, id=cell_id))
        roles.append((cell_id, role))

    def code(source: str, role: str) -> None:
        cell_id = f"p7-{len(cells) + 1:04d}"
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
        "the adjacent P7 data snapshot and identities. It does not execute a "
        "solver, proof, shell, or network operation.",
        "integrity_intro",
    )
    code(_integrity_source(plan, projection), "integrity")
    markdown(_target_markdown(projection), "target")
    by_key = {
        proposal.candidate_key: (proposal, evaluation)
        for proposal, evaluation in zip(projection.proposals, projection.evaluations, strict=True)
    }
    for key in (CANDIDATE_A_KEY, CANDIDATE_B_KEY, CANDIDATE_C_KEY):
        proposal, evaluation = by_key[key]
        markdown(_proposal_markdown(proposal, evaluation), key)
    markdown(_evidence_markdown(projection), "evidence")
    markdown(_residual_markdown(projection), "tradeoffs")
    markdown(_audit_markdown(projection), "audits")
    markdown(_decision_markdown(projection), "decision")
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
        raise RepairNotebookError("; ".join(errors))
    return RenderedRepairNotebook(
        notebook=notebook,
        source_bytes=nbformat.writes(notebook, version=4).encode("utf-8"),
        data_bytes=data,
        data_sha256=data_sha256,
        cell_roles=tuple(roles),
    )
