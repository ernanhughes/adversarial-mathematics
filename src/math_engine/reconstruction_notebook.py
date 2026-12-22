"""Deterministic P6 reader-facing notebook over reconstruction records."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Literal

from pydantic import field_validator, model_validator

from math_engine.canonical import content_hash, derived_id, is_sha256
from math_engine.dossiers import ConclusionStatus, ValidationDossier
from math_engine.external_sources import DependencyGraph, InvalidationProjection
from math_engine.models import FrozenModel
from math_engine.notebook_policy import audit_code_cells
from math_engine.notebook_rendering import _fence, _safe_inline, _table
from math_engine.reconstruction import (
    KernelDependencies,
    KernelStatementAudit,
    ReconstructionContract,
    ReconstructionNotebookPlan,
    ReconstructionSourceReference,
)

DATA_FILE = "p6-notebook-data.json"


class ReconstructionNotebookError(ValueError):
    """Raised when a P6 notebook cannot be rendered safely."""


class P6ExecutionCounts(FrozenModel):
    """Observed math-adapter invocations, separated by phase.

    ``p2_*`` counts come from the single declarative case run. Dossier,
    notebook, and kernel-audit phases must remain zero: they consume recorded
    evidence rather than re-running a mathematical system.
    """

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
            raise ValueError("execution counts must be non-negative")
        return value

    @model_validator(mode="after")
    def _reconciled(self) -> P6ExecutionCounts:
        if self.p2_adapter_executions != (
            self.p2_sympy_executions
            + self.p2_z3_executions
            + self.p2_lean_executions
            + self.p2_rocq_executions
        ):
            raise ValueError("P2 execution counts do not reconcile")
        if (
            self.dossier_adapter_executions
            or self.notebook_adapter_executions
            or self.kernel_audit_executions
        ):
            raise ValueError("P6 projection phases must not invoke adapters")
        return self


class ReconstructionNotebookProjection(FrozenModel):
    schema_version: Literal["math-p6-notebook-projection-v1"] = "math-p6-notebook-projection-v1"
    projection_id: str = ""
    classification: Literal["external-theorem-reconstruction-projection-not-new-evidence"] = (
        "external-theorem-reconstruction-projection-not-new-evidence"
    )
    plan_id: str
    notebook_plan_id: str
    investigation_id: str
    source_reference: ReconstructionSourceReference
    reconstruction_contract: ReconstructionContract
    historical_dossier: ValidationDossier
    modern_dossier: ValidationDossier
    false_dossier: ValidationDossier
    false_claim_fingerprint: str
    kernel_statement_audit: KernelStatementAudit
    kernel_dependencies: KernelDependencies
    dependency_graph: DependencyGraph
    invalidation: InvalidationProjection
    execution_counts: P6ExecutionCounts
    limitations: tuple[str, ...] = ()
    provenance: tuple[str, ...] = ()

    @field_validator("plan_id", "notebook_plan_id", "investigation_id")
    @classmethod
    def _non_empty(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("P6 projection identity fields must be non-empty")
        return value

    @field_validator("false_claim_fingerprint")
    @classmethod
    def _hash(cls, value: str) -> str:
        if not is_sha256(value):
            raise ValueError("false claim fingerprint must be lowercase SHA-256")
        return value

    @model_validator(mode="after")
    def _closure(self) -> ReconstructionNotebookProjection:
        historical = self.historical_dossier.conclusion
        modern = self.modern_dossier.conclusion
        false = self.false_dossier.conclusion
        if historical.claim_fingerprint != (self.source_reference.historical_claim_fingerprint):
            raise ValueError("historical dossier does not bind the P5 claim")
        if historical.status is not ConclusionStatus.NOT_EVALUATED:
            raise ValueError("historical dossier must remain not_evaluated")
        if modern.claim_fingerprint != self.reconstruction_contract.modern_claim_fingerprint:
            raise ValueError("modern dossier does not bind the modern claim")
        if modern.status not in {
            ConclusionStatus.FORMAL_STATEMENT_VERIFIED,
            ConclusionStatus.INCOMPLETE,
        }:
            raise ValueError("modern dossier has an unexpected conclusion status")
        if false.claim_fingerprint != self.false_claim_fingerprint:
            raise ValueError("false dossier does not bind the false claim")
        if false.status is not ConclusionStatus.REFUTED_BY_VALID_COUNTEREXAMPLE:
            raise ValueError("false dossier must be refuted")
        if self.kernel_statement_audit.claim_fingerprint != (
            self.reconstruction_contract.modern_claim_fingerprint
        ):
            raise ValueError("kernel audit does not bind the modern claim")
        if self.kernel_dependencies.claim_fingerprint != (
            self.reconstruction_contract.modern_claim_fingerprint
        ):
            raise ValueError("kernel dependencies do not bind the modern claim")
        if self.kernel_statement_audit.semantic_equivalence != "not_established":
            raise ValueError("kernel audit semantic equivalence must remain unestablished")
        expected = self.semantic_id
        if self.projection_id and self.projection_id != expected:
            raise ValueError("projection_id does not match semantic identity")
        object.__setattr__(self, "projection_id", expected)
        return self

    def semantic_payload(self) -> dict[str, object]:
        return self.model_dump(mode="json", exclude={"projection_id"})

    @property
    def semantic_id(self) -> str:
        return derived_id("p6-notebook-projection", self.semantic_payload())

    @property
    def content_hash(self) -> str:
        return content_hash(self)


@dataclass(frozen=True)
class RenderedReconstructionNotebook:
    notebook: object
    source_bytes: bytes
    data_bytes: bytes
    data_sha256: str
    cell_roles: tuple[tuple[str, str], ...]


def projection_bytes(projection: ReconstructionNotebookProjection) -> bytes:
    return (
        json.dumps(
            projection.model_dump(mode="json"),
            indent=2,
            sort_keys=True,
            ensure_ascii=False,
        )
        + "\n"
    ).encode("utf-8")


def _title(plan: ReconstructionNotebookPlan, projection: ReconstructionNotebookProjection) -> str:
    return "\n".join(
        [
            f"# {_safe_inline(plan.title)}",
            "",
            f"> {_safe_inline(plan.subtitle)}",
            "",
            f"- Classification: `{projection.classification}`",
            f"- P6 plan: `{projection.plan_id}`",
            f"- Notebook plan: `{projection.notebook_plan_id}`",
            f"- Source reference: `{projection.source_reference.source_reference_id}`",
            f"- Reconstruction: `{projection.reconstruction_contract.reconstruction_id}`",
            f"- Historical dossier: `{projection.historical_dossier.dossier_id}`",
            f"- Modern dossier: `{projection.modern_dossier.dossier_id}`",
            f"- False-claim dossier: `{projection.false_dossier.dossier_id}`",
            f"- Historical conclusion: `{projection.historical_dossier.conclusion.status.value}`",
            f"- Modern conclusion: `{projection.modern_dossier.conclusion.status.value}`",
            f"- False-claim conclusion: `{projection.false_dossier.conclusion.status.value}`",
            f"- Kernel statement audit: `{projection.kernel_statement_audit.status}`",
            "",
            "This notebook is a deterministic projection of P6 qualification records. "
            "It is not a proof, a source-equivalence proof, a peer review, or new "
            "mathematical evidence.",
        ]
    )


def _reading_guide() -> str:
    return "\n".join(
        [
            "## How to read this notebook",
            "",
            "The following distinctions are preserved:",
            "",
            "- The P5 historical source claim remains `not_evaluated`.",
            "- The modern coordinate theorem is a separate project-authored claim.",
            "- Lean and Rocq establish the modern encoded theorem, not the historical claim.",
            "- SymPy and Z3 results are bounded by their exact encodings.",
            "- Structural alignment of formal statements is not semantic equivalence.",
            "- The negative control refutes only the deliberately false no-orthogonality claim.",
            "- The notebook does not invoke any mathematical tool or network.",
        ]
    )


def _source_markdown(projection: ReconstructionNotebookProjection) -> str:
    source = projection.source_reference
    return "\n".join(
        [
            "## Immutable P5 source identity",
            "",
            f"- Source manifest: `{source.source_manifest_id}`",
            f"- Source span: `{source.source_span_id}`",
            f"- Historical claim: `{source.historical_claim_id}@{source.historical_claim_version}`",
            f"- Historical fingerprint: `{source.historical_claim_fingerprint}`",
            f"- P5 pilot plan: `{source.p5_pilot_plan_id}`",
            f"- P5 dossier: `{source.p5_dossier_id}`",
            f"- Parent PDF SHA-256: `{source.parent_file_sha256}`",
            f"- Page capture SHA-256: `{source.page_capture_sha256}`",
            f"- Transcription SHA-256: `{source.transcription_sha256}`",
            f"- Normalized SHA-256: `{source.normalized_sha256}`",
            f"- Upstream source fidelity: `{source.upstream_source_fidelity.value}`",
            f"- Statement correspondence: `{source.statement_correspondence.value}`",
            f"- Semantic equivalence: `{source.semantic_equivalence}`",
            "",
            "The historical dossier is the preserved P5 dossier. Its conclusion is "
            f"`{projection.historical_dossier.conclusion.status.value}`. P6 does not "
            "upgrade it.",
            "",
        ]
    )


def _historical_markdown(projection: ReconstructionNotebookProjection) -> str:
    claim = projection.historical_dossier.communication.claim
    dossier = projection.historical_dossier
    lines = [
        "## Historical source claim",
        "",
        _fence(claim.human_statement, "text"),
        "",
        "Canonical historical interpretation:",
        "",
        _fence(claim.canonical_formulation, "text"),
        "",
        f"- Historical conclusion: `{dossier.conclusion.status.value}`",
        f"- Supporting results: "
        f"{_safe_inline(', '.join(dossier.conclusion.supporting_result_ids) or 'none')}",
        f"- Supporting audits: "
        f"{_safe_inline(', '.join(dossier.conclusion.supporting_audit_ids) or 'none')}",
        "",
    ]
    if dossier.conclusion.prohibited_inferences:
        lines.append("Historical prohibited inferences:")
        lines.extend(f"- {_safe_inline(item)}" for item in dossier.conclusion.prohibited_inferences)
        lines.append("")
    return "\n".join(lines)


def _mapping_markdown(projection: ReconstructionNotebookProjection) -> str:
    contract = projection.reconstruction_contract
    lines = [
        "## Historical-to-modern reconstruction",
        "",
        f"- Reconstruction: `{contract.reconstruction_id}`",
        f"- Classification: `{contract.classification}`",
        f"- Correspondence standing: `{contract.correspondence_standing}`",
        f"- Semantic equivalence: `{contract.semantic_equivalence}`",
        "",
        "### Mapping rules",
        "",
        _table(
            ["Historical concept", "Modern representation", "Translation rule", "Exercised"],
            [
                [
                    rule.historical_concept,
                    rule.modern_representation,
                    rule.translation_rule,
                    str(rule.exercised),
                ]
                for rule in contract.mapping_rules
            ],
        ),
        "",
        "### Excluded source features",
        "",
        *(f"- {_safe_inline(item)}" for item in contract.excluded_source_features),
        "",
        "### Known differences",
        "",
        *(f"- {_safe_inline(item)}" for item in contract.known_differences),
        "",
        "### Unresolved equivalence obligations",
        "",
        *(f"- {_safe_inline(item)}" for item in contract.unresolved_equivalence_obligations),
        "",
    ]
    return "\n".join(lines)


def _modern_markdown(projection: ReconstructionNotebookProjection) -> str:
    dossier = projection.modern_dossier
    claim = dossier.communication.claim
    audit = projection.kernel_statement_audit
    lines = [
        "## Modern coordinate theorem",
        "",
        _fence(claim.human_statement, "text"),
        "",
        "Canonical formulation:",
        "",
        _fence(claim.canonical_formulation, "text"),
        "",
        f"- Modern claim fingerprint: `{claim.fingerprint}`",
        f"- Modern conclusion: `{dossier.conclusion.status.value}`",
        f"- Structural kernel audit: `{audit.status}`",
        f"- Semantic equivalence: `{audit.semantic_equivalence}`",
        "",
        "### Evidence",
        "",
        _table(
            ["Result", "System", "Status", "Execution", "Summary"],
            [
                [
                    result.result_id,
                    result.system,
                    result.status.value,
                    result.execution_status.value,
                    result.summary,
                ]
                for result in dossier.report.results
            ],
        ),
        "",
    ]
    sympy = next((result for result in dossier.report.results if result.system == "sympy"), None)
    if sympy is not None:
        residual = _safe_inline(sympy.outputs.get("residual", "not recorded"))
        expanded = _safe_inline(sympy.outputs.get("residual_plus_two_dot_expanded", "not recorded"))
        orthogonal = _safe_inline(sympy.outputs.get("residual_under_orthogonality", "not recorded"))
        lines.extend(
            [
                "### Residual identity",
                "",
                f"- Residual: `{residual}`",
                f"- Expanded residual + 2*dot: `{expanded}`",
                f"- Residual under orthogonality: `{orthogonal}`",
                "",
            ]
        )
    lines.extend(
        [
            "### Kernel statement and axiom audit",
            "",
            _table(
                [
                    "System",
                    "Status",
                    "Axiom status",
                    "Axioms",
                    "Return code",
                ],
                [
                    [
                        system.system,
                        system.status,
                        system.axiom_status,
                        ", ".join(system.axioms) or "none",
                        str(system.returncode),
                    ]
                    for system in audit.systems
                ],
            ),
            "",
        ]
    )
    for system in audit.systems:
        lines.extend(
            [
                f"#### {system.system} kernel type",
                "",
                _fence(system.kernel_type, "text"),
                "",
                f"- Proof source: `{system.proof_source_path}`",
                f"- Proof source SHA-256: `{system.proof_source_sha256}`",
                f"- Kernel return code: `{system.returncode}`",
                "",
            ]
        )
    return "\n".join(lines)


def _false_markdown(projection: ReconstructionNotebookProjection) -> str:
    dossier = projection.false_dossier
    claim = dossier.communication.claim
    lines = [
        "## Deliberately false no-orthogonality control",
        "",
        _fence(claim.human_statement, "text"),
        "",
        f"- False claim fingerprint: `{claim.fingerprint}`",
        f"- False-claim conclusion: `{dossier.conclusion.status.value}`",
        "",
        "### Results",
        "",
        _table(
            ["Result", "System", "Status", "Summary"],
            [
                [
                    result.result_id,
                    result.system,
                    result.status.value,
                    result.summary,
                ]
                for result in dossier.report.results
            ],
        ),
        "",
    ]
    for result in dossier.report.results:
        if result.counterexample is not None:
            counterexample = result.counterexample
            assignment = _safe_inline(
                ", ".join(
                    f"{key}={value}" for key, value in sorted(counterexample.assignment.items())
                )
            )
            lines.extend(
                [
                    f"### Counterexample from `{result.result_id}`",
                    "",
                    f"- Assignment: {assignment}",
                    f"- Expected: `{counterexample.expected_expression}`",
                    f"- Actual: `{counterexample.actual_expression}`",
                    f"- Residual: `{counterexample.residual}`",
                    f"- Validation: {_safe_inline(counterexample.validation)}",
                    "",
                ]
            )
    return "\n".join(lines)


def _conclusions_markdown(projection: ReconstructionNotebookProjection) -> str:
    return "\n".join(
        [
            "## Three separate conclusions",
            "",
            _table(
                ["Claim", "Conclusion", "Supporting results", "Supporting audits"],
                [
                    [
                        "Historical P5 source claim",
                        projection.historical_dossier.conclusion.status.value,
                        ", ".join(projection.historical_dossier.conclusion.supporting_result_ids)
                        or "none",
                        ", ".join(projection.historical_dossier.conclusion.supporting_audit_ids)
                        or "none",
                    ],
                    [
                        "Modern coordinate theorem",
                        projection.modern_dossier.conclusion.status.value,
                        ", ".join(projection.modern_dossier.conclusion.supporting_result_ids)
                        or "none",
                        ", ".join(projection.modern_dossier.conclusion.supporting_audit_ids)
                        or "none",
                    ],
                    [
                        "False no-orthogonality claim",
                        projection.false_dossier.conclusion.status.value,
                        ", ".join(projection.false_dossier.conclusion.supporting_result_ids)
                        or "none",
                        ", ".join(projection.false_dossier.conclusion.supporting_audit_ids)
                        or "none",
                    ],
                ],
            ),
            "",
            "Source anchoring and kernel acceptance do not establish historical "
            "correspondence. Cross-kernel semantic equivalence remains "
            "`not_established`.",
            "",
        ]
    )


def _dependency_markdown(projection: ReconstructionNotebookProjection) -> str:
    counts = projection.execution_counts
    return "\n".join(
        [
            "## Dependency and execution status",
            "",
            f"- Dependency graph: `{projection.dependency_graph.graph_id}`",
            f"- Nodes/edges: {len(projection.dependency_graph.nodes)} / "
            f"{len(projection.dependency_graph.edges)}",
            f"- Invalidation: `{projection.invalidation.status}`",
            f"- P2 adapter executions: {counts.p2_adapter_executions}",
            f"- Dossier adapter executions: {counts.dossier_adapter_executions}",
            f"- Notebook adapter executions: {counts.notebook_adapter_executions}",
            f"- Separate kernel audit executions: {counts.kernel_audit_executions}",
            "",
            "The dossier and notebook projections invoke zero mathematical adapters. "
            "The kernel audit uses the recorded Lean and Rocq execution outputs; it "
            "does not re-run a prover.",
            "",
        ]
    )


def _limitations_markdown(projection: ReconstructionNotebookProjection) -> str:
    return "\n".join(
        [
            "## Limitations and prohibited inferences",
            "",
            *(f"- {_safe_inline(item)}" for item in projection.limitations),
            "",
        ]
    )


def _provenance_markdown(projection: ReconstructionNotebookProjection) -> str:
    return "\n".join(
        [
            "## Provenance and reproduction",
            "",
            f"- P6 plan: `{projection.plan_id}`",
            f"- Source reference: `{projection.source_reference.source_reference_id}`",
            f"- Reconstruction: `{projection.reconstruction_contract.reconstruction_id}`",
            f"- Kernel audit: `{projection.kernel_statement_audit.audit_id}`",
            f"- Kernel dependencies: `{projection.kernel_dependencies.dependencies_id}`",
            f"- Modern dossier: `{projection.modern_dossier.dossier_id}`",
            f"- False dossier: `{projection.false_dossier.dossier_id}`",
            "",
            "The notebook integrity cell verifies the adjacent data snapshot. The "
            "summary cell prints recorded values only.",
        ]
    )


def _integrity_source(
    plan: ReconstructionNotebookPlan,
    projection: ReconstructionNotebookProjection,
) -> str:
    return (
        "from pathlib import Path\n"
        "from math_engine.reconstruction_notebook import ReconstructionNotebookProjection\n\n"
        f"EXPECTED_PROJECTION_ID = {projection.projection_id!r}\n"
        f"EXPECTED_PLAN_ID = {projection.plan_id!r}\n"
        f"EXPECTED_NOTEBOOK_PLAN_ID = {plan.notebook_plan_id!r}\n"
        f"EXPECTED_SOURCE_REFERENCE = {projection.source_reference.source_reference_id!r}\n"
        f"EXPECTED_RECONSTRUCTION = {projection.reconstruction_contract.reconstruction_id!r}\n"
        f"EXPECTED_MODERN_FINGERPRINT = "
        f"{projection.reconstruction_contract.modern_claim_fingerprint!r}\n"
        f"EXPECTED_FALSE_FINGERPRINT = {projection.false_claim_fingerprint!r}\n"
        f"EXPECTED_HISTORICAL_CONCLUSION = "
        f"{projection.historical_dossier.conclusion.status.value!r}\n"
        f"EXPECTED_MODERN_CONCLUSION = {projection.modern_dossier.conclusion.status.value!r}\n"
        f"EXPECTED_FALSE_CONCLUSION = {projection.false_dossier.conclusion.status.value!r}\n\n"
        f"raw = Path({DATA_FILE!r}).read_bytes()\n"
        "projection = ReconstructionNotebookProjection.model_validate_json(raw)\n"
        "if projection.projection_id != EXPECTED_PROJECTION_ID:\n"
        "    raise ValueError('P6 notebook semantic identity mismatch')\n"
        "if projection.plan_id != EXPECTED_PLAN_ID:\n"
        "    raise ValueError('P6 plan identity mismatch')\n"
        "if projection.notebook_plan_id != EXPECTED_NOTEBOOK_PLAN_ID:\n"
        "    raise ValueError('P6 notebook plan identity mismatch')\n"
        "if projection.source_reference.source_reference_id != EXPECTED_SOURCE_REFERENCE:\n"
        "    raise ValueError('P6 source reference mismatch')\n"
        "if projection.reconstruction_contract.reconstruction_id != EXPECTED_RECONSTRUCTION:\n"
        "    raise ValueError('P6 reconstruction mismatch')\n"
        "if projection.reconstruction_contract.modern_claim_fingerprint "
        "!= EXPECTED_MODERN_FINGERPRINT:\n"
        "    raise ValueError('P6 modern claim mismatch')\n"
        "if projection.false_claim_fingerprint != EXPECTED_FALSE_FINGERPRINT:\n"
        "    raise ValueError('P6 false claim mismatch')\n"
        "if projection.historical_dossier.conclusion.status.value "
        "!= EXPECTED_HISTORICAL_CONCLUSION:\n"
        "    raise ValueError('P6 historical conclusion mismatch')\n"
        "if projection.modern_dossier.conclusion.status.value != EXPECTED_MODERN_CONCLUSION:\n"
        "    raise ValueError('P6 modern conclusion mismatch')\n"
        "if projection.false_dossier.conclusion.status.value != EXPECTED_FALSE_CONCLUSION:\n"
        "    raise ValueError('P6 false conclusion mismatch')\n"
        "print('integrity: verified')\n"
        "print(f'plan: {projection.plan_id}')\n"
        "print(f'source: {projection.source_reference.source_reference_id}')\n"
        "print(f'reconstruction: {projection.reconstruction_contract.reconstruction_id}')\n"
        "print(f'kernel-audit: {projection.kernel_statement_audit.status}')\n"
    )


def _summary_source() -> str:
    return (
        "print(f'historical-conclusion: {projection.historical_dossier.conclusion.status.value}')\n"
        "print(f'modern-conclusion: {projection.modern_dossier.conclusion.status.value}')\n"
        "print(f'false-conclusion: {projection.false_dossier.conclusion.status.value}')\n"
        "print(f'reconstruction-standing: "
        "{projection.reconstruction_contract.correspondence_standing}')\n"
        "print(f'semantic-equivalence: "
        "{projection.reconstruction_contract.semantic_equivalence}')\n"
        "print(f'kernel-audit: {projection.kernel_statement_audit.status}')\n"
        "for system in projection.kernel_statement_audit.systems:\n"
        "    print(\n"
        "        f'kernel: {system.system} | {system.status} | '\n"
        "        f'{system.axiom_status} | {system.axioms}'\n"
        "    )\n"
        "print(f'p2-adapter-executions: {projection.execution_counts.p2_adapter_executions}')\n"
        "print(f'dossier-adapter-executions: "
        "{projection.execution_counts.dossier_adapter_executions}')\n"
        "print(f'notebook-adapter-executions: "
        "{projection.execution_counts.notebook_adapter_executions}')\n"
    )


def render_reconstruction_notebook(
    plan: ReconstructionNotebookPlan,
    projection: ReconstructionNotebookProjection,
) -> RenderedReconstructionNotebook:
    try:
        import nbformat
        from nbformat.v4 import new_code_cell, new_markdown_cell, new_notebook
    except ImportError as exc:  # pragma: no cover
        raise ReconstructionNotebookError(
            "notebook tooling is unavailable; install the notebook dependency group"
        ) from exc

    data = projection_bytes(projection)
    data_sha256 = hashlib.sha256(data).hexdigest()
    cells = []
    roles: list[tuple[str, str]] = []

    def markdown(source: str, role: str) -> None:
        cell_id = f"p6-{len(cells) + 1:04d}"
        cells.append(new_markdown_cell(source=source, id=cell_id))
        roles.append((cell_id, role))

    def code(source: str, role: str) -> None:
        cell_id = f"p6-{len(cells) + 1:04d}"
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
        "The following engine-owned cell verifies the adjacent P6 data snapshot "
        "and records. It does not execute a proof, solver, symbolic engine, or "
        "source fetch.",
        "integrity_intro",
    )
    code(_integrity_source(plan, projection), "integrity")
    markdown(_source_markdown(projection), "source")
    markdown(_historical_markdown(projection), "historical")
    markdown(_mapping_markdown(projection), "reconstruction")
    markdown(_modern_markdown(projection), "modern")
    markdown(_false_markdown(projection), "negative_control")
    markdown(_conclusions_markdown(projection), "conclusions")
    markdown(_dependency_markdown(projection), "dependencies")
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
        raise ReconstructionNotebookError("; ".join(errors))
    return RenderedReconstructionNotebook(
        notebook=notebook,
        source_bytes=nbformat.writes(notebook, version=4).encode("utf-8"),
        data_bytes=data,
        data_sha256=data_sha256,
        cell_roles=tuple(roles),
    )
