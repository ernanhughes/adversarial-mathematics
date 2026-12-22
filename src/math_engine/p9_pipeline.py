"""Build, archive, and independently verify a P9 correspondence bundle."""

from __future__ import annotations

import contextlib
import hashlib
import json
import shutil
import tempfile
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace

from math_engine.canonical import (
    safe_relative_path,
    sha256_file,
    sha256_text,
)
from math_engine.cross_kernel import (
    P9Arm,
    P9BundleOwner,
    P9CellCounts,
    P9CellRef,
    P9ClaimSpec,
    P9Corpus,
    P9DeclarationRecord,
    P9Error,
    P9ExtractionRecord,
    P9Plan,
    P9QualificationIndex,
    P9SourceManifest,
    P9System,
    load_model,
)
from math_engine.cross_kernel_comparison import run_comparison
from math_engine.cross_kernel_extraction import ExtractionResult, parse_declarations, run_extraction
from math_engine.notebook_execution import NotebookExecutionRecord, execute_notebook
from math_engine.notebook_plans import NotebookExecutionPolicy
from math_engine.p9_notebook import (
    DATA_FILE,
    P9NotebookProjection,
    RenderedP9Notebook,
    projection_bytes,
    render_p9_notebook,
)

OWNER_FILE = "p9-bundle-owner.json"
INDEX_FILE = "qualification-index.json"
REPORT_FILE = "qualification-report.md"
NOTEBOOK_DATA_FILE = DATA_FILE
ROOT_FILES = (
    "qualification-plan.snapshot.json",
    "source/claim-spec.json",
    "source/corpus.json",
    "source/manifest.json",
    "extraction/extraction-record.json",
    "mappings/definition-map.json",
    "comparison/comparison-record.json",
    "comparison/arm-evaluation.json",
    "comparison/negative-controls.json",
    "comparison/validation-vector.json",
    "verification-protocol.json",
    INDEX_FILE,
    REPORT_FILE,
)


@dataclass(frozen=True)
class P9BuildResult:
    plan: P9Plan
    claim: P9ClaimSpec
    corpus: P9Corpus
    extraction: ExtractionResult
    extraction_record: P9ExtractionRecord
    comparison_bundle: object
    projection: P9NotebookProjection
    rendered: RenderedP9Notebook
    execution: object
    index: P9QualificationIndex
    report: str


def _json_bytes(value) -> bytes:
    payload = (
        value.model_dump(mode="json") if hasattr(value, "model_dump") else value
    )
    return (
        json.dumps(payload, sort_keys=True, indent=2, ensure_ascii=False) + "\n"
    ).encode("utf-8")


def _write_json(path: Path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(_json_bytes(value))


def _read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def _load(repo_root: Path, path: Path, model, label: str):
    target = path if path.is_absolute() else repo_root / path
    return load_model(target, model, label)


def _resolve(repo_root: Path, value: Path) -> Path:
    return value if value.is_absolute() else repo_root / value


def validate_plan(
    repo_root: Path, plan_path: Path
) -> tuple[P9Plan, P9ClaimSpec, P9Corpus]:
    repo_root = repo_root.resolve()
    plan = _load(repo_root, plan_path, P9Plan, "P9 plan")
    claim = _load(repo_root, Path(plan.claim_spec_path), P9ClaimSpec, "P9 claim")
    corpus = _load(repo_root, Path(plan.corpus_path), P9Corpus, "P9 corpus")
    if sha256_file(repo_root / plan.claim_spec_path, normalize_lf=True) != (
        plan.claim_spec_sha256
    ):
        raise P9Error("P9 claim specification hash does not match the plan")
    if sha256_file(repo_root / plan.corpus_path, normalize_lf=True) != (
        plan.corpus_sha256
    ):
        raise P9Error("P9 corpus hash does not match the plan")
    if claim.claim_id != corpus.claim_id:
        raise P9Error("P9 corpus claim ID does not match the claim specification")
    declaration_ids = {item.declaration_id for item in plan.declarations}
    declaration_by_id = {item.declaration_id: item for item in plan.declarations}
    for case in corpus.cases:
        for declaration_id in (case.lean_declaration_id, case.rocq_declaration_id):
            if declaration_id not in declaration_ids:
                raise P9Error(
                    f"case {case.case_id} names unknown declaration {declaration_id}"
                )
        lean = declaration_by_id[case.lean_declaration_id]
        rocq = declaration_by_id[case.rocq_declaration_id]
        if lean.system is not P9System.LEAN4 or rocq.system is not P9System.ROCQ:
            raise P9Error(f"case {case.case_id} declaration systems are reversed")
        if case.kind.value == "coverage":
            if lean.claim_role != "coverage" or rocq.claim_role != "coverage":
                raise P9Error("coverage cases must use coverage declarations")
        elif lean.claim_role == "coverage" or rocq.claim_role == "coverage":
            raise P9Error("scored cases must not use coverage declarations")
    known_mappings = {item.mapping_id for item in corpus.mappings}
    for case in corpus.cases:
        if set(case.required_mapping_ids) - known_mappings:
            raise P9Error(f"case {case.case_id} names unknown mappings")
    source_by_id = {item.source_id: item for item in plan.sources}
    for source in plan.sources:
        path = repo_root / source.path
        if not path.is_file():
            raise P9Error(f"P9 source is missing: {source.path}")
        if sha256_file(path, normalize_lf=True) != source.sha256:
            raise P9Error(f"P9 source hash changed: {source.path}")
    for declaration in plan.declarations:
        source = source_by_id[declaration.source_id]
        audit = source_by_id[declaration.audit_source_id]
        if source.role not in {"declaration_source", "audit_driver"}:
            raise P9Error(
                f"declaration {declaration.declaration_id} does not use a "
                "declaration source"
            )
        if audit.role != "audit_driver":
            raise P9Error(
                f"declaration {declaration.declaration_id} does not use an audit driver"
            )
        if source.system is not declaration.system or audit.system is not declaration.system:
            raise P9Error("declaration source system mismatch")
    for module in plan.build_lean_modules:
        if not any(
            item.system is P9System.LEAN4
            and item.module == module
            and item.role in {"declaration_source", "build_config"}
            for item in plan.sources
        ):
            raise P9Error(f"Lean build module {module} has no source pin")
    for module in plan.build_rocq_modules:
        if not any(
            item.system is P9System.ROCQ
            and item.module == module
            and item.role == "declaration_source"
            for item in plan.sources
        ):
            raise P9Error(f"Rocq build module {module} has no source pin")
    if len({Path(item.path).name for item in plan.sources}) != len(plan.sources):
        raise P9Error("P9 source snapshots require unique basenames")
    for artifact in plan.protected_artifacts:
        path = repo_root / artifact.path
        if not path.is_file():
            raise P9Error(f"protected artifact is missing: {artifact.path}")
        if sha256_file(path, normalize_lf=True) != artifact.sha256:
            raise P9Error(f"protected artifact changed: {artifact.path}")
    return plan, claim, corpus


def _protected_hashes(repo_root: Path, plan: P9Plan) -> dict[str, str]:
    return {
        item.path: sha256_file(repo_root / item.path, normalize_lf=True)
        for item in plan.protected_artifacts
    }


def _source_texts(repo_root: Path, plan: P9Plan) -> dict[str, str]:
    return {
        item.source_id: (repo_root / item.path).read_text(encoding="utf-8")
        for item in plan.sources
    }


def _build_extraction_record(
    extraction: ExtractionResult,
) -> P9ExtractionRecord:
    commands = {item.command_id: item for item in extraction.manifest.kernel_commands}
    try:
        lean_audit = commands["lean-audit"]
        rocq_audit = commands["rocq-audit"]
    except KeyError as exc:
        raise P9Error("kernel audit command is missing") from exc
    return P9ExtractionRecord(
        extraction_id="",
        manifest_id=extraction.manifest.manifest_id,
        declaration_record_ids=tuple(
            sorted(item.record_id for item in extraction.declarations)
        ),
        lean_audit_stdout_sha256=lean_audit.stdout_sha256,
        rocq_audit_stdout_sha256=rocq_audit.stdout_sha256,
        limitations=(
            "The extraction records actual kernel output; it does not establish "
            "cross-kernel equivalence.",
        ),
    )


def _build_projection(
    *,
    plan: P9Plan,
    claim: P9ClaimSpec,
    corpus: P9Corpus,
    extraction: ExtractionResult,
    comparison_bundle,
) -> P9NotebookProjection:
    # Runtime is environment-dependent. Keep it in the arm-evaluation record,
    # but exclude it from the reader-facing projection so the notebook identity
    # is reproducible across machines.
    stable_arm_evaluation = comparison_bundle.arm_evaluation.model_copy(
        update={
            "metrics": tuple(
                metric.model_copy(update={"runtime_ms": 0})
                for metric in comparison_bundle.arm_evaluation.metrics
            )
        }
    )
    return P9NotebookProjection(
        projection_id="",
        plan_id=plan.plan_id,
        claim=claim,
        corpus=corpus,
        declarations=extraction.declarations,
        definition_map=comparison_bundle.definition_map,
        assumptions=comparison_bundle.assumptions,
        comparison=comparison_bundle.comparison,
        case_results=comparison_bundle.case_results,
        arm_evaluation=stable_arm_evaluation,
        negative_controls=comparison_bundle.negative_controls,
        vector=comparison_bundle.vector,
        source_manifest_id=extraction.manifest.manifest_id,
        limitations=tuple(
            list(plan.limitations)
            + list(corpus.limitations)
            + list(comparison_bundle.vector.limitations)
        ),
    )


def _build_index(
    *,
    plan: P9Plan,
    claim: P9ClaimSpec,
    corpus: P9Corpus,
    extraction: ExtractionResult,
    extraction_record: P9ExtractionRecord,
    comparison_bundle,
    rendered: RenderedP9Notebook,
    execution,
    repo_root: Path,
) -> P9QualificationIndex:
    cells = []
    for cell, (cell_id, role) in zip(
        rendered.notebook.cells, rendered.cell_roles, strict=True
    ):
        if cell.id != cell_id:
            raise P9Error("P9 notebook cell IDs drifted")
        cells.append(P9CellRef(cell_id=cell_id, cell_type=cell.cell_type, role=role))
    markdown = sum(1 for cell in rendered.notebook.cells if cell.cell_type == "markdown")
    code = sum(1 for cell in rendered.notebook.cells if cell.cell_type == "code")
    command_counts = {"lean4": 0, "rocq": 0}
    for command in extraction.manifest.kernel_commands:
        command_counts[command.system.value] += 1
    return P9QualificationIndex(
        index_id="",
        plan_id=plan.plan_id,
        plan_content_hash=plan.content_hash,
        claim_spec_id=claim.claim_spec_id,
        claim_spec_content_hash=claim.content_hash,
        corpus_id=corpus.corpus_id,
        corpus_content_hash=corpus.content_hash,
        source_manifest_id=extraction.manifest.manifest_id,
        source_manifest_content_hash=extraction.manifest.content_hash,
        extraction_id=extraction_record.extraction_id,
        extraction_content_hash=extraction_record.content_hash,
        declaration_record_ids=tuple(
            sorted(item.record_id for item in extraction.declarations)
        ),
        definition_map_id=comparison_bundle.definition_map.map_id,
        definition_map_content_hash=comparison_bundle.definition_map.content_hash,
        assumption_comparison_ids=tuple(
            sorted(item.comparison_id for item in comparison_bundle.assumptions)
        ),
        comparison_id=comparison_bundle.comparison.comparison_id,
        comparison_content_hash=comparison_bundle.comparison.content_hash,
        arm_evaluation_id=comparison_bundle.arm_evaluation.evaluation_id,
        arm_evaluation_content_hash=comparison_bundle.arm_evaluation.content_hash,
        negative_control_id=comparison_bundle.negative_controls.record_id,
        negative_control_content_hash=comparison_bundle.negative_controls.content_hash,
        vector_id=comparison_bundle.vector.vector_id,
        vector_content_hash=comparison_bundle.vector.content_hash,
        notebook_data_sha256=rendered.data_sha256,
        source_notebook_sha256=hashlib.sha256(rendered.source_bytes).hexdigest(),
        executed_notebook_sha256=execution.executed_sha256,
        canonical_executed_sha256=execution.canonical_sha256,
        execution_record_id=execution.record.execution_record_id,
        execution_record_content_hash=execution.record.content_hash,
        cell_counts=P9CellCounts(
            total=len(rendered.notebook.cells), markdown=markdown, code=code
        ),
        cells=tuple(cells),
        kernel_execution_counts=command_counts,
        protected_artifact_hashes=_protected_hashes(repo_root, plan),
        limitations=tuple(
            list(plan.limitations)
            + list(corpus.limitations)
            + list(comparison_bundle.vector.limitations)
        ),
    )


def _report(
    *,
    plan: P9Plan,
    claim: P9ClaimSpec,
    corpus: P9Corpus,
    extraction: ExtractionResult,
    comparison_bundle,
    projection: P9NotebookProjection,
    index: P9QualificationIndex,
) -> str:
    primary = next(
        item
        for item in comparison_bundle.case_results
        if item.kind.value == "positive"
    )
    lean = next(
        item
        for item in extraction.declarations
        if item.declaration_id == primary.lean_declaration_id
    )
    rocq = next(
        item
        for item in extraction.declarations
        if item.declaration_id == primary.rocq_declaration_id
    )
    lines = [
        "# MATH-VAL01-P9 cross-kernel proof correspondence",
        "",
        f"- Claim: `{claim.claim_id}@{claim.version}`",
        f"- Claim specification: `{claim.claim_spec_id}`",
        f"- Corpus/protocol: `{corpus.corpus_id}`",
        f"- Plan: `{plan.plan_id}`",
        f"- Index: `{index.index_id}`",
        f"- Canonical executed notebook: `{index.canonical_executed_sha256}`",
        "",
        "## Intended claim",
        "",
        claim.human_statement,
        "",
        "## Primary kernel declarations",
        "",
        "| System | Declaration | Kernel accepted | Axioms |",
        "|---|---|---|---|",
        f"| Lean 4 | `{lean.name}` | {lean.kernel_accepted} | "
        f"{', '.join(lean.axioms)} |",
        f"| Rocq | `{rocq.name}` | {rocq.kernel_accepted} | "
        f"{', '.join(rocq.axioms)} |",
        "",
        "### Lean kernel type",
        "",
        "```text",
        lean.kernel_signature,
        "```",
        "",
        "### Rocq kernel type",
        "",
        "```text",
        rocq.kernel_signature,
        "```",
        "",
        "## Correspondence classification",
        "",
        "| Field | Value |",
        "|---|---|",
        f"| Primary classification | `{primary.classification.value}` |",
        f"| Strongest evidence layer | `{primary.evidence_level.value}` |",
        f"| Formal equivalence | `{primary.formal_equivalence}` |",
        f"| Cross-kernel support | `{projection.vector.cross_kernel_correspondence.value}` |",
        f"| Definition mapping | `{projection.vector.definition_mapping_status.value}` |",
        f"| Negative controls | `{projection.vector.negative_control_detection}` |",
        f"| Historical correspondence | `{projection.vector.historical_correspondence}` |",
        "",
        "The strongest supported classification is `structurally_consistent`. "
        "It is not a formal cross-kernel equivalence proof.",
        "",
        "## Corpus results",
        "",
        "| Case | Kind | Classification | Expected | D assumptions | Reasons |",
        "|---|---|---|---|---|---|",
    ]
    for result in comparison_bundle.case_results:
        d_arm = next(
            item for item in result.arm_results if item.arm is P9Arm.D_ASSUMPTIONS
        )
        lines.append(
            f"| `{result.case_id}` | {result.kind.value} | "
            f"`{result.classification.value}` | {result.expectation_met} | "
            f"`{d_arm.outcome.value}` | {', '.join(result.reason_codes) or '-'} |"
        )
    lines.extend(
        [
            "",
            "## Negative controls",
            "",
            f"- Scored negative controls: "
            f"`{len(projection.negative_controls.negative_case_ids)}`",
            f"- Kernel-accepted pairs: "
            f"`{len(projection.negative_controls.kernel_accepted_pair_ids)}`",
            f"- Detected by arm D: "
            f"`{len(projection.negative_controls.detected_case_ids)}`",
            f"- Status: `{projection.negative_controls.status}`",
            "",
            "## Baseline metrics",
            "",
            "| Arm | Detected | False acceptance | False rejection | Inconclusive | Coverage |",
            "|---|---:|---:|---:|---:|---:|",
        ]
    )
    for metric in projection.arm_evaluation.metrics:
        lines.append(
            f"| `{metric.arm.value}` | {metric.true_mismatch_detection} | "
            f"{metric.false_acceptance} | {metric.false_rejection} | "
            f"{metric.inconclusive} | {metric.coverage} |"
        )
    lines.extend(
        [
            "",
            "Runtime is recorded in `comparison/arm-evaluation.json`. It is "
            "excluded from the semantic notebook and report identities because "
            "it is environment-dependent.",
            "",
            "## Definition mappings",
            "",
            "| Mapping | Concept | Status | Unresolved differences |",
            "|---|---|---|---|",
        ]
    )
    for item in projection.definition_map.items:
        lines.append(
            f"| `{item.mapping_id}` | {item.concept} | `{item.status.value}` | "
            f"{'; '.join(item.unresolved_differences) or '-'} |"
        )
    lines.extend(
        [
            "",
            "## Validation vector",
            "",
            f"- Lean statement identity: `{projection.vector.lean_statement_identity}`",
            f"- Rocq statement identity: `{projection.vector.rocq_statement_identity}`",
            f"- Lean kernel acceptance: `{projection.vector.lean_kernel_acceptance.value}`",
            f"- Rocq kernel acceptance: `{projection.vector.rocq_kernel_acceptance.value}`",
            f"- Lean assumptions: `{', '.join(projection.vector.lean_assumption_inventory)}`",
            f"- Rocq assumptions: `{', '.join(projection.vector.rocq_assumption_inventory)}`",
            f"- Statement structure: `{projection.vector.statement_structure_status}`",
            f"- Formal equivalence: `{projection.vector.formal_equivalence_status}`",
            f"- Correspondence qualification: "
            f"`{projection.vector.correspondence_qualification}`",
            "",
            "## Archive identities",
            "",
            f"- Source manifest: `{index.source_manifest_id}`",
            f"- Extraction: `{index.extraction_id}`",
            f"- Definition map: `{index.definition_map_id}`",
            f"- Comparison: `{index.comparison_id}`",
            f"- Arm evaluation: `{index.arm_evaluation_id}`",
            f"- Negative controls: `{index.negative_control_id}`",
            f"- Vector: `{index.vector_id}`",
            f"- Notebook data SHA-256: `{index.notebook_data_sha256}`",
            f"- Source notebook SHA-256: `{index.source_notebook_sha256}`",
            f"- Executed notebook SHA-256: `{index.executed_notebook_sha256}`",
            f"- Canonical executed SHA-256: `{index.canonical_executed_sha256}`",
            "",
            "## Preservation",
            "",
            "The following historical artifacts are pinned and verified unchanged:",
            "",
            "| Artifact | SHA-256 |",
            "|---|---|",
        ]
    )
    for path, digest in sorted(index.protected_artifact_hashes.items()):
        lines.append(f"| `{path}` | `{digest}` |")
    lines.extend(
        [
            "",
            "## Reproduction",
            "",
            "```text",
            "uv run math-engine p9 validate experiments/cross-kernel/p9/p9.plan.json",
            "uv run math-engine p9 build experiments/cross-kernel/p9/p9.plan.json \\",
            "  --lean <lean> --lake <lake> --rocq <rocq> --clean \\",
            "  --output .ci/math-val01-p9",
            "uv run math-engine p9 verify .ci/math-val01-p9 \\",
            "  --plan experiments/cross-kernel/p9/p9.plan.json",
            "```",
            "",
            "## Limitations",
            "",
            *[f"- {item}" for item in index.limitations],
            "",
        ]
    )
    return "\n".join(lines)


def _expected_files(stage: Path) -> tuple[str, ...]:
    return tuple(
        sorted(
            path.relative_to(stage).as_posix()
            for path in stage.rglob("*")
            if path.is_file() and path.name != OWNER_FILE
        )
    )


def _stage(
    *,
    stage: Path,
    plan: P9Plan,
    claim: P9ClaimSpec,
    corpus: P9Corpus,
    extraction: ExtractionResult,
    extraction_record: P9ExtractionRecord,
    comparison_bundle,
    projection: P9NotebookProjection,
    rendered: RenderedP9Notebook,
    execution,
    index: P9QualificationIndex,
    report: str,
    work_dir: Path,
) -> None:
    stage.mkdir(parents=True, exist_ok=True)
    _write_json(stage / "qualification-plan.snapshot.json", plan)
    _write_json(stage / "source" / "claim-spec.json", claim)
    _write_json(stage / "source" / "corpus.json", corpus)
    _write_json(stage / "source" / "manifest.json", extraction.manifest)
    for source in extraction.manifest.files:
        source_file = work_dir / "sources" / source.system.value / Path(source.path).name
        target = stage / "source" / "files" / source.system.value / Path(source.path).name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source_file, target)
    for log in sorted((work_dir / "logs").glob("*")):
        target = stage / "source" / "logs" / log.name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(log, target)
    for declaration in extraction.declarations:
        _write_json(
            stage / "extraction" / "declarations" / f"{declaration.declaration_id}.json",
            declaration,
        )
    _write_json(stage / "extraction" / "extraction-record.json", extraction_record)
    _write_json(stage / "mappings" / "definition-map.json", comparison_bundle.definition_map)
    for assumption in comparison_bundle.assumptions:
        _write_json(
            stage / "assumptions" / f"{assumption.case_id}.json",
            assumption,
        )
    _write_json(
        stage / "comparison" / "comparison-record.json",
        comparison_bundle.comparison,
    )
    for result in comparison_bundle.case_results:
        _write_json(
            stage / "comparison" / "case-results" / f"{result.case_id}.json",
            result,
        )
    _write_json(
        stage / "comparison" / "arm-evaluation.json",
        comparison_bundle.arm_evaluation,
    )
    _write_json(
        stage / "comparison" / "negative-controls.json",
        comparison_bundle.negative_controls,
    )
    _write_json(
        stage / "comparison" / "validation-vector.json",
        comparison_bundle.vector,
    )
    _write_json(
        stage / "verification-protocol.json",
        {
            "schema_version": "math-p9-verification-protocol-v1",
            "checks": [
                "owner_manifest_exact",
                "plan_and_inputs_current",
                "source_snapshots_and_logs_intact",
                "kernel_declarations_reparsed",
                "definition_map_recomputed",
                "assumptions_recomputed",
                "comparison_recomputed",
                "arms_and_negative_controls_recomputed",
                "notebook_rerendered_and_replayed",
                "index_and_report_regenerated",
                "protected_artifacts_unchanged",
            ],
            "kernel_executions_during_verify": 0,
            "network_during_verify": False,
            "shell_during_verify": False,
        },
    )
    _write_json(stage / NOTEBOOK_DATA_FILE, projection)
    (stage / plan.notebook.output_filename).write_bytes(rendered.source_bytes)
    executed_name = f"{Path(plan.notebook.output_filename).stem}.executed.ipynb"
    (stage / executed_name).write_bytes(execution.executed_bytes)
    _write_json(stage / "notebook-execution.json", execution.record)
    _write_json(stage / INDEX_FILE, index)
    (stage / REPORT_FILE).write_text(report, encoding="utf-8")
    owner = P9BundleOwner(owned_files=_expected_files(stage))
    _write_json(stage / OWNER_FILE, owner)


def _clean(output: Path) -> None:
    if not output.is_dir():
        return
    owner_path = output / OWNER_FILE
    entries = [item for item in output.iterdir()]
    if not entries:
        return
    if not owner_path.is_file():
        raise P9Error("refusing to clean an unowned P9 output directory")
    owner = load_model(owner_path, P9BundleOwner, "P9 owner manifest")
    root = output.resolve()
    for relative in owner.owned_files:
        candidate = (output / safe_relative_path(relative)).resolve()
        if candidate != root and root not in candidate.parents:
            raise P9Error("P9 owned file escapes the bundle")
        if candidate.is_file():
            candidate.unlink()
    owner_path.unlink(missing_ok=True)
    for path in sorted(root.rglob("*"), reverse=True):
        if path.is_dir():
            with contextlib.suppress(OSError):
                path.rmdir()
    with contextlib.suppress(OSError):
        output.rmdir()


def _publish(stage: Path, output: Path, *, clean: bool) -> None:
    if output.exists() and any(output.iterdir()):
        if not clean:
            raise P9Error("P9 output exists; pass --clean to replace it")
        _clean(output)
    output.mkdir(parents=True, exist_ok=True)
    files = sorted(path for path in stage.rglob("*") if path.is_file())
    ordered = [path for path in files if path.name != OWNER_FILE]
    ordered.extend(path for path in files if path.name == OWNER_FILE)
    for path in ordered:
        target = output / path.relative_to(stage)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, target)


def _execute(
    plan: P9Plan, rendered: RenderedP9Notebook, stage: Path
):
    policy = NotebookExecutionPolicy(
        kernel_name=plan.notebook.kernel_name,
        timeout_seconds=plan.notebook.timeout_seconds,
    )
    (stage / NOTEBOOK_DATA_FILE).write_bytes(rendered.data_bytes)
    return execute_notebook(
        policy,
        rendered.source_bytes,
        stage,
        data_filename=NOTEBOOK_DATA_FILE,
    )


def build_bundle(
    *,
    repo_root: Path,
    plan_path: Path,
    output: Path,
    lean_executable: Path,
    lake_executable: Path,
    rocq_executable: Path,
    clean: bool = False,
    timeout_seconds: int = 1800,
) -> P9BuildResult:
    repo_root = repo_root.resolve()
    output = _resolve(repo_root, output)
    plan, claim, corpus = validate_plan(repo_root, plan_path)
    output.parent.mkdir(parents=True, exist_ok=True)
    work_dir = Path(
        tempfile.mkdtemp(prefix="p9-work-", dir=str(output.parent))
    )
    try:
        extraction = run_extraction(
            repo_root=repo_root,
            plan=plan,
            work_dir=work_dir,
            lean_executable=lean_executable,
            lake_executable=lake_executable,
            rocq_executable=rocq_executable,
            timeout_seconds=timeout_seconds,
        )
        extraction_record = _build_extraction_record(extraction)
        source_texts = _source_texts(repo_root, plan)
        comparison_bundle = run_comparison(
            claim=claim,
            corpus=corpus,
            declarations=extraction.declarations,
            source_texts=source_texts,
        )
        for result in comparison_bundle.case_results:
            if result.expectation_met is False:
                raise P9Error(
                    f"P9 corpus expectation was not met for {result.case_id}: "
                    f"observed {result.classification.value}, expected "
                    f"{result.expected_classification.value}"
                )
        projection = _build_projection(
            plan=plan,
            claim=claim,
            corpus=corpus,
            extraction=extraction,
            comparison_bundle=comparison_bundle,
        )
        rendered = render_p9_notebook(plan, projection)
        stage = work_dir / "stage"
        stage.mkdir(parents=True, exist_ok=True)
        execution = _execute(plan, rendered, stage)
        index = _build_index(
            plan=plan,
            claim=claim,
            corpus=corpus,
            extraction=extraction,
            extraction_record=extraction_record,
            comparison_bundle=comparison_bundle,
            rendered=rendered,
            execution=execution,
            repo_root=repo_root,
        )
        report = _report(
            plan=plan,
            claim=claim,
            corpus=corpus,
            extraction=extraction,
            comparison_bundle=comparison_bundle,
            projection=projection,
            index=index,
        )
        _stage(
            stage=stage,
            plan=plan,
            claim=claim,
            corpus=corpus,
            extraction=extraction,
            extraction_record=extraction_record,
            comparison_bundle=comparison_bundle,
            projection=projection,
            rendered=rendered,
            execution=execution,
            index=index,
            report=report,
            work_dir=work_dir,
        )
        _publish(stage, output, clean=clean)
        return P9BuildResult(
            plan=plan,
            claim=claim,
            corpus=corpus,
            extraction=extraction,
            extraction_record=extraction_record,
            comparison_bundle=comparison_bundle,
            projection=projection,
            rendered=rendered,
            execution=execution,
            index=index,
            report=report,
        )
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)


def _verify_owner(bundle: Path) -> P9BundleOwner:
    owner_path = bundle / OWNER_FILE
    if not owner_path.is_file():
        raise P9Error("P9 bundle owner manifest is missing")
    owner = load_model(owner_path, P9BundleOwner, "P9 owner manifest")
    actual = tuple(
        sorted(
            path.relative_to(bundle).as_posix()
            for path in bundle.rglob("*")
            if path.is_file() and path.name != OWNER_FILE
        )
    )
    if tuple(owner.owned_files) != actual:
        raise P9Error("P9 owner manifest does not match the bundle files")
    return owner


def _verify_manifest(
    *, bundle: Path, repo_root: Path, plan: P9Plan, manifest: P9SourceManifest
) -> None:
    source_by_id = {item.source_id: item for item in plan.sources}
    for record in manifest.files:
        pin = source_by_id.get(record.source_id)
        if pin is None:
            raise P9Error(f"source manifest has unknown source {record.source_id}")
        if record.path != pin.path or record.sha256 != pin.sha256:
            raise P9Error(f"source manifest pin changed for {record.source_id}")
        snapshot = bundle / "source" / "files" / record.system.value / Path(record.path).name
        if not snapshot.is_file():
            raise P9Error(f"source snapshot is missing for {record.source_id}")
        if sha256_file(snapshot, normalize_lf=True) != record.sha256:
            raise P9Error(f"source snapshot hash mismatch for {record.source_id}")
        if sha256_file(repo_root / record.path, normalize_lf=True) != record.sha256:
            raise P9Error(f"repository source hash mismatch for {record.path}")
    for command in manifest.kernel_commands:
        for suffix in ("stdout", "stderr"):
            log = bundle / "source" / "logs" / f"{command.command_id}.{suffix}.log"
            if not log.is_file():
                raise P9Error(f"kernel log is missing: {log.name}")
            data = log.read_text(encoding="utf-8")
            digest = sha256_text(data)
            expected = (
                command.stdout_sha256 if suffix == "stdout" else command.stderr_sha256
            )
            if digest != expected:
                raise P9Error(f"kernel log hash mismatch: {log.name}")


def _bundle_source_texts(
    *, bundle: Path, manifest: P9SourceManifest
) -> dict[str, str]:
    texts: dict[str, str] = {}
    for record in manifest.files:
        path = bundle / "source" / "files" / record.system.value / Path(record.path).name
        texts[record.source_id] = path.read_text(encoding="utf-8")
    return texts


def _verify_notebook(
    *,
    bundle: Path,
    plan: P9Plan,
    rendered: RenderedP9Notebook,
    index: P9QualificationIndex,
) -> object:
    data_path = bundle / NOTEBOOK_DATA_FILE
    if data_path.read_bytes() != rendered.data_bytes:
        raise P9Error("notebook data snapshot does not match the projection")
    source_path = bundle / plan.notebook.output_filename
    if source_path.read_bytes() != rendered.source_bytes:
        raise P9Error("source notebook does not match the rendered notebook")
    with tempfile.TemporaryDirectory(prefix="p9-verify-") as temp:
        temp_path = Path(temp)
        (temp_path / NOTEBOOK_DATA_FILE).write_bytes(rendered.data_bytes)
        execution = execute_notebook(
            NotebookExecutionPolicy(
                kernel_name=plan.notebook.kernel_name,
                timeout_seconds=plan.notebook.timeout_seconds,
            ),
            rendered.source_bytes,
            temp_path,
            data_filename=NOTEBOOK_DATA_FILE,
        )
    if execution.canonical_sha256 != index.canonical_executed_sha256:
        raise P9Error("replayed canonical notebook hash does not match the index")
    executed_path = bundle / f"{Path(plan.notebook.output_filename).stem}.executed.ipynb"
    if not executed_path.is_file():
        raise P9Error("executed notebook is missing")
    if hashlib.sha256(executed_path.read_bytes()).hexdigest() != (
        index.executed_notebook_sha256
    ):
        raise P9Error("executed notebook hash does not match the index")
    return execution


def verify_bundle(
    *,
    repo_root: Path,
    bundle: Path,
    plan_path: Path,
    reexecute_notebook: bool = True,
    transcript_path: Path | None = None,
) -> dict[str, object]:
    repo_root = repo_root.resolve()
    bundle = _resolve(repo_root, bundle)
    if not bundle.is_dir():
        raise P9Error(f"P9 bundle does not exist: {bundle}")
    plan, claim, corpus = validate_plan(repo_root, plan_path)
    owner = _verify_owner(bundle)
    checks: list[str] = []
    bundle_plan = load_model(
        bundle / "qualification-plan.snapshot.json", P9Plan, "P9 bundle plan"
    )
    if bundle_plan.model_dump(mode="json") != plan.model_dump(mode="json"):
        raise P9Error("bundle plan snapshot does not match the committed plan")
    checks.append("plan_snapshot")
    bundle_claim = load_model(
        bundle / "source" / "claim-spec.json", P9ClaimSpec, "P9 bundle claim"
    )
    bundle_corpus = load_model(
        bundle / "source" / "corpus.json", P9Corpus, "P9 bundle corpus"
    )
    if bundle_claim != claim or bundle_corpus != corpus:
        raise P9Error("bundle claim or corpus does not match the committed inputs")
    checks.append("input_snapshots")
    manifest = load_model(
        bundle / "source" / "manifest.json", P9SourceManifest, "P9 source manifest"
    )
    _verify_manifest(bundle=bundle, repo_root=repo_root, plan=plan, manifest=manifest)
    checks.append("source_manifest_and_logs")
    for artifact in plan.protected_artifacts:
        if sha256_file(repo_root / artifact.path, normalize_lf=True) != artifact.sha256:
            raise P9Error(f"protected artifact changed: {artifact.path}")
    checks.append("protected_artifacts")

    lean_audit = next(
        item for item in manifest.kernel_commands if item.command_id == "lean-audit"
    )
    rocq_audit = next(
        item for item in manifest.kernel_commands if item.command_id == "rocq-audit"
    )
    lean_stdout = (bundle / "source" / "logs" / "lean-audit.stdout.log").read_text(
        encoding="utf-8"
    )
    rocq_stdout = (bundle / "source" / "logs" / "rocq-audit.stdout.log").read_text(
        encoding="utf-8"
    )
    lean_version = next(
        item.tool_version
        for item in (
            load_model(
                bundle / "extraction" / "declarations" / f"{item.declaration_id}.json",
                P9DeclarationRecord,
                "P9 declaration",
            )
            for item in plan.declarations
            if item.system is P9System.LEAN4
        )
    )
    rocq_version = next(
        item.tool_version
        for item in (
            load_model(
                bundle / "extraction" / "declarations" / f"{item.declaration_id}.json",
                P9DeclarationRecord,
                "P9 declaration",
            )
            for item in plan.declarations
            if item.system is P9System.ROCQ
        )
    )
    if hashlib.sha256(lean_stdout.encode("utf-8")).hexdigest() != (
        lean_audit.stdout_sha256
    ):
        raise P9Error("Lean audit log hash does not match its command record")
    if hashlib.sha256(rocq_stdout.encode("utf-8")).hexdigest() != (
        rocq_audit.stdout_sha256
    ):
        raise P9Error("Rocq audit log hash does not match its command record")
    declarations = parse_declarations(
        plan=plan,
        lean_stdout=lean_stdout,
        rocq_stdout=rocq_stdout,
        lean_version=lean_version,
        rocq_version=rocq_version,
        lean_command_id=lean_audit.command_id,
        rocq_command_id=rocq_audit.command_id,
    )
    for declaration in declarations:
        embedded = load_model(
            bundle / "extraction" / "declarations" / f"{declaration.declaration_id}.json",
            P9DeclarationRecord,
            "P9 embedded declaration",
        )
        if embedded != declaration:
            raise P9Error(
                f"reparsed declaration differs from the archive: "
                f"{declaration.declaration_id}"
            )
    checks.append("declarations_reparsed")

    source_texts = _bundle_source_texts(bundle=bundle, manifest=manifest)
    comparison_bundle = run_comparison(
        claim=claim,
        corpus=corpus,
        declarations=declarations,
        source_texts=source_texts,
    )
    embedded_map = load_model(
        bundle / "mappings" / "definition-map.json",
        type(comparison_bundle.definition_map),
        "P9 definition map",
    )
    if embedded_map != comparison_bundle.definition_map:
        raise P9Error("recomputed definition map differs from the archive")
    for assumption in comparison_bundle.assumptions:
        embedded = load_model(
            bundle / "assumptions" / f"{assumption.case_id}.json",
            type(assumption),
            "P9 assumption comparison",
        )
        if embedded != assumption:
            raise P9Error("recomputed assumption comparison differs from the archive")
    for result in comparison_bundle.case_results:
        embedded = load_model(
            bundle / "comparison" / "case-results" / f"{result.case_id}.json",
            type(result),
            "P9 case result",
        )
        if embedded != result:
            raise P9Error("recomputed case result differs from the archive")
    for name, value in (
        ("comparison-record.json", comparison_bundle.comparison),
        ("arm-evaluation.json", comparison_bundle.arm_evaluation),
        ("negative-controls.json", comparison_bundle.negative_controls),
        ("validation-vector.json", comparison_bundle.vector),
    ):
        embedded = load_model(
            bundle / "comparison" / name, type(value), f"P9 {name}"
        )
        if name == "arm-evaluation.json":
            if embedded.semantic_id != value.semantic_id:
                raise P9Error("recomputed arm evaluation differs from the archive")
        elif embedded != value:
            raise P9Error(f"recomputed {name} differs from the archive")
    checks.append("comparison_recomputed")

    extraction = ExtractionResult(
        declarations=declarations,
        manifest=manifest,
        lean_audit_stdout=lean_stdout,
        rocq_audit_stdout=rocq_stdout,
    )
    extraction_record = load_model(
        bundle / "extraction" / "extraction-record.json",
        P9ExtractionRecord,
        "P9 extraction record",
    )
    expected_extraction_record = _build_extraction_record(extraction)
    if extraction_record != expected_extraction_record:
        raise P9Error("extraction record differs from the recomputed evidence")
    projection = _build_projection(
        plan=plan,
        claim=claim,
        corpus=corpus,
        extraction=extraction,
        comparison_bundle=comparison_bundle,
    )
    embedded_projection = load_model(
        bundle / NOTEBOOK_DATA_FILE,
        P9NotebookProjection,
        "P9 notebook projection",
    )
    if embedded_projection != projection:
        raise P9Error("recomputed notebook projection differs from the archive")
    rendered = render_p9_notebook(plan, projection)
    if rendered.data_bytes != projection_bytes(embedded_projection):
        raise P9Error("rendered notebook data differs from the archive")
    index = load_model(bundle / INDEX_FILE, P9QualificationIndex, "P9 index")
    executed_path = bundle / f"{Path(plan.notebook.output_filename).stem}.executed.ipynb"
    execution_record = load_model(
        bundle / "notebook-execution.json",
        NotebookExecutionRecord,
        "P9 notebook execution record",
    )
    for label, expected, actual in (
        ("source manifest", index.source_manifest_content_hash, manifest.content_hash),
        ("extraction", index.extraction_content_hash, extraction_record.content_hash),
        (
            "definition map",
            index.definition_map_content_hash,
            comparison_bundle.definition_map.content_hash,
        ),
        (
            "comparison",
            index.comparison_content_hash,
            comparison_bundle.comparison.content_hash,
        ),
        (
            "arm evaluation",
            index.arm_evaluation_content_hash,
            comparison_bundle.arm_evaluation.content_hash,
        ),
        (
            "negative controls",
            index.negative_control_content_hash,
            comparison_bundle.negative_controls.content_hash,
        ),
        (
            "validation vector",
            index.vector_content_hash,
            comparison_bundle.vector.content_hash,
        ),
        (
            "notebook execution",
            index.execution_record_content_hash,
            execution_record.content_hash,
        ),
    ):
        if expected != actual:
            raise P9Error(f"{label} content hash does not match the index")
    if reexecute_notebook:
        replay = _verify_notebook(
            bundle=bundle, plan=plan, rendered=rendered, index=index
        )
        canonical = replay.canonical_sha256
        checks.append("notebook_replayed")
    else:
        canonical = index.canonical_executed_sha256
    execution = SimpleNamespace(
        executed_bytes=executed_path.read_bytes(),
        executed_sha256=index.executed_notebook_sha256,
        canonical_sha256=canonical,
        record=execution_record,
    )
    expected_index = _build_index(
        plan=plan,
        claim=claim,
        corpus=corpus,
        extraction=extraction,
        extraction_record=expected_extraction_record,
        comparison_bundle=comparison_bundle,
        rendered=rendered,
        execution=execution,
        repo_root=repo_root,
    )
    if expected_index != index:
        raise P9Error("recomputed qualification index differs from the archive")
    checks.append("index_recomputed")
    report = _report(
        plan=plan,
        claim=claim,
        corpus=corpus,
        extraction=extraction,
        comparison_bundle=comparison_bundle,
        projection=projection,
        index=index,
    )
    if (bundle / REPORT_FILE).read_text(encoding="utf-8") != report:
        raise P9Error("recomputed qualification report differs from the archive")
    checks.append("report_recomputed")
    transcript = {
        "schema_version": "math-p9-verification-transcript-v1",
        "ok": True,
        "bundle": bundle.name,
        "index_id": index.index_id,
        "vector_id": index.vector_id,
        "canonical_executed_sha256": index.canonical_executed_sha256,
        "owner_files": len(owner.owned_files),
        "checks": checks,
        "kernel_executions": 0,
        "network_used": False,
        "shell_used": False,
        "limitations": [
            "Verification recomputes evidence from the bundle and replays the "
            "Python notebook; it does not re-run Lean or Rocq.",
            "Formal cross-kernel equivalence remains not established.",
        ],
    }
    if transcript_path is not None:
        target = _resolve(repo_root, transcript_path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(_json_bytes(transcript))
    return transcript


__all__ = [
    "P9BuildResult",
    "build_bundle",
    "validate_plan",
    "verify_bundle",
]
