"""Declarative, fail-closed case execution.

The runner validates the complete plan before probing or executing anything.
Only registered trusted adapters can produce evidence.
"""

from __future__ import annotations

import platform
import sys
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from pydantic import field_validator, model_validator

from math_engine.adapters.builtins import build_default_registry
from math_engine.adapters.protocol import (
    Adapter,
    AdapterError,
    AdapterRequest,
)
from math_engine.adapters.registry import AdapterRegistry
from math_engine.canonical import (
    content_hash,
    derived_id,
    is_sha256,
    resolve_repo_path,
    safe_relative_path,
)
from math_engine.case_reporting import ensure_case_output, write_case_bundle
from math_engine.cases import (
    CaseClaim,
    CaseManifest,
    load_case_manifest,
)
from math_engine.equivalence import audit_claim_bindings
from math_engine.models import (
    Claim,
    EvidenceResult,
    EvidenceStatus,
    ExecutionMode,
    ExecutionStatus,
    FormalizationBinding,
    FrozenModel,
    QualificationReport,
    ToolCapability,
    assess_claim,
)
from math_engine.validation import assert_report_semantics
from math_engine.validation_profiles import (
    DEFAULT_EXTERNAL_TIMEOUT_SECONDS,
    ExpectedOutcome,
    ValidationCheck,
    ValidationPurpose,
)

_CHECK_SUCCESS_STATUSES = {
    EvidenceStatus.FORMALLY_VERIFIED,
    EvidenceStatus.COMPUTATION_VERIFIED_WITHIN_DOMAIN,
    EvidenceStatus.REFUTED_BY_VALID_COUNTEREXAMPLE,
}
_HIDDEN_PRIMARY_STATUSES = {
    EvidenceStatus.FORMALLY_VERIFIED,
    EvidenceStatus.COMPUTATION_VERIFIED_WITHIN_DOMAIN,
}


class CaseRunError(ValueError):
    """Raised when a case cannot be compiled, probed, or executed honestly."""


class CaseExecutionEntry(FrozenModel):
    case_id: str
    check_id: str
    adapter_id: str
    probe_key: str
    system: str
    claim_fingerprint: str
    formalization_binding_id: str | None = None
    result_id: str
    execution_status: ExecutionStatus
    evidence_status: EvidenceStatus

    @field_validator(
        "case_id", "check_id", "adapter_id", "probe_key", "system", "result_id"
    )
    @classmethod
    def _non_empty(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("execution-map fields must be non-empty")
        return value

    @field_validator("claim_fingerprint")
    @classmethod
    def _fingerprint(cls, value: str) -> str:
        if not is_sha256(value):
            raise ValueError("claim_fingerprint must be lowercase SHA-256")
        return value

    @field_validator("formalization_binding_id")
    @classmethod
    def _binding_id(cls, value: str | None) -> str | None:
        if value is not None and not value.strip():
            raise ValueError("formalization_binding_id must be non-empty when present")
        return value


class CaseExecutionMap(FrozenModel):
    schema_version: Literal["math-case-execution-map-v1"] = (
        "math-case-execution-map-v1"
    )
    execution_map_id: str
    manifest_id: str
    investigation_id: str
    classification: Literal["execution-map-not-conclusion"] = (
        "execution-map-not-conclusion"
    )
    entries: tuple[CaseExecutionEntry, ...]
    limitations: tuple[str, ...] = (
        "The execution map records adapter-to-result ownership; it is not a "
        "validation conclusion and does not establish correspondence.",
    )

    @field_validator("manifest_id", "investigation_id")
    @classmethod
    def _non_empty(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("execution-map identity fields must be non-empty")
        return value

    def semantic_payload(self) -> dict[str, object]:
        return self.model_dump(mode="json", exclude={"execution_map_id"})

    @property
    def semantic_id(self) -> str:
        return derived_id("case-execution-map", self.semantic_payload())

    @property
    def content_hash(self) -> str:
        return content_hash(self)

    @model_validator(mode="after")
    def _validate_map(self) -> CaseExecutionMap:
        expected = self.semantic_id
        if self.execution_map_id and self.execution_map_id != expected:
            raise ValueError("execution_map_id does not match semantic identity")
        object.__setattr__(self, "execution_map_id", expected)
        if not self.entries:
            raise ValueError("execution map needs at least one entry")
        check_ids = [entry.check_id for entry in self.entries]
        if len(check_ids) != len(set(check_ids)):
            raise ValueError("execution map check IDs must be unique")
        result_ids = [entry.result_id for entry in self.entries]
        if len(result_ids) != len(set(result_ids)):
            raise ValueError("execution map result IDs must be unique")
        return self


@dataclass(frozen=True)
class CompiledCheck:
    case_id: str
    claim: Claim
    check: ValidationCheck
    adapter: Adapter
    formalization_binding: FormalizationBinding | None
    probe_key: str


@dataclass(frozen=True)
class CompiledProbe:
    probe_key: str
    adapter: Adapter
    system: str


@dataclass(frozen=True)
class CompiledCasePlan:
    manifest: CaseManifest
    claims: tuple[Claim, ...]
    checks: tuple[CompiledCheck, ...]
    probes: tuple[CompiledProbe, ...]


@dataclass(frozen=True)
class CaseRunResult:
    manifest: CaseManifest
    report: QualificationReport
    execution_map: CaseExecutionMap
    capabilities: tuple[ToolCapability, ...]
    output_dir: Path | None


def _resolve_claim(repo_root: Path, case: CaseClaim) -> Claim:
    path = resolve_repo_path(repo_root, case.claim_path)
    if not path.is_file():
        raise CaseRunError(f"claim file does not exist: {case.claim_path}")
    try:
        claim = Claim.model_validate_json(path.read_text(encoding="utf-8"))
    except ValueError as exc:
        raise CaseRunError(f"claim failed validation: {case.claim_path}: {exc}") from exc
    if claim.claim_id != case.expected_claim_id:
        raise CaseRunError(
            f"{case.claim_path}: claim ID {claim.claim_id!r} does not match "
            f"declared {case.expected_claim_id!r}"
        )
    if claim.version != case.expected_claim_version:
        raise CaseRunError(
            f"{case.claim_path}: claim version {claim.version!r} does not match "
            f"declared {case.expected_claim_version!r}"
        )
    if claim.fingerprint != case.expected_claim_fingerprint:
        raise CaseRunError(
            f"{case.claim_path}: claim fingerprint is stale; no adapter was executed"
        )
    return claim


def _binding_for(
    claim: Claim, check: ValidationCheck, adapter: Adapter
) -> FormalizationBinding | None:
    if check.formalization_binding_id is None:
        return None
    matches = [
        binding
        for binding in claim.formalizations
        if binding.binding_id == check.formalization_binding_id
    ]
    if len(matches) != 1:
        raise CaseRunError(
            f"check {check.check_id!r} references unknown formalization "
            f"{check.formalization_binding_id!r}"
        )
    binding = matches[0]
    if binding.system != adapter.descriptor.system:
        raise CaseRunError(
            f"check {check.check_id!r} binding system {binding.system!r} does not "
            f"match adapter system {adapter.descriptor.system!r}"
        )
    return binding


def compile_case_manifest(
    repo_root: Path,
    manifest: CaseManifest,
    registry: AdapterRegistry,
) -> CompiledCasePlan:
    """Validate every claim, adapter, check, and probe before execution."""

    repo_root = repo_root.resolve()
    claims: list[Claim] = []
    checks: list[CompiledCheck] = []
    claim_keys: set[tuple[str, str]] = set()

    for case in manifest.claims:
        claim = _resolve_claim(repo_root, case)
        key = (claim.claim_id, claim.version)
        if key in claim_keys:
            raise CaseRunError(f"duplicate claim version in case manifest: {key}")
        claim_keys.add(key)
        claims.append(claim)
        for binding in case.checks:
            try:
                adapter = registry.resolve(binding.adapter_id)
                registry.validate_check_binding(
                    adapter, binding.check, claim.claim_id
                )
            except AdapterError as exc:
                raise CaseRunError(f"check {binding.check.check_id!r}: {exc}") from exc
            formalization = _binding_for(claim, binding.check, adapter)
            checks.append(
                CompiledCheck(
                    case_id=case.case_id,
                    claim=claim,
                    check=binding.check,
                    adapter=adapter,
                    formalization_binding=formalization,
                    probe_key=adapter.descriptor.probe_key,
                )
            )

    probes: list[CompiledProbe] = []
    probe_by_key: dict[str, CompiledProbe] = {}
    probe_by_system: dict[str, str] = {}

    checks_by_id = {compiled.check.check_id: compiled for compiled in checks}
    missing_checks = set(manifest.execution_order) - set(checks_by_id)
    if missing_checks:
        raise CaseRunError(
            f"execution order references unknown checks: {sorted(missing_checks)}"
        )
    ordered_checks = tuple(
        checks_by_id[check_id] for check_id in manifest.execution_order
    )

    def add_probe(adapter: Adapter) -> None:
        descriptor = adapter.descriptor
        existing = probe_by_key.get(descriptor.probe_key)
        if existing is not None:
            if existing.system != descriptor.system:
                raise CaseRunError(
                    f"probe key {descriptor.probe_key!r} has conflicting systems"
                )
            return
        other_key = probe_by_system.get(descriptor.system)
        if other_key is not None and other_key != descriptor.probe_key:
            raise CaseRunError(
                f"system {descriptor.system!r} is declared under multiple probe keys"
            )
        probe = CompiledProbe(
            probe_key=descriptor.probe_key,
            adapter=adapter,
            system=descriptor.system,
        )
        probe_by_key[descriptor.probe_key] = probe
        probe_by_system[descriptor.system] = descriptor.probe_key
        probes.append(probe)

    for compiled in ordered_checks:
        add_probe(compiled.adapter)

    for capability_probe in manifest.capability_probes:
        try:
            adapter = registry.resolve(capability_probe.adapter_id)
        except AdapterError as exc:
            raise CaseRunError(
                f"capability probe {capability_probe.adapter_id!r}: {exc}"
            ) from exc
        descriptor = adapter.descriptor
        if descriptor.produces_evidence:
            raise CaseRunError(
                f"{capability_probe.adapter_id!r} is not a probe-only adapter"
            )
        if descriptor.probe_key != capability_probe.probe_key:
            raise CaseRunError(
                f"{capability_probe.adapter_id!r}: declared probe key does not match"
            )
        if descriptor.system != capability_probe.system:
            raise CaseRunError(
                f"{capability_probe.adapter_id!r}: declared system does not match"
            )
        add_probe(adapter)

    return CompiledCasePlan(
        manifest=manifest,
        claims=tuple(claims),
        checks=ordered_checks,
        probes=tuple(probes),
    )


def _probe_capabilities(
    plan: CompiledCasePlan,
) -> dict[str, ToolCapability]:
    capabilities: dict[str, ToolCapability] = {}
    for probe in plan.probes:
        try:
            capability = probe.adapter.probe()
        except Exception as exc:  # trusted probe boundary: fail closed
            raise CaseRunError(
                f"capability probe {probe.probe_key!r} failed: "
                f"{type(exc).__name__}: {exc}"
            ) from exc
        if capability.system != probe.system:
            raise CaseRunError(
                f"probe {probe.probe_key!r} returned system "
                f"{capability.system!r}, expected {probe.system!r}"
            )
        capabilities[probe.probe_key] = capability
    return capabilities


def _validate_result(
    compiled: CompiledCheck,
    result: EvidenceResult,
    capability: ToolCapability,
    seen_result_ids: set[str],
) -> None:
    check = compiled.check
    adapter = compiled.adapter
    if not result.result_id.strip():
        raise CaseRunError(f"check {check.check_id!r} returned an empty result ID")
    if result.result_id in seen_result_ids:
        raise CaseRunError(f"duplicate result ID: {result.result_id}")
    if result.claim_id != compiled.claim.claim_id:
        raise CaseRunError(
            f"{result.result_id}: result claim ID does not match the declared claim"
        )
    if result.claim_version != compiled.claim.version:
        raise CaseRunError(
            f"{result.result_id}: result claim version does not match the declared claim"
        )
    if result.claim_fingerprint != compiled.claim.fingerprint:
        raise CaseRunError(
            f"{result.result_id}: result claim fingerprint does not match the claim"
        )
    if result.system != adapter.descriptor.system:
        raise CaseRunError(
            f"{result.result_id}: result system {result.system!r} does not match "
            f"adapter system {adapter.descriptor.system!r}"
        )
    if check.system.value != "any" and result.system != check.system.value:
        raise CaseRunError(
            f"{result.result_id}: result system does not match the declared check"
        )
    if result.execution_mode is not ExecutionMode.ACTUAL:
        raise CaseRunError(
            f"{result.result_id}: P2 accepts only actual execution results"
        )
    known_assumptions = {item.assumption_id for item in compiled.claim.assumptions}
    unknown_assumptions = set(result.assumption_ids) - known_assumptions
    if unknown_assumptions:
        raise CaseRunError(
            f"{result.result_id}: undeclared assumptions {sorted(unknown_assumptions)}"
        )
    for artifact_path in result.artifact_paths:
        try:
            safe_relative_path(artifact_path)
        except ValueError as exc:
            raise CaseRunError(
                f"{result.result_id}: unsafe artifact path {artifact_path!r}: {exc}"
            ) from exc

    if check.expected_statuses and result.status not in check.expected_statuses:
        raise CaseRunError(
            f"{result.result_id}: status {result.status.value!r} is not in the "
            "declared expected statuses"
        )
    if (
        check.expected_outcome is ExpectedOutcome.SUCCESS
        and result.status not in _CHECK_SUCCESS_STATUSES
    ):
        raise CaseRunError(
            f"{result.result_id}: check expected success but the adapter did not succeed"
        )
    if (
        check.expected_outcome is ExpectedOutcome.FAILURE
        and result.status in _CHECK_SUCCESS_STATUSES
    ):
        raise CaseRunError(
            f"{result.result_id}: check expected failure but the adapter succeeded"
        )
    if (
        check.expected_outcome is ExpectedOutcome.NOT_INSTALLED
        and result.execution_status is not ExecutionStatus.NOT_INSTALLED
    ):
        raise CaseRunError(
            f"{result.result_id}: check expected an unavailable tool"
        )
    if (
        check.purpose
        in {ValidationPurpose.NEGATIVE_CONTROL, ValidationPurpose.COMPARATOR}
        and result.status in _HIDDEN_PRIMARY_STATUSES
    ):
        raise CaseRunError(
            f"{result.result_id}: positive primary evidence cannot be hidden as a control"
        )
    if not capability.available and result.status in _CHECK_SUCCESS_STATUSES:
        raise CaseRunError(
            f"{result.result_id}: strong evidence from unavailable system "
            f"{result.system!r}"
        )
    if (
        result.execution_status is ExecutionStatus.NOT_INSTALLED
        and capability.available
    ):
        raise CaseRunError(
            f"{result.result_id}: not_installed result for available system "
            f"{result.system!r}"
        )
    if (
        result.status is EvidenceStatus.FORMALLY_VERIFIED
        and result.outputs.get("returncode") != 0
    ):
        raise CaseRunError(
            f"{result.result_id}: formal evidence lacks a zero kernel return code"
        )


def _execute_checks(
    plan: CompiledCasePlan,
    capabilities: dict[str, ToolCapability],
    repo_root: Path,
) -> tuple[tuple[EvidenceResult, ...], tuple[CaseExecutionEntry, ...]]:
    results: list[EvidenceResult] = []
    entries: list[CaseExecutionEntry] = []
    seen_result_ids: set[str] = set()
    for compiled in plan.checks:
        capability = capabilities[compiled.probe_key]
        request = AdapterRequest(
            repo_root=repo_root,
            claim=compiled.claim,
            check=compiled.check,
            formalization_binding=compiled.formalization_binding,
            capability=capability,
            timeout_seconds=compiled.check.timeout_seconds
            or DEFAULT_EXTERNAL_TIMEOUT_SECONDS,
        )
        try:
            result = compiled.adapter.execute(request)
        except Exception as exc:  # trusted execution boundary: abort, never simulate
            raise CaseRunError(
                f"adapter {compiled.adapter.descriptor.adapter_id!r} failed for check "
                f"{compiled.check.check_id!r}: {type(exc).__name__}: {exc}"
            ) from exc
        _validate_result(compiled, result, capability, seen_result_ids)
        seen_result_ids.add(result.result_id)
        results.append(result)
        entries.append(
            CaseExecutionEntry(
                case_id=compiled.case_id,
                check_id=compiled.check.check_id,
                adapter_id=compiled.adapter.descriptor.adapter_id,
                probe_key=compiled.probe_key,
                system=compiled.adapter.descriptor.system,
                claim_fingerprint=compiled.claim.fingerprint,
                formalization_binding_id=(
                    compiled.formalization_binding.binding_id
                    if compiled.formalization_binding is not None
                    else None
                ),
                result_id=result.result_id,
                execution_status=result.execution_status,
                evidence_status=result.status,
            )
        )
    return tuple(results), tuple(entries)


def build_execution_map(
    manifest: CaseManifest, entries: tuple[CaseExecutionEntry, ...]
) -> CaseExecutionMap:
    return CaseExecutionMap(
        execution_map_id="",
        manifest_id=manifest.manifest_id,
        investigation_id=manifest.investigation_id,
        entries=entries,
    )


def runtime_environment() -> dict[str, str]:
    return {
        "python": sys.version.replace("\n", " "),
        "platform": platform.platform(),
        "implementation": platform.python_implementation(),
    }


def run_case(
    repo_root: Path,
    manifest_path: Path,
    output_dir: Path,
    *,
    registry: AdapterRegistry | None = None,
    clock: Callable[[], datetime] | None = None,
    clean: bool = False,
    write: bool = True,
) -> CaseRunResult:
    """Validate, probe once, execute, validate, and only then write output."""

    repo_root = repo_root.resolve()
    clock = clock or (lambda: datetime.now(UTC))
    manifest_file = (
        manifest_path if manifest_path.is_absolute() else repo_root / manifest_path
    )
    manifest = load_case_manifest(manifest_file)
    output: Path | None = ensure_case_output(repo_root, output_dir) if write else None

    registry = registry if registry is not None else build_default_registry(clock=clock)
    if not registry.frozen:
        registry.freeze()
    plan = compile_case_manifest(repo_root, manifest, registry)
    capabilities = _probe_capabilities(plan)
    results, entries = _execute_checks(plan, capabilities, repo_root)

    claims = plan.claims
    assessments = tuple(assess_claim(claim, list(results)) for claim in claims)
    equivalence_findings = (
        tuple(
            finding
            for claim in claims
            for finding in audit_claim_bindings(claim)
        )
        if manifest.binding_audit == "declared_metadata_only"
        else ()
    )
    report = QualificationReport(
        investigation_id=manifest.investigation_id,
        generated_at=clock(),
        claims=claims,
        results=results,
        assessments=assessments,
        capabilities=tuple(capabilities.values()),
        equivalence_findings=equivalence_findings,
        environment=runtime_environment(),
        limitations=manifest.limitations,
    )
    assert_report_semantics(report)
    execution_map = build_execution_map(manifest, entries)
    if output is not None:
        write_case_bundle(
            report,
            manifest,
            execution_map,
            output,
            clean=clean,
        )
    return CaseRunResult(
        manifest=manifest,
        report=report,
        execution_map=execution_map,
        capabilities=tuple(capabilities.values()),
        output_dir=output,
    )
