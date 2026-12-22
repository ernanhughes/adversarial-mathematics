"""P3 dossier assembly from a validated P2 execution bundle."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from math_engine.adapters.builtins import build_default_registry
from math_engine.canonical import (
    resolve_repo_path,
    safe_relative_path,
    semantic_identity,
    sha256_file,
)
from math_engine.case_runner import (
    CaseExecutionMap,
    CompiledCasePlan,
    compile_case_manifest,
)
from math_engine.cases import CaseManifest
from math_engine.communication import ClaimRole, TheoremCommunication
from math_engine.correspondence import CorrespondenceAudit, CorrespondenceStatus
from math_engine.dossier_correspondence import evaluate_correspondence
from math_engine.dossier_plans import DossierCase, DossierPlan
from math_engine.dossiers import (
    ArtifactRef,
    ArtifactRole,
    BoundedConclusion,
    CheckCoverage,
    ConclusionComputation,
    CoverageOutcome,
    ValidationDossier,
    VerificationMode,
    build_artifact_ref,
    build_bounded_conclusion,
    compute_conclusion,
)
from math_engine.models import (
    Claim,
    EvidenceResult,
    EvidenceStatus,
    ExecutionMode,
    ExecutionStatus,
    QualificationReport,
    assess_claim,
)
from math_engine.validation import assert_report_semantics
from math_engine.validation_profiles import (
    ExpectedOutcome,
    ValidationCheck,
    ValidationProfile,
    ValidationPurpose,
)


class DossierPipelineError(ValueError):
    """Raised when P3 inputs or assembly violate the fail-closed pipeline."""


@dataclass(frozen=True)
class PlanCaseContext:
    case: DossierCase
    claim: Claim
    communication: TheoremCommunication
    profile: ValidationProfile
    compiled: CompiledCasePlan


@dataclass(frozen=True)
class PlanContext:
    plan: DossierPlan
    manifest: CaseManifest
    cases: tuple[PlanCaseContext, ...]


@dataclass(frozen=True)
class ProjectedCase:
    context: PlanCaseContext
    report: QualificationReport
    results_by_id: dict[str, EvidenceResult]
    entry_by_check: dict[str, object]
    results_by_binding: dict[str, tuple[EvidenceResult, ...]]


@dataclass(frozen=True)
class AssembledCase:
    context: PlanCaseContext
    claim_report: QualificationReport
    audits: tuple[CorrespondenceAudit, ...]
    coverage: tuple[CheckCoverage, ...]
    comparator_result_ids: tuple[str, ...]
    conclusion: BoundedConclusion
    dossier: ValidationDossier


@dataclass(frozen=True)
class P2Bundle:
    root: Path
    report: QualificationReport
    manifest: CaseManifest
    execution_map: CaseExecutionMap
    compiled: CompiledCasePlan


@dataclass(frozen=True)
class DossierBuild:
    plan_context: PlanContext
    bundle: P2Bundle
    cases: tuple[AssembledCase, ...]


def _load_model(path: Path, model, label: str):
    if not path.is_file():
        raise DossierPipelineError(f"{label} does not exist: {path}")
    try:
        return model.model_validate_json(path.read_text(encoding="utf-8"))
    except ValueError as exc:
        raise DossierPipelineError(f"{label} failed validation: {exc}") from exc


def _load_contract(path: Path, model, label: str):
    return _load_model(path, model, label)


def load_plan_context(repo_root: Path, plan: DossierPlan) -> PlanContext:
    repo_root = repo_root.resolve()
    manifest_path = resolve_repo_path(repo_root, plan.case_manifest_path)
    manifest = _load_model(manifest_path, CaseManifest, "P2 case manifest")
    if manifest.manifest_id != plan.expected_case_manifest_id:
        raise DossierPipelineError("P3 plan expected a different P2 manifest ID")
    if manifest.investigation_id != plan.investigation_id:
        raise DossierPipelineError("P3 plan investigation does not match P2 manifest")
    manifest_cases = {case.case_id: case for case in manifest.claims}
    registry = build_default_registry()
    registry.freeze()
    compiled = compile_case_manifest(repo_root, manifest, registry)
    compiled_by_case = {}
    for check in compiled.checks:
        compiled_by_case.setdefault(check.case_id, []).append(check)

    contexts: list[PlanCaseContext] = []
    seen_case_ids: set[str] = set()
    for case in plan.cases:
        if case.case_id in seen_case_ids:
            raise DossierPipelineError("duplicate plan case ID")
        seen_case_ids.add(case.case_id)
        manifest_case = manifest_cases.get(case.case_id)
        if manifest_case is None:
            raise DossierPipelineError(
                f"plan case {case.case_id!r} is absent from the P2 manifest"
            )
        if manifest_case.claim_path != case.claim_path:
            raise DossierPipelineError(
                f"plan case {case.case_id!r} claim path does not match P2"
            )
        claim_path = resolve_repo_path(repo_root, case.claim_path)
        claim = _load_model(claim_path, Claim, "claim")
        if (
            claim.claim_id != case.expected_claim_id
            or claim.version != case.expected_claim_version
            or claim.fingerprint != case.expected_claim_fingerprint
        ):
            raise DossierPipelineError(
                f"plan case {case.case_id!r} does not pin the exact claim"
            )
        communication_path = resolve_repo_path(repo_root, case.communication_path)
        communication = _load_contract(
            communication_path, TheoremCommunication, "theorem communication"
        )
        if communication.communication_id != case.expected_communication_id:
            raise DossierPipelineError(
                f"plan case {case.case_id!r} expected communication ID mismatch"
            )
        if (
            communication.claim.claim_id != claim.claim_id
            or communication.claim.version != claim.version
            or communication.claim_fingerprint != claim.fingerprint
        ):
            raise DossierPipelineError(
                f"communication for {case.case_id!r} does not bind the exact claim"
            )
        profile_path = resolve_repo_path(repo_root, case.profile_path)
        profile = _load_contract(
            profile_path, ValidationProfile, "validation profile"
        )
        if profile.profile_id != case.expected_profile_id:
            raise DossierPipelineError(
                f"plan case {case.case_id!r} expected profile ID mismatch"
            )
        if (
            profile.communication_id != communication.communication_id
            or profile.claim_fingerprint != claim.fingerprint
        ):
            raise DossierPipelineError(
                f"profile for {case.case_id!r} does not match communication/claim"
            )

        compiled_checks = compiled_by_case.get(case.case_id, [])
        compiled_by_id = {check.check.check_id: check for check in compiled_checks}
        manifest_check_ids = {
            binding.check.check_id for binding in manifest_case.checks
        }
        profile_p2_checks = {
            check.check_id: check
            for check in profile.checks
            if check.purpose is not ValidationPurpose.CORRESPONDENCE
        }
        if set(profile_p2_checks) != manifest_check_ids:
            raise DossierPipelineError(
                f"profile for {case.case_id!r} does not reuse the P2 checks"
            )
        for check_id, check in profile_p2_checks.items():
            if compiled_by_id[check_id].check != check:
                raise DossierPipelineError(
                    f"profile check {check_id!r} differs from the P2 check"
                )
        correspondence_checks = {
            check.check_id: check
            for check in profile.checks
            if check.purpose is ValidationPurpose.CORRESPONDENCE
        }
        spec_checks = {spec.check_id for spec in case.correspondence_specs}
        if spec_checks != set(correspondence_checks):
            raise DossierPipelineError(
                f"correspondence specs for {case.case_id!r} do not match profile"
            )
        span_ids = {span.span_id for span in communication.source_spans}
        binding_ids = {binding.binding_id for binding in claim.formalizations}
        for spec in case.correspondence_specs:
            if spec.formalization_binding_id not in binding_ids:
                raise DossierPipelineError(
                    f"correspondence spec {spec.check_id!r} binding is unknown"
                )
            if not set(spec.source_span_ids) <= span_ids:
                raise DossierPipelineError(
                    f"correspondence spec {spec.check_id!r} span is unknown"
                )
            check = correspondence_checks[spec.check_id]
            if check.formalization_binding_id != spec.formalization_binding_id:
                raise DossierPipelineError(
                    f"correspondence spec {spec.check_id!r} binding does not match profile"
                )
        for artifact in communication.source_artifacts:
            path = resolve_repo_path(repo_root, artifact.snapshot_path)
            if not path.is_file() or sha256_file(path) != artifact.content_sha256:
                raise DossierPipelineError(
                    f"source artifact is missing or stale: {artifact.snapshot_path}"
                )
        contexts.append(
            PlanCaseContext(
                case=case,
                claim=claim,
                communication=communication,
                profile=profile,
                compiled=CompiledCasePlan(
                    manifest=manifest,
                    claims=(claim,),
                    checks=tuple(compiled_checks),
                    probes=compiled.probes,
                ),
            )
        )
    if set(plan.dossier_order) != seen_case_ids:
        raise DossierPipelineError("plan dossier order does not cover every case")
    return PlanContext(plan=plan, manifest=manifest, cases=tuple(contexts))


def _ensure_case_bundle(repo_root: Path, bundle_dir: Path) -> Path:
    root = repo_root.resolve()
    path = bundle_dir if bundle_dir.is_absolute() else root / bundle_dir
    path = path.resolve()
    if path == root or root not in path.parents:
        raise DossierPipelineError("P2 case bundle must be inside the repository")
    for protected in (
        "artifacts/math01",
        "artifacts/math01-r3",
        "artifacts/math01-r4",
    ):
        protected_path = (root / protected).resolve()
        if path == protected_path or protected_path in path.parents:
            raise DossierPipelineError("P2 input may not be an accepted evidence directory")
    required = ("report.json", "case-manifest.snapshot.json", "execution-map.json")
    for name in required:
        if not (path / name).is_file():
            raise DossierPipelineError(f"P2 bundle is missing {name}")
    return path


def load_p2_bundle(repo_root: Path, bundle_dir: Path, plan: DossierPlan) -> P2Bundle:
    repo_root = repo_root.resolve()
    root = _ensure_case_bundle(repo_root, bundle_dir)
    report = _load_model(root / "report.json", QualificationReport, "P2 report")
    manifest = _load_model(
        root / "case-manifest.snapshot.json", CaseManifest, "P2 manifest"
    )
    execution_map = _load_model(
        root / "execution-map.json", CaseExecutionMap, "P2 execution map"
    )
    if manifest.manifest_id != plan.expected_case_manifest_id:
        raise DossierPipelineError("P2 manifest does not match the P3 plan")
    if execution_map.manifest_id != manifest.manifest_id:
        raise DossierPipelineError("execution map manifest ID mismatch")
    if (
        report.investigation_id != manifest.investigation_id
        or execution_map.investigation_id != manifest.investigation_id
    ):
        raise DossierPipelineError("P2 investigation IDs do not match")
    if execution_map.classification != "execution-map-not-conclusion":
        raise DossierPipelineError("execution map must not be a conclusion")
    try:
        assert_report_semantics(report)
    except ValueError as exc:
        raise DossierPipelineError(f"P2 report failed semantic validation: {exc}") from exc

    registry = build_default_registry()
    registry.freeze()
    compiled = compile_case_manifest(repo_root, manifest, registry)
    compiled_by_check = {check.check.check_id: check for check in compiled.checks}
    claims_by_key = {(claim.claim_id, claim.version): claim for claim in report.claims}
    if len(claims_by_key) != len(report.claims):
        raise DossierPipelineError("P2 report has duplicate claim versions")
    manifest_claim_keys = {
        (case.expected_claim_id, case.expected_claim_version)
        for case in manifest.claims
    }
    if set(claims_by_key) != manifest_claim_keys:
        raise DossierPipelineError("P2 report claim set does not match the manifest")
    for case in manifest.claims:
        claim = claims_by_key[(case.expected_claim_id, case.expected_claim_version)]
        if claim.fingerprint != case.expected_claim_fingerprint:
            raise DossierPipelineError("P2 report claim fingerprint is stale")

    results_by_id = {result.result_id: result for result in report.results}
    if len(results_by_id) != len(report.results):
        raise DossierPipelineError("P2 report has duplicate result IDs")
    entries_by_check = {entry.check_id: entry for entry in execution_map.entries}
    if len(entries_by_check) != len(execution_map.entries):
        raise DossierPipelineError("execution map has duplicate check IDs")
    entry_result_ids = [entry.result_id for entry in execution_map.entries]
    if len(entry_result_ids) != len(set(entry_result_ids)):
        raise DossierPipelineError("execution map has duplicate result IDs")
    if set(entries_by_check) != set(compiled_by_check):
        raise DossierPipelineError("execution map does not cover the manifest checks exactly")
    if set(results_by_id) != set(entry_result_ids):
        raise DossierPipelineError("P2 results and execution map do not match exactly")

    for check_id, entry in entries_by_check.items():
        compiled_check = compiled_by_check[check_id]
        result = results_by_id[entry.result_id]
        descriptor = compiled_check.adapter.descriptor
        if entry.case_id != compiled_check.case_id:
            raise DossierPipelineError(f"{check_id}: case ID mismatch")
        if entry.adapter_id != descriptor.adapter_id:
            raise DossierPipelineError(f"{check_id}: adapter ID mismatch")
        if entry.probe_key != descriptor.probe_key:
            raise DossierPipelineError(f"{check_id}: probe key mismatch")
        if entry.system != descriptor.system or result.system != descriptor.system:
            raise DossierPipelineError(f"{check_id}: system mismatch")
        if entry.claim_fingerprint != compiled_check.claim.fingerprint:
            raise DossierPipelineError(f"{check_id}: claim fingerprint mismatch")
        expected_binding = (
            compiled_check.formalization_binding.binding_id
            if compiled_check.formalization_binding is not None
            else None
        )
        if entry.formalization_binding_id != expected_binding:
            raise DossierPipelineError(f"{check_id}: formalization binding mismatch")
        if (
            result.claim_id != compiled_check.claim.claim_id
            or result.claim_version != compiled_check.claim.version
            or result.claim_fingerprint != compiled_check.claim.fingerprint
        ):
            raise DossierPipelineError(f"{check_id}: result claim mismatch")
        if (
            result.execution_status is not entry.execution_status
            or result.status is not entry.evidence_status
        ):
            raise DossierPipelineError(f"{check_id}: map status does not match result")
        if result.execution_mode is not ExecutionMode.ACTUAL:
            raise DossierPipelineError(f"{check_id}: non-actual execution")
        if result.status in {
            EvidenceStatus.FORMALLY_VERIFIED,
            EvidenceStatus.COMPUTATION_VERIFIED_WITHIN_DOMAIN,
            EvidenceStatus.REFUTED_BY_VALID_COUNTEREXAMPLE,
        } and (
            result.execution_status is not ExecutionStatus.SUCCEEDED
            or result.execution_mode is not ExecutionMode.ACTUAL
        ):
            raise DossierPipelineError(
                f"{check_id}: strong evidence is not actual success"
            )
        if (
            result.status is EvidenceStatus.FORMALLY_VERIFIED
            and result.outputs.get("returncode") != 0
        ):
            raise DossierPipelineError(
                f"{check_id}: formal result lacks returncode 0"
            )
        for artifact_path in result.artifact_paths:
            safe_relative_path(artifact_path)
        if compiled_check.formalization_binding is not None:
            formal_path = resolve_repo_path(
                repo_root, compiled_check.formalization_binding.artifact_path
            )
            if not formal_path.is_file():
                raise DossierPipelineError(f"{check_id}: formal source is missing")
            if (
                compiled_check.check.purpose is ValidationPurpose.PROOF
                and result.execution_status is not ExecutionStatus.NOT_INSTALLED
            ):
                recorded = result.inputs.get("source_sha256")
                if not recorded:
                    raise DossierPipelineError(f"{check_id}: formal source hash is absent")
                if recorded != sha256_file(formal_path, normalize_lf=True):
                    raise DossierPipelineError(f"{check_id}: formal source hash is stale")
    for system in {check.adapter.descriptor.system for check in compiled.checks}:
        if not any(item.system == system for item in report.capabilities):
            raise DossierPipelineError(f"P2 report has no capability record for {system}")
    return P2Bundle(
        root=root,
        report=report,
        manifest=manifest,
        execution_map=execution_map,
        compiled=compiled,
    )


def project_claim(bundle: P2Bundle, context: PlanCaseContext) -> ProjectedCase:
    claim = context.claim
    matches = [
        item
        for item in bundle.report.claims
        if item.claim_id == claim.claim_id
        and item.version == claim.version
        and item.fingerprint == claim.fingerprint
    ]
    if len(matches) != 1:
        raise DossierPipelineError("claim-scoped projection found no unique claim")
    entries = {
        entry.check_id: entry
        for entry in bundle.execution_map.entries
        if entry.case_id == context.case.case_id
    }
    compiled_checks = {check.check.check_id: check for check in context.compiled.checks}
    if set(entries) != set(compiled_checks):
        raise DossierPipelineError("claim projection execution map is incomplete")
    result_ids = {entry.result_id for entry in entries.values()}
    results = tuple(
        result for result in bundle.report.results if result.result_id in result_ids
    )
    if {result.result_id for result in results} != result_ids:
        raise DossierPipelineError("claim projection is missing a result")
    systems = {
        check.adapter.descriptor.system for check in compiled_checks.values()
    } | {result.system for result in results}
    capabilities = tuple(
        capability
        for capability in bundle.report.capabilities
        if capability.system in systems
    )
    if {capability.system for capability in capabilities} != systems:
        raise DossierPipelineError("claim projection is missing a capability")
    binding_ids = {binding.binding_id for binding in claim.formalizations}
    equivalence = tuple(
        finding
        for finding in bundle.report.equivalence_findings
        if finding.left_binding in binding_ids and finding.right_binding in binding_ids
    )
    assessment = assess_claim(claim, list(results))
    report = QualificationReport(
        investigation_id=bundle.report.investigation_id,
        generated_at=bundle.report.generated_at,
        claims=(claim,),
        results=results,
        assessments=(assessment,),
        capabilities=capabilities,
        equivalence_findings=equivalence,
        environment=bundle.report.environment,
        limitations=bundle.report.limitations,
    )
    try:
        assert_report_semantics(report)
    except ValueError as exc:
        raise DossierPipelineError(f"claim-scoped report failed validation: {exc}") from exc
    results_by_binding: dict[str, tuple[EvidenceResult, ...]] = {}
    for _check_id, entry in entries.items():
        binding_id = entry.formalization_binding_id
        if binding_id is None:
            continue
        results_by_binding[binding_id] = (
            *results_by_binding.get(binding_id, ()),
            {result.result_id: result for result in results}[entry.result_id],
        )
    return ProjectedCase(
        context=context,
        report=report,
        results_by_id={result.result_id: result for result in results},
        entry_by_check=entries,
        results_by_binding=results_by_binding,
    )


def _coverage_outcome(check: ValidationCheck, result: EvidenceResult) -> CoverageOutcome:
    if check.expected_outcome is ExpectedOutcome.NOT_INSTALLED:
        return (
            CoverageOutcome.SATISFIED
            if result.execution_status is ExecutionStatus.NOT_INSTALLED
            else CoverageOutcome.FAILED
        )
    if result.execution_status is ExecutionStatus.NOT_INSTALLED:
        return CoverageOutcome.NOT_RUN
    if result.execution_status is ExecutionStatus.TIMED_OUT:
        return CoverageOutcome.FAILED
    if check.expected_statuses and result.status not in check.expected_statuses:
        return CoverageOutcome.FAILED
    if check.expected_outcome is ExpectedOutcome.SUCCESS:
        return (
            CoverageOutcome.SATISFIED
            if result.status
            in {
                EvidenceStatus.FORMALLY_VERIFIED,
                EvidenceStatus.COMPUTATION_VERIFIED_WITHIN_DOMAIN,
                EvidenceStatus.REFUTED_BY_VALID_COUNTEREXAMPLE,
            }
            else CoverageOutcome.FAILED
        )
    if check.expected_outcome is ExpectedOutcome.FAILURE:
        return (
            CoverageOutcome.SATISFIED
            if result.status
            not in {
                EvidenceStatus.FORMALLY_VERIFIED,
                EvidenceStatus.COMPUTATION_VERIFIED_WITHIN_DOMAIN,
                EvidenceStatus.REFUTED_BY_VALID_COUNTEREXAMPLE,
            }
            and result.execution_status
            in {ExecutionStatus.SUCCEEDED, ExecutionStatus.UNSUPPORTED}
            else CoverageOutcome.FAILED
        )
    if check.purpose is ValidationPurpose.PROOF:
        return (
            CoverageOutcome.SATISFIED
            if result.status is EvidenceStatus.FORMALLY_VERIFIED
            else CoverageOutcome.FAILED
        )
    if check.purpose is ValidationPurpose.COMPUTATION:
        return (
            CoverageOutcome.SATISFIED
            if result.status is EvidenceStatus.COMPUTATION_VERIFIED_WITHIN_DOMAIN
            else CoverageOutcome.FAILED
        )
    if check.purpose is ValidationPurpose.COUNTEREXAMPLE:
        return (
            CoverageOutcome.SATISFIED
            if result.status is EvidenceStatus.REFUTED_BY_VALID_COUNTEREXAMPLE
            else CoverageOutcome.FAILED
        )
    if check.purpose is ValidationPurpose.NEGATIVE_CONTROL:
        return (
            CoverageOutcome.SATISFIED
            if result.status
            not in {
                EvidenceStatus.FORMALLY_VERIFIED,
                EvidenceStatus.COMPUTATION_VERIFIED_WITHIN_DOMAIN,
            }
            else CoverageOutcome.FAILED
        )
    if check.purpose is ValidationPurpose.COMPARATOR:
        return (
            CoverageOutcome.SATISFIED
            if result.execution_status is ExecutionStatus.SUCCEEDED
            and result.status is not EvidenceStatus.NOT_EVALUATED
            else CoverageOutcome.FAILED
        )
    return CoverageOutcome.FAILED


def _relative(repo_root: Path, path: Path) -> str:
    resolved = path.resolve()
    root = repo_root.resolve()
    try:
        return resolved.relative_to(root).as_posix()
    except ValueError as exc:
        raise DossierPipelineError(f"artifact escapes the repository: {path}") from exc


def _artifact_media_type(path: str) -> str:
    return "application/json" if path.endswith(".json") else "text/plain"


def _build_artifacts(
    repo_root: Path,
    bundle: P2Bundle,
    context: PlanCaseContext,
    claim_report: QualificationReport,
    *,
    include_execution_artifacts: bool = True,
) -> tuple[ArtifactRef, ...]:
    refs: dict[str, ArtifactRef] = {}

    def add(
        path: Path,
        *,
        role: ArtifactRole,
        mode: VerificationMode,
        description: str,
    ) -> None:
        if not path.is_file():
            raise DossierPipelineError(f"referenced artifact is missing: {path}")
        relative = _relative(repo_root, path)
        digest = sha256_file(path, normalize_lf=mode is VerificationMode.LF_NORMALIZED)
        existing = refs.get(relative)
        if existing is not None:
            if existing.sha256 != digest or existing.verification_mode is not mode:
                raise DossierPipelineError(f"artifact identity conflict for {relative}")
            return
        refs[relative] = build_artifact_ref(
            path=relative,
            sha256=digest,
            role=role,
            media_type=_artifact_media_type(relative),
            verification_mode=mode,
            description=description,
        )

    if include_execution_artifacts:
        add(
            bundle.root / "report.json",
            role=ArtifactRole.REPORT,
            mode=VerificationMode.RAW,
            description="Full P2 qualification report",
        )
        add(
            bundle.root / "case-manifest.snapshot.json",
            role=ArtifactRole.EVIDENCE,
            mode=VerificationMode.RAW,
            description="P2 case manifest snapshot",
        )
        add(
            bundle.root / "execution-map.json",
            role=ArtifactRole.EVIDENCE,
            mode=VerificationMode.RAW,
            description="P2 execution map",
        )
    for result in claim_report.results:
        if include_execution_artifacts:
            result_file = bundle.root / "results" / f"{result.result_id}.json"
            add(
                result_file,
                role=ArtifactRole.EVIDENCE,
                mode=VerificationMode.RAW,
                description=f"P2 result record for {result.result_id}",
            )
        for artifact_path in result.artifact_paths:
            path = resolve_repo_path(repo_root, artifact_path)
            add(
                path,
                role=ArtifactRole.FORMAL
                if path.suffix in {".lean", ".v", ".thy"}
                else ArtifactRole.OTHER,
                mode=VerificationMode.LF_NORMALIZED
                if path.suffix in {".lean", ".v", ".thy"}
                else VerificationMode.RAW,
                description="Result artifact path",
            )
    for artifact in context.communication.source_artifacts:
        path = resolve_repo_path(repo_root, artifact.snapshot_path)
        add(
            path,
            role=ArtifactRole.SOURCE,
            mode=VerificationMode.RAW,
            description=artifact.title,
        )
    for binding in context.claim.formalizations:
        path = resolve_repo_path(repo_root, binding.artifact_path)
        is_kernel = binding.system in {"lean4", "rocq", "isabelle"}
        add(
            path,
            role=ArtifactRole.FORMAL if is_kernel else ArtifactRole.OTHER,
            mode=VerificationMode.LF_NORMALIZED
            if is_kernel
            else VerificationMode.RAW,
            description=f"Formalization source for {binding.binding_id}",
        )
    add(
        resolve_repo_path(repo_root, context.case.communication_path),
        role=ArtifactRole.OTHER,
        mode=VerificationMode.RAW,
        description="P3 theorem communication contract",
    )
    add(
        resolve_repo_path(repo_root, context.case.profile_path),
        role=ArtifactRole.OTHER,
        mode=VerificationMode.RAW,
        description="P3 validation profile contract",
    )
    return tuple(refs[key] for key in sorted(refs))


def _unique(values: list[str]) -> tuple[str, ...]:
    return tuple(dict.fromkeys(item for item in values if item.strip()))


def _conclusion_metadata(
    context: PlanCaseContext,
    audits: tuple[CorrespondenceAudit, ...],
    report: QualificationReport,
    plan: DossierPlan,
    *,
    supporting_result_ids: tuple[str, ...],
    supporting_audit_ids: tuple[str, ...],
) -> tuple[tuple[str, ...], tuple[str, ...], tuple[str, ...], tuple[str, ...]]:
    obligations: list[str] = [
        *context.claim.unresolved_obligations,
        *context.communication.unresolved_obligations,
    ]
    conclusion_limitations: list[str] = [
        *(f"Communication: {item}" for item in context.communication.limitations),
        *(f"Profile: {item}" for item in context.profile.limitations),
    ]
    supporting_results = set(supporting_result_ids)
    supporting_audits = set(supporting_audit_ids)
    for audit in audits:
        obligations.extend(audit.unresolved_obligations)
        if audit.status is not CorrespondenceStatus.ALIGNED:
            obligations.extend(
                check.details
                for check in audit.checks
                if check.status is not CorrespondenceStatus.ALIGNED
            )
        if audit.audit_id in supporting_audits:
            conclusion_limitations.extend(
                f"Audit {audit.audit_id}: {item}" for item in audit.limitations
            )
    for result in report.results:
        obligations.extend(result.unresolved_obligations)
        if result.status in {
            EvidenceStatus.NOT_EVALUATED,
            EvidenceStatus.INCONCLUSIVE,
            EvidenceStatus.UNSUPPORTED,
        }:
            obligations.append(f"{result.result_id}: {result.summary}")
        if result.result_id in supporting_results:
            conclusion_limitations.extend(
                f"Result {result.result_id}: {item}" for item in result.limitations
            )
    dossier_limitations = [
        *(f"Plan: {item}" for item in plan.limitations),
        *(f"Claim: {item}" for item in context.claim.limitations),
        *conclusion_limitations,
    ]
    prohibited = [
        "Kernel acceptance does not establish semantic equivalence between proof systems.",
        "A mathematical result does not establish empirical adequacy.",
        "No reviewer approval is implied without an authentic reviewer attestation.",
        "Computation and solver results are bounded by their exact encodings and domains.",
    ]
    if context.communication.claim_role is ClaimRole.SOURCE_CLAIM:
        prohibited.append(
            "Source qualification uses a project-owned qualification statement, "
            "not an external historical source."
        )
    if context.communication.claim_role is ClaimRole.NEGATIVE_CONTROL:
        prohibited.append(
            "The counterexample refutes only the exact target claim and its assumptions."
        )
    return (
        _unique(obligations),
        _unique(conclusion_limitations),
        _unique(dossier_limitations),
        _unique(prohibited),
    )


def assemble_case(
    repo_root: Path,
    bundle: P2Bundle,
    projected: ProjectedCase,
    plan: DossierPlan,
    *,
    include_execution_artifacts: bool = True,
    stable_execution_provenance: bool = False,
) -> AssembledCase:
    context = projected.context
    profile = context.profile
    audits = evaluate_correspondence(
        repo_root,
        context.communication,
        context.claim,
        context.case.correspondence_specs,
        tuple(
            check
            for check in profile.checks
            if check.purpose is ValidationPurpose.CORRESPONDENCE
        ),
        projected.results_by_binding,
    )
    audit_by_check = {
        check.check_id: audit.audit_id
        for audit in audits
        for check in audit.checks
    }
    audit_by_id = {audit.audit_id: audit for audit in audits}
    coverage: list[CheckCoverage] = []
    covered_results: set[str] = set()
    for check in profile.checks:
        if check.purpose is ValidationPurpose.CORRESPONDENCE:
            if check.check_id not in audit_by_check:
                raise DossierPipelineError(
                    f"correspondence check {check.check_id!r} has no audit"
                )
            outcome = (
                CoverageOutcome.SATISFIED
                if audit_by_id[audit_by_check[check.check_id]].status
                is CorrespondenceStatus.ALIGNED
                else CoverageOutcome.FAILED
            )
            coverage.append(
                CheckCoverage(
                    check_id=check.check_id,
                    audit_ids=(audit_by_check[check.check_id],),
                    outcome=outcome,
                    notes="Deterministic structural correspondence audit.",
                )
            )
            continue
        entry = projected.entry_by_check.get(check.check_id)
        if entry is None:
            raise DossierPipelineError(
                f"profile check {check.check_id!r} has no execution map entry"
            )
        result = projected.results_by_id.get(entry.result_id)
        if result is None:
            raise DossierPipelineError(f"profile check {check.check_id!r} result is missing")
        if result.result_id in covered_results:
            raise DossierPipelineError("a result is assigned to more than one check")
        covered_results.add(result.result_id)
        coverage.append(
            CheckCoverage(
                check_id=check.check_id,
                result_ids=(result.result_id,),
                outcome=_coverage_outcome(check, result),
                notes="Derived from the P2 execution map and actual result.",
            )
        )
    if covered_results != set(projected.results_by_id):
        raise DossierPipelineError("coverage does not assign every result exactly once")
    comparator_ids = tuple(
        sorted(
            result_id
            for check_id, check in (
                (check.check_id, check) for check in profile.checks
            )
            if check.purpose is ValidationPurpose.COMPARATOR
            for result_id in next(
                item.result_ids for item in coverage if item.check_id == check_id
            )
        )
    )
    conclusion_parts: ConclusionComputation = compute_conclusion(
        context.communication,
        profile,
        projected.report,
        audits,
        tuple(coverage),
    )
    obligations, conclusion_limitations, dossier_limitations, prohibited = (
        _conclusion_metadata(
            context,
            audits,
            projected.report,
            plan,
            supporting_result_ids=conclusion_parts.supporting_result_ids,
            supporting_audit_ids=conclusion_parts.supporting_audit_ids,
        )
    )
    conclusion = build_bounded_conclusion(
        communication_id=context.communication.communication_id,
        claim_fingerprint=context.claim.fingerprint,
        status=conclusion_parts.status.value,
        supporting_result_ids=conclusion_parts.supporting_result_ids,
        supporting_audit_ids=conclusion_parts.supporting_audit_ids,
        required_check_ids=conclusion_parts.required_check_ids,
        unresolved_obligations=obligations,
        limitations=conclusion_limitations,
        prohibited_inferences=prohibited,
    )
    artifacts = _build_artifacts(
        repo_root,
        bundle,
        context,
        projected.report,
        include_execution_artifacts=include_execution_artifacts,
    )
    dossier = ValidationDossier(
        dossier_id="",
        communication=context.communication,
        profile=profile,
        report=projected.report,
        correspondence_audits=audits,
        check_coverage=tuple(coverage),
        comparator_result_ids=comparator_ids,
        artifact_refs=artifacts,
        conclusion=conclusion,
        limitations=dossier_limitations,
        provenance=(
            f"plan:{context.case.case_id}",
            f"p2-manifest:{bundle.manifest.manifest_id}",
            f"p2-execution-map:{bundle.execution_map.execution_map_id}",
            (
                "p2-report-semantic-sha256:"
                + semantic_identity(projected.report)
                if stable_execution_provenance
                else "p2-report-sha256:"
                + sha256_file(bundle.root / "report.json")
            ),
            "projection:all-results-for-exact-claim",
            "correspondence:deterministic-structural",
        ),
    )
    dossier.verify_local_artifacts(repo_root)
    return AssembledCase(
        context=context,
        claim_report=projected.report,
        audits=audits,
        coverage=tuple(coverage),
        comparator_result_ids=comparator_ids,
        conclusion=conclusion,
        dossier=dossier,
    )


def build_dossiers(
    repo_root: Path,
    plan: DossierPlan,
    bundle_dir: Path,
    *,
    include_execution_artifacts: bool = True,
    stable_execution_provenance: bool = False,
) -> DossierBuild:
    plan_context = load_plan_context(repo_root, plan)
    bundle = load_p2_bundle(repo_root, bundle_dir, plan)
    by_case = {context.case.case_id: context for context in plan_context.cases}
    assembled: list[AssembledCase] = []
    for case_id in plan.dossier_order:
        context = by_case[case_id]
        projected = project_claim(bundle, context)
        assembled.append(
            assemble_case(
                repo_root,
                bundle,
                projected,
                plan,
                include_execution_artifacts=include_execution_artifacts,
                stable_execution_provenance=stable_execution_provenance,
            )
        )
    return DossierBuild(
        plan_context=plan_context,
        bundle=bundle,
        cases=tuple(assembled),
    )
