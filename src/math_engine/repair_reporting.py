"""P7 repair qualification bundle, index, report, and independent verification."""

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
from typing import Literal

from pydantic import field_validator, model_validator

from math_engine.canonical import (
    content_hash,
    derived_id,
    is_sha256,
    safe_relative_path,
    sha256_file,
)
from math_engine.case_reporting import render_case_markdown
from math_engine.case_runner import CaseExecutionMap, run_case
from math_engine.cases import CaseManifest, load_case_manifest
from math_engine.dossier_pipeline import build_dossiers
from math_engine.dossier_plans import DossierPlan, load_dossier_plan
from math_engine.dossier_reporting import (
    DossierIndex,
    render_dossier_markdown,
    verify_dossier_bundle,
    write_dossier_bundle,
)
from math_engine.dossier_reporting import (
    build_index as build_dossier_index,
)
from math_engine.dossiers import ConclusionStatus, ValidationDossier
from math_engine.external_sources import (
    DependencyEdge,
    DependencyGraph,
    DependencyKind,
    DependencyNode,
    InvalidationProjection,
    compute_invalidation,
)
from math_engine.models import Claim, FrozenModel, QualificationReport
from math_engine.notebook_execution import (
    ExecutedNotebook,
    NotebookExecutionError,
    NotebookExecutionRecord,
    canonical_executed_hash,
    execute_notebook,
)
from math_engine.notebook_policy import audit_code_cells
from math_engine.notebook_rendering import _safe_inline
from math_engine.notebook_reporting import (
    NotebookCellCounts,
    NotebookCellRef,
    _validate_executed_outputs,
)
from math_engine.reconstruction import KernelStatementAudit, normalized_sha256
from math_engine.reconstruction_reporting import (
    _json_bytes,
    _legacy_json_bytes,
    _normalized_bytes,
    _owned_files,
    _p2_expected_files,
    _p3_expected_files,
    _remove_empty_directories,
    _write_json,
    verify_reconstruction_bundle,
)
from math_engine.repair_audit import (
    RepairAuditError,
    build_candidate_kernel_audit,
)
from math_engine.repair_evaluation import (
    RepairEvaluationError,
    build_repair_evaluations,
)
from math_engine.repair_notebook import (
    DATA_FILE,
    P7ExecutionCounts,
    RenderedRepairNotebook,
    RepairNotebookProjection,
    projection_bytes,
    render_repair_notebook,
)
from math_engine.repairs import (
    CANDIDATE_A_KEY,
    CANDIDATE_B_KEY,
    CANDIDATE_C_KEY,
    P6_KERNEL_AUDIT_ID,
    P6_MODERN_DOSSIER_ID,
    P6_PLAN_ID,
    P6_RECONSTRUCTION_ID,
    P6_TARGET_DOSSIER_ID,
    ClaimRepairProposal,
    PremiseSatisfiability,
    RepairComparison,
    RepairDecision,
    RepairEvaluation,
    RepairKernelDependenciesIndex,
    RepairKernelStatementAudit,
    RepairNotebookPlan,
    RepairOverfitControl,
    RepairPlan,
    RepairTargetReference,
    load_repair_notebook_plan,
    load_repair_plan,
)

OWNER_FILE = "p7-bundle-owner.json"
P7_ROOT_FILES = (
    "qualification-plan.snapshot.json",
    "target-reference.json",
    "target-counterexample.json",
    "kernel-dependencies.json",
    "repair-comparison.json",
    "repair-decision.json",
    "overfit-control.json",
    "dependency-graph.json",
    "invalidation-projection.json",
    DATA_FILE,
    "notebook-execution.json",
    "qualification-index.json",
    "qualification-report.md",
)
PROTECTED_OUTPUT_DIRS = (
    "artifacts/math01",
    "artifacts/math01-r3",
    "artifacts/math01-r4",
    "artifacts/history",
    "experiments",
    "formal",
    "docs",
    "book",
)
PRIOR_STAGE_DIRS = (
    ".ci/math01",
    ".ci/math-val01-p2",
    ".ci/math-val01-p3",
    ".ci/math-val01-p4",
    ".ci/math-val01-p5",
    ".ci/math-val01-p6",
)
P7_P2_OWNER = ".p2-bundle-owner.json"
P7_P3_OWNER = ".p3-bundle-owner.json"


class RepairOutputError(ValueError):
    """Raised when a P7 output bundle is unsafe or inconsistent."""


class RepairBundleOwner(FrozenModel):
    schema_version: Literal["math-p7-bundle-owner-v1"] = "math-p7-bundle-owner-v1"
    owned_files: tuple[str, ...]
    classification: Literal["P7 counterexample-guided repair bundle; qualification projection"] = (
        "P7 counterexample-guided repair bundle; qualification projection"
    )

    @field_validator("owned_files")
    @classmethod
    def _files(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if not value or len(value) != len(set(value)):
            raise ValueError("P7 owner files must be unique and non-empty")
        return tuple(safe_relative_path(item) for item in value)

    @model_validator(mode="after")
    def _sorted(self) -> RepairBundleOwner:
        if self.owned_files != tuple(sorted(self.owned_files)):
            raise ValueError("P7 owner files must be sorted")
        return self


class RepairQualificationIndex(FrozenModel):
    schema_version: Literal["math-p7-qualification-index-v1"] = "math-p7-qualification-index-v1"
    index_id: str = ""
    classification: Literal["counterexample-guided-repair-qualification"] = (
        "counterexample-guided-repair-qualification"
    )
    plan_id: str
    plan_content_hash: str
    target_reference_id: str
    target_reference_sha256: str
    target_claim_id: str
    target_claim_version: str
    target_claim_fingerprint: str
    target_dossier_id: str
    target_dossier_content_hash: str
    modern_dossier_id: str
    modern_dossier_content_hash: str
    p6_index_id: str
    p6_canonical_executed_sha256: str
    p6_plan_id: str
    p6_reconstruction_id: str
    p6_kernel_audit_id: str
    proposal_ids: tuple[str, ...]
    candidate_claim_ids: tuple[str, ...]
    candidate_claim_fingerprints: tuple[str, ...]
    semantic_delta_ids: tuple[str, ...]
    p2_manifest_id: str
    p2_execution_map_id: str
    p2_report_sha256: str
    p3_plan_id: str
    p3_plan_content_hash: str
    p3_index_id: str
    p3_index_content_hash: str
    candidate_b_dossier_id: str
    candidate_b_dossier_content_hash: str
    candidate_b_conclusion: ConclusionStatus
    candidate_c_dossier_id: str
    candidate_c_dossier_content_hash: str
    candidate_c_conclusion: ConclusionStatus
    kernel_audit_ids: tuple[str, ...]
    kernel_dependencies_index_id: str
    premise_ids: tuple[str, ...]
    overfit_control_id: str
    evaluation_ids: tuple[str, ...]
    comparison_id: str
    decision_id: str
    decision_status: Literal["not_decided"]
    notebook_plan_id: str
    notebook_plan_content_hash: str
    notebook_data_sha256: str
    source_notebook_sha256: str
    executed_notebook_sha256: str
    canonical_executed_sha256: str
    execution_record_id: str
    execution_record_sha256: str
    execution_status: Literal["succeeded"] = "succeeded"
    kernel_name: str
    cells_executed: int
    cell_counts: NotebookCellCounts
    cells: tuple[NotebookCellRef, ...]
    execution_counts: P7ExecutionCounts
    dependency_graph_id: str
    invalidation_projection_id: str
    invalidation_status: Literal["current", "stale"]
    accepted_math01_report_sha256: str
    accepted_r3_sha256: str
    accepted_r4_sha256: str
    accepted_artifacts_preserved: Literal["verified"] = "verified"
    historical_claim_id: str
    historical_claim_fingerprint: str
    historical_conclusion: Literal["not_evaluated"] = "not_evaluated"
    limitations: tuple[str, ...] = ()
    provenance: tuple[str, ...] = ()
    generated_at: datetime

    @field_validator(
        "plan_id",
        "target_reference_id",
        "target_claim_id",
        "target_claim_version",
        "target_dossier_id",
        "modern_dossier_id",
        "p6_index_id",
        "p6_plan_id",
        "p6_reconstruction_id",
        "p6_kernel_audit_id",
        "p2_manifest_id",
        "p2_execution_map_id",
        "p3_plan_id",
        "p3_index_id",
        "candidate_b_dossier_id",
        "candidate_c_dossier_id",
        "kernel_dependencies_index_id",
        "overfit_control_id",
        "comparison_id",
        "decision_id",
        "notebook_plan_id",
        "execution_record_id",
        "kernel_name",
        "dependency_graph_id",
        "invalidation_projection_id",
        "historical_claim_id",
    )
    @classmethod
    def _non_empty(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("P7 index identity fields must be non-empty")
        return value

    @field_validator(
        "plan_content_hash",
        "target_reference_sha256",
        "target_claim_fingerprint",
        "target_dossier_content_hash",
        "modern_dossier_content_hash",
        "p6_canonical_executed_sha256",
        "p2_report_sha256",
        "p3_plan_content_hash",
        "p3_index_content_hash",
        "candidate_b_dossier_content_hash",
        "candidate_c_dossier_content_hash",
        "notebook_plan_content_hash",
        "notebook_data_sha256",
        "source_notebook_sha256",
        "executed_notebook_sha256",
        "canonical_executed_sha256",
        "execution_record_sha256",
        "accepted_math01_report_sha256",
        "accepted_r3_sha256",
        "accepted_r4_sha256",
        "historical_claim_fingerprint",
    )
    @classmethod
    def _hash(cls, value: str) -> str:
        if not is_sha256(value):
            raise ValueError("P7 index hashes must be lowercase SHA-256")
        return value

    @field_validator(
        "proposal_ids",
        "candidate_claim_ids",
        "candidate_claim_fingerprints",
        "semantic_delta_ids",
        "kernel_audit_ids",
        "premise_ids",
        "evaluation_ids",
    )
    @classmethod
    def _unique_tuple(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if not value or len(value) != len(set(value)):
            raise ValueError("P7 index tuple fields must be unique and non-empty")
        return value

    @field_validator("cells_executed")
    @classmethod
    def _cells(cls, value: int) -> int:
        if isinstance(value, bool) or value <= 0:
            raise ValueError("P7 cells_executed must be positive")
        return value

    def semantic_payload(self) -> dict[str, object]:
        """Stable identity; volatile content hashes remain in content_hash."""

        return self.model_dump(
            mode="json",
            exclude={
                "index_id",
                "generated_at",
                "execution_record_sha256",
                "execution_record_id",
                "executed_notebook_sha256",
                "source_notebook_sha256",
                "notebook_data_sha256",
                "p2_report_sha256",
                "p3_index_id",
                "p3_index_content_hash",
                "target_dossier_content_hash",
                "modern_dossier_content_hash",
                "candidate_b_dossier_content_hash",
                "candidate_c_dossier_content_hash",
            },
        )

    @property
    def semantic_id(self) -> str:
        return derived_id("p7-qualification-index", self.semantic_payload())

    @property
    def content_hash(self) -> str:
        return content_hash(self)

    @model_validator(mode="after")
    def _id(self) -> RepairQualificationIndex:
        expected = self.semantic_id
        if self.index_id and self.index_id != expected:
            raise ValueError("index_id does not match semantic identity")
        object.__setattr__(self, "index_id", expected)
        if self.cell_counts.total != len(self.cells):
            raise ValueError("P7 cell count does not match cells")
        return self


@dataclass(frozen=True)
class RepairBuild:
    plan: RepairPlan
    target: RepairTargetReference
    proposals: tuple[ClaimRepairProposal, ...]
    p6_index: object
    p6_report: QualificationReport
    p6_target_dossier: ValidationDossier
    p6_modern_dossier: ValidationDossier
    p6_kernel_audit: KernelStatementAudit
    p2_report: QualificationReport
    p2_manifest: CaseManifest
    p2_execution_map: CaseExecutionMap
    p2_bundle_dir: Path
    p6_bundle_dir: Path
    control_claim: Claim
    p3_build: object
    p3_index: DossierIndex
    dossiers: dict[str, ValidationDossier]
    audits: dict[str, RepairKernelStatementAudit]
    dependencies: RepairKernelDependenciesIndex
    premises: tuple[PremiseSatisfiability, ...]
    evaluations: tuple[RepairEvaluation, ...]
    overfit_control: RepairOverfitControl
    comparison: RepairComparison
    decision: RepairDecision
    graph: DependencyGraph
    invalidation: InvalidationProjection
    projection: RepairNotebookProjection
    rendered: RenderedRepairNotebook
    execution: ExecutedNotebook
    index: RepairQualificationIndex


def _read_model(path: Path, model, label: str):
    try:
        return model.model_validate_json(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise RepairOutputError(f"cannot read {label}: {exc}") from exc


def _read_json(path: Path, label: str):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise RepairOutputError(f"cannot read {label}: {exc}") from exc


def _ensure_output(repo_root: Path, output_dir: Path, p6_bundle: Path) -> Path:
    root = repo_root.resolve()
    path = output_dir if output_dir.is_absolute() else root / output_dir
    path = path.resolve()
    if path == root or root not in path.parents:
        raise RepairOutputError("P7 output must be a dedicated repository subdirectory")
    for protected in PROTECTED_OUTPUT_DIRS:
        protected_path = (root / protected).resolve()
        if path == protected_path or protected_path in path.parents:
            raise RepairOutputError(f"P7 output may not be written under {protected}")
    p6 = p6_bundle if p6_bundle.is_absolute() else root / p6_bundle
    p6 = p6.resolve()
    if path == p6 or p6 in path.parents or path in p6.parents:
        raise RepairOutputError("P7 output may not overlap the input P6 bundle")
    for relative in PRIOR_STAGE_DIRS:
        prior = (root / relative).resolve()
        if path == prior or prior in path.parents:
            raise RepairOutputError(f"P7 output may not overwrite prior stage {relative}")
    return path


def _accepted_hashes(repo_root: Path) -> dict[str, str]:
    expected = {
        "artifacts/math01/report.json": (
            "ba0eee5af97fde2e5f569c76b5bfac0df66b8fc2a88840f3979b2e2d853995f9"
        ),
        "artifacts/math01-r3/interface-baseline.json": (
            "32404af3bdcd4114e9c7439c82dc62fed9dde51a51305b61a255ab1e19ef3e48"
        ),
        "artifacts/math01-r4/statement-alignment.json": (
            "04edc83bf51eaee575c9f5d158484dc3e995d73fb015f94e80a5039c3386d7f3"
        ),
    }
    observed: dict[str, str] = {}
    for relative, digest in expected.items():
        path = repo_root / relative
        if not path.is_file():
            raise RepairOutputError(f"accepted artifact is missing: {relative}")
        value = sha256_file(path, normalize_lf=True)
        if value != digest:
            raise RepairOutputError(f"accepted artifact hash changed: {relative}")
        observed[relative] = value
    return observed


def _load_plan_records(repo_root: Path, plan: RepairPlan):
    target = _read_model(
        repo_root / plan.target_reference_path,
        RepairTargetReference,
        "target reference",
    )
    if target.target_reference_id != plan.expected_target_reference_id:
        raise RepairOutputError("target reference ID does not match the plan")
    proposals: dict[str, ClaimRepairProposal] = {}
    by_path = {item.candidate_key: item for item in plan.proposal_bindings}
    for key in (CANDIDATE_A_KEY, CANDIDATE_B_KEY, CANDIDATE_C_KEY):
        binding = by_path[key]
        proposal = _read_model(
            repo_root / binding.proposal_path,
            ClaimRepairProposal,
            f"{key} proposal",
        )
        if proposal.proposal_id != binding.expected_proposal_id:
            raise RepairOutputError(f"{key} proposal ID does not match the plan")
        if proposal.target_reference_id != target.target_reference_id:
            raise RepairOutputError(f"{key} proposal target mismatch")
        if proposal.target_claim.fingerprint != target.target_claim_fingerprint:
            raise RepairOutputError(f"{key} proposal does not embed the target claim")
        if proposal.candidate_claim.fingerprint == target.target_claim_fingerprint:
            raise RepairOutputError(f"{key} proposal did not create a new claim")
        # The proposal validator already recomputed the delta; recompute again
        # against the target object to catch a target/proposal splice.
        from math_engine.repairs import compute_semantic_delta

        expected_delta = compute_semantic_delta(
            target.target_claim, proposal.candidate_claim, proposal.repair_kind
        )
        if expected_delta != proposal.semantic_delta:
            raise RepairOutputError(f"{key} semantic delta is not recomputed")
        proposals[key] = proposal
    return target, proposals


def _execution_counts(report: QualificationReport) -> P7ExecutionCounts:
    systems = [result.system for result in report.results]
    return P7ExecutionCounts(
        p2_adapter_executions=len(systems),
        p2_sympy_executions=systems.count("sympy"),
        p2_z3_executions=systems.count("z3"),
        p2_lean_executions=systems.count("lean4"),
        p2_rocq_executions=systems.count("rocq"),
    )


def _p2_snapshot(
    repo_root: Path,
    execution_dir: Path,
    committed_manifest_path: str,
) -> tuple[QualificationReport, CaseManifest, CaseExecutionMap]:
    owner = _owned_files(execution_dir / P7_P2_OWNER, "P7 P2 owner")
    report = _read_model(execution_dir / "report.json", QualificationReport, "P7 P2 report")
    manifest = _read_model(
        execution_dir / "case-manifest.snapshot.json", CaseManifest, "P7 P2 manifest"
    )
    execution_map = _read_model(execution_dir / "execution-map.json", CaseExecutionMap, "P7 P2 map")
    committed = load_case_manifest(repo_root / committed_manifest_path)
    if manifest != committed:
        raise RepairOutputError("P7 P2 manifest snapshot differs from the committed plan")
    expected = set(_p2_expected_files(report, manifest))
    owner_expected = expected - {P7_P2_OWNER}
    if owner != tuple(sorted(owner_expected)):
        raise RepairOutputError("P7 P2 owner manifest is not exact")
    for relative in expected:
        if not (execution_dir / safe_relative_path(relative)).is_file():
            raise RepairOutputError(f"P7 P2 file is missing: {relative}")
    if _normalized_bytes(execution_dir / "report.json") != _legacy_json_bytes(report):
        raise RepairOutputError("P7 P2 report bytes drift")
    if _normalized_bytes(execution_dir / "execution-map.json") != _legacy_json_bytes(execution_map):
        raise RepairOutputError("P7 P2 map bytes drift")
    if _normalized_bytes(execution_dir / "case-manifest.snapshot.json") != (
        _legacy_json_bytes(manifest)
    ):
        raise RepairOutputError("P7 P2 manifest bytes drift")
    capabilities = _read_json(execution_dir / "capabilities.json", "P7 P2 capabilities")
    if capabilities != [item.model_dump(mode="json") for item in report.capabilities]:
        raise RepairOutputError("P7 P2 capabilities drift")
    if _normalized_bytes(execution_dir / "report.md") != (
        render_case_markdown(report).encode("utf-8")
    ):
        raise RepairOutputError("P7 P2 Markdown drift")
    for claim in report.claims:
        path = execution_dir / "claims" / f"{claim.claim_id}-{claim.version}.json"
        if _read_model(path, Claim, "P7 claim snapshot") != claim:
            raise RepairOutputError("P7 claim snapshot mismatch")
    for result in report.results:
        path = execution_dir / "results" / f"{result.result_id}.json"
        if _normalized_bytes(path) != _legacy_json_bytes(result):
            raise RepairOutputError("P7 result snapshot drift")
    return report, manifest, execution_map


def _p3_snapshot(
    repo_root: Path,
    dossier_dir: Path,
    plan: DossierPlan,
    execution_dir: Path,
) -> tuple[DossierIndex, object]:
    stored_index = verify_dossier_bundle(repo_root, dossier_dir)
    snapshot = _read_model(dossier_dir / "plan.snapshot.json", DossierPlan, "P7 P3 plan")
    if snapshot != plan:
        raise RepairOutputError("P7 P3 plan snapshot differs from committed plan")
    owner = _owned_files(dossier_dir / P7_P3_OWNER, "P7 P3 owner")
    p3_build = build_dossiers(
        repo_root,
        plan,
        execution_dir,
        include_execution_artifacts=False,
        stable_execution_provenance=True,
    )
    expected_index = build_dossier_index(p3_build, generated_at=stored_index.generated_at)
    if stored_index != expected_index:
        raise RepairOutputError("P7 P3 index does not match fresh assembly")
    expected_files = set(_p3_expected_files(stored_index, plan, p3_build.cases))
    if owner != tuple(sorted(expected_files - {P7_P3_OWNER})):
        raise RepairOutputError("P7 P3 owner manifest is not exact")
    if _normalized_bytes(dossier_dir / "dossier-index.json") != _legacy_json_bytes(stored_index):
        raise RepairOutputError("P7 P3 index bytes drift")
    if _normalized_bytes(dossier_dir / "dossier-report.md") != (
        render_dossier_markdown(p3_build, stored_index).encode("utf-8")
    ):
        raise RepairOutputError("P7 P3 report Markdown drift")
    for item in p3_build.cases:
        case_id = item.context.case.case_id
        stored = _read_model(
            dossier_dir / "dossiers" / f"{case_id}.dossier.json",
            ValidationDossier,
            f"P7 {case_id} dossier",
        )
        if stored != item.dossier:
            raise RepairOutputError(f"P7 {case_id} dossier differs from fresh assembly")
    return stored_index, p3_build


def _p7_expected_files(
    *,
    plan: RepairPlan,
    notebook_plan: RepairNotebookPlan,
    p2_report: QualificationReport,
    p2_manifest: CaseManifest,
    p3_index: DossierIndex,
    dossier_plan: DossierPlan,
    dossiers,
    proposals: tuple[ClaimRepairProposal, ...],
    target: RepairTargetReference,
) -> tuple[str, ...]:
    names = set(P7_ROOT_FILES)
    names.update(f"execution/{item}" for item in _p2_expected_files(p2_report, p2_manifest))
    names.update(
        f"dossiers/{item}" for item in _p3_expected_files(p3_index, dossier_plan, dossiers)
    )
    for proposal in proposals:
        names.add(f"repair-proposals/{proposal.candidate_key}.json")
        names.add(f"semantic-deltas/{proposal.candidate_key}.json")
    names.update(
        {
            "candidate-claims/candidate-a.json",
            "candidate-claims/candidate-b.json",
            "candidate-claims/candidate-c.json",
            "candidate-claims/candidate-overfit.json",
            f"statement-audits/{CANDIDATE_B_KEY}.json",
            f"statement-audits/{CANDIDATE_C_KEY}.json",
            f"premise-satisfiability/{CANDIDATE_A_KEY}.json",
            f"premise-satisfiability/{CANDIDATE_B_KEY}.json",
            f"premise-satisfiability/{CANDIDATE_C_KEY}.json",
            f"repair-evaluations/{CANDIDATE_A_KEY}.json",
            f"repair-evaluations/{CANDIDATE_B_KEY}.json",
            f"repair-evaluations/{CANDIDATE_C_KEY}.json",
            "p6-reference/target-dossier.json",
            "p6-reference/modern-dossier.json",
            "p6-reference/kernel-statement-audit.json",
            "p6-reference/kernel-dependencies.json",
        }
    )
    names.update(
        f"p6-reference/refutation-results/{item}.json" for item in target.refutation_result_ids
    )
    names.add(notebook_plan.output_filename)
    names.add(f"{Path(notebook_plan.output_filename).stem}.executed.ipynb")
    return tuple(sorted(names))


def _build_graph(
    *,
    plan: RepairPlan,
    target: RepairTargetReference,
    proposals: tuple[ClaimRepairProposal, ...],
    p6_index: RepairQualificationIndex | object,
    p6_target_dossier: ValidationDossier,
    p6_modern_dossier: ValidationDossier,
    dossiers: dict[str, ValidationDossier],
    audits: dict[str, RepairKernelStatementAudit],
    dependencies: RepairKernelDependenciesIndex,
    premises: tuple[PremiseSatisfiability, ...],
    overfit_control: RepairOverfitControl,
    evaluations: tuple[RepairEvaluation, ...],
    comparison: RepairComparison,
    decision: RepairDecision,
    notebook_id: str,
    p2_report: QualificationReport,
) -> DependencyGraph:
    nodes = [
        DependencyNode(
            node_id=target.target_reference_id,
            kind=DependencyKind.REPAIR_TARGET,
            content_hash=target.content_hash,
        ),
        DependencyNode(
            node_id=target.p6_index_id,
            kind=DependencyKind.P6_REFERENCE,
            content_hash=target.p6_canonical_executed_sha256,
        ),
        DependencyNode(
            node_id=p6_target_dossier.dossier_id,
            kind=DependencyKind.DOSSIER,
            content_hash=p6_target_dossier.dossier_id,
        ),
        DependencyNode(
            node_id=p6_modern_dossier.dossier_id,
            kind=DependencyKind.DOSSIER,
            content_hash=p6_modern_dossier.dossier_id,
        ),
    ]
    for result_id in target.refutation_result_ids:
        nodes.append(
            DependencyNode(
                node_id=result_id,
                kind=DependencyKind.EXECUTION_RESULT,
                content_hash=target.target_reference_id,
            )
        )
    for proposal in proposals:
        nodes.append(
            DependencyNode(
                node_id=proposal.proposal_id,
                kind=DependencyKind.REPAIR_PROPOSAL,
                content_hash=proposal.content_hash,
            )
        )
        nodes.append(
            DependencyNode(
                node_id=proposal.candidate_claim.fingerprint,
                kind=DependencyKind.CLAIM,
                content_hash=proposal.candidate_claim.fingerprint,
            )
        )
    for key in (CANDIDATE_B_KEY, CANDIDATE_C_KEY):
        dossier = dossiers[
            "candidate-b-conclusion" if key == CANDIDATE_B_KEY else "candidate-c-vacuous"
        ]
        nodes.append(
            DependencyNode(
                node_id=dossier.dossier_id,
                kind=DependencyKind.DOSSIER,
                content_hash=dossier.dossier_id,
            )
        )
        nodes.append(
            DependencyNode(
                node_id=audits[key].audit_id,
                kind=DependencyKind.STATEMENT_AUDIT,
                content_hash=audits[key].semantic_id,
            )
        )
    nodes.append(
        DependencyNode(
            node_id=dependencies.dependencies_index_id,
            kind=DependencyKind.KERNEL_DEPENDENCIES,
            content_hash=dependencies.content_hash,
        )
    )
    for premise in premises:
        nodes.append(
            DependencyNode(
                node_id=premise.premise_id,
                kind=DependencyKind.PREMISE_SATISFIABILITY,
                content_hash=premise.content_hash,
            )
        )
    nodes.append(
        DependencyNode(
            node_id=overfit_control.control_id,
            kind=DependencyKind.REPAIR_CONTROL,
            content_hash=overfit_control.content_hash,
        )
    )
    for evaluation in evaluations:
        nodes.append(
            DependencyNode(
                node_id=evaluation.evaluation_id,
                kind=DependencyKind.REPAIR_EVALUATION,
                content_hash=evaluation.semantic_id,
            )
        )
    nodes.extend(
        [
            DependencyNode(
                node_id=comparison.comparison_id,
                kind=DependencyKind.REPAIR_COMPARISON,
                content_hash=comparison.content_hash,
            ),
            DependencyNode(
                node_id=decision.decision_id,
                kind=DependencyKind.REPAIR_DECISION,
                content_hash=decision.content_hash,
            ),
            DependencyNode(
                node_id=notebook_id,
                kind=DependencyKind.NOTEBOOK_PROJECTION,
                content_hash=notebook_id,
            ),
        ]
    )
    for result in p2_report.results:
        nodes.append(
            DependencyNode(
                node_id=result.result_id,
                kind=DependencyKind.EXECUTION_RESULT,
                content_hash=result.claim_fingerprint,
            )
        )
    edges = [
        DependencyEdge(source_id=target.p6_index_id, target_id=target.target_reference_id),
    ]
    for result_id in target.refutation_result_ids:
        edges.append(DependencyEdge(source_id=target.target_reference_id, target_id=result_id))
    edges.extend(
        [
            DependencyEdge(
                source_id=target.target_reference_id,
                target_id=p6_target_dossier.dossier_id,
            ),
            DependencyEdge(
                source_id=target.target_reference_id,
                target_id=p6_modern_dossier.dossier_id,
            ),
        ]
    )
    for proposal in proposals:
        edges.append(
            DependencyEdge(
                source_id=target.target_reference_id,
                target_id=proposal.proposal_id,
            )
        )
        edges.append(
            DependencyEdge(
                source_id=proposal.proposal_id,
                target_id=proposal.candidate_claim.fingerprint,
            )
        )
    for key in (CANDIDATE_B_KEY, CANDIDATE_C_KEY):
        dossier = dossiers[
            "candidate-b-conclusion" if key == CANDIDATE_B_KEY else "candidate-c-vacuous"
        ]
        proposal = next(item for item in proposals if item.candidate_key == key)
        edges.append(
            DependencyEdge(
                source_id=proposal.candidate_claim.fingerprint,
                target_id=dossier.dossier_id,
            )
        )
        edges.append(
            DependencyEdge(
                source_id=audits[key].audit_id,
                target_id=dossier.dossier_id,
            )
        )
        edges.append(
            DependencyEdge(
                source_id=dossier.dossier_id,
                target_id=next(
                    item.evaluation_id for item in evaluations if item.candidate_key == key
                ),
            )
        )
        edges.append(
            DependencyEdge(
                source_id=audits[key].audit_id,
                target_id=next(
                    item.evaluation_id for item in evaluations if item.candidate_key == key
                ),
            )
        )
    for premise in premises:
        edges.append(
            DependencyEdge(
                source_id=premise.premise_id,
                target_id=next(
                    item.evaluation_id
                    for item in evaluations
                    if item.candidate_key == premise.candidate_key
                ),
            )
        )
    for result in p2_report.results:
        for evaluation in evaluations:
            if evaluation.candidate_claim_fingerprint == result.claim_fingerprint:
                edges.append(
                    DependencyEdge(
                        source_id=result.result_id,
                        target_id=evaluation.evaluation_id,
                    )
                )
    edges.append(
        DependencyEdge(
            source_id=overfit_control.control_id,
            target_id=comparison.comparison_id,
        )
    )
    for evaluation in evaluations:
        edges.append(
            DependencyEdge(
                source_id=evaluation.evaluation_id,
                target_id=comparison.comparison_id,
            )
        )
    edges.append(
        DependencyEdge(
            source_id=comparison.comparison_id,
            target_id=decision.decision_id,
        )
    )
    edges.append(
        DependencyEdge(
            source_id=dependencies.dependencies_index_id,
            target_id=notebook_id,
        )
    )
    for item in (target.target_reference_id, comparison.comparison_id, decision.decision_id):
        edges.append(DependencyEdge(source_id=item, target_id=notebook_id))
    return DependencyGraph(graph_id="", nodes=tuple(nodes), edges=tuple(edges))


def _build_projection(
    *,
    plan: RepairPlan,
    notebook_plan: RepairNotebookPlan,
    target: RepairTargetReference,
    proposals: tuple[ClaimRepairProposal, ...],
    premises: tuple[PremiseSatisfiability, ...],
    p6_target_dossier: ValidationDossier,
    p6_modern_dossier: ValidationDossier,
    dossiers: dict[str, ValidationDossier],
    audits: dict[str, RepairKernelStatementAudit],
    dependencies: RepairKernelDependenciesIndex,
    overfit_control: RepairOverfitControl,
    evaluations: tuple[RepairEvaluation, ...],
    comparison: RepairComparison,
    decision: RepairDecision,
    p7_report: QualificationReport,
    graph: DependencyGraph,
    invalidation: InvalidationProjection,
    execution_counts: P7ExecutionCounts,
) -> RepairNotebookProjection:
    return RepairNotebookProjection(
        projection_id="",
        plan_id=plan.plan_id,
        notebook_plan_id=notebook_plan.notebook_plan_id,
        investigation_id=plan.investigation_id,
        target=target,
        proposals=proposals,
        premises=premises,
        p6_target_dossier=p6_target_dossier,
        p6_modern_dossier=p6_modern_dossier,
        candidate_b_dossier=dossiers["candidate-b-conclusion"],
        candidate_c_dossier=dossiers["candidate-c-vacuous"],
        kernel_audits=(audits[CANDIDATE_B_KEY], audits[CANDIDATE_C_KEY]),
        kernel_dependencies=dependencies,
        overfit_control=overfit_control,
        evaluations=evaluations,
        comparison=comparison,
        decision=decision,
        p7_report=p7_report,
        dependency_graph=graph,
        invalidation=invalidation,
        execution_counts=execution_counts,
        limitations=(
            *plan.limitations,
            "The original refuted claim remains immutable.",
            "No repair is selected or accepted.",
            "Historical Euclid remains not_evaluated.",
        ),
        provenance=(
            f"plan:{plan.plan_id}",
            f"target:{target.target_reference_id}",
            "notebook:repair-projection",
        ),
    )


def _build_index(
    *,
    repo_root: Path,
    plan: RepairPlan,
    notebook_plan: RepairNotebookPlan,
    target: RepairTargetReference,
    proposals: tuple[ClaimRepairProposal, ...],
    p6_index: object,
    p6_target_dossier: ValidationDossier,
    p6_modern_dossier: ValidationDossier,
    p2_report: QualificationReport,
    p2_execution_map: CaseExecutionMap,
    p2_report_sha256: str,
    p3_plan: DossierPlan,
    p3_index: DossierIndex,
    dossiers: dict[str, ValidationDossier],
    audits: dict[str, RepairKernelStatementAudit],
    dependencies: RepairKernelDependenciesIndex,
    premises: tuple[PremiseSatisfiability, ...],
    overfit_control: RepairOverfitControl,
    evaluations: tuple[RepairEvaluation, ...],
    comparison: RepairComparison,
    decision: RepairDecision,
    rendered: RenderedRepairNotebook,
    execution: ExecutedNotebook,
    execution_counts: P7ExecutionCounts,
    graph: DependencyGraph,
    invalidation: InvalidationProjection,
    accepted: dict[str, str],
    generated_at: datetime,
) -> RepairQualificationIndex:
    markdown = sum(1 for cell in rendered.notebook.cells if cell.cell_type == "markdown")
    code = sum(1 for cell in rendered.notebook.cells if cell.cell_type == "code")
    cells = tuple(
        NotebookCellRef(cell_id=cell.id, cell_type=cell.cell_type, role=role)
        for cell, (cell_id, role) in zip(rendered.notebook.cells, rendered.cell_roles, strict=True)
        if cell.id == cell_id
    )
    if len(cells) != len(rendered.notebook.cells):
        raise RepairOutputError("P7 notebook cell IDs drifted")
    if execution.record.cells_executed != code:
        raise RepairOutputError("P7 code-cell count drifted")
    return RepairQualificationIndex(
        index_id="",
        plan_id=plan.plan_id,
        plan_content_hash=plan.content_hash,
        target_reference_id=target.target_reference_id,
        target_reference_sha256=sha256_file(
            repo_root / plan.target_reference_path, normalize_lf=True
        ),
        target_claim_id=target.target_claim_id,
        target_claim_version=target.target_claim_version,
        target_claim_fingerprint=target.target_claim_fingerprint,
        target_dossier_id=p6_target_dossier.dossier_id,
        target_dossier_content_hash=p6_target_dossier.content_hash,
        modern_dossier_id=p6_modern_dossier.dossier_id,
        modern_dossier_content_hash=p6_modern_dossier.content_hash,
        p6_index_id=p6_index.index_id,
        p6_canonical_executed_sha256=target.p6_canonical_executed_sha256,
        p6_plan_id=p6_index.plan_id,
        p6_reconstruction_id=p6_index.reconstruction_id,
        p6_kernel_audit_id=p6_index.kernel_statement_audit_id,
        proposal_ids=tuple(item.proposal_id for item in proposals),
        candidate_claim_ids=tuple(item.candidate_claim.claim_id for item in proposals),
        candidate_claim_fingerprints=tuple(item.candidate_claim.fingerprint for item in proposals),
        semantic_delta_ids=tuple(item.semantic_delta.delta_id for item in proposals),
        p2_manifest_id=p2_execution_map.manifest_id,
        p2_execution_map_id=p2_execution_map.execution_map_id,
        p2_report_sha256=p2_report_sha256,
        p3_plan_id=p3_plan.plan_id,
        p3_plan_content_hash=p3_plan.content_hash,
        p3_index_id=p3_index.index_id,
        p3_index_content_hash=p3_index.content_hash,
        candidate_b_dossier_id=dossiers["candidate-b-conclusion"].dossier_id,
        candidate_b_dossier_content_hash=dossiers["candidate-b-conclusion"].content_hash,
        candidate_b_conclusion=dossiers["candidate-b-conclusion"].conclusion.status,
        candidate_c_dossier_id=dossiers["candidate-c-vacuous"].dossier_id,
        candidate_c_dossier_content_hash=dossiers["candidate-c-vacuous"].content_hash,
        candidate_c_conclusion=dossiers["candidate-c-vacuous"].conclusion.status,
        kernel_audit_ids=(
            audits[CANDIDATE_B_KEY].audit_id,
            audits[CANDIDATE_C_KEY].audit_id,
        ),
        kernel_dependencies_index_id=dependencies.dependencies_index_id,
        premise_ids=tuple(item.premise_id for item in premises),
        overfit_control_id=overfit_control.control_id,
        evaluation_ids=tuple(item.evaluation_id for item in evaluations),
        comparison_id=comparison.comparison_id,
        decision_id=decision.decision_id,
        decision_status=decision.status,
        notebook_plan_id=notebook_plan.notebook_plan_id,
        notebook_plan_content_hash=notebook_plan.content_hash,
        notebook_data_sha256=rendered.data_sha256,
        source_notebook_sha256=hashlib.sha256(rendered.source_bytes).hexdigest(),
        executed_notebook_sha256=execution.executed_sha256,
        canonical_executed_sha256=execution.canonical_sha256,
        execution_record_id=execution.record.execution_record_id,
        execution_record_sha256=execution.record.content_hash,
        execution_status="succeeded",
        kernel_name=execution.record.kernel_name,
        cells_executed=execution.record.cells_executed,
        cell_counts=NotebookCellCounts(total=len(cells), markdown=markdown, code=code),
        cells=cells,
        execution_counts=execution_counts,
        dependency_graph_id=graph.graph_id,
        invalidation_projection_id=invalidation.projection_id,
        invalidation_status=invalidation.status,
        accepted_math01_report_sha256=accepted["artifacts/math01/report.json"],
        accepted_r3_sha256=accepted["artifacts/math01-r3/interface-baseline.json"],
        accepted_r4_sha256=accepted["artifacts/math01-r4/statement-alignment.json"],
        historical_claim_id=target.historical_claim_id,
        historical_claim_fingerprint=target.historical_claim_fingerprint,
        limitations=(
            "The historical Euclid claim remains not_evaluated.",
            "No repair candidate is selected or accepted.",
            "Candidate C is rejected as vacuous despite kernel acceptance.",
        ),
        provenance=(
            f"plan:{plan.plan_id}",
            f"target:{target.target_reference_id}",
            "classification:counterexample-guided-repair-qualification",
        ),
        generated_at=generated_at,
    )


def _report(build: RepairBuild) -> str:
    index = build.index
    plan = build.plan
    target = build.target
    lines = [
        "# MATH-VAL01-P7 counterexample-guided repair report",
        "",
        "This report is a projection of P7 records. It records mathematical "
        "qualification separately from project or author acceptance.",
        "",
        "## Identity",
        "",
        f"- Investigation: `{plan.investigation_id}`",
        f"- Plan: `{plan.plan_id}`",
        f"- Target reference: `{target.target_reference_id}`",
        f"- Target claim: `{target.target_claim_id}@{target.target_claim_version}`",
        f"- Target dossier: `{index.target_dossier_id}`",
        f"- P6 index: `{index.p6_index_id}`",
        f"- P6 canonical notebook: `{index.p6_canonical_executed_sha256}`",
        f"- P7 index: `{index.index_id}`",
        "",
        "## P6 gate",
        "",
        f"- P6 plan: `{index.p6_plan_id}`",
        f"- P6 reconstruction: `{index.p6_reconstruction_id}`",
        f"- P6 kernel audit: `{index.p6_kernel_audit_id}`",
        f"- Historical conclusion: `{index.historical_conclusion}`",
        "",
        "## Candidates",
        "",
        "| Candidate | Claim | Repair kind | Domain | Conclusion | Eligibility |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    by_key = {
        item.candidate_key: (item, evaluation)
        for item, evaluation in zip(build.proposals, build.evaluations, strict=True)
    }
    for key in (CANDIDATE_A_KEY, CANDIDATE_B_KEY, CANDIDATE_C_KEY):
        proposal, evaluation = by_key[key]
        entry = next(item for item in build.comparison.entries if item.candidate_key == key)
        lines.append(
            f"| `{key}` | `{proposal.candidate_claim_id}@"
            f"{proposal.candidate_claim_version}` | `{proposal.repair_kind}` | "
            f"`{entry.domain}` | `{entry.conclusion}` | "
            f"`{evaluation.repair_eligibility}` |"
        )
    lines.extend(
        [
            "",
            "## Premise satisfiability and non-vacuity",
            "",
            "| Candidate | Premise | Witness/result | Non-vacuity |",
            "| --- | --- | --- | --- |",
        ]
    )
    for premise in build.premises:
        evaluation = next(
            item for item in build.evaluations if item.candidate_key == premise.candidate_key
        )
        evidence = (
            ", ".join(f"{key}={value}" for key, value in premise.witness.items())
            if premise.witness
            else ", ".join(premise.result_ids) or "no extra premise"
        )
        lines.append(
            f"| `{premise.candidate_key}` | `{premise.standing}` | "
            f"{_safe_inline(evidence)} | `{evaluation.non_vacuity_standing}` |"
        )
    lines.extend(
        [
            "",
            "## Overfitting control",
            "",
            f"- Control: `{build.overfit_control.control_id}`",
            f"- Excluded condition: `{build.overfit_control.excluded_condition}`",
            f"- Excluded witness residual: `{build.overfit_control.excluded_witness.residual}`",
            f"- Second witness dot: `{build.overfit_control.second_witness.dot}`",
            f"- Second witness residual: `{build.overfit_control.second_witness.residual}`",
            "",
            "## Evidence",
            "",
            "| Result | System | Status | Execution | Summary |",
            "| --- | --- | --- | --- | --- |",
        ]
    )
    for result in build.p2_report.results:
        lines.append(
            f"| `{result.result_id}` | `{result.system}` | `{result.status.value}` | "
            f"`{result.execution_status.value}` | {_safe_inline(result.summary)} |"
        )
    lines.extend(
        [
            "",
            "## Kernel audits",
            "",
            "| Candidate | System | Status | Axioms | Return code |",
            "| --- | --- | --- | --- | --- |",
        ]
    )
    for key in (CANDIDATE_B_KEY, CANDIDATE_C_KEY):
        audit = build.audits[key]
        for system in audit.systems:
            lines.append(
                f"| `{key}` | `{system.system}` | `{system.status}` / "
                f"`{system.axiom_status}` | "
                f"{_safe_inline(', '.join(system.axioms) or 'none')} | "
                f"{system.returncode} |"
            )
    lines.extend(
        [
            "",
            "## Decision",
            "",
            f"- Status: `{build.decision.status}`",
            f"- Selected proposal: `{build.decision.selected_proposal_id}`",
            f"- Project acceptance: `{build.decision.project_acceptance}`",
            f"- Author acceptance: `{build.decision.author_acceptance}`",
            f"- Publisher acceptance: `{build.decision.publisher_acceptance}`",
            "",
            "Both mathematically qualified candidates remain unselected. "
            "Candidate C remains visible as a rejected vacuous control.",
            "",
            "## Notebook",
            "",
            f"- Plan: `{index.notebook_plan_id}`",
            f"- Data SHA-256: `{index.notebook_data_sha256}`",
            f"- Source notebook SHA-256: `{index.source_notebook_sha256}`",
            f"- Executed notebook SHA-256: `{index.executed_notebook_sha256}`",
            f"- Canonical executed SHA-256: `{index.canonical_executed_sha256}`",
            f"- Execution record: `{index.execution_record_id}`",
            f"- Cells: {index.cell_counts.total} "
            f"({index.cell_counts.markdown} Markdown, "
            f"{index.cell_counts.code} code)",
            "",
            "## Execution counts",
            "",
            f"- P2 adapter executions: {index.execution_counts.p2_adapter_executions}",
            f"- P2 SymPy: {index.execution_counts.p2_sympy_executions}",
            f"- P2 Z3: {index.execution_counts.p2_z3_executions}",
            f"- P2 Lean: {index.execution_counts.p2_lean_executions}",
            f"- P2 Rocq: {index.execution_counts.p2_rocq_executions}",
            f"- Dossiers: {index.execution_counts.dossier_adapter_executions}",
            f"- Notebook: {index.execution_counts.notebook_adapter_executions}",
            f"- Kernel audit: {index.execution_counts.kernel_audit_executions}",
            "",
            "## Accepted artifacts",
            "",
            f"- `artifacts/math01/report.json`: `{index.accepted_math01_report_sha256}`",
            f"- `artifacts/math01-r3/interface-baseline.json`: `{index.accepted_r3_sha256}`",
            f"- `artifacts/math01-r4/statement-alignment.json`: `{index.accepted_r4_sha256}`",
            "",
            "## Limitations",
            "",
            *(f"- {_safe_inline(item)}" for item in index.limitations),
            "",
        ]
    )
    return "\n".join(lines)


def _load_p6_bundle(
    repo_root: Path,
    p6_bundle: Path,
    plan: RepairPlan,
    *,
    reexecute: bool,
):
    p6 = p6_bundle if p6_bundle.is_absolute() else repo_root / p6_bundle
    p6 = p6.resolve()
    if not p6.is_dir():
        raise RepairOutputError(f"P6 bundle does not exist: {p6}")
    try:
        p6_index = verify_reconstruction_bundle(
            repo_root,
            p6,
            plan_path=Path(plan.p6.p6_plan_path),
            reexecute=reexecute,
        )
    except ValueError as exc:
        raise RepairOutputError(f"P6 bundle verification failed: {exc}") from exc
    if p6_index.index_id != plan.p6.p6_index_id:
        raise RepairOutputError("P6 index does not match the plan")
    if p6_index.canonical_executed_sha256 != plan.p6.p6_canonical_executed_sha256:
        raise RepairOutputError("P6 canonical notebook hash does not match the plan")
    if p6_index.plan_id != P6_PLAN_ID:
        raise RepairOutputError("P6 plan ID changed")
    if p6_index.reconstruction_id != P6_RECONSTRUCTION_ID:
        raise RepairOutputError("P6 reconstruction changed")
    if p6_index.kernel_statement_audit_id != P6_KERNEL_AUDIT_ID:
        raise RepairOutputError("P6 kernel audit changed")
    if p6_index.historical_conclusion is not ConclusionStatus.NOT_EVALUATED:
        raise RepairOutputError("P6 historical conclusion was upgraded")
    p6_report = _read_model(p6 / "execution" / "report.json", QualificationReport, "P6 report")
    target_dossier = _read_model(
        p6 / "dossiers" / "dossiers" / "pythagorean-all-triangles.dossier.json",
        ValidationDossier,
        "P6 target dossier",
    )
    modern_dossier = _read_model(
        p6 / "dossiers" / "dossiers" / "pythagorean-coordinate.dossier.json",
        ValidationDossier,
        "P6 modern dossier",
    )
    historical_dossier = _read_model(
        p6 / "historical" / "dossier.json",
        ValidationDossier,
        "P6 historical dossier",
    )
    kernel_audit = _read_model(
        p6 / "statement-audits" / "kernel-statement-audit.json",
        KernelStatementAudit,
        "P6 kernel audit",
    )
    if (
        target_dossier.dossier_id != P6_TARGET_DOSSIER_ID
        or target_dossier.conclusion.status is not ConclusionStatus.REFUTED_BY_VALID_COUNTEREXAMPLE
    ):
        raise RepairOutputError("P6 target dossier is not the expected refutation")
    if (
        modern_dossier.dossier_id != P6_MODERN_DOSSIER_ID
        or modern_dossier.conclusion.status is not ConclusionStatus.FORMAL_STATEMENT_VERIFIED
    ):
        raise RepairOutputError("P6 modern dossier is not the expected qualification")
    if historical_dossier.conclusion.status is not ConclusionStatus.NOT_EVALUATED:
        raise RepairOutputError("P6 historical dossier was upgraded")
    if historical_dossier.conclusion.claim_fingerprint != (
        "fd0fb38ad870dee2f3e77a0cbcab20e48a8f8701687ea0caae9d56e8b2ca50d4"
    ):
        raise RepairOutputError("P6 historical claim fingerprint changed")
    if kernel_audit.audit_id != P6_KERNEL_AUDIT_ID:
        raise RepairOutputError("P6 kernel audit does not bind the expected ID")
    return (
        p6_index,
        p6_report,
        target_dossier,
        modern_dossier,
        historical_dossier,
        kernel_audit,
    )


def validate_repair_plan(repo_root: Path, plan_path: Path) -> RepairPlan:
    repo_root = repo_root.resolve()
    path = plan_path if plan_path.is_absolute() else repo_root / plan_path
    plan = load_repair_plan(path)
    target, proposals = _load_plan_records(repo_root, plan)

    target_file = repo_root / target.target_claim_path
    if not target_file.is_file():
        raise RepairOutputError("target claim file is missing")
    if sha256_file(target_file, normalize_lf=True) != target.target_claim_sha256:
        raise RepairOutputError("target claim file hash mismatch")
    target_from_file = _read_model(target_file, Claim, "target claim")
    if target_from_file != target.target_claim:
        raise RepairOutputError("target reference does not embed the committed target claim")

    historical = _read_model(repo_root / plan.p6.historical_claim_path, Claim, "historical claim")
    if (
        historical.claim_id != "euclid-elements-i47"
        or historical.version != "2.0.0"
        or historical.fingerprint != plan.p6.historical_claim_fingerprint
    ):
        raise RepairOutputError("historical P5 claim identity changed")
    modern = _read_model(repo_root / plan.p6.modern_claim_path, Claim, "P6 modern claim")
    if modern.fingerprint != plan.p6.modern_claim_fingerprint:
        raise RepairOutputError("P6 modern claim fingerprint changed")
    if proposals[CANDIDATE_A_KEY].candidate_claim != modern:
        raise RepairOutputError("Candidate A does not reuse the exact P6 modern claim")
    from math_engine.reconstruction import load_reconstruction_plan

    p6_plan = load_reconstruction_plan(repo_root / plan.p6.p6_plan_path)
    if p6_plan.plan_id != P6_PLAN_ID:
        raise RepairOutputError("committed P6 plan identity changed")

    manifest = load_case_manifest(repo_root / plan.case_manifest_path)
    if manifest.manifest_id != plan.expected_case_manifest_id:
        raise RepairOutputError("P7 case manifest ID does not match the plan")
    if len(manifest.claims) != 4:
        raise RepairOutputError("P7 case manifest must contain four claims")
    by_claim_id = {claim.expected_claim_id: claim for claim in manifest.claims}
    for proposal in proposals.values():
        case = by_claim_id.get(proposal.candidate_claim.claim_id)
        if case is None:
            raise RepairOutputError(f"case manifest is missing {proposal.candidate_claim.claim_id}")
        if case.expected_claim_fingerprint != proposal.candidate_claim.fingerprint:
            raise RepairOutputError("case manifest candidate fingerprint mismatch")
        claim_path = repo_root / case.claim_path
        claim = _read_model(claim_path, Claim, "P7 candidate claim")
        if claim != proposal.candidate_claim:
            raise RepairOutputError("case claim file differs from the proposal")
    control_case = by_claim_id.get("pythagorean-dot-not-one-overfit-2d")
    if control_case is None:
        raise RepairOutputError("overfitting control claim is missing")
    control_claim = _read_model(
        repo_root / control_case.claim_path, Claim, "overfitting control claim"
    )
    if control_claim.fingerprint != control_case.expected_claim_fingerprint:
        raise RepairOutputError("overfitting control claim fingerprint mismatch")
    if len(manifest.execution_order) != 11:
        raise RepairOutputError("P7 case manifest must execute eleven checks")

    dossier_plan = load_dossier_plan(repo_root / plan.dossier_plan_path)
    if dossier_plan.plan_id != plan.expected_dossier_plan_id:
        raise RepairOutputError("P7 dossier plan ID does not match the plan")
    if set(dossier_plan.dossier_order) != {
        "candidate-b-conclusion",
        "candidate-c-vacuous",
    }:
        raise RepairOutputError("P7 dossier plan must contain B and C only")
    for case in dossier_plan.cases:
        proposal = proposals[
            CANDIDATE_B_KEY if case.case_id == "candidate-b-conclusion" else CANDIDATE_C_KEY
        ]
        if case.expected_claim_fingerprint != proposal.candidate_claim.fingerprint:
            raise RepairOutputError("P7 dossier plan claim fingerprint mismatch")
    notebook_plan = load_repair_notebook_plan(repo_root / plan.notebook_plan_path)
    if notebook_plan.notebook_plan_id != plan.expected_notebook_plan_id:
        raise RepairOutputError("P7 notebook plan ID does not match the plan")
    if notebook_plan.investigation_id != plan.investigation_id:
        raise RepairOutputError("P7 notebook investigation mismatch")

    expected_audits = {
        (CANDIDATE_B_KEY, "lean4"),
        (CANDIDATE_B_KEY, "rocq"),
        (CANDIDATE_C_KEY, "lean4"),
        (CANDIDATE_C_KEY, "rocq"),
    }
    if {(item.candidate_key, item.system) for item in plan.formal_audits} != expected_audits:
        raise RepairOutputError("P7 formal audit bindings are incomplete")
    for binding in plan.formal_audits:
        source = repo_root / binding.proof_source_path
        if not source.is_file():
            raise RepairOutputError(f"P7 formal source is missing: {binding.proof_source_path}")
        if normalized_sha256(source) != binding.proof_source_sha256:
            raise RepairOutputError("P7 formal source hash changed")
        if not binding.expected_axioms:
            raise RepairOutputError("P7 formal audit must pin an axiom baseline")
        text = source.read_text(encoding="utf-8")
        if re.search(r"(?m)^\s*axiom\b", text) or re.search(r"\bsorry\b", text):
            raise RepairOutputError("P7 Lean source contains a placeholder or axiom")
        if re.search(r"(?m)^\s*Axiom\b", text) or re.search(r"\bAdmitted\s*\.", text):
            raise RepairOutputError("P7 Rocq source contains a placeholder or axiom")
    from math_engine.dossier_pipeline import load_plan_context

    load_plan_context(repo_root, dossier_plan)
    _accepted_hashes(repo_root)
    return plan


def _write_canonical(path: Path, value) -> None:
    path.write_bytes(_json_bytes(value))


def _stage(
    staged: Path,
    *,
    repo_root: Path,
    build: RepairBuild,
    notebook_plan: RepairNotebookPlan,
) -> None:
    staged.mkdir(parents=True, exist_ok=True)
    plan = build.plan
    _write_json(staged / "qualification-plan.snapshot.json", plan)
    _write_json(staged / "target-reference.json", build.target)
    _write_json(staged / "target-counterexample.json", build.target.counterexample)
    for proposal in build.proposals:
        _write_json(staged / "repair-proposals" / f"{proposal.candidate_key}.json", proposal)
        _write_json(
            staged / "semantic-deltas" / f"{proposal.candidate_key}.json",
            proposal.semantic_delta,
        )
    _write_json(
        staged / "candidate-claims" / "candidate-a.json", build.proposals[0].candidate_claim
    )
    _write_json(
        staged / "candidate-claims" / "candidate-b.json", build.proposals[1].candidate_claim
    )
    _write_json(
        staged / "candidate-claims" / "candidate-c.json", build.proposals[2].candidate_claim
    )
    _write_json(staged / "candidate-claims" / "candidate-overfit.json", build.control_claim)
    _write_json(
        staged / "statement-audits" / f"{CANDIDATE_B_KEY}.json",
        build.audits[CANDIDATE_B_KEY],
    )
    _write_json(
        staged / "statement-audits" / f"{CANDIDATE_C_KEY}.json",
        build.audits[CANDIDATE_C_KEY],
    )
    _write_json(staged / "kernel-dependencies.json", build.dependencies)
    for premise in build.premises:
        _write_json(
            staged / "premise-satisfiability" / f"{premise.candidate_key}.json",
            premise,
        )
    _write_json(staged / "overfit-control.json", build.overfit_control)
    for evaluation in build.evaluations:
        _write_json(
            staged / "repair-evaluations" / f"{evaluation.candidate_key}.json",
            evaluation,
        )
    _write_json(staged / "repair-comparison.json", build.comparison)
    _write_json(staged / "repair-decision.json", build.decision)

    p6 = build.p6_bundle_dir
    _write_json(
        staged / "p6-reference" / "target-dossier.json",
        build.p6_target_dossier,
    )
    _write_json(
        staged / "p6-reference" / "modern-dossier.json",
        build.p6_modern_dossier,
    )
    _write_json(
        staged / "p6-reference" / "kernel-statement-audit.json",
        build.p6_kernel_audit,
    )
    (staged / "p6-reference").mkdir(parents=True, exist_ok=True)
    shutil.copy2(
        p6 / "kernel-dependencies.json", staged / "p6-reference" / "kernel-dependencies.json"
    )
    for result_id in build.target.refutation_result_ids:
        source = p6 / "execution" / "results" / f"{result_id}.json"
        target = staged / "p6-reference" / "refutation-results" / f"{result_id}.json"
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)

    execution = staged / "execution"
    execution.mkdir(parents=True, exist_ok=True)
    for path in sorted(build.p2_bundle_dir.rglob("*")):
        if path.is_file():
            target = execution / path.relative_to(build.p2_bundle_dir)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, target)
    dossier_index = write_dossier_bundle(
        build.p3_build,
        repo_root,
        staged / "dossiers",
        clean=True,
        clock=lambda _: build.p3_index.generated_at,
    )
    if dossier_index != build.p3_index:
        raise RepairOutputError("P7 P3 index changed during staging")
    _write_json(staged / "dependency-graph.json", build.graph)
    _write_json(staged / "invalidation-projection.json", build.invalidation)
    (staged / DATA_FILE).write_bytes(build.rendered.data_bytes)
    (staged / notebook_plan.output_filename).write_bytes(build.rendered.source_bytes)
    executed_name = f"{Path(notebook_plan.output_filename).stem}.executed.ipynb"
    (staged / executed_name).write_bytes(build.execution.executed_bytes)
    _write_json(staged / "notebook-execution.json", build.execution.record)
    _write_json(staged / "qualification-index.json", build.index)
    (staged / "qualification-report.md").write_bytes(_report(build).encode("utf-8"))
    owner = RepairBundleOwner(
        owned_files=_p7_expected_files(
            plan=plan,
            notebook_plan=notebook_plan,
            p2_report=build.p2_report,
            p2_manifest=build.p2_manifest,
            p3_index=build.p3_index,
            dossier_plan=load_dossier_plan(repo_root / plan.dossier_plan_path),
            dossiers=build.p3_build.cases,
            proposals=build.proposals,
            target=build.target,
        )
    )
    _write_json(staged / OWNER_FILE, owner)


def _clean(output: Path, plan: RepairPlan, notebook_plan: RepairNotebookPlan) -> None:
    if not output.is_dir():
        return
    owner_path = output / OWNER_FILE
    known_roots = (
        "execution",
        "dossiers",
        "repair-proposals",
        "candidate-claims",
        "semantic-deltas",
        "statement-audits",
        "premise-satisfiability",
        "repair-evaluations",
        "p6-reference",
    )
    if owner_path.is_file():
        owner = _read_model(owner_path, RepairBundleOwner, "P7 owner manifest")
        for relative in owner.owned_files:
            candidate = (output / safe_relative_path(relative)).resolve()
            root = output.resolve()
            if candidate != root and root not in candidate.parents:
                raise RepairOutputError("P7 owned file escapes the bundle")
            if candidate.is_file():
                candidate.unlink()
    else:
        if any((output / item).is_dir() for item in known_roots):
            raise RepairOutputError(
                "refusing to clean an unowned P7 bundle with evidence subdirectories"
            )
    for name in (*P7_ROOT_FILES, "overfit-control.json"):
        (output / name).unlink(missing_ok=True)
    (output / notebook_plan.output_filename).unlink(missing_ok=True)
    (output / f"{Path(notebook_plan.output_filename).stem}.executed.ipynb").unlink(missing_ok=True)
    owner_path.unlink(missing_ok=True)
    for item in known_roots:
        _remove_empty_directories(output / item)
    with contextlib.suppress(OSError):
        output.rmdir()


def _publish(
    staged: Path,
    output: Path,
    *,
    plan: RepairPlan,
    notebook_plan: RepairNotebookPlan,
    clean: bool,
) -> None:
    output.parent.mkdir(parents=True, exist_ok=True)
    if clean:
        _clean(output, plan, notebook_plan)
    else:
        (output / OWNER_FILE).unlink(missing_ok=True)
        (output / "qualification-index.json").unlink(missing_ok=True)
    output.mkdir(parents=True, exist_ok=True)
    files = sorted(path for path in staged.rglob("*") if path.is_file())
    ordered = [
        path
        for path in files
        if path.name not in {"qualification-index.json", "qualification-report.md", OWNER_FILE}
    ]
    ordered.extend(path for path in files if path.name == "qualification-report.md")
    ordered.extend(path for path in files if path.name == "qualification-index.json")
    ordered.extend(path for path in files if path.name == OWNER_FILE)
    copied: list[Path] = []
    try:
        for path in ordered:
            target = output / path.relative_to(staged)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, target)
            copied.append(target)
    except Exception:
        for path in copied:
            with contextlib.suppress(OSError):
                path.unlink()
        raise


def _stdout_lines(notebook) -> tuple[str, ...]:
    lines: list[str] = []
    for cell in notebook.cells:
        if cell.cell_type != "code" or cell.metadata.get("p4_role") != "summary":
            continue
        for output in cell.outputs:
            if output.output_type == "stream" and output.name == "stdout":
                lines.extend(str(output.text).splitlines())
    return tuple(lines)


def _expected_summary(projection: RepairNotebookProjection) -> tuple[str, ...]:
    lines: list[str] = []
    for evaluation in projection.evaluations:
        lines.append(
            f"candidate: {evaluation.candidate_key} | "
            f"{evaluation.mathematical_conclusion.value} | "
            f"{evaluation.premise_satisfiability} | "
            f"{evaluation.non_vacuity_standing} | "
            f"{evaluation.repair_eligibility}"
        )
    counts = projection.execution_counts
    lines.extend(
        [
            f"decision: {projection.decision.status}",
            f"selected: {projection.decision.selected_proposal_id}",
            f"p2-adapter-executions: {counts.p2_adapter_executions}",
            f"dossier-adapter-executions: {counts.dossier_adapter_executions}",
            f"notebook-adapter-executions: {counts.notebook_adapter_executions}",
        ]
    )
    return tuple(lines)


def build_repair_bundle(
    repo_root: Path,
    plan_path: Path,
    p6_bundle: Path,
    output_dir: Path,
    *,
    clean: bool = False,
    clock=datetime.now,
) -> RepairBuild:
    repo_root = repo_root.resolve()
    plan = validate_repair_plan(repo_root, plan_path)
    target, proposals = _load_plan_records(repo_root, plan)
    p6 = p6_bundle if p6_bundle.is_absolute() else repo_root / p6_bundle
    p6 = p6.resolve()
    (
        p6_index,
        p6_report,
        p6_target_dossier,
        p6_modern_dossier,
        _p6_historical_dossier,
        p6_kernel_audit,
    ) = _load_p6_bundle(repo_root, p6, plan, reexecute=False)
    if target.target_dossier_id != p6_target_dossier.dossier_id:
        raise RepairOutputError("target dossier changed")
    if target.p6_modern_dossier_id != p6_modern_dossier.dossier_id:
        raise RepairOutputError("P6 modern dossier changed")
    if target.p6_kernel_audit_id != p6_kernel_audit.audit_id:
        raise RepairOutputError("P6 kernel audit changed")
    for result_id in target.refutation_result_ids:
        matches = [item for item in p6_report.results if item.result_id == result_id]
        if len(matches) != 1:
            raise RepairOutputError(f"P6 refutation result is missing: {result_id}")
        if matches[0].status.value != "refuted_by_valid_counterexample":
            raise RepairOutputError(f"P6 refutation result is not valid: {result_id}")
    dossier_plan = load_dossier_plan(repo_root / plan.dossier_plan_path)
    notebook_plan = load_repair_notebook_plan(repo_root / plan.notebook_plan_path)
    output = _ensure_output(repo_root, output_dir, p6)
    output.parent.mkdir(parents=True, exist_ok=True)
    execution_dir = Path(tempfile.mkdtemp(prefix=".p7-exec-", dir=output.parent))
    staged: Path | None = None
    try:
        case_result = run_case(
            repo_root,
            Path(plan.case_manifest_path),
            execution_dir,
            clean=True,
            clock=clock,
        )
        p2_report = case_result.report
        p2_manifest = case_result.manifest
        p2_execution_map = case_result.execution_map
        if len(p2_report.results) != 11:
            raise RepairOutputError("P7 case run did not execute eleven checks")
        if {item.system for item in p2_report.capabilities} != {
            "sympy",
            "z3",
            "lean4",
            "rocq",
        }:
            raise RepairOutputError("P7 case run lacks a required system")
        if not all(item.available for item in p2_report.capabilities):
            raise RepairOutputError("P7 requires every declared system")
        p3_build = build_dossiers(
            repo_root,
            dossier_plan,
            execution_dir,
            include_execution_artifacts=False,
            stable_execution_provenance=True,
        )
        p3_index = build_dossier_index(p3_build, generated_at=clock(UTC))
        dossiers = {item.context.case.case_id: item.dossier for item in p3_build.cases}
        if dossiers["candidate-b-conclusion"].conclusion.status is not (
            ConclusionStatus.FORMAL_STATEMENT_VERIFIED
        ):
            raise RepairOutputError("Candidate B dossier did not reach formal verification")
        if dossiers["candidate-c-vacuous"].conclusion.status is not (
            ConclusionStatus.FORMAL_STATEMENT_VERIFIED
        ):
            raise RepairOutputError("Candidate C implication was not formally verified")
        control_claim = next(
            item
            for item in p2_report.claims
            if item.claim_id == "pythagorean-dot-not-one-overfit-2d"
        )
        audits: dict[str, RepairKernelStatementAudit] = {}
        dependencies_records = []
        for key, claim_id in (
            (CANDIDATE_B_KEY, "squared-distance-decomposition-2d"),
            (CANDIDATE_C_KEY, "pythagorean-vacuous-premise-2d"),
        ):
            claim = next(item for item in p2_report.claims if item.claim_id == claim_id)
            try:
                audit, deps = build_candidate_kernel_audit(repo_root, plan, claim, p2_report, key)
            except RepairAuditError as exc:
                raise RepairOutputError(str(exc)) from exc
            if audit.status != "structurally_aligned":
                raise RepairOutputError(f"{key} kernel audit is not aligned")
            if any(system.axiom_status != "verified" for system in audit.systems):
                raise RepairOutputError(f"{key} axiom baseline is not verified")
            audits[key] = audit
            dependencies_records.append(deps)
        dependencies = RepairKernelDependenciesIndex(
            dependencies_index_id="",
            dependencies=tuple(dependencies_records),
        )
        try:
            premises, evaluations, overfit_control, comparison, decision = build_repair_evaluations(
                target=target,
                proposals=proposals,
                p6_report=p6_report,
                p6_target_dossier=p6_target_dossier,
                p6_modern_dossier=p6_modern_dossier,
                p6_kernel_audit=p6_kernel_audit,
                p7_report=p2_report,
                p7_dossiers=dossiers,
                p7_audits=audits,
            )
        except RepairEvaluationError as exc:
            raise RepairOutputError(str(exc)) from exc
        if evaluations[2].repair_eligibility != "rejected_vacuous":
            raise RepairOutputError("Candidate C was not rejected as vacuous")
        graph = _build_graph(
            plan=plan,
            target=target,
            proposals=tuple(
                proposals[key] for key in (CANDIDATE_A_KEY, CANDIDATE_B_KEY, CANDIDATE_C_KEY)
            ),
            p6_index=p6_index,
            p6_target_dossier=p6_target_dossier,
            p6_modern_dossier=p6_modern_dossier,
            dossiers=dossiers,
            audits=audits,
            dependencies=dependencies,
            premises=premises,
            overfit_control=overfit_control,
            evaluations=evaluations,
            comparison=comparison,
            decision=decision,
            notebook_id=notebook_plan.notebook_plan_id,
            p2_report=p2_report,
        )
        invalidation = compute_invalidation(graph, ())
        execution_counts = _execution_counts(p2_report)
        projection = _build_projection(
            plan=plan,
            notebook_plan=notebook_plan,
            target=target,
            proposals=tuple(
                proposals[key] for key in (CANDIDATE_A_KEY, CANDIDATE_B_KEY, CANDIDATE_C_KEY)
            ),
            premises=premises,
            p6_target_dossier=p6_target_dossier,
            p6_modern_dossier=p6_modern_dossier,
            dossiers=dossiers,
            audits=audits,
            dependencies=dependencies,
            overfit_control=overfit_control,
            evaluations=evaluations,
            comparison=comparison,
            decision=decision,
            p7_report=p2_report,
            graph=graph,
            invalidation=invalidation,
            execution_counts=execution_counts,
        )
        rendered = render_repair_notebook(notebook_plan, projection)
        second = render_repair_notebook(notebook_plan, projection)
        if rendered.source_bytes != second.source_bytes:
            raise RepairOutputError("P7 notebook rendering is not deterministic")
        with tempfile.TemporaryDirectory(prefix="math-p7-exec-") as directory:
            workdir = Path(directory)
            (workdir / DATA_FILE).write_bytes(rendered.data_bytes)
            try:
                execution = execute_notebook(
                    notebook_plan,
                    rendered.source_bytes,
                    workdir,
                    data_filename=DATA_FILE,
                )
            except NotebookExecutionError as exc:
                raise RepairOutputError(str(exc)) from exc
        index = _build_index(
            repo_root=repo_root,
            plan=plan,
            notebook_plan=notebook_plan,
            target=target,
            proposals=tuple(
                proposals[key] for key in (CANDIDATE_A_KEY, CANDIDATE_B_KEY, CANDIDATE_C_KEY)
            ),
            p6_index=p6_index,
            p6_target_dossier=p6_target_dossier,
            p6_modern_dossier=p6_modern_dossier,
            p2_report=p2_report,
            p2_execution_map=p2_execution_map,
            p2_report_sha256=sha256_file(execution_dir / "report.json", normalize_lf=True),
            p3_plan=dossier_plan,
            p3_index=p3_index,
            dossiers=dossiers,
            audits=audits,
            dependencies=dependencies,
            premises=premises,
            overfit_control=overfit_control,
            evaluations=evaluations,
            comparison=comparison,
            decision=decision,
            rendered=rendered,
            execution=execution,
            execution_counts=execution_counts,
            graph=graph,
            invalidation=invalidation,
            accepted=_accepted_hashes(repo_root),
            generated_at=clock(UTC),
        )
        build = RepairBuild(
            plan=plan,
            target=target,
            proposals=tuple(
                proposals[key] for key in (CANDIDATE_A_KEY, CANDIDATE_B_KEY, CANDIDATE_C_KEY)
            ),
            p6_index=p6_index,
            p6_report=p6_report,
            p6_target_dossier=p6_target_dossier,
            p6_modern_dossier=p6_modern_dossier,
            p6_kernel_audit=p6_kernel_audit,
            p2_report=p2_report,
            p2_manifest=p2_manifest,
            p2_execution_map=p2_execution_map,
            p2_bundle_dir=execution_dir,
            p6_bundle_dir=p6,
            control_claim=control_claim,
            p3_build=p3_build,
            p3_index=p3_index,
            dossiers=dossiers,
            audits=audits,
            dependencies=dependencies,
            premises=premises,
            evaluations=evaluations,
            overfit_control=overfit_control,
            comparison=comparison,
            decision=decision,
            graph=graph,
            invalidation=invalidation,
            projection=projection,
            rendered=rendered,
            execution=execution,
            index=index,
        )
        staged = Path(tempfile.mkdtemp(prefix=".p7-stage-", dir=output.parent))
        _stage(staged, repo_root=repo_root, build=build, notebook_plan=notebook_plan)
        verify_repair_bundle(
            repo_root,
            staged,
            plan_path=plan_path,
            p6_bundle=p6,
            reexecute=False,
        )
        _publish(
            staged,
            output,
            plan=plan,
            notebook_plan=notebook_plan,
            clean=clean,
        )
        verify_repair_bundle(
            repo_root,
            output,
            plan_path=plan_path,
            p6_bundle=p6,
            reexecute=False,
        )
    finally:
        shutil.rmtree(execution_dir, ignore_errors=True)
        if staged is not None:
            shutil.rmtree(staged, ignore_errors=True)
    return build


def verify_repair_bundle(
    repo_root: Path,
    bundle_dir: Path,
    *,
    plan_path: Path,
    p6_bundle: Path,
    reexecute: bool = True,
) -> RepairQualificationIndex:
    repo_root = repo_root.resolve()
    path = bundle_dir if bundle_dir.is_absolute() else repo_root / bundle_dir
    path = path.resolve()
    if path == repo_root or repo_root not in path.parents:
        raise RepairOutputError("P7 bundle must be inside the repository")
    if not path.is_dir():
        raise RepairOutputError("P7 bundle does not exist")
    plan = validate_repair_plan(repo_root, plan_path)
    target, proposals = _load_plan_records(repo_root, plan)
    p6 = p6_bundle if p6_bundle.is_absolute() else repo_root / p6_bundle
    p6 = p6.resolve()
    (
        p6_index,
        p6_report,
        p6_target_dossier,
        p6_modern_dossier,
        _p6_historical_dossier,
        p6_kernel_audit,
    ) = _load_p6_bundle(repo_root, p6, plan, reexecute=False)
    for name in (*P7_ROOT_FILES, OWNER_FILE):
        if not (path / name).is_file():
            raise RepairOutputError(f"P7 bundle is missing {name}")
    snapshot = _read_model(
        path / "qualification-plan.snapshot.json", RepairPlan, "P7 plan snapshot"
    )
    if snapshot != plan:
        raise RepairOutputError("P7 plan snapshot differs from the committed plan")
    stored_target = _read_model(
        path / "target-reference.json", RepairTargetReference, "P7 target reference"
    )
    if stored_target != target:
        raise RepairOutputError("P7 target reference differs from the committed input")
    stored_proposals = {}
    for proposal in proposals.values():
        stored = _read_model(
            path / "repair-proposals" / f"{proposal.candidate_key}.json",
            ClaimRepairProposal,
            "P7 repair proposal",
        )
        if stored != proposal:
            raise RepairOutputError("P7 proposal differs from the committed input")
        stored_proposals[proposal.candidate_key] = stored
        stored_delta = _read_model(
            path / "semantic-deltas" / f"{proposal.candidate_key}.json",
            proposal.semantic_delta.__class__,
            "P7 semantic delta",
        )
        if stored_delta != proposal.semantic_delta:
            raise RepairOutputError("P7 semantic delta differs from the proposal")
    for relative, expected_claim in {
        "candidate-claims/candidate-a.json": proposals[CANDIDATE_A_KEY].candidate_claim,
        "candidate-claims/candidate-b.json": proposals[CANDIDATE_B_KEY].candidate_claim,
        "candidate-claims/candidate-c.json": proposals[CANDIDATE_C_KEY].candidate_claim,
    }.items():
        stored_claim = _read_model(path / relative, Claim, "P7 candidate claim")
        if stored_claim != expected_claim:
            raise RepairOutputError(f"P7 candidate claim drift: {relative}")
    p2_report, p2_manifest, p2_execution_map = _p2_snapshot(
        repo_root, path / "execution", plan.case_manifest_path
    )
    dossier_plan = load_dossier_plan(repo_root / plan.dossier_plan_path)
    p3_index, p3_build = _p3_snapshot(
        repo_root, path / "dossiers", dossier_plan, path / "execution"
    )
    dossiers = {item.context.case.case_id: item.dossier for item in p3_build.cases}
    control_claim = next(
        item for item in p2_report.claims if item.claim_id == "pythagorean-dot-not-one-overfit-2d"
    )
    stored_control_claim = _read_model(
        path / "candidate-claims" / "candidate-overfit.json",
        Claim,
        "P7 overfitting claim",
    )
    if stored_control_claim != control_claim:
        raise RepairOutputError("P7 overfitting claim drift")
    audits: dict[str, RepairKernelStatementAudit] = {}
    dependencies_records = []
    for key, claim_id in (
        (CANDIDATE_B_KEY, "squared-distance-decomposition-2d"),
        (CANDIDATE_C_KEY, "pythagorean-vacuous-premise-2d"),
    ):
        claim = next(item for item in p2_report.claims if item.claim_id == claim_id)
        try:
            audit, deps = build_candidate_kernel_audit(repo_root, plan, claim, p2_report, key)
        except RepairAuditError as exc:
            raise RepairOutputError(str(exc)) from exc
        audits[key] = audit
        dependencies_records.append(deps)
    dependencies = RepairKernelDependenciesIndex(
        dependencies_index_id="", dependencies=tuple(dependencies_records)
    )
    stored_audits = {
        key: _read_model(
            path / "statement-audits" / f"{key}.json",
            RepairKernelStatementAudit,
            f"P7 {key} audit",
        )
        for key in (CANDIDATE_B_KEY, CANDIDATE_C_KEY)
    }
    if stored_audits != audits:
        raise RepairOutputError("P7 statement audits differ from fresh execution")
    stored_dependencies = _read_model(
        path / "kernel-dependencies.json",
        RepairKernelDependenciesIndex,
        "P7 kernel dependencies",
    )
    if stored_dependencies != dependencies:
        raise RepairOutputError("P7 kernel dependencies differ from fresh execution")
    try:
        premises, evaluations, overfit_control, comparison, decision = build_repair_evaluations(
            target=target,
            proposals=proposals,
            p6_report=p6_report,
            p6_target_dossier=p6_target_dossier,
            p6_modern_dossier=p6_modern_dossier,
            p6_kernel_audit=p6_kernel_audit,
            p7_report=p2_report,
            p7_dossiers=dossiers,
            p7_audits=audits,
        )
    except RepairEvaluationError as exc:
        raise RepairOutputError(str(exc)) from exc
    stored_premises = tuple(
        _read_model(
            path / "premise-satisfiability" / f"{key}.json",
            PremiseSatisfiability,
            f"P7 {key} premise",
        )
        for key in (CANDIDATE_A_KEY, CANDIDATE_B_KEY, CANDIDATE_C_KEY)
    )
    if stored_premises != premises:
        raise RepairOutputError("P7 premise records differ from fresh evaluation")
    stored_evaluations = tuple(
        _read_model(
            path / "repair-evaluations" / f"{key}.json",
            RepairEvaluation,
            f"P7 {key} evaluation",
        )
        for key in (CANDIDATE_A_KEY, CANDIDATE_B_KEY, CANDIDATE_C_KEY)
    )
    if stored_evaluations != evaluations:
        raise RepairOutputError("P7 evaluations differ from fresh evaluation")
    stored_overfit = _read_model(
        path / "overfit-control.json", RepairOverfitControl, "P7 overfit control"
    )
    if stored_overfit != overfit_control:
        raise RepairOutputError("P7 overfitting control differs")
    stored_comparison = _read_model(
        path / "repair-comparison.json", RepairComparison, "P7 comparison"
    )
    if stored_comparison != comparison:
        raise RepairOutputError("P7 comparison differs")
    stored_decision = _read_model(path / "repair-decision.json", RepairDecision, "P7 decision")
    if stored_decision != decision:
        raise RepairOutputError("P7 decision differs")
    graph = _build_graph(
        plan=plan,
        target=target,
        proposals=tuple(
            proposals[key] for key in (CANDIDATE_A_KEY, CANDIDATE_B_KEY, CANDIDATE_C_KEY)
        ),
        p6_index=p6_index,
        p6_target_dossier=p6_target_dossier,
        p6_modern_dossier=p6_modern_dossier,
        dossiers=dossiers,
        audits=audits,
        dependencies=dependencies,
        premises=premises,
        overfit_control=overfit_control,
        evaluations=evaluations,
        comparison=comparison,
        decision=decision,
        notebook_id=load_repair_notebook_plan(repo_root / plan.notebook_plan_path).notebook_plan_id,
        p2_report=p2_report,
    )
    invalidation = compute_invalidation(graph, ())
    stored_graph = _read_model(path / "dependency-graph.json", DependencyGraph, "P7 graph")
    stored_invalidation = _read_model(
        path / "invalidation-projection.json",
        InvalidationProjection,
        "P7 invalidation",
    )
    if stored_graph != graph:
        raise RepairOutputError("P7 dependency graph differs")
    if stored_invalidation != invalidation:
        raise RepairOutputError("P7 invalidation differs")
    counts = _execution_counts(p2_report)
    notebook_plan = load_repair_notebook_plan(repo_root / plan.notebook_plan_path)
    projection = _build_projection(
        plan=plan,
        notebook_plan=notebook_plan,
        target=target,
        proposals=tuple(
            proposals[key] for key in (CANDIDATE_A_KEY, CANDIDATE_B_KEY, CANDIDATE_C_KEY)
        ),
        premises=premises,
        p6_target_dossier=p6_target_dossier,
        p6_modern_dossier=p6_modern_dossier,
        dossiers=dossiers,
        audits=audits,
        dependencies=dependencies,
        overfit_control=overfit_control,
        evaluations=evaluations,
        comparison=comparison,
        decision=decision,
        p7_report=p2_report,
        graph=graph,
        invalidation=invalidation,
        execution_counts=counts,
    )
    stored_projection = _read_model(path / DATA_FILE, RepairNotebookProjection, "P7 notebook data")
    if stored_projection != projection:
        raise RepairOutputError("P7 notebook projection differs from records")
    if (path / DATA_FILE).read_bytes() != projection_bytes(projection):
        raise RepairOutputError("P7 notebook data bytes drift")
    rendered = render_repair_notebook(notebook_plan, projection)
    stored_index = _read_model(
        path / "qualification-index.json",
        RepairQualificationIndex,
        "P7 index",
    )
    record = _read_model(
        path / "notebook-execution.json",
        NotebookExecutionRecord,
        "P7 execution record",
    )
    try:
        import nbformat
    except ImportError as exc:  # pragma: no cover
        raise RepairOutputError("nbformat is unavailable") from exc
    executed_bytes = (
        path / f"{Path(notebook_plan.output_filename).stem}.executed.ipynb"
    ).read_bytes()
    executed_notebook = nbformat.reads(executed_bytes.decode("utf-8"), as_version=4)
    execution = ExecutedNotebook(
        notebook=executed_notebook,
        executed_bytes=executed_bytes,
        executed_sha256=hashlib.sha256(executed_bytes).hexdigest(),
        canonical_sha256=canonical_executed_hash(executed_notebook),
        record=record,
    )
    accepted = _accepted_hashes(repo_root)
    expected_index = _build_index(
        repo_root=repo_root,
        plan=plan,
        notebook_plan=notebook_plan,
        target=target,
        proposals=tuple(
            proposals[key] for key in (CANDIDATE_A_KEY, CANDIDATE_B_KEY, CANDIDATE_C_KEY)
        ),
        p6_index=p6_index,
        p6_target_dossier=p6_target_dossier,
        p6_modern_dossier=p6_modern_dossier,
        p2_report=p2_report,
        p2_execution_map=p2_execution_map,
        p2_report_sha256=sha256_file(path / "execution" / "report.json", normalize_lf=True),
        p3_plan=dossier_plan,
        p3_index=p3_index,
        dossiers=dossiers,
        audits=audits,
        dependencies=dependencies,
        premises=premises,
        overfit_control=overfit_control,
        evaluations=evaluations,
        comparison=comparison,
        decision=decision,
        rendered=rendered,
        execution=execution,
        execution_counts=counts,
        graph=graph,
        invalidation=invalidation,
        accepted=accepted,
        generated_at=stored_index.generated_at,
    )
    if expected_index != stored_index:
        raise RepairOutputError("P7 index does not match recomputed records")
    if (path / "qualification-index.json").read_bytes() != _json_bytes(expected_index):
        raise RepairOutputError("P7 index bytes drift")
    if (path / notebook_plan.output_filename).read_bytes() != rendered.source_bytes:
        raise RepairOutputError("P7 source notebook does not match rendering")
    if (path / "notebook-execution.json").read_bytes() != _json_bytes(record):
        raise RepairOutputError("P7 execution record bytes drift")
    if hashlib.sha256(rendered.source_bytes).hexdigest() != (stored_index.source_notebook_sha256):
        raise RepairOutputError("P7 source notebook hash mismatch")
    if execution.executed_sha256 != stored_index.executed_notebook_sha256:
        raise RepairOutputError("P7 executed notebook hash mismatch")
    if execution.canonical_sha256 != stored_index.canonical_executed_sha256:
        raise RepairOutputError("P7 canonical notebook hash mismatch")
    if record.source_notebook_sha256 != stored_index.source_notebook_sha256:
        raise RepairOutputError("P7 execution source hash mismatch")
    if record.notebook_data_sha256 != stored_index.notebook_data_sha256:
        raise RepairOutputError("P7 execution data hash mismatch")
    if record.executed_notebook_sha256 != stored_index.executed_notebook_sha256:
        raise RepairOutputError("P7 execution output hash mismatch")
    if record.canonical_executed_sha256 != stored_index.canonical_executed_sha256:
        raise RepairOutputError("P7 execution canonical hash mismatch")
    if record.mathematical_adapters_invoked != 0:
        raise RepairOutputError("P7 notebook invoked a mathematical adapter")
    if record.network_used or record.shell_used:
        raise RepairOutputError("P7 notebook used network or shell")
    if record.retries != 0:
        raise RepairOutputError("P7 notebook used a retry")
    source_notebook = nbformat.reads(rendered.source_bytes.decode("utf-8"), as_version=4)
    errors = (*audit_code_cells(source_notebook), *audit_code_cells(executed_notebook))
    if errors:
        raise RepairOutputError("P7 forbidden code-cell operation: " + "; ".join(errors))
    _validate_executed_outputs(source_notebook, executed_notebook)
    if _stdout_lines(executed_notebook) != _expected_summary(projection):
        raise RepairOutputError("P7 executed summary differs from records")
    expected_report = _report(
        RepairBuild(
            plan=plan,
            target=target,
            proposals=tuple(
                proposals[key] for key in (CANDIDATE_A_KEY, CANDIDATE_B_KEY, CANDIDATE_C_KEY)
            ),
            p6_index=p6_index,
            p6_report=p6_report,
            p6_target_dossier=p6_target_dossier,
            p6_modern_dossier=p6_modern_dossier,
            p6_kernel_audit=p6_kernel_audit,
            p2_report=p2_report,
            p2_manifest=p2_manifest,
            p2_execution_map=p2_execution_map,
            p2_bundle_dir=path / "execution",
            p6_bundle_dir=p6,
            control_claim=control_claim,
            p3_build=p3_build,
            p3_index=p3_index,
            dossiers=dossiers,
            audits=audits,
            dependencies=dependencies,
            premises=premises,
            evaluations=evaluations,
            overfit_control=overfit_control,
            comparison=comparison,
            decision=decision,
            graph=graph,
            invalidation=invalidation,
            projection=projection,
            rendered=rendered,
            execution=execution,
            index=stored_index,
        )
    )
    if (path / "qualification-report.md").read_bytes() != expected_report.encode("utf-8"):
        raise RepairOutputError("P7 report does not match records")
    if reexecute:
        with tempfile.TemporaryDirectory(prefix="math-p7-verify-") as directory:
            workdir = Path(directory)
            (workdir / DATA_FILE).write_bytes(rendered.data_bytes)
            try:
                reexecuted = execute_notebook(
                    notebook_plan,
                    rendered.source_bytes,
                    workdir,
                    data_filename=DATA_FILE,
                )
            except NotebookExecutionError as exc:
                raise RepairOutputError(f"P7 notebook re-execution failed: {exc}") from exc
        if reexecuted.canonical_sha256 != stored_index.canonical_executed_sha256:
            raise RepairOutputError("P7 re-execution changed canonical output")
        if _stdout_lines(reexecuted.notebook) != _stdout_lines(executed_notebook):
            raise RepairOutputError("P7 re-execution changed summary output")
    for relative, record_value in {
        "target-counterexample.json": target.counterexample,
        "repair-comparison.json": comparison,
        "repair-decision.json": decision,
        "overfit-control.json": overfit_control,
    }.items():
        if _normalized_bytes(path / relative) != _json_bytes(record_value):
            raise RepairOutputError(f"P7 canonical bytes drift: {relative}")
    for relative, model in {
        "p6-reference/target-dossier.json": p6_target_dossier,
        "p6-reference/modern-dossier.json": p6_modern_dossier,
        "p6-reference/kernel-statement-audit.json": p6_kernel_audit,
    }.items():
        if _normalized_bytes(path / relative) != _json_bytes(model):
            raise RepairOutputError(f"P7 P6 reference drift: {relative}")
    if _normalized_bytes(path / "p6-reference" / "kernel-dependencies.json") != (
        _normalized_bytes(p6 / "kernel-dependencies.json")
    ):
        raise RepairOutputError("P7 P6 dependency reference drift")
    for result_id in target.refutation_result_ids:
        if _normalized_bytes(
            path / "p6-reference" / "refutation-results" / f"{result_id}.json"
        ) != _normalized_bytes(p6 / "execution" / "results" / f"{result_id}.json"):
            raise RepairOutputError(f"P7 {result_id} reference drift")
    expected_files = _p7_expected_files(
        plan=plan,
        notebook_plan=notebook_plan,
        p2_report=p2_report,
        p2_manifest=p2_manifest,
        p3_index=p3_index,
        dossier_plan=dossier_plan,
        dossiers=p3_build.cases,
        proposals=tuple(
            proposals[key] for key in (CANDIDATE_A_KEY, CANDIDATE_B_KEY, CANDIDATE_C_KEY)
        ),
        target=target,
    )
    owner = _read_model(path / OWNER_FILE, RepairBundleOwner, "P7 owner manifest")
    if owner.owned_files != expected_files:
        raise RepairOutputError("P7 owner manifest is not exact")
    for relative in expected_files:
        if not (path / safe_relative_path(relative)).is_file():
            raise RepairOutputError(f"P7 owner file is missing: {relative}")
    if _normalized_bytes(path / OWNER_FILE) != _json_bytes(owner):
        raise RepairOutputError("P7 owner manifest bytes drift")
    return stored_index
