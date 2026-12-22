"""P6 qualification bundle, index, report, and independent verification."""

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
    StatementCorrespondenceStanding,
    compute_invalidation,
)
from math_engine.models import (
    Claim,
    FrozenModel,
    QualificationReport,
)
from math_engine.notebook_execution import (
    ExecutedNotebook,
    NotebookExecutionError,
    NotebookExecutionRecord,
    canonical_executed_hash,
    execute_notebook,
)
from math_engine.notebook_policy import audit_code_cells
from math_engine.notebook_rendering import _fence, _safe_inline
from math_engine.notebook_reporting import (
    NotebookCellCounts,
    NotebookCellRef,
    _validate_executed_outputs,
)
from math_engine.reconstruction import (
    KernelDependencies,
    KernelStatementAudit,
    ReconstructionContract,
    ReconstructionNotebookPlan,
    ReconstructionPlan,
    ReconstructionSourceReference,
    load_reconstruction_notebook_plan,
    load_reconstruction_plan,
)
from math_engine.reconstruction_audit import (
    ReconstructionAuditError,
    build_kernel_statement_audit,
)
from math_engine.reconstruction_notebook import (
    DATA_FILE,
    P6ExecutionCounts,
    ReconstructionNotebookProjection,
    RenderedReconstructionNotebook,
    projection_bytes,
    render_reconstruction_notebook,
)
from math_engine.validation_profiles import CheckClassification

OWNER_FILE = "p6-bundle-owner.json"
P6_ROOT_FILES = (
    "qualification-plan.snapshot.json",
    "source-reference.json",
    "reconstruction-contract.json",
    "historical/dossier.json",
    "statement-audits/kernel-statement-audit.json",
    "kernel-dependencies.json",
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
    "experiments/external/euclid-i47",
)
P5_SOURCE_MANIFEST_ID = (
    "external-source-a2be8b1a50a98dcdb2966d7558eb9a94bf0ba1ce3ecd3061d54a956df65ed258"
)
P5_SOURCE_SPAN_ID = "external-span-3342688e6b4b81e9f392b24e31c23fddb526a482fcf5dfe69cb47f964a482651"
P5_HISTORICAL_CLAIM_ID = "euclid-elements-i47"
P5_HISTORICAL_CLAIM_VERSION = "2.0.0"
P5_HISTORICAL_CLAIM_FINGERPRINT = "fd0fb38ad870dee2f3e77a0cbcab20e48a8f8701687ea0caae9d56e8b2ca50d4"
P5_PARENT_PDF_SHA256 = "79dbcba256dd42f928df7375a642da0cc7d2bdf5353ce0967c5f112f988525a9"
P5_PAGE_CAPTURE_SHA256 = "71e431c773d0f101eb627572e5d19b80c355c319ab653a7bae9f33eb645275b6"
P5_TRANSCRIPTION_SHA256 = "2250259fae6de407199ed7d6b1a2ba03bf778c9a4711bfabf66fcbbf21ace8b6"
P5_NORMALIZED_SHA256 = "775a9f7b7100cc84c7c74b217ee0d6a19a81527790b12f7fcc47cf20413f8c19"
P5_PILOT_PLAN_ID = (
    "external-pilot-plan-de7cd17d1ecaf1fe896f654cbd2a38af30968974d0ac8664c73022e34a83592f"
)
P5_DOSSIER_ID = "dossier-784fdd03ae32cc340d0f513757f9f34231265bc9659f231bc034557d78bea63f"
P6_P2_OWNER = ".p2-bundle-owner.json"
P6_P3_OWNER = ".p3-bundle-owner.json"
ACCEPTED_HASHES = {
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


class ReconstructionOutputError(ValueError):
    """Raised when a P6 bundle is unsafe or inconsistent."""


class ReconstructionBundleOwner(FrozenModel):
    schema_version: Literal["math-p6-bundle-owner-v1"] = "math-p6-bundle-owner-v1"
    owned_files: tuple[str, ...]
    classification: Literal[
        "P6 external theorem reconstruction bundle; qualification projection"
    ] = "P6 external theorem reconstruction bundle; qualification projection"

    @field_validator("owned_files")
    @classmethod
    def _files(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if not value or len(value) != len(set(value)):
            raise ValueError("P6 owner files must be unique and non-empty")
        return tuple(safe_relative_path(item) for item in value)

    @model_validator(mode="after")
    def _sorted(self) -> ReconstructionBundleOwner:
        if self.owned_files != tuple(sorted(self.owned_files)):
            raise ValueError("P6 owner files must be sorted")
        return self


class ReconstructionQualificationIndex(FrozenModel):
    schema_version: Literal["math-p6-qualification-index-v1"] = "math-p6-qualification-index-v1"
    index_id: str = ""
    classification: Literal["external-theorem-reconstruction-qualification"] = (
        "external-theorem-reconstruction-qualification"
    )
    plan_id: str
    plan_content_hash: str
    source_reference_id: str
    source_reference_sha256: str
    reconstruction_id: str
    reconstruction_sha256: str
    historical_claim_id: str
    historical_claim_version: str
    historical_claim_fingerprint: str
    modern_claim_id: str
    modern_claim_version: str
    modern_claim_fingerprint: str
    false_claim_id: str
    false_claim_version: str
    false_claim_fingerprint: str
    upstream_source_fidelity: Literal["not_evaluated"]
    statement_correspondence: StatementCorrespondenceStanding
    reconstruction_standing: Literal["project_authored_interpretation"]
    semantic_equivalence: Literal["not_established"]
    historical_conclusion: ConclusionStatus
    modern_conclusion: ConclusionStatus
    false_conclusion: ConclusionStatus
    historical_dossier_id: str
    historical_dossier_content_hash: str
    modern_dossier_id: str
    modern_dossier_content_hash: str
    false_dossier_id: str
    false_dossier_content_hash: str
    p2_manifest_id: str
    p2_execution_map_id: str
    p2_report_sha256: str
    p3_plan_id: str
    p3_plan_content_hash: str
    p3_index_id: str
    p3_index_content_hash: str
    kernel_statement_audit_id: str
    kernel_statement_audit_status: Literal[
        "structurally_aligned", "partial", "mismatch", "unresolved"
    ]
    kernel_dependencies_id: str
    lean_source_sha256: str
    rocq_source_sha256: str
    lean_axioms: tuple[str, ...]
    rocq_axioms: tuple[str, ...]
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
    execution_counts: P6ExecutionCounts
    dependency_graph_id: str
    invalidation_projection_id: str
    invalidation_status: Literal["current", "stale"]
    accepted_math01_report_sha256: str
    accepted_r3_sha256: str
    accepted_r4_sha256: str
    accepted_artifacts_preserved: Literal["verified"] = "verified"
    limitations: tuple[str, ...] = ()
    provenance: tuple[str, ...] = ()
    generated_at: datetime

    @field_validator(
        "plan_id",
        "source_reference_id",
        "reconstruction_id",
        "historical_claim_id",
        "historical_claim_version",
        "modern_claim_id",
        "modern_claim_version",
        "false_claim_id",
        "false_claim_version",
        "historical_dossier_id",
        "modern_dossier_id",
        "false_dossier_id",
        "p2_manifest_id",
        "p2_execution_map_id",
        "p3_plan_id",
        "p3_index_id",
        "kernel_statement_audit_id",
        "kernel_dependencies_id",
        "notebook_plan_id",
        "execution_record_id",
        "kernel_name",
        "dependency_graph_id",
        "invalidation_projection_id",
    )
    @classmethod
    def _non_empty(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("P6 index identity fields must be non-empty")
        return value

    @field_validator(
        "plan_content_hash",
        "source_reference_sha256",
        "reconstruction_sha256",
        "historical_claim_fingerprint",
        "modern_claim_fingerprint",
        "false_claim_fingerprint",
        "historical_dossier_content_hash",
        "modern_dossier_content_hash",
        "false_dossier_content_hash",
        "p2_report_sha256",
        "p3_plan_content_hash",
        "p3_index_content_hash",
        "lean_source_sha256",
        "rocq_source_sha256",
        "notebook_plan_content_hash",
        "notebook_data_sha256",
        "source_notebook_sha256",
        "executed_notebook_sha256",
        "canonical_executed_sha256",
        "execution_record_sha256",
        "accepted_math01_report_sha256",
        "accepted_r3_sha256",
        "accepted_r4_sha256",
    )
    @classmethod
    def _hash(cls, value: str) -> str:
        if not is_sha256(value):
            raise ValueError("P6 index hashes must be lowercase SHA-256")
        return value

    @field_validator("cells_executed")
    @classmethod
    def _cells(cls, value: int) -> int:
        if isinstance(value, bool) or value <= 0:
            raise ValueError("P6 cells_executed must be positive")
        return value

    def semantic_payload(self) -> dict[str, object]:
        """Return the identity payload.

        Volatile execution fields are excluded from the derived ID and remain
        covered by ``content_hash`` and the independent bundle verification.
        The excluded values are timings, raw execution hashes, and P2/P3 link
        hashes whose own inputs contain timings; dossier IDs and dossier
        semantics remain in the payload.
        """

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
                "historical_dossier_content_hash",
                "modern_dossier_content_hash",
                "false_dossier_content_hash",
            },
        )

    @property
    def semantic_id(self) -> str:
        return derived_id("p6-qualification-index", self.semantic_payload())

    @property
    def content_hash(self) -> str:
        return content_hash(self)

    @model_validator(mode="after")
    def _id(self) -> ReconstructionQualificationIndex:
        expected = self.semantic_id
        if self.index_id and self.index_id != expected:
            raise ValueError("index_id does not match semantic identity")
        object.__setattr__(self, "index_id", expected)
        if self.cell_counts.total != len(self.cells):
            raise ValueError("P6 cell count does not match cells")
        return self


@dataclass(frozen=True)
class ReconstructionBuild:
    plan: ReconstructionPlan
    source_reference: ReconstructionSourceReference
    contract: ReconstructionContract
    historical_dossier: ValidationDossier
    modern_dossier: ValidationDossier
    false_dossier: ValidationDossier
    p2_report: QualificationReport
    p2_manifest: CaseManifest
    p2_execution_map: CaseExecutionMap
    p2_bundle_dir: Path
    p3_index: DossierIndex
    kernel_audit: KernelStatementAudit
    kernel_dependencies: KernelDependencies
    projection: ReconstructionNotebookProjection
    rendered: RenderedReconstructionNotebook
    execution: ExecutedNotebook
    index: ReconstructionQualificationIndex


def _write_json(path: Path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = value.model_dump(mode="json") if hasattr(value, "model_dump") else value
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_bytes(
        (json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False) + "\n").encode("utf-8")
    )
    temporary.replace(path)


def _ensure_output(repo_root: Path, output_dir: Path) -> Path:
    root = repo_root.resolve()
    path = output_dir if output_dir.is_absolute() else root / output_dir
    path = path.resolve()
    if path == root or root not in path.parents:
        raise ReconstructionOutputError(
            "P6 output must be a dedicated directory inside the repository"
        )
    for protected in PROTECTED_OUTPUT_DIRS:
        protected_path = (root / protected).resolve()
        if path == protected_path or protected_path in path.parents:
            raise ReconstructionOutputError(
                f"P6 output may not be written under protected path {protected}"
            )
    return path


def _accepted_hashes(repo_root: Path) -> dict[str, str]:
    observed: dict[str, str] = {}
    for relative, expected in ACCEPTED_HASHES.items():
        path = repo_root / relative
        if not path.is_file():
            raise ReconstructionOutputError(f"accepted artifact is missing: {relative}")
        value = sha256_file(path, normalize_lf=True)
        if value != expected:
            raise ReconstructionOutputError(f"accepted artifact hash changed: {relative}")
        observed[relative] = value
    return observed


def _load_historical(
    repo_root: Path, source_reference: ReconstructionSourceReference
) -> ValidationDossier:
    for relative, expected in (
        (source_reference.source_manifest_path, source_reference.source_manifest_sha256),
        (source_reference.source_span_path, source_reference.source_span_sha256),
        (source_reference.historical_claim_path, source_reference.historical_claim_sha256),
        (source_reference.p5_pilot_plan_path, source_reference.p5_pilot_plan_sha256),
        (source_reference.p5_dossier_path, source_reference.p5_dossier_sha256),
    ):
        path = repo_root / relative
        if not path.is_file():
            raise ReconstructionOutputError(f"P5 source file is missing: {relative}")
        if sha256_file(path, normalize_lf=True) != expected:
            raise ReconstructionOutputError(f"P5 source file hash mismatch: {relative}")
    dossier = ValidationDossier.model_validate_json(
        (repo_root / source_reference.p5_dossier_path).read_text(encoding="utf-8")
    )
    if dossier.dossier_id != source_reference.p5_dossier_id:
        raise ReconstructionOutputError("P5 dossier ID does not match source reference")
    if dossier.conclusion.claim_fingerprint != (source_reference.historical_claim_fingerprint):
        raise ReconstructionOutputError("P5 dossier does not bind the historical claim")
    if dossier.conclusion.status is not ConclusionStatus.NOT_EVALUATED:
        raise ReconstructionOutputError("P5 historical dossier conclusion changed")
    return dossier


def _load_context(repo_root: Path, plan: ReconstructionPlan):
    source_reference = ReconstructionSourceReference.model_validate_json(
        (repo_root / plan.source_reference_path).read_text(encoding="utf-8")
    )
    if source_reference.source_reference_id != plan.expected_source_reference_id:
        raise ReconstructionOutputError("source reference ID does not match the plan")
    contract = ReconstructionContract.model_validate_json(
        (repo_root / plan.reconstruction_contract_path).read_text(encoding="utf-8")
    )
    if contract.reconstruction_id != plan.expected_reconstruction_id:
        raise ReconstructionOutputError("reconstruction ID does not match the plan")
    historical = Claim.model_validate_json(
        (repo_root / plan.historical_claim_path).read_text(encoding="utf-8")
    )
    modern = Claim.model_validate_json(
        (repo_root / plan.modern_claim_path).read_text(encoding="utf-8")
    )
    false = Claim.model_validate_json(
        (repo_root / plan.false_claim_path).read_text(encoding="utf-8")
    )
    if (
        historical.claim_id != plan.expected_historical_claim_id
        or historical.version != plan.expected_historical_claim_version
        or historical.fingerprint != plan.expected_historical_claim_fingerprint
    ):
        raise ReconstructionOutputError("historical claim does not match the plan")
    if (
        modern.claim_id != plan.expected_modern_claim_id
        or modern.version != plan.expected_modern_claim_version
        or modern.fingerprint != plan.expected_modern_claim_fingerprint
    ):
        raise ReconstructionOutputError("modern claim does not match the plan")
    if (
        false.claim_id != plan.expected_false_claim_id
        or false.version != plan.expected_false_claim_version
        or false.fingerprint != plan.expected_false_claim_fingerprint
    ):
        raise ReconstructionOutputError("false claim does not match the plan")
    if (
        contract.source_reference_id != source_reference.source_reference_id
        or contract.historical_claim_id != historical.claim_id
        or contract.historical_claim_version != historical.version
        or contract.historical_claim_fingerprint != historical.fingerprint
        or contract.modern_claim_id != modern.claim_id
        or contract.modern_claim_version != modern.version
        or contract.modern_claim_fingerprint != modern.fingerprint
    ):
        raise ReconstructionOutputError("reconstruction bindings are inconsistent")
    case_manifest = load_case_manifest(repo_root / plan.case_manifest_path)
    if case_manifest.manifest_id != plan.expected_case_manifest_id:
        raise ReconstructionOutputError("case manifest ID does not match the plan")
    dossier_plan = load_dossier_plan(repo_root / plan.dossier_plan_path)
    if dossier_plan.plan_id != plan.expected_dossier_plan_id:
        raise ReconstructionOutputError("dossier plan ID does not match the plan")
    notebook_plan = load_reconstruction_notebook_plan(repo_root / plan.notebook_plan_path)
    if notebook_plan.notebook_plan_id != plan.expected_notebook_plan_id:
        raise ReconstructionOutputError("notebook plan ID does not match the plan")
    historical_dossier = _load_historical(repo_root, source_reference)
    return (
        source_reference,
        contract,
        historical,
        modern,
        false,
        case_manifest,
        dossier_plan,
        notebook_plan,
        historical_dossier,
    )


def _p2_expected_files(report: QualificationReport, manifest: CaseManifest) -> tuple[str, ...]:
    del manifest
    names = {
        "report.json",
        "report.md",
        "capabilities.json",
        "case-manifest.snapshot.json",
        "execution-map.json",
        ".p2-bundle-owner.json",
    }
    for claim in report.claims:
        names.add(f"claims/{claim.claim_id}-{claim.version}.json")
    for result in report.results:
        names.add(f"results/{result.result_id}.json")
    return tuple(sorted(names))


def _p3_expected_files(index: DossierIndex, plan: DossierPlan, dossiers) -> tuple[str, ...]:
    names = {
        "dossier-index.json",
        "dossier-report.md",
        "plan.snapshot.json",
        ".p3-bundle-owner.json",
    }
    by_case = {item.context.case.case_id: item.dossier for item in dossiers}
    for entry in index.entries:
        names.add(f"communications/{entry.case_id}.json")
        names.add(f"profiles/{entry.case_id}.json")
        names.add(f"claim-reports/{entry.case_id}.report.json")
        names.add(f"dossiers/{entry.case_id}.dossier.json")
        dossier = by_case[entry.case_id]
        for audit in dossier.correspondence_audits:
            check_id = audit.checks[0].check_id
            names.add(f"correspondence-audits/{entry.case_id}__{check_id}.json")
    if set(plan.dossier_order) != set(by_case):
        raise ReconstructionOutputError("P3 dossier order does not match dossiers")
    return tuple(sorted(names))


def _p6_expected_files(
    plan: ReconstructionPlan, notebook_plan: ReconstructionNotebookPlan
) -> tuple[str, ...]:
    output = notebook_plan.output_filename
    stem = Path(output).stem
    names = {
        *P6_ROOT_FILES,
        output,
        f"{stem}.executed.ipynb",
    }
    return tuple(sorted(names))


def _expected_bundle_files(
    plan: ReconstructionPlan,
    notebook_plan: ReconstructionNotebookPlan,
    report: QualificationReport,
    manifest: CaseManifest,
    p3_index: DossierIndex,
    dossier_plan: DossierPlan,
    dossiers: tuple[ValidationDossier, ...],
) -> tuple[str, ...]:
    files = {f"execution/{item}" for item in _p2_expected_files(report, manifest)}
    files.update(
        f"dossiers/{item}" for item in _p3_expected_files(p3_index, dossier_plan, dossiers)
    )
    files.update(_p6_expected_files(plan, notebook_plan))
    return tuple(sorted(files))


def _build_dependency_graph(
    *,
    plan: ReconstructionPlan,
    source_reference: ReconstructionSourceReference,
    contract: ReconstructionContract,
    historical: Claim,
    modern: Claim,
    false: Claim,
    p2_execution_map: CaseExecutionMap,
    kernel_audit: KernelStatementAudit,
    kernel_dependencies: KernelDependencies,
    historical_dossier_id: str,
    modern_dossier_id: str,
    false_dossier_id: str,
    notebook_id: str,
) -> DependencyGraph:
    nodes = [
        DependencyNode(
            node_id=source_reference.source_manifest_id,
            kind=DependencyKind.SOURCE_MANIFEST,
            content_hash=source_reference.content_hash,
        ),
        DependencyNode(
            node_id=source_reference.source_span_id,
            kind=DependencyKind.SOURCE_SPAN,
            content_hash=source_reference.content_hash,
        ),
        DependencyNode(
            node_id=historical.fingerprint,
            kind=DependencyKind.CLAIM,
            content_hash=historical.fingerprint,
        ),
        DependencyNode(
            node_id=contract.reconstruction_id,
            kind=DependencyKind.RECONSTRUCTION,
            content_hash=contract.content_hash,
        ),
        DependencyNode(
            node_id=modern.fingerprint,
            kind=DependencyKind.CLAIM,
            content_hash=modern.fingerprint,
        ),
        DependencyNode(
            node_id=false.fingerprint,
            kind=DependencyKind.CLAIM,
            content_hash=false.fingerprint,
        ),
        DependencyNode(
            node_id=kernel_audit.audit_id,
            kind=DependencyKind.STATEMENT_AUDIT,
            content_hash=kernel_audit.semantic_id,
        ),
        DependencyNode(
            node_id=kernel_dependencies.dependencies_id,
            kind=DependencyKind.KERNEL_DEPENDENCIES,
            content_hash=kernel_dependencies.content_hash,
        ),
        DependencyNode(
            node_id=historical_dossier_id,
            kind=DependencyKind.DOSSIER,
            content_hash=historical_dossier_id,
        ),
        DependencyNode(
            node_id=modern_dossier_id,
            kind=DependencyKind.DOSSIER,
            content_hash=modern_dossier_id,
        ),
        DependencyNode(
            node_id=false_dossier_id,
            kind=DependencyKind.DOSSIER,
            content_hash=false_dossier_id,
        ),
        DependencyNode(
            node_id=notebook_id,
            kind=DependencyKind.NOTEBOOK_PROJECTION,
            content_hash=notebook_id,
        ),
    ]
    edges = [
        DependencyEdge(
            source_id=source_reference.source_manifest_id,
            target_id=source_reference.source_span_id,
        ),
        DependencyEdge(
            source_id=source_reference.source_span_id,
            target_id=historical.fingerprint,
        ),
        DependencyEdge(
            source_id=historical.fingerprint,
            target_id=contract.reconstruction_id,
        ),
        DependencyEdge(
            source_id=contract.reconstruction_id,
            target_id=modern.fingerprint,
        ),
        DependencyEdge(
            source_id=contract.reconstruction_id,
            target_id=false.fingerprint,
        ),
        DependencyEdge(
            source_id=contract.reconstruction_id,
            target_id=kernel_audit.audit_id,
        ),
        DependencyEdge(
            source_id=kernel_audit.audit_id,
            target_id=kernel_dependencies.dependencies_id,
        ),
        DependencyEdge(
            source_id=historical.fingerprint,
            target_id=historical_dossier_id,
        ),
        DependencyEdge(
            source_id=modern.fingerprint,
            target_id=modern_dossier_id,
        ),
        DependencyEdge(
            source_id=false.fingerprint,
            target_id=false_dossier_id,
        ),
        DependencyEdge(
            source_id=modern.fingerprint,
            target_id=notebook_id,
        ),
        DependencyEdge(
            source_id=false.fingerprint,
            target_id=notebook_id,
        ),
        DependencyEdge(
            source_id=historical.fingerprint,
            target_id=notebook_id,
        ),
        DependencyEdge(
            source_id=kernel_audit.audit_id,
            target_id=notebook_id,
        ),
        DependencyEdge(
            source_id=modern_dossier_id,
            target_id=notebook_id,
        ),
        DependencyEdge(
            source_id=false_dossier_id,
            target_id=notebook_id,
        ),
        DependencyEdge(
            source_id=historical_dossier_id,
            target_id=notebook_id,
        ),
    ]
    for binding in plan.formal_audits:
        node_id = f"formal-source:{binding.system}"
        nodes.append(
            DependencyNode(
                node_id=node_id,
                kind=DependencyKind.FORMAL_SOURCE,
                content_hash=binding.proof_source_sha256,
            )
        )
        edges.append(
            DependencyEdge(
                source_id=contract.reconstruction_id,
                target_id=node_id,
            )
        )
        edges.append(
            DependencyEdge(
                source_id=node_id,
                target_id=kernel_audit.audit_id,
            )
        )
    for entry in p2_execution_map.entries:
        nodes.append(
            DependencyNode(
                node_id=entry.result_id,
                kind=DependencyKind.EXECUTION_RESULT,
                content_hash=entry.claim_fingerprint,
            )
        )
        if entry.case_id == "pythagorean-coordinate":
            edges.append(DependencyEdge(source_id=modern.fingerprint, target_id=entry.result_id))
            edges.append(DependencyEdge(source_id=entry.result_id, target_id=modern_dossier_id))
            edges.append(DependencyEdge(source_id=entry.result_id, target_id=kernel_audit.audit_id))
        elif entry.case_id == "pythagorean-all-triangles":
            edges.append(DependencyEdge(source_id=false.fingerprint, target_id=entry.result_id))
            edges.append(DependencyEdge(source_id=entry.result_id, target_id=false_dossier_id))
    return DependencyGraph(graph_id="", nodes=tuple(nodes), edges=tuple(edges))


def _build_projection(
    *,
    plan: ReconstructionPlan,
    notebook_plan: ReconstructionNotebookPlan,
    source_reference: ReconstructionSourceReference,
    contract: ReconstructionContract,
    historical_dossier: ValidationDossier,
    modern_dossier: ValidationDossier,
    false_dossier: ValidationDossier,
    kernel_audit: KernelStatementAudit,
    kernel_dependencies: KernelDependencies,
    dependency_graph: DependencyGraph,
    invalidation: InvalidationProjection,
    execution_counts: P6ExecutionCounts,
) -> ReconstructionNotebookProjection:
    return ReconstructionNotebookProjection(
        projection_id="",
        plan_id=plan.plan_id,
        notebook_plan_id=notebook_plan.notebook_plan_id,
        investigation_id=plan.investigation_id,
        source_reference=source_reference,
        reconstruction_contract=contract,
        historical_dossier=historical_dossier,
        modern_dossier=modern_dossier,
        false_dossier=false_dossier,
        false_claim_fingerprint=false_dossier.conclusion.claim_fingerprint,
        kernel_statement_audit=kernel_audit,
        kernel_dependencies=kernel_dependencies,
        dependency_graph=dependency_graph,
        invalidation=invalidation,
        execution_counts=execution_counts,
        limitations=(
            *plan.limitations,
            *contract.limitations,
            "The historical dossier remains not_evaluated.",
            "The notebook is a projection and invokes no mathematical adapter.",
        ),
        provenance=(
            f"plan:{plan.plan_id}",
            f"source-reference:{source_reference.source_reference_id}",
            f"reconstruction:{contract.reconstruction_id}",
            "notebook:p6-reconstruction-projection",
        ),
    )


def _build_index(
    *,
    repo_root: Path,
    plan: ReconstructionPlan,
    notebook_plan: ReconstructionNotebookPlan,
    source_reference: ReconstructionSourceReference,
    contract: ReconstructionContract,
    historical_dossier: ValidationDossier,
    modern_dossier: ValidationDossier,
    false_dossier: ValidationDossier,
    p2_report: QualificationReport,
    p2_execution_map: CaseExecutionMap,
    p2_report_sha256: str,
    p3_plan: DossierPlan,
    p3_index: DossierIndex,
    kernel_audit: KernelStatementAudit,
    kernel_dependencies: KernelDependencies,
    rendered: RenderedReconstructionNotebook,
    execution: ExecutedNotebook,
    execution_counts: P6ExecutionCounts,
    dependency_graph: DependencyGraph,
    invalidation: InvalidationProjection,
    accepted: dict[str, str],
    generated_at: datetime,
) -> ReconstructionQualificationIndex:
    markdown = sum(1 for cell in rendered.notebook.cells if cell.cell_type == "markdown")
    code = sum(1 for cell in rendered.notebook.cells if cell.cell_type == "code")
    cells = tuple(
        NotebookCellRef(cell_id=cell.id, cell_type=cell.cell_type, role=role)
        for cell, (cell_id, role) in zip(rendered.notebook.cells, rendered.cell_roles, strict=True)
        if cell.id == cell_id
    )
    if len(cells) != len(rendered.notebook.cells):
        raise ReconstructionOutputError("P6 notebook cell IDs drifted")
    if execution.record.cells_executed != code:
        raise ReconstructionOutputError("P6 execution code-cell count drifted")
    lean = next(item for item in kernel_audit.systems if item.system == "lean4")
    rocq = next(item for item in kernel_audit.systems if item.system == "rocq")
    return ReconstructionQualificationIndex(
        index_id="",
        plan_id=plan.plan_id,
        plan_content_hash=plan.content_hash,
        source_reference_id=source_reference.source_reference_id,
        source_reference_sha256=sha256_file(
            repo_root / plan.source_reference_path, normalize_lf=True
        ),
        reconstruction_id=contract.reconstruction_id,
        reconstruction_sha256=sha256_file(
            repo_root / plan.reconstruction_contract_path, normalize_lf=True
        ),
        historical_claim_id=source_reference.historical_claim_id,
        historical_claim_version=source_reference.historical_claim_version,
        historical_claim_fingerprint=source_reference.historical_claim_fingerprint,
        modern_claim_id=contract.modern_claim_id,
        modern_claim_version=contract.modern_claim_version,
        modern_claim_fingerprint=contract.modern_claim_fingerprint,
        false_claim_id=false_dossier.communication.claim.claim_id,
        false_claim_version=false_dossier.communication.claim.version,
        false_claim_fingerprint=false_dossier.communication.claim.fingerprint,
        upstream_source_fidelity="not_evaluated",
        statement_correspondence=source_reference.statement_correspondence,
        reconstruction_standing=contract.correspondence_standing,
        semantic_equivalence=contract.semantic_equivalence,
        historical_conclusion=historical_dossier.conclusion.status,
        modern_conclusion=modern_dossier.conclusion.status,
        false_conclusion=false_dossier.conclusion.status,
        historical_dossier_id=historical_dossier.dossier_id,
        historical_dossier_content_hash=historical_dossier.content_hash,
        modern_dossier_id=modern_dossier.dossier_id,
        modern_dossier_content_hash=modern_dossier.content_hash,
        false_dossier_id=false_dossier.dossier_id,
        false_dossier_content_hash=false_dossier.content_hash,
        p2_manifest_id=p2_execution_map.manifest_id,
        p2_execution_map_id=p2_execution_map.execution_map_id,
        p2_report_sha256=p2_report_sha256,
        p3_plan_id=p3_plan.plan_id,
        p3_plan_content_hash=p3_plan.content_hash,
        p3_index_id=p3_index.index_id,
        p3_index_content_hash=p3_index.content_hash,
        kernel_statement_audit_id=kernel_audit.audit_id,
        kernel_statement_audit_status=kernel_audit.status,
        kernel_dependencies_id=kernel_dependencies.dependencies_id,
        lean_source_sha256=lean.proof_source_sha256,
        rocq_source_sha256=rocq.proof_source_sha256,
        lean_axioms=lean.axioms,
        rocq_axioms=rocq.axioms,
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
        dependency_graph_id=dependency_graph.graph_id,
        invalidation_projection_id=invalidation.projection_id,
        invalidation_status=invalidation.status,
        accepted_math01_report_sha256=accepted["artifacts/math01/report.json"],
        accepted_r3_sha256=accepted["artifacts/math01-r3/interface-baseline.json"],
        accepted_r4_sha256=accepted["artifacts/math01-r4/statement-alignment.json"],
        limitations=(
            "The historical claim remains not_evaluated.",
            "The modern conclusion is bounded by the declared proof and structural checks.",
            "Cross-kernel semantic equivalence remains not_established.",
        ),
        provenance=(
            f"plan:{plan.plan_id}",
            f"source-reference:{source_reference.source_reference_id}",
            f"reconstruction:{contract.reconstruction_id}",
            f"p2-manifest:{p2_execution_map.manifest_id}",
            f"p3-plan:{p3_plan.plan_id}",
            "classification:external-theorem-reconstruction-qualification",
        ),
        generated_at=generated_at,
    )


def _report(
    build: ReconstructionBuild,
) -> str:
    index = build.index
    plan = build.plan
    source = build.source_reference
    contract = build.contract
    audit = build.kernel_audit
    deps = build.kernel_dependencies
    modern_results = _safe_inline(
        ", ".join(build.modern_dossier.conclusion.supporting_result_ids) or "none"
    )
    modern_audits = _safe_inline(
        ", ".join(build.modern_dossier.conclusion.supporting_audit_ids) or "none"
    )
    false_results = _safe_inline(
        ", ".join(build.false_dossier.conclusion.supporting_result_ids) or "none"
    )
    false_audits = _safe_inline(
        ", ".join(build.false_dossier.conclusion.supporting_audit_ids) or "none"
    )
    lines = [
        "# MATH-VAL01-P6 external theorem reconstruction report",
        "",
        "This report is a projection of the P6 qualification records. It does not "
        "create evidence and does not identify the modern coordinate theorem with "
        "the historical source claim.",
        "",
        "## Identity",
        "",
        f"- Investigation: `{plan.investigation_id}`",
        f"- Plan: `{plan.plan_id}`",
        f"- Source reference: `{source.source_reference_id}`",
        f"- Reconstruction: `{contract.reconstruction_id}`",
        f"- Historical claim: `{source.historical_claim_id}@{source.historical_claim_version}`",
        f"- Modern claim: `{contract.modern_claim_id}@{contract.modern_claim_version}`",
        f"- False claim: `{index.false_claim_id}@{index.false_claim_version}`",
        f"- P2 manifest: `{index.p2_manifest_id}`",
        f"- P3 index: `{index.p3_index_id}`",
        f"- P6 index: `{index.index_id}`",
        "",
        "## P5 source boundary",
        "",
        f"- Source manifest: `{source.source_manifest_id}`",
        f"- Source span: `{source.source_span_id}`",
        f"- Parent PDF SHA-256: `{source.parent_file_sha256}`",
        f"- Page capture SHA-256: `{source.page_capture_sha256}`",
        f"- Transcription SHA-256: `{source.transcription_sha256}`",
        f"- Normalized SHA-256: `{source.normalized_sha256}`",
        f"- Upstream source fidelity: `{source.upstream_source_fidelity.value}`",
        f"- Statement correspondence: `{source.statement_correspondence.value}`",
        f"- Historical conclusion: `{index.historical_conclusion.value}`",
        "",
        "## Reconstruction mapping",
        "",
        "| Historical concept | Modern representation | Translation rule | Exercised |",
        "| --- | --- | --- | --- |",
    ]
    for rule in contract.mapping_rules:
        lines.append(
            f"| {_safe_inline(rule.historical_concept)} | "
            f"{_safe_inline(rule.modern_representation)} | "
            f"{_safe_inline(rule.translation_rule)} | {rule.exercised} |"
        )
    lines.extend(
        [
            "",
            f"- Correspondence standing: `{contract.correspondence_standing}`",
            f"- Semantic equivalence: `{contract.semantic_equivalence}`",
            "",
            "### Unresolved equivalence obligations",
            "",
            *(f"- {_safe_inline(item)}" for item in contract.unresolved_equivalence_obligations),
            "",
            "## Evidence and conclusions",
            "",
            "| Claim | Conclusion | Supporting results | Supporting audits |",
            "| --- | --- | --- | --- |",
            f"| Historical P5 source | `{index.historical_conclusion.value}` | none | none |",
            f"| Modern coordinate theorem | `{index.modern_conclusion.value}` | "
            f"{modern_results} | {modern_audits} |",
            f"| False no-orthogonality claim | `{index.false_conclusion.value}` | "
            f"{false_results} | {false_audits} |",
            "",
            "### Modern evidence",
            "",
            "| Result | System | Status | Summary |",
            "| --- | --- | --- | --- |",
        ]
    )
    for result in build.modern_dossier.report.results:
        lines.append(
            f"| `{result.result_id}` | `{result.system}` | `{result.status.value}` | "
            f"{_safe_inline(result.summary)} |"
        )
    lines.extend(
        [
            "",
            "### Kernel statement and axiom audit",
            "",
            "| System | Audit status | Axiom status | Axioms | Return code |",
            "| --- | --- | --- | --- | --- |",
        ]
    )
    for system in audit.systems:
        lines.append(
            f"| `{system.system}` | `{system.status}` | `{system.axiom_status}` | "
            f"{_safe_inline(', '.join(system.axioms) or 'none')} | {system.returncode} |"
        )
    lines.extend(
        [
            "",
            "Kernel axiom baselines:",
            "",
            "| System | Theorem | Axiom baseline |",
            "| --- | --- | --- |",
            *(f"| `{item.system}` | `{item.theorem}` | `{item.status}` |" for item in deps.systems),
        ]
    )
    for system in audit.systems:
        lines.extend(
            [
                "",
                f"#### {system.system} kernel type",
                "",
                _fence(system.kernel_type, "text"),
                "",
                f"- Proof source: `{system.proof_source_path}`",
                f"- Source SHA-256: `{system.proof_source_sha256}`",
                f"- Command: `{' '.join(system.command)}`",
                f"- Duration seconds: `{system.duration_seconds}`",
            ]
        )
    lines.extend(
        [
            "",
            "## Negative control",
            "",
            "The false claim omits orthogonality. Both SymPy and Z3 use the fixed "
            "witness A=(0,0), B=(1,0), C=(1,1); the exact residual is `-2`.",
            "",
            "| Result | System | Status |",
            "| --- | --- | --- |",
        ]
    )
    for result in build.false_dossier.report.results:
        lines.append(f"| `{result.result_id}` | `{result.system}` | `{result.status.value}` |")
    lines.extend(
        [
            "",
            "## Notebook identity",
            "",
            f"- Notebook plan: `{index.notebook_plan_id}`",
            f"- Notebook data SHA-256: `{index.notebook_data_sha256}`",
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
            f"- P2 SymPy executions: {index.execution_counts.p2_sympy_executions}",
            f"- P2 Z3 executions: {index.execution_counts.p2_z3_executions}",
            f"- P2 Lean executions: {index.execution_counts.p2_lean_executions}",
            f"- P2 Rocq executions: {index.execution_counts.p2_rocq_executions}",
            f"- Dossier adapter executions: {index.execution_counts.dossier_adapter_executions}",
            f"- Notebook adapter executions: {index.execution_counts.notebook_adapter_executions}",
            f"- Kernel-audit adapter executions: {index.execution_counts.kernel_audit_executions}",
            "",
            "## Accepted-artifact preservation",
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


def _read_model(path: Path, model, label: str):
    try:
        return model.model_validate_json(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ReconstructionOutputError(f"cannot read {label}: {exc}") from exc


def _read_json(path: Path, label: str):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ReconstructionOutputError(f"cannot read {label}: {exc}") from exc


def _validate_source_pin(
    repo_root: Path, source: ReconstructionSourceReference
) -> dict[str, object]:
    checks = {
        "source_manifest_id": P5_SOURCE_MANIFEST_ID,
        "source_span_id": P5_SOURCE_SPAN_ID,
        "historical_claim_id": P5_HISTORICAL_CLAIM_ID,
        "historical_claim_version": P5_HISTORICAL_CLAIM_VERSION,
        "historical_claim_fingerprint": P5_HISTORICAL_CLAIM_FINGERPRINT,
        "p5_pilot_plan_id": P5_PILOT_PLAN_ID,
        "p5_dossier_id": P5_DOSSIER_ID,
        "parent_file_sha256": P5_PARENT_PDF_SHA256,
        "page_capture_sha256": P5_PAGE_CAPTURE_SHA256,
        "transcription_sha256": P5_TRANSCRIPTION_SHA256,
        "normalized_sha256": P5_NORMALIZED_SHA256,
    }
    for field, expected in checks.items():
        if getattr(source, field) != expected:
            raise ReconstructionOutputError(
                f"P5 source reference {field} does not match the pinned value"
            )
    manifest = _read_json(repo_root / source.source_manifest_path, "P5 source manifest")
    span = _read_json(repo_root / source.source_span_path, "P5 source span")
    pilot = _read_json(repo_root / source.p5_pilot_plan_path, "P5 pilot plan")
    dossier = _read_json(repo_root / source.p5_dossier_path, "P5 dossier")
    historical = _read_model(repo_root / source.historical_claim_path, Claim, "P5 historical claim")
    if manifest.get("source_manifest_id") != P5_SOURCE_MANIFEST_ID:
        raise ReconstructionOutputError("P5 source manifest ID changed")
    if manifest.get("upstream", {}).get("file_sha256") != P5_PARENT_PDF_SHA256:
        raise ReconstructionOutputError("P5 parent PDF hash changed")
    if manifest.get("capture", {}).get("page_capture_sha256") != (P5_PAGE_CAPTURE_SHA256):
        raise ReconstructionOutputError("P5 page-capture hash changed")
    if manifest.get("transcription", {}).get("transcription_sha256") != (P5_TRANSCRIPTION_SHA256):
        raise ReconstructionOutputError("P5 transcription hash changed")
    if manifest.get("normalized", {}).get("normalized_sha256") != (P5_NORMALIZED_SHA256):
        raise ReconstructionOutputError("P5 normalized hash changed")
    fidelity = manifest.get("fidelity", {})
    if fidelity.get("upstream_source_fidelity") != "not_evaluated":
        raise ReconstructionOutputError("P5 upstream source fidelity must remain not_evaluated")
    if fidelity.get("statement_correspondence") != "project_authored_interpretation":
        raise ReconstructionOutputError("P5 statement correspondence changed")
    if fidelity.get("semantic_equivalence") != "not_established":
        raise ReconstructionOutputError("P5 semantic equivalence changed")
    if span.get("external_span_id") != P5_SOURCE_SPAN_ID:
        raise ReconstructionOutputError("P5 source span ID changed")
    if span.get("source_manifest_id") != P5_SOURCE_MANIFEST_ID:
        raise ReconstructionOutputError("P5 source span does not bind the source manifest")
    if pilot.get("plan_id") != P5_PILOT_PLAN_ID:
        raise ReconstructionOutputError("P5 pilot plan ID changed")
    if pilot.get("expected_claim_fingerprint") != P5_HISTORICAL_CLAIM_FINGERPRINT:
        raise ReconstructionOutputError("P5 pilot plan claim fingerprint changed")
    if dossier.get("dossier_id") != P5_DOSSIER_ID:
        raise ReconstructionOutputError("P5 dossier ID changed")
    if dossier.get("conclusion", {}).get("status") != "not_evaluated":
        raise ReconstructionOutputError("P5 historical dossier conclusion changed")
    if historical.fingerprint != P5_HISTORICAL_CLAIM_FINGERPRINT:
        raise ReconstructionOutputError("P5 historical claim fingerprint changed")
    return {
        "manifest": manifest,
        "span": span,
        "pilot": pilot,
        "dossier": dossier,
        "claim": historical,
    }


def _validate_claim_shapes(modern: Claim, false: Claim, historical: Claim) -> None:
    if historical.claim_id != P5_HISTORICAL_CLAIM_ID:
        raise ReconstructionOutputError("historical claim ID changed")
    if modern.claim_id == historical.claim_id or false.claim_id == modern.claim_id:
        raise ReconstructionOutputError("P6 claims must be distinct")
    expected_variables = {"a_x", "a_y", "b_x", "b_y", "c_x", "c_y"}
    for claim in (modern, false):
        variables = {item.variable for item in claim.quantifiers}
        if len(claim.quantifiers) != 6 or variables != expected_variables:
            raise ReconstructionOutputError(
                f"{claim.claim_id} must quantify exactly the six coordinates"
            )
        if any(item.kind != "forall" or item.domain != "Real" for item in claim.quantifiers):
            raise ReconstructionOutputError(f"{claim.claim_id} must use six universal real binders")
    modern_assumptions = {item.assumption_id for item in modern.assumptions}
    if "p6-orthogonality-at-A" not in modern_assumptions:
        raise ReconstructionOutputError("modern claim lacks the orthogonality hypothesis")
    if any(
        "orthogon" in item.assumption_id.lower() or "orthogon" in item.statement.lower()
        for item in false.assumptions
    ):
        raise ReconstructionOutputError("the negative-control claim must omit orthogonality")
    if "= 0 ->" in false.canonical_formulation:
        raise ReconstructionOutputError(
            "the negative-control claim must not include an orthogonality implication"
        )
    if "= 0 ->" not in modern.canonical_formulation:
        raise ReconstructionOutputError("modern claim must expose the orthogonality implication")
    binding_systems = {item.system for item in modern.formalizations}
    if binding_systems != {"lean4", "rocq"}:
        raise ReconstructionOutputError(
            "modern claim must bind independently authored Lean and Rocq formalizations"
        )


def _validate_formal_audits(repo_root: Path, plan: ReconstructionPlan, modern: Claim) -> None:
    bindings = {item.binding_id: item for item in modern.formalizations}
    by_system = {item.system: item for item in plan.formal_audits}
    if set(by_system) != set(plan.required_formal_systems):
        raise ReconstructionOutputError("required formal systems lack audit bindings")
    for audit in plan.formal_audits:
        source = repo_root / audit.proof_source_path
        if not source.is_file():
            raise ReconstructionOutputError(f"formal source is missing: {audit.proof_source_path}")
        observed = sha256_file(source, normalize_lf=True)
        if observed != audit.proof_source_sha256:
            raise ReconstructionOutputError(
                f"{audit.system} formal source hash does not match the plan"
            )
        binding = bindings.get(
            next(
                (item.binding_id for item in modern.formalizations if item.system == audit.system),
                "",
            )
        )
        if binding is None or binding.artifact_path != audit.proof_source_path:
            raise ReconstructionOutputError(
                f"{audit.system} audit does not bind the modern claim source"
            )
        if binding.proposition != audit.proposition:
            raise ReconstructionOutputError(
                f"{audit.system} audit proposition does not match the claim"
            )
        if not audit.expected_axioms:
            raise ReconstructionOutputError(
                f"{audit.system} audit must pin an observed axiom baseline"
            )
        text = source.read_text(encoding="utf-8")
        if audit.system == "lean4":
            if re.search(r"(?m)^\s*axiom\b", text) or re.search(r"\bsorry\b", text):
                raise ReconstructionOutputError("Lean source contains a placeholder or axiom")
        else:
            if re.search(r"(?m)^\s*Axiom\b", text) or re.search(r"\bAdmitted\s*\.", text):
                raise ReconstructionOutputError("Rocq source contains a placeholder or axiom")


def validate_reconstruction_plan(repo_root: Path, plan_path: Path) -> ReconstructionPlan:
    repo_root = repo_root.resolve()
    path = plan_path if plan_path.is_absolute() else repo_root / plan_path
    plan = load_reconstruction_plan(path)
    (
        source_reference,
        contract,
        historical,
        modern,
        false,
        case_manifest,
        dossier_plan,
        notebook_plan,
        historical_dossier,
    ) = _load_context(repo_root, plan)
    _validate_source_pin(repo_root, source_reference)
    _validate_claim_shapes(modern, false, historical)
    if contract.source_reference_id != source_reference.source_reference_id:
        raise ReconstructionOutputError("reconstruction source reference mismatch")
    if (
        contract.historical_claim_id != historical.claim_id
        or contract.historical_claim_version != historical.version
        or contract.historical_claim_fingerprint != historical.fingerprint
        or contract.modern_claim_id != modern.claim_id
        or contract.modern_claim_version != modern.version
        or contract.modern_claim_fingerprint != modern.fingerprint
    ):
        raise ReconstructionOutputError("reconstruction claim bindings mismatch")
    if contract.correspondence_standing != "project_authored_interpretation":
        raise ReconstructionOutputError("reconstruction correspondence must be project-authored")
    if contract.semantic_equivalence != "not_established":
        raise ReconstructionOutputError("reconstruction semantic equivalence must remain open")
    if not all(rule.exercised for rule in contract.mapping_rules):
        raise ReconstructionOutputError("every reconstruction mapping rule must be exercised")
    _validate_formal_audits(repo_root, plan, modern)
    if historical_dossier.conclusion.status is not ConclusionStatus.NOT_EVALUATED:
        raise ReconstructionOutputError("historical dossier must remain not_evaluated")
    if historical_dossier.conclusion.claim_fingerprint != historical.fingerprint:
        raise ReconstructionOutputError("historical dossier does not bind the P5 claim")
    case_claims = {item.case_id: item for item in case_manifest.claims}
    expected_cases = {
        "pythagorean-coordinate": (modern.claim_id, modern.version),
        "pythagorean-all-triangles": (false.claim_id, false.version),
        "euclid-i47-historical": (historical.claim_id, historical.version),
    }
    if set(case_claims) != set(expected_cases):
        raise ReconstructionOutputError("P6 case manifest claims are incomplete")
    for case_id, (claim_id, version) in expected_cases.items():
        case = case_claims[case_id]
        if (
            case.expected_claim_id != claim_id
            or case.expected_claim_version != version
            or case.expected_claim_fingerprint
            != {
                "pythagorean-coordinate": modern.fingerprint,
                "pythagorean-all-triangles": false.fingerprint,
                "euclid-i47-historical": historical.fingerprint,
            }[case_id]
        ):
            raise ReconstructionOutputError(f"{case_id} case does not bind the expected claim")
    if case_claims["euclid-i47-historical"].checks:
        raise ReconstructionOutputError("the historical claim must have no P6 checks")
    if dossier_plan.expected_case_manifest_id != case_manifest.manifest_id:
        raise ReconstructionOutputError("P6 dossier plan uses a different case manifest")
    if set(dossier_plan.dossier_order) != {
        "pythagorean-coordinate",
        "pythagorean-all-triangles",
    }:
        raise ReconstructionOutputError("P6 dossier plan must exclude the historical dossier")
    if notebook_plan.investigation_id != plan.investigation_id:
        raise ReconstructionOutputError("notebook plan investigation mismatch")
    if notebook_plan.execution_policy.network or notebook_plan.execution_policy.shell:
        raise ReconstructionOutputError("notebook policy must forbid network and shell access")
    from math_engine.dossier_pipeline import load_plan_context

    plan_context = load_plan_context(repo_root, dossier_plan)
    false_profile = next(
        context.profile
        for context in plan_context.cases
        if context.case.case_id == "pythagorean-all-triangles"
    )
    if any(
        check.classification is not CheckClassification.REQUIRED
        for check in false_profile.checks
    ):
        raise ReconstructionOutputError(
            "the negative-control checks must remain required"
        )
    _accepted_hashes(repo_root)
    return plan


def _legacy_json_bytes(value) -> bytes:
    payload = value.model_dump(mode="json") if hasattr(value, "model_dump") else value
    return (json.dumps(payload, indent=2, sort_keys=True) + "\n").encode("utf-8")


def _normalized_bytes(path: Path) -> bytes:
    return path.read_bytes().replace(b"\r\n", b"\n")


def _owned_files(path: Path, label: str) -> tuple[str, ...]:
    payload = _read_json(path, label)
    files = payload.get("owned_files")
    if not isinstance(files, list) or not all(isinstance(item, str) for item in files):
        raise ReconstructionOutputError(f"{label} has an invalid owned_files list")
    return tuple(files)


def _p2_snapshot(
    repo_root: Path,
    execution_dir: Path,
    plan: ReconstructionPlan,
) -> tuple[QualificationReport, CaseManifest, CaseExecutionMap]:
    owner = _owned_files(execution_dir / P6_P2_OWNER, "P2 owner manifest")
    report = _read_model(execution_dir / "report.json", QualificationReport, "P2 report")
    manifest = _read_model(
        execution_dir / "case-manifest.snapshot.json", CaseManifest, "P2 manifest"
    )
    execution_map = _read_model(
        execution_dir / "execution-map.json", CaseExecutionMap, "P2 execution map"
    )
    committed = load_case_manifest(repo_root / plan.case_manifest_path)
    if manifest != committed:
        raise ReconstructionOutputError("P2 manifest snapshot differs from the committed plan")
    expected = set(_p2_expected_files(report, manifest))
    owner_expected = expected - {P6_P2_OWNER}
    if owner != tuple(sorted(owner_expected)):
        raise ReconstructionOutputError("P2 owner manifest is not the exact expected file set")
    for relative in expected:
        if not (execution_dir / safe_relative_path(relative)).is_file():
            raise ReconstructionOutputError(f"P2 bundle file is missing: {relative}")
    for reference in report.claims:
        path = execution_dir / "claims" / f"{reference.claim_id}-{reference.version}.json"
        if _read_model(path, Claim, "P2 claim snapshot") != reference:
            raise ReconstructionOutputError("P2 claim snapshot differs from the report")
    for result in report.results:
        path = execution_dir / "results" / f"{result.result_id}.json"
        if _normalized_bytes(path) != _legacy_json_bytes(result):
            raise ReconstructionOutputError("P2 result snapshot bytes drift")
    if _normalized_bytes(execution_dir / "report.json") != _legacy_json_bytes(report):
        raise ReconstructionOutputError("P2 report bytes drift")
    if _normalized_bytes(execution_dir / "execution-map.json") != (
        _legacy_json_bytes(execution_map)
    ):
        raise ReconstructionOutputError("P2 execution-map bytes drift")
    if _normalized_bytes(execution_dir / "case-manifest.snapshot.json") != (
        _legacy_json_bytes(manifest)
    ):
        raise ReconstructionOutputError("P2 manifest snapshot bytes drift")
    capabilities = _read_json(execution_dir / "capabilities.json", "P2 capabilities")
    if capabilities != [item.model_dump(mode="json") for item in report.capabilities]:
        raise ReconstructionOutputError("P2 capabilities drift")
    expected_report_markdown = render_case_markdown(report).encode("utf-8")
    if _normalized_bytes(execution_dir / "report.md") != expected_report_markdown:
        raise ReconstructionOutputError("P2 report Markdown drift")
    return report, manifest, execution_map


def _json_bytes(value) -> bytes:
    payload = value.model_dump(mode="json") if hasattr(value, "model_dump") else value
    return (json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False) + "\n").encode(
        "utf-8"
    )


def _p3_snapshot(
    repo_root: Path,
    dossier_dir: Path,
    plan: DossierPlan,
    execution_dir: Path,
) -> tuple[DossierIndex, object]:
    stored_index = verify_dossier_bundle(repo_root, dossier_dir)
    snapshot = _read_model(dossier_dir / "plan.snapshot.json", DossierPlan, "P3 plan")
    if snapshot != plan:
        raise ReconstructionOutputError("P3 plan snapshot differs from the committed plan")
    owner = _owned_files(dossier_dir / P6_P3_OWNER, "P3 owner manifest")
    p3_build = build_dossiers(
        repo_root,
        plan,
        execution_dir,
        include_execution_artifacts=False,
        stable_execution_provenance=True,
    )
    expected_index = build_dossier_index(p3_build, generated_at=stored_index.generated_at)
    if stored_index != expected_index:
        stored_payload = stored_index.model_dump(mode="json")
        expected_payload = expected_index.model_dump(mode="json")
        differences = sorted(
            key
            for key in set(stored_payload) | set(expected_payload)
            if stored_payload.get(key) != expected_payload.get(key)
        )
        detail: list[str] = []
        for stored_entry, expected_entry in zip(
            stored_index.entries, expected_index.entries, strict=False
        ):
            entry_payload = stored_entry.model_dump(mode="json")
            expected_payload = expected_entry.model_dump(mode="json")
            changed = sorted(
                key
                for key in set(entry_payload) | set(expected_payload)
                if entry_payload.get(key) != expected_payload.get(key)
            )
            if changed:
                detail.append(f"{stored_entry.case_id}: " + ", ".join(changed))
        raise ReconstructionOutputError(
            "P3 dossier index does not match fresh assembly from P2 evidence: "
            + ", ".join(differences)
            + ("; " + "; ".join(detail) if detail else "")
        )
    expected_files = set(_p3_expected_files(stored_index, plan, p3_build.cases))
    owner_expected = expected_files - {P6_P3_OWNER}
    if owner != tuple(sorted(owner_expected)):
        raise ReconstructionOutputError("P3 owner manifest is not the exact expected file set")
    if _normalized_bytes(dossier_dir / "dossier-index.json") != (_legacy_json_bytes(stored_index)):
        raise ReconstructionOutputError("P3 dossier-index bytes drift")
    for item in p3_build.cases:
        case_id = item.context.case.case_id
        stored = _read_model(
            dossier_dir / "dossiers" / f"{case_id}.dossier.json",
            ValidationDossier,
            f"{case_id} dossier",
        )
        if stored != item.dossier:
            raise ReconstructionOutputError(f"{case_id} dossier does not match fresh assembly")
    return stored_index, p3_build


def _execution_counts(report: QualificationReport) -> P6ExecutionCounts:
    systems = [result.system for result in report.results]
    counts = {
        "p2_sympy_executions": systems.count("sympy"),
        "p2_z3_executions": systems.count("z3"),
        "p2_lean_executions": systems.count("lean4"),
        "p2_rocq_executions": systems.count("rocq"),
    }
    return P6ExecutionCounts(
        p2_adapter_executions=len(systems),
        **counts,
    )


def _stdout_lines(notebook) -> tuple[str, ...]:
    lines: list[str] = []
    for cell in notebook.cells:
        if cell.cell_type != "code" or cell.metadata.get("p4_role") != "summary":
            continue
        for output in cell.outputs:
            if output.output_type == "stream" and output.name == "stdout":
                lines.extend(str(output.text).splitlines())
    return tuple(lines)


def _expected_summary(projection: ReconstructionNotebookProjection) -> tuple[str, ...]:
    lines = [
        f"historical-conclusion: {projection.historical_dossier.conclusion.status.value}",
        f"modern-conclusion: {projection.modern_dossier.conclusion.status.value}",
        f"false-conclusion: {projection.false_dossier.conclusion.status.value}",
        f"reconstruction-standing: {projection.reconstruction_contract.correspondence_standing}",
        f"semantic-equivalence: {projection.reconstruction_contract.semantic_equivalence}",
        f"kernel-audit: {projection.kernel_statement_audit.status}",
    ]
    for system in projection.kernel_statement_audit.systems:
        lines.append(
            f"kernel: {system.system} | {system.status} | {system.axiom_status} | {system.axioms}"
        )
    counts = projection.execution_counts
    lines.extend(
        [
            f"p2-adapter-executions: {counts.p2_adapter_executions}",
            f"dossier-adapter-executions: {counts.dossier_adapter_executions}",
            f"notebook-adapter-executions: {counts.notebook_adapter_executions}",
        ]
    )
    return tuple(lines)


def _stage(
    staged: Path,
    *,
    repo_root: Path,
    build: ReconstructionBuild,
    p3_build,
    notebook_plan: ReconstructionNotebookPlan,
) -> None:
    staged.mkdir(parents=True, exist_ok=True)
    plan = build.plan
    _write_json(staged / "qualification-plan.snapshot.json", plan)
    _write_json(staged / "source-reference.json", build.source_reference)
    _write_json(staged / "reconstruction-contract.json", build.contract)
    _write_json(staged / "historical" / "dossier.json", build.historical_dossier)
    execution = staged / "execution"
    execution.mkdir(parents=True, exist_ok=True)
    for path in sorted(build.p2_bundle_dir.rglob("*")):
        if not path.is_file():
            continue
        target = execution / path.relative_to(build.p2_bundle_dir)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, target)
    dossier_index = write_dossier_bundle(
        p3_build,
        repo_root,
        staged / "dossiers",
        clean=True,
        clock=lambda _: build.p3_index.generated_at,
    )
    if dossier_index != build.p3_index:
        raise ReconstructionOutputError("P3 index changed during staging")
    _write_json(
        staged / "statement-audits" / "kernel-statement-audit.json",
        build.kernel_audit,
    )
    _write_json(staged / "kernel-dependencies.json", build.kernel_dependencies)
    _write_json(staged / "dependency-graph.json", build.projection.dependency_graph)
    _write_json(staged / "invalidation-projection.json", build.projection.invalidation)
    (staged / DATA_FILE).write_bytes(build.rendered.data_bytes)
    (staged / notebook_plan.output_filename).write_bytes(build.rendered.source_bytes)
    executed_name = f"{Path(notebook_plan.output_filename).stem}.executed.ipynb"
    (staged / executed_name).write_bytes(build.execution.executed_bytes)
    _write_json(staged / "notebook-execution.json", build.execution.record)
    _write_json(staged / "qualification-index.json", build.index)
    (staged / "qualification-report.md").write_bytes(_report(build).encode("utf-8"))
    owner = ReconstructionBundleOwner(
        owned_files=_expected_bundle_files(
            plan,
            notebook_plan,
            build.p2_report,
            build.p2_manifest,
            build.p3_index,
            load_dossier_plan(repo_root / plan.dossier_plan_path),
            p3_build.cases,
        )
    )
    _write_json(staged / OWNER_FILE, owner)


def _remove_empty_directories(root: Path) -> None:
    if not root.is_dir():
        return
    for path in sorted(
        (item for item in root.rglob("*") if item.is_dir()),
        key=lambda item: len(item.parts),
        reverse=True,
    ):
        with contextlib.suppress(OSError):
            path.rmdir()
    with contextlib.suppress(OSError):
        root.rmdir()


def _clean(
    output: Path,
    plan: ReconstructionPlan,
    notebook_plan: ReconstructionNotebookPlan,
) -> None:
    if not output.is_dir():
        return
    owner_path = output / OWNER_FILE
    known_roots = ("execution", "dossiers", "historical", "statement-audits")
    if owner_path.is_file():
        owner = _read_model(owner_path, ReconstructionBundleOwner, "P6 owner manifest")
        for relative in owner.owned_files:
            safe = safe_relative_path(relative)
            candidate = (output / safe).resolve()
            root = output.resolve()
            if candidate != root and root not in candidate.parents:
                raise ReconstructionOutputError("P6 owned file escapes the bundle")
            if candidate.is_file():
                candidate.unlink()
    else:
        if any((output / item).is_dir() for item in known_roots):
            raise ReconstructionOutputError(
                "refusing to clean an unowned P6 bundle with evidence subdirectories"
            )
    for relative in _p6_expected_files(plan, notebook_plan):
        (output / safe_relative_path(relative)).unlink(missing_ok=True)
    owner_path.unlink(missing_ok=True)
    for item in known_roots:
        _remove_empty_directories(output / item)
    with contextlib.suppress(OSError):
        output.rmdir()


def _publish(
    staged: Path,
    output: Path,
    *,
    clean: bool,
    plan: ReconstructionPlan,
    notebook_plan: ReconstructionNotebookPlan,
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


def _verify_p6_projection(
    *,
    repo_root: Path,
    bundle: Path,
    projection: ReconstructionNotebookProjection,
    source_reference: ReconstructionSourceReference,
    contract: ReconstructionContract,
    historical_dossier: ValidationDossier,
    modern_dossier: ValidationDossier,
    false_dossier: ValidationDossier,
    kernel_audit: KernelStatementAudit,
    kernel_dependencies: KernelDependencies,
    graph: DependencyGraph,
    invalidation: InvalidationProjection,
    rendered: RenderedReconstructionNotebook,
    execution: ExecutedNotebook,
    execution_record: NotebookExecutionRecord,
    stored_index: ReconstructionQualificationIndex,
    notebook_plan: ReconstructionNotebookPlan,
    p3_index: DossierIndex,
    p3_build,
    plan: ReconstructionPlan,
    p2_report: QualificationReport,
    p2_manifest: CaseManifest,
    p2_execution_map: CaseExecutionMap,
    p2_report_sha256: str,
    accepted: dict[str, str],
    reexecute: bool,
) -> None:
    if projection.source_reference != source_reference:
        raise ReconstructionOutputError("P6 projection source reference mismatch")
    if projection.reconstruction_contract != contract:
        raise ReconstructionOutputError("P6 projection reconstruction mismatch")
    if projection.historical_dossier != historical_dossier:
        raise ReconstructionOutputError("P6 projection historical dossier mismatch")
    if projection.modern_dossier != modern_dossier:
        raise ReconstructionOutputError("P6 projection modern dossier mismatch")
    if projection.false_dossier != false_dossier:
        raise ReconstructionOutputError("P6 projection false dossier mismatch")
    if projection.kernel_statement_audit != kernel_audit:
        raise ReconstructionOutputError("P6 projection kernel audit mismatch")
    if projection.kernel_dependencies != kernel_dependencies:
        raise ReconstructionOutputError("P6 projection kernel dependencies mismatch")
    if projection.dependency_graph != graph:
        raise ReconstructionOutputError("P6 projection dependency graph mismatch")
    if projection.invalidation != invalidation:
        raise ReconstructionOutputError("P6 projection invalidation mismatch")
    if projection.execution_counts != _execution_counts(p2_report):
        raise ReconstructionOutputError("P6 projection execution counts mismatch")
    if projection.execution_counts.dossier_adapter_executions != 0:
        raise ReconstructionOutputError("P6 dossier stage invoked a mathematical adapter")
    if projection.execution_counts.notebook_adapter_executions != 0:
        raise ReconstructionOutputError("P6 notebook stage invoked a mathematical adapter")
    if projection.execution_counts.kernel_audit_executions != 0:
        raise ReconstructionOutputError("P6 kernel audit invoked a mathematical adapter")
    expected_index = _build_index(
        repo_root=repo_root,
        plan=plan,
        notebook_plan=notebook_plan,
        source_reference=source_reference,
        contract=contract,
        historical_dossier=historical_dossier,
        modern_dossier=modern_dossier,
        false_dossier=false_dossier,
        p2_report=p2_report,
        p2_execution_map=p2_execution_map,
        p2_report_sha256=p2_report_sha256,
        p3_plan=load_dossier_plan(repo_root / plan.dossier_plan_path),
        p3_index=p3_index,
        kernel_audit=kernel_audit,
        kernel_dependencies=kernel_dependencies,
        rendered=rendered,
        execution=execution,
        execution_counts=projection.execution_counts,
        dependency_graph=graph,
        invalidation=invalidation,
        accepted=accepted,
        generated_at=stored_index.generated_at,
    )
    if expected_index != stored_index:
        raise ReconstructionOutputError("P6 qualification index does not match records")
    if (bundle / "qualification-index.json").read_bytes() != _json_bytes(expected_index):
        raise ReconstructionOutputError("P6 qualification-index bytes drift")
    if (bundle / DATA_FILE).read_bytes() != projection_bytes(projection):
        raise ReconstructionOutputError("P6 notebook data snapshot drift")
    if (bundle / "notebook-execution.json").read_bytes() != _json_bytes(execution_record):
        raise ReconstructionOutputError("P6 execution record bytes drift")
    source_name = notebook_plan.output_filename
    executed_name = f"{Path(source_name).stem}.executed.ipynb"
    if (bundle / source_name).read_bytes() != rendered.source_bytes:
        raise ReconstructionOutputError("P6 source notebook does not match trusted rendering")
    if (bundle / executed_name).read_bytes() != execution.executed_bytes:
        raise ReconstructionOutputError("P6 executed notebook bytes drift")
    if hashlib.sha256(rendered.source_bytes).hexdigest() != stored_index.source_notebook_sha256:
        raise ReconstructionOutputError("P6 source notebook hash mismatch")
    if execution.executed_sha256 != stored_index.executed_notebook_sha256:
        raise ReconstructionOutputError("P6 executed notebook hash mismatch")
    if execution.canonical_sha256 != stored_index.canonical_executed_sha256:
        raise ReconstructionOutputError("P6 canonical executed hash mismatch")
    if execution_record.source_notebook_sha256 != stored_index.source_notebook_sha256:
        raise ReconstructionOutputError("P6 execution source hash mismatch")
    if execution_record.notebook_data_sha256 != stored_index.notebook_data_sha256:
        raise ReconstructionOutputError("P6 execution data hash mismatch")
    if execution_record.executed_notebook_sha256 != stored_index.executed_notebook_sha256:
        raise ReconstructionOutputError("P6 execution output hash mismatch")
    if execution_record.canonical_executed_sha256 != stored_index.canonical_executed_sha256:
        raise ReconstructionOutputError("P6 execution canonical hash mismatch")
    if execution_record.execution_record_id != stored_index.execution_record_id:
        raise ReconstructionOutputError("P6 execution record ID mismatch")
    if execution_record.status != "succeeded" or execution_record.errors:
        raise ReconstructionOutputError("P6 notebook execution did not succeed cleanly")
    if execution_record.mathematical_adapters_invoked != 0:
        raise ReconstructionOutputError("P6 notebook invoked a mathematical adapter")
    if execution_record.network_used or execution_record.shell_used:
        raise ReconstructionOutputError("P6 notebook used network or shell access")
    if execution_record.retries != 0:
        raise ReconstructionOutputError("P6 notebook used a retry")
    if execution_record.kernel_name != notebook_plan.execution_policy.kernel_name:
        raise ReconstructionOutputError("P6 execution kernel does not match the plan")
    if execution_record.timeout_seconds != notebook_plan.execution_policy.timeout_seconds:
        raise ReconstructionOutputError("P6 execution timeout does not match the plan")
    try:
        import nbformat
    except ImportError as exc:  # pragma: no cover
        raise ReconstructionOutputError("nbformat is unavailable") from exc
    source_notebook = nbformat.reads(rendered.source_bytes.decode("utf-8"), as_version=4)
    executed_notebook = nbformat.reads(execution.executed_bytes.decode("utf-8"), as_version=4)
    if canonical_executed_hash(executed_notebook) != stored_index.canonical_executed_sha256:
        raise ReconstructionOutputError("P6 canonical executed hash does not match bytes")
    errors = (*audit_code_cells(source_notebook), *audit_code_cells(executed_notebook))
    if errors:
        raise ReconstructionOutputError("P6 forbidden code-cell operation: " + "; ".join(errors))
    _validate_executed_outputs(source_notebook, executed_notebook)
    if _stdout_lines(executed_notebook) != _expected_summary(projection):
        raise ReconstructionOutputError("P6 executed summary output does not match records")
    expected_report = _report(
        ReconstructionBuild(
            plan=plan,
            source_reference=source_reference,
            contract=contract,
            historical_dossier=historical_dossier,
            modern_dossier=modern_dossier,
            false_dossier=false_dossier,
            p2_report=p2_report,
            p2_manifest=p2_manifest,
            p2_execution_map=p2_execution_map,
            p2_bundle_dir=bundle / "execution",
            p3_index=p3_index,
            kernel_audit=kernel_audit,
            kernel_dependencies=kernel_dependencies,
            projection=projection,
            rendered=rendered,
            execution=execution,
            index=stored_index,
        )
    )
    if (bundle / "qualification-report.md").read_bytes() != expected_report.encode("utf-8"):
        raise ReconstructionOutputError("P6 qualification report does not match records")
    if reexecute:
        with tempfile.TemporaryDirectory(prefix="math-p6-verify-") as directory:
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
                raise ReconstructionOutputError(f"P6 notebook re-execution failed: {exc}") from exc
        if reexecuted.canonical_sha256 != stored_index.canonical_executed_sha256:
            raise ReconstructionOutputError("P6 re-execution changed canonical output")
        if _stdout_lines(reexecuted.notebook) != _stdout_lines(executed_notebook):
            raise ReconstructionOutputError("P6 re-execution changed summary output")


def verify_reconstruction_bundle(
    repo_root: Path,
    bundle_dir: Path,
    *,
    plan_path: Path,
    reexecute: bool = True,
) -> ReconstructionQualificationIndex:
    repo_root = repo_root.resolve()
    path = bundle_dir if bundle_dir.is_absolute() else repo_root / bundle_dir
    path = path.resolve()
    if path == repo_root or repo_root not in path.parents:
        raise ReconstructionOutputError("P6 bundle must be inside the repository")
    if not path.is_dir():
        raise ReconstructionOutputError("P6 bundle does not exist")
    plan = validate_reconstruction_plan(repo_root, plan_path)
    (
        source_reference,
        contract,
        historical,
        modern,
        false,
        case_manifest,
        dossier_plan,
        notebook_plan,
        historical_dossier,
    ) = _load_context(repo_root, plan)
    del modern, false, case_manifest
    for name in (*P6_ROOT_FILES, OWNER_FILE):
        if not (path / name).is_file():
            raise ReconstructionOutputError(f"P6 bundle is missing {name}")
    snapshot = _read_model(
        path / "qualification-plan.snapshot.json", ReconstructionPlan, "P6 plan snapshot"
    )
    if snapshot != plan:
        raise ReconstructionOutputError("P6 plan snapshot does not match the committed plan")
    stored_source = _read_model(
        path / "source-reference.json",
        ReconstructionSourceReference,
        "P6 source reference",
    )
    if stored_source != source_reference:
        raise ReconstructionOutputError("P6 source-reference snapshot mismatch")
    stored_contract = _read_model(
        path / "reconstruction-contract.json",
        ReconstructionContract,
        "P6 reconstruction contract",
    )
    if stored_contract != contract:
        raise ReconstructionOutputError("P6 reconstruction-contract snapshot mismatch")
    stored_historical = _read_model(
        path / "historical" / "dossier.json",
        ValidationDossier,
        "P6 historical dossier",
    )
    if stored_historical != historical_dossier:
        raise ReconstructionOutputError("P6 historical dossier differs from the P5 dossier")
    p2_report, p2_manifest, p2_execution_map = _p2_snapshot(repo_root, path / "execution", plan)
    p3_index, p3_build = _p3_snapshot(
        repo_root, path / "dossiers", dossier_plan, path / "execution"
    )
    by_case = {item.context.case.case_id: item.dossier for item in p3_build.cases}
    modern_dossier = by_case["pythagorean-coordinate"]
    false_dossier = by_case["pythagorean-all-triangles"]
    try:
        kernel_audit, kernel_dependencies = build_kernel_statement_audit(
            repo_root,
            plan,
            next(
                item
                for item in p2_report.claims
                if item.claim_id == stored_contract.modern_claim_id
                and item.version == stored_contract.modern_claim_version
            ),
            p2_report,
        )
    except ReconstructionAuditError as exc:
        raise ReconstructionOutputError(str(exc)) from exc
    stored_audit = _read_model(
        path / "statement-audits" / "kernel-statement-audit.json",
        KernelStatementAudit,
        "P6 kernel statement audit",
    )
    stored_dependencies = _read_model(
        path / "kernel-dependencies.json", KernelDependencies, "P6 kernel dependencies"
    )
    if kernel_audit != stored_audit:
        raise ReconstructionOutputError("P6 kernel statement audit does not match evidence")
    if kernel_dependencies != stored_dependencies:
        raise ReconstructionOutputError("P6 kernel dependencies do not match evidence")
    graph = _build_dependency_graph(
        plan=plan,
        source_reference=source_reference,
        contract=contract,
        historical=historical,
        modern=next(
            item
            for item in p2_report.claims
            if item.claim_id == stored_contract.modern_claim_id
            and item.version == stored_contract.modern_claim_version
        ),
        false=next(
            item
            for item in p2_report.claims
            if item.claim_id == false_dossier.communication.claim.claim_id
            and item.version == false_dossier.communication.claim.version
        ),
        p2_execution_map=p2_execution_map,
        kernel_audit=kernel_audit,
        kernel_dependencies=kernel_dependencies,
        historical_dossier_id=historical_dossier.dossier_id,
        modern_dossier_id=modern_dossier.dossier_id,
        false_dossier_id=false_dossier.dossier_id,
        notebook_id=notebook_plan.notebook_plan_id,
    )
    invalidation = compute_invalidation(graph, ())
    stored_graph = _read_model(
        path / "dependency-graph.json", DependencyGraph, "P6 dependency graph"
    )
    stored_invalidation = _read_model(
        path / "invalidation-projection.json",
        InvalidationProjection,
        "P6 invalidation projection",
    )
    if graph != stored_graph:
        raise ReconstructionOutputError("P6 dependency graph does not match records")
    if invalidation != stored_invalidation:
        raise ReconstructionOutputError("P6 invalidation projection does not match records")
    projection = _build_projection(
        plan=plan,
        notebook_plan=notebook_plan,
        source_reference=source_reference,
        contract=contract,
        historical_dossier=historical_dossier,
        modern_dossier=modern_dossier,
        false_dossier=false_dossier,
        kernel_audit=kernel_audit,
        kernel_dependencies=kernel_dependencies,
        dependency_graph=graph,
        invalidation=invalidation,
        execution_counts=_execution_counts(p2_report),
    )
    stored_projection = _read_model(
        path / DATA_FILE,
        ReconstructionNotebookProjection,
        "P6 notebook data",
    )
    if stored_projection != projection:
        raise ReconstructionOutputError("P6 notebook projection does not match records")
    if (path / DATA_FILE).read_bytes() != projection_bytes(projection):
        raise ReconstructionOutputError("P6 notebook data snapshot drift")
    rendered = render_reconstruction_notebook(notebook_plan, projection)
    stored_index = _read_model(
        path / "qualification-index.json",
        ReconstructionQualificationIndex,
        "P6 qualification index",
    )
    record = _read_model(
        path / "notebook-execution.json",
        NotebookExecutionRecord,
        "P6 execution record",
    )
    try:
        import nbformat
    except ImportError as exc:  # pragma: no cover
        raise ReconstructionOutputError("nbformat is unavailable") from exc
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
    _verify_p6_projection(
        repo_root=repo_root,
        bundle=path,
        projection=projection,
        source_reference=source_reference,
        contract=contract,
        historical_dossier=historical_dossier,
        modern_dossier=modern_dossier,
        false_dossier=false_dossier,
        kernel_audit=kernel_audit,
        kernel_dependencies=kernel_dependencies,
        graph=graph,
        invalidation=invalidation,
        rendered=rendered,
        execution=execution,
        execution_record=record,
        stored_index=stored_index,
        notebook_plan=notebook_plan,
        p3_index=p3_index,
        p3_build=p3_build,
        plan=plan,
        p2_report=p2_report,
        p2_manifest=p2_manifest,
        p2_execution_map=p2_execution_map,
        p2_report_sha256=sha256_file(path / "execution" / "report.json", normalize_lf=True),
        accepted=accepted,
        reexecute=reexecute,
    )
    owner = _read_model(path / OWNER_FILE, ReconstructionBundleOwner, "P6 owner manifest")
    expected_files = _expected_bundle_files(
        plan,
        notebook_plan,
        p2_report,
        p2_manifest,
        p3_index,
        dossier_plan,
        p3_build.cases,
    )
    if owner.owned_files != expected_files:
        raise ReconstructionOutputError("P6 owner manifest is not the exact expected file set")
    for relative in expected_files:
        if not (path / safe_relative_path(relative)).is_file():
            raise ReconstructionOutputError(f"P6 owner file is missing: {relative}")
    return stored_index


def build_reconstruction_bundle(
    repo_root: Path,
    plan_path: Path,
    output_dir: Path,
    *,
    clean: bool = False,
    clock=datetime.now,
) -> ReconstructionBuild:
    repo_root = repo_root.resolve()
    plan = validate_reconstruction_plan(repo_root, plan_path)
    (
        source_reference,
        contract,
        historical,
        modern,
        false,
        _case_manifest,
        dossier_plan,
        notebook_plan,
        historical_dossier,
    ) = _load_context(repo_root, plan)
    output = _ensure_output(repo_root, output_dir)
    output.parent.mkdir(parents=True, exist_ok=True)
    execution_dir = Path(tempfile.mkdtemp(prefix=".p6-exec-", dir=output.parent))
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
        if len(p2_report.results) != 6:
            raise ReconstructionOutputError("P6 case run did not execute six checks")
        if {item.system for item in p2_report.capabilities} != {
            "sympy",
            "z3",
            "lean4",
            "rocq",
        }:
            raise ReconstructionOutputError("P6 case run lacks a required system capability")
        if not all(item.available for item in p2_report.capabilities):
            raise ReconstructionOutputError("P6 case run requires every declared system")
        p3_build = build_dossiers(
            repo_root,
            dossier_plan,
            execution_dir,
            include_execution_artifacts=False,
            stable_execution_provenance=True,
        )
        p3_index = build_dossier_index(p3_build, generated_at=clock(UTC))
        by_case = {item.context.case.case_id: item.dossier for item in p3_build.cases}
        modern_dossier = by_case["pythagorean-coordinate"]
        false_dossier = by_case["pythagorean-all-triangles"]
        if modern_dossier.conclusion.status is not ConclusionStatus.FORMAL_STATEMENT_VERIFIED:
            raise ReconstructionOutputError(
                "modern dossier did not reach formal_statement_verified"
            )
        if false_dossier.conclusion.status is not (
            ConclusionStatus.REFUTED_BY_VALID_COUNTEREXAMPLE
        ):
            raise ReconstructionOutputError("negative control did not refute the false claim")
        if historical_dossier.conclusion.status is not ConclusionStatus.NOT_EVALUATED:
            raise ReconstructionOutputError("historical dossier was unexpectedly upgraded")
        try:
            kernel_audit, kernel_dependencies = build_kernel_statement_audit(
                repo_root,
                plan,
                next(
                    item
                    for item in p2_report.claims
                    if item.claim_id == modern.claim_id and item.version == modern.version
                ),
                p2_report,
            )
        except ReconstructionAuditError as exc:
            raise ReconstructionOutputError(str(exc)) from exc
        if kernel_audit.status != "structurally_aligned":
            raise ReconstructionOutputError("kernel statement audit is not aligned")
        if any(item.axiom_status != "verified" for item in kernel_audit.systems):
            raise ReconstructionOutputError("kernel axiom baseline is not verified")
        graph = _build_dependency_graph(
            plan=plan,
            source_reference=source_reference,
            contract=contract,
            historical=historical,
            modern=modern,
            false=false,
            p2_execution_map=p2_execution_map,
            kernel_audit=kernel_audit,
            kernel_dependencies=kernel_dependencies,
            historical_dossier_id=historical_dossier.dossier_id,
            modern_dossier_id=modern_dossier.dossier_id,
            false_dossier_id=false_dossier.dossier_id,
            notebook_id=notebook_plan.notebook_plan_id,
        )
        invalidation = compute_invalidation(graph, ())
        execution_counts = _execution_counts(p2_report)
        projection = _build_projection(
            plan=plan,
            notebook_plan=notebook_plan,
            source_reference=source_reference,
            contract=contract,
            historical_dossier=historical_dossier,
            modern_dossier=modern_dossier,
            false_dossier=false_dossier,
            kernel_audit=kernel_audit,
            kernel_dependencies=kernel_dependencies,
            dependency_graph=graph,
            invalidation=invalidation,
            execution_counts=execution_counts,
        )
        rendered = render_reconstruction_notebook(notebook_plan, projection)
        second = render_reconstruction_notebook(notebook_plan, projection)
        if rendered.source_bytes != second.source_bytes:
            raise ReconstructionOutputError("P6 notebook rendering is not deterministic")
        with tempfile.TemporaryDirectory(prefix="math-p6-exec-") as directory:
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
                raise ReconstructionOutputError(str(exc)) from exc
        index = _build_index(
            repo_root=repo_root,
            plan=plan,
            notebook_plan=notebook_plan,
            source_reference=source_reference,
            contract=contract,
            historical_dossier=historical_dossier,
            modern_dossier=modern_dossier,
            false_dossier=false_dossier,
            p2_report=p2_report,
            p2_execution_map=p2_execution_map,
            p2_report_sha256=sha256_file(execution_dir / "report.json", normalize_lf=True),
            p3_plan=dossier_plan,
            p3_index=p3_index,
            kernel_audit=kernel_audit,
            kernel_dependencies=kernel_dependencies,
            rendered=rendered,
            execution=execution,
            execution_counts=execution_counts,
            dependency_graph=graph,
            invalidation=invalidation,
            accepted=_accepted_hashes(repo_root),
            generated_at=clock(UTC),
        )
        build = ReconstructionBuild(
            plan=plan,
            source_reference=source_reference,
            contract=contract,
            historical_dossier=historical_dossier,
            modern_dossier=modern_dossier,
            false_dossier=false_dossier,
            p2_report=p2_report,
            p2_manifest=p2_manifest,
            p2_execution_map=p2_execution_map,
            p2_bundle_dir=execution_dir,
            p3_index=p3_index,
            kernel_audit=kernel_audit,
            kernel_dependencies=kernel_dependencies,
            projection=projection,
            rendered=rendered,
            execution=execution,
            index=index,
        )
        staged = Path(tempfile.mkdtemp(prefix=".p6-stage-", dir=output.parent))
        _stage(
            staged,
            repo_root=repo_root,
            build=build,
            p3_build=p3_build,
            notebook_plan=notebook_plan,
        )
        verify_reconstruction_bundle(
            repo_root,
            staged,
            plan_path=plan_path,
            reexecute=False,
        )
        _publish(
            staged,
            output,
            clean=clean,
            plan=plan,
            notebook_plan=notebook_plan,
        )
    finally:
        shutil.rmtree(execution_dir, ignore_errors=True)
        if staged is not None:
            shutil.rmtree(staged, ignore_errors=True)
    return build
