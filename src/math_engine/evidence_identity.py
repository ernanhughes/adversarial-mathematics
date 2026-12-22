"""Stage 03C stable evidence identities.

This module adds a sidecar identity layer above the historical P2/P3/P4
artifacts. It does not change any existing P2/P3/P4 identity or publication
hash. The three identities are:

* evidence-contract: protected mathematical inputs and checking rules;
* evidence-result: the validated outcomes and dependencies produced under that
  contract;
* execution: the specific recorded run, including raw P2/P3/P4 identities,
  timestamps and environment.

Historical bundles remain valid and keep their original raw identities.
"""

# ruff: noqa: E501

from __future__ import annotations

import json
from pathlib import Path
from typing import Literal

from pydantic import ValidationError, field_validator, model_validator

from math_engine.canonical import (
    canonical_json,
    derived_id,
    is_sha256,
    sha256_file,
)
from math_engine.dossier_reporting import DossierIndex, verify_dossier_bundle
from math_engine.dossiers import ValidationDossier
from math_engine.models import Claim, EvidenceResult, FrozenModel, QualificationReport
from math_engine.notebook_execution import NotebookExecutionRecord
from math_engine.notebook_reporting import NotebookIndex, verify_notebook_bundle
from math_engine.publication import assert_public_safe

CONTRACT_SCHEMA = "math-evidence-contract-v1"
RESULT_SCHEMA = "math-evidence-result-v1"
EXECUTION_SCHEMA = "math-evidence-execution-v1"
BUNDLE_SCHEMA = "math-evidence-identity-bundle-v1"
RECONCILIATION_SCHEMA = "math-evidence-reconciliation-v1"


class EvidenceIdentityError(ValueError):
    """Raised when stable evidence identities cannot be built or verified."""


def _validation_summary(exc: ValidationError) -> str:
    details = []
    for item in exc.errors(include_input=False):
        location = ".".join(str(part) for part in item.get("loc", ()))
        message = item.get("msg", "invalid value")
        details.append(f"{location}: {message}" if location else str(message))
    return "; ".join(details) or "invalid value"


def _json_bytes(value: object) -> bytes:
    payload = value.model_dump(mode="json") if hasattr(value, "model_dump") else value
    return (
        json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False) + "\n"
    ).encode("utf-8")


def _repo_dir(repo_root: Path, path: Path, label: str) -> Path:
    root = repo_root.resolve()
    candidate = path if path.is_absolute() else root / path
    candidate = candidate.resolve()
    if candidate != root and root not in candidate.parents:
        raise EvidenceIdentityError(f"{label} must be inside the repository")
    if not candidate.is_dir():
        raise EvidenceIdentityError(f"{label} is missing")
    return candidate


def _sorted_unique(values: tuple[str, ...] | list[str]) -> list[str]:
    return sorted(dict.fromkeys(str(item) for item in values))


def _normalise_hash_map(values: dict[str, str]) -> dict[str, str]:
    return {str(key): str(value) for key, value in sorted(values.items())}


def _claim_contract_payload(claim: Claim) -> dict[str, object]:
    payload = claim.model_dump(mode="json", exclude={"provenance"})
    payload["assumptions"] = sorted(
        payload.get("assumptions", []), key=lambda item: item["assumption_id"]
    )
    payload["formalizations"] = sorted(
        payload.get("formalizations", []), key=lambda item: item["binding_id"]
    )
    payload["dependencies"] = _sorted_unique(tuple(payload.get("dependencies", ())))
    payload["applicable_systems"] = _sorted_unique(
        tuple(payload.get("applicable_systems", ()))
    )
    payload["unresolved_obligations"] = _sorted_unique(
        tuple(payload.get("unresolved_obligations", ()))
    )
    payload["limitations"] = _sorted_unique(tuple(payload.get("limitations", ())))
    return payload


def _communication_contract_payload(communication) -> dict[str, object]:
    source_artifacts = sorted(
        (item.semantic_payload() for item in communication.source_artifacts),
        key=lambda item: (
            str(item.get("snapshot_path", "")),
            str(item.get("content_sha256", "")),
        ),
    )
    source_spans = sorted(
        (item.semantic_payload() for item in communication.source_spans),
        key=lambda item: (
            str(item.get("locator", "")),
            str(item.get("text_sha256", "")),
        ),
    )
    interpretations = sorted(
        (item.semantic_payload() for item in communication.interpretations),
        key=lambda item: (
            str(item.get("span_id", "")),
            str(item.get("statement", "")),
        ),
    )
    return {
        "schema_version": communication.schema_version,
        "name": communication.name,
        "claim_role": communication.claim_role.value,
        "standing": communication.standing.value,
        "selected_interpretation_id": communication.selected_interpretation_id,
        "language_source": (
            communication.language_source.model_dump(mode="json")
            if communication.language_source is not None
            else None
        ),
        "language_state": (
            communication.language_state.model_dump(mode="json")
            if communication.language_state is not None
            else None
        ),
        "source_artifacts": source_artifacts,
        "source_spans": source_spans,
        "interpretations": interpretations,
        "claim_normalizations": sorted(
            (item.model_dump(mode="json") for item in communication.claim_normalizations),
            key=lambda item: (item["field"], item["source_value"]),
        ),
        "lineage": _sorted_unique(communication.lineage),
        "limitations": _sorted_unique(communication.limitations),
        "provenance": _sorted_unique(communication.provenance),
        "unresolved_obligations": _sorted_unique(
            communication.unresolved_obligations
        ),
    }


def _profile_contract_payload(profile) -> dict[str, object]:
    checks = sorted(
        (item.model_dump(mode="json") for item in profile.checks),
        key=lambda item: item["check_id"],
    )
    return {
        "schema_version": profile.schema_version,
        "claim_fingerprint": profile.claim_fingerprint,
        "checks": checks,
        "required_check_ids": _sorted_unique(profile.required_check_ids),
        "advisory_check_ids": _sorted_unique(profile.advisory_check_ids),
        "limitations": _sorted_unique(profile.limitations),
        "provenance": _sorted_unique(profile.provenance),
    }


def _contract_artifact_refs(dossier: ValidationDossier) -> list[dict[str, object]]:
    refs = []
    for item in dossier.artifact_refs:
        path = item.path
        if path.startswith(".ci/"):
            continue
        if path.startswith("experiments/relativity/dossiers/communications/"):
            continue
        if path.startswith("experiments/relativity/dossiers/profiles/"):
            continue
        refs.append(
            {
                "path": path,
                "sha256": item.sha256,
                "verification_mode": item.verification_mode.value,
                "role": item.role.value,
                "media_type": item.media_type,
                "description": item.description,
            }
        )
    return sorted(refs, key=lambda item: str(item["path"]))


def _contract_payload(
    case_id: str, dossier: ValidationDossier, communication, profile
) -> dict[str, object]:
    return {
        "schema_version": CONTRACT_SCHEMA,
        "case_id": case_id,
        "claim": _claim_contract_payload(communication.claim),
        "communication": _communication_contract_payload(communication),
        "profile": _profile_contract_payload(profile),
        "artifact_refs": _contract_artifact_refs(dossier),
    }


def _normalise_result(result: EvidenceResult) -> dict[str, object]:
    source_sha256 = result.inputs.get("source_sha256")
    return {
        "result_id": result.result_id,
        "claim_id": result.claim_id,
        "claim_version": result.claim_version,
        "claim_fingerprint": result.claim_fingerprint,
        "system": result.system,
        "status": result.status.value,
        "execution_status": result.execution_status.value,
        "execution_mode": result.execution_mode.value,
        "summary": result.summary,
        "encoded_domain": result.encoded_domain,
        "assumption_ids": _sorted_unique(result.assumption_ids),
        "tool_version": result.tool_version,
        "source_sha256": str(source_sha256) if source_sha256 else None,
        "counterexample": (
            result.counterexample.model_dump(mode="json")
            if result.counterexample is not None
            else None
        ),
        "unresolved_obligations": _sorted_unique(result.unresolved_obligations),
        "limitations": _sorted_unique(result.limitations),
    }


def _normalise_capability(capability) -> dict[str, object]:
    return {
        "system": capability.system,
        "available": capability.available,
        "version": capability.version,
    }


def _normalise_coverage(coverage) -> dict[str, object]:
    return {
        "check_id": coverage.check_id,
        "outcome": coverage.outcome.value,
        "result_ids": _sorted_unique(coverage.result_ids),
        "notes": coverage.notes,
    }


def _normalise_attestation(attestation) -> dict[str, object]:
    if attestation is None:
        return {}
    payload = attestation.model_dump(
        mode="json",
        exclude={"attestation_id", "communication_id", "attested_at"},
    )
    payload["source_span_ids"] = _sorted_unique(attestation.source_span_ids)
    payload["source_hashes"] = _normalise_hash_map(attestation.source_hashes)
    return payload


def _normalise_audit(audit) -> dict[str, object]:
    checks = []
    for item in audit.checks:
        payload = item.model_dump(mode="json", exclude={"communication_id"})
        payload["source_span_ids"] = _sorted_unique(item.source_span_ids)
        payload["source_hashes"] = _normalise_hash_map(item.source_hashes)
        checks.append(payload)
    return {
        "method": audit.method.value,
        "status": audit.status.value,
        "claim_fingerprint": audit.claim_fingerprint,
        "checks": sorted(checks, key=lambda item: item["check_id"]),
        "reviewer_attestation": _normalise_attestation(audit.reviewer_attestation),
        "semantic_equivalence": audit.semantic_equivalence,
        "limitations": _sorted_unique(audit.limitations),
        "unresolved_obligations": _sorted_unique(audit.unresolved_obligations),
    }


def _result_payload(
    case_id: str, dossier: ValidationDossier, contract_id: str
) -> dict[str, object]:
    conclusion = dossier.conclusion.model_dump(
        mode="json",
        exclude={
            "conclusion_id",
            "communication_id",
            "supporting_audit_ids",
        },
    )
    conclusion["supporting_result_ids"] = _sorted_unique(
        dossier.conclusion.supporting_result_ids
    )
    conclusion["required_check_ids"] = _sorted_unique(
        dossier.conclusion.required_check_ids
    )
    conclusion["unresolved_obligations"] = _sorted_unique(
        dossier.conclusion.unresolved_obligations
    )
    conclusion["limitations"] = _sorted_unique(dossier.conclusion.limitations)
    conclusion["prohibited_inferences"] = _sorted_unique(
        dossier.conclusion.prohibited_inferences
    )
    assessments = sorted(
        (
            item.model_dump(mode="json")
            for item in dossier.report.assessments
        ),
        key=lambda item: (item["claim_id"], item["claim_version"]),
    )
    for item in assessments:
        item["supporting_result_ids"] = _sorted_unique(item["supporting_result_ids"])
        item["conflicting_result_ids"] = _sorted_unique(item["conflicting_result_ids"])
        item["unresolved_obligations"] = _sorted_unique(item["unresolved_obligations"])
    return {
        "schema_version": RESULT_SCHEMA,
        "case_id": case_id,
        "contract_id": contract_id,
        "claim_fingerprint": dossier.communication.claim_fingerprint,
        "results": sorted(
            (_normalise_result(item) for item in dossier.report.results),
            key=lambda item: (item["system"], item["result_id"]),
        ),
        "capabilities": sorted(
            (_normalise_capability(item) for item in dossier.report.capabilities),
            key=lambda item: item["system"],
        ),
        "assessments": assessments,
        "coverage": sorted(
            (_normalise_coverage(item) for item in dossier.check_coverage),
            key=lambda item: item["check_id"],
        ),
        "correspondence": sorted(
            (_normalise_audit(item) for item in dossier.correspondence_audits),
            key=lambda item: (item["method"], item["status"]),
        ),
        "conclusion": conclusion,
        "report_limitations": _sorted_unique(dossier.report.limitations),
        "dossier_limitations": _sorted_unique(dossier.limitations),
    }


class EvidenceContractIdentity(FrozenModel):
    schema_version: Literal[CONTRACT_SCHEMA] = CONTRACT_SCHEMA
    contract_id: str = ""
    case_id: str
    claim_id: str
    claim_version: str
    claim_fingerprint: str
    payload: dict[str, object]

    @field_validator("case_id", "claim_id", "claim_version")
    @classmethod
    def _non_empty(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("evidence contract identity fields must be non-empty")
        return value

    @field_validator("claim_fingerprint")
    @classmethod
    def _hash(cls, value: str) -> str:
        if not is_sha256(value):
            raise ValueError("claim fingerprint must be lowercase SHA-256")
        return value

    @model_validator(mode="after")
    def _derived_id(self) -> EvidenceContractIdentity:
        expected = derived_id("evidence-contract", self.payload)
        if self.contract_id and self.contract_id != expected:
            raise ValueError("contract_id does not match semantic payload")
        object.__setattr__(self, "contract_id", expected)
        return self


class EvidenceResultIdentity(FrozenModel):
    schema_version: Literal[RESULT_SCHEMA] = RESULT_SCHEMA
    result_id: str = ""
    case_id: str
    claim_fingerprint: str
    contract_id: str
    payload: dict[str, object]

    @field_validator("case_id", "contract_id")
    @classmethod
    def _non_empty(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("evidence result identity fields must be non-empty")
        return value

    @field_validator("claim_fingerprint")
    @classmethod
    def _hash(cls, value: str) -> str:
        if not is_sha256(value):
            raise ValueError("claim fingerprint must be lowercase SHA-256")
        return value

    @model_validator(mode="after")
    def _derived_id(self) -> EvidenceResultIdentity:
        expected = derived_id("evidence-result", self.payload)
        if self.result_id and self.result_id != expected:
            raise ValueError("result_id does not match semantic payload")
        object.__setattr__(self, "result_id", expected)
        return self


class ExecutionIdentity(FrozenModel):
    schema_version: Literal[EXECUTION_SCHEMA] = EXECUTION_SCHEMA
    execution_id: str = ""
    payload: dict[str, object]

    @model_validator(mode="after")
    def _derived_id(self) -> ExecutionIdentity:
        expected = derived_id("evidence-execution", self.payload)
        if self.execution_id and self.execution_id != expected:
            raise ValueError("execution_id does not match semantic payload")
        object.__setattr__(self, "execution_id", expected)
        return self


class CaseEvidenceIdentity(FrozenModel):
    case_id: str
    claim_id: str
    claim_version: str
    claim_fingerprint: str
    contract: EvidenceContractIdentity
    result: EvidenceResultIdentity

    @model_validator(mode="after")
    def _case_closure(self) -> CaseEvidenceIdentity:
        if self.contract.case_id != self.case_id or self.result.case_id != self.case_id:
            raise ValueError("case identity does not match its contract/result")
        if self.contract.contract_id != self.result.contract_id:
            raise ValueError("result identity does not bind its contract identity")
        if self.contract.claim_fingerprint != self.claim_fingerprint:
            raise ValueError("contract claim fingerprint does not match the case")
        if self.result.claim_fingerprint != self.claim_fingerprint:
            raise ValueError("result claim fingerprint does not match the case")
        return self


class EvidenceIdentityBundle(FrozenModel):
    schema_version: Literal[BUNDLE_SCHEMA] = BUNDLE_SCHEMA
    identity_id: str = ""
    publication_contract_id: str = ""
    execution: ExecutionIdentity
    cases: tuple[CaseEvidenceIdentity, ...]

    @field_validator("cases")
    @classmethod
    def _cases(cls, value: tuple[CaseEvidenceIdentity, ...]) -> tuple[CaseEvidenceIdentity, ...]:
        if not value:
            raise ValueError("evidence identity bundle needs cases")
        case_ids = [item.case_id for item in value]
        if len(case_ids) != len(set(case_ids)):
            raise ValueError("evidence identity case IDs must be unique")
        if case_ids != sorted(case_ids):
            raise ValueError("evidence identity cases must be sorted")
        return value

    @model_validator(mode="after")
    def _derived_ids(self) -> EvidenceIdentityBundle:
        stable = {
            "schema_version": "math-evidence-publication-contract-v1",
            "cases": [
                {
                    "case_id": item.case_id,
                    "contract_id": item.contract.contract_id,
                    "result_id": item.result.result_id,
                }
                for item in self.cases
            ],
        }
        publication_contract_id = derived_id("evidence-publication-contract", stable)
        if (
            self.publication_contract_id
            and self.publication_contract_id != publication_contract_id
        ):
            raise ValueError("publication_contract_id does not match stable cases")
        object.__setattr__(self, "publication_contract_id", publication_contract_id)
        identity_payload = {
            "schema_version": BUNDLE_SCHEMA,
            "publication_contract_id": publication_contract_id,
            "execution_id": self.execution.execution_id,
            "cases": [
                {
                    "case_id": item.case_id,
                    "contract_id": item.contract.contract_id,
                    "result_id": item.result.result_id,
                }
                for item in self.cases
            ],
        }
        expected = derived_id("evidence-identity", identity_payload)
        if self.identity_id and self.identity_id != expected:
            raise ValueError("identity_id does not match bundle identity")
        object.__setattr__(self, "identity_id", expected)
        return self


class CaseReconciliation(FrozenModel):
    case_id: str
    contract_id_match: bool
    result_id_match: bool
    contract_payload_match: bool
    result_payload_match: bool


class EvidenceReconciliation(FrozenModel):
    schema_version: Literal[RECONCILIATION_SCHEMA] = RECONCILIATION_SCHEMA
    report_id: str = ""
    reconciled: bool
    publication_contract_id_match: bool
    execution_distinct: bool
    raw_identity_match: bool
    accepted_execution_id: str
    fresh_execution_id: str
    accepted_publication_contract_id: str
    fresh_publication_contract_id: str
    accepted_case_ids: tuple[str, ...]
    fresh_case_ids: tuple[str, ...]
    cases: tuple[CaseReconciliation, ...]
    limitations: tuple[str, ...] = ()

    @model_validator(mode="after")
    def _derived_id(self) -> EvidenceReconciliation:
        payload = self.model_dump(mode="json", exclude={"report_id"})
        expected = derived_id("evidence-reconciliation", payload)
        if self.report_id and self.report_id != expected:
            raise ValueError("report_id does not match reconciliation payload")
        object.__setattr__(self, "report_id", expected)
        return self


def load_evidence_identity(path: Path) -> EvidenceIdentityBundle:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
        return EvidenceIdentityBundle.model_validate(payload)
    except (OSError, json.JSONDecodeError, ValidationError) as exc:
        raise EvidenceIdentityError(
            f"evidence identity failed validation: {_validation_summary(exc) if isinstance(exc, ValidationError) else 'cannot load'}"
        ) from exc


def evidence_identity_bytes(bundle: EvidenceIdentityBundle) -> bytes:
    return _json_bytes(bundle)


def _execution_payload(
    p2_report: QualificationReport,
    p2_report_sha256: str,
    p3_index: DossierIndex,
    p4_index: NotebookIndex,
    p4_execution: NotebookExecutionRecord,
) -> dict[str, object]:
    return {
        "schema_version": EXECUTION_SCHEMA,
        "p2": {
            "manifest_id": p3_index.p2_manifest_id,
            "execution_map_id": p3_index.p2_execution_map_id,
            "report_sha256": p2_report_sha256,
            "generated_at": p2_report.generated_at.isoformat(),
            "investigation_id": p2_report.investigation_id,
            "environment": _normalise_hash_map(p2_report.environment),
            "capabilities": sorted(
                (_normalise_capability(item) for item in p2_report.capabilities),
                key=lambda item: item["system"],
            ),
        },
        "p3": {
            "plan_id": p3_index.plan_id,
            "index_id": p3_index.index_id,
            "index_content_hash": p3_index.content_hash,
            "generated_at": p3_index.generated_at.isoformat(),
            "p2_report_sha256": p3_index.p2_report_sha256,
            "dossiers": [
                {
                    "case_id": item.case_id,
                    "dossier_id": item.dossier_id,
                    "dossier_content_hash": item.dossier_content_hash,
                }
                for item in sorted(p3_index.entries, key=lambda item: item.case_id)
            ],
        },
        "p4": {
            "plan_id": p4_index.plan_id,
            "index_id": p4_index.index_id,
            "index_content_hash": p4_index.content_hash,
            "generated_at": p4_index.generated_at.isoformat(),
            "projection_id": p4_index.projection_id,
            "projection_content_hash": p4_index.projection_content_hash,
            "p2_report_sha256": p4_index.p2_report_sha256,
            "source_notebook_sha256": p4_index.source_notebook_sha256,
            "executed_notebook_sha256": p4_index.executed_notebook_sha256,
            "canonical_executed_sha256": p4_index.canonical_executed_sha256,
            "notebook_data_sha256": p4_index.notebook_data_sha256,
            "execution_record_id": p4_index.execution_record_id,
            "execution_record_sha256": p4_index.execution_record_sha256,
            "cell_counts": p4_index.cell_counts.model_dump(mode="json"),
        },
        "p4_execution": {
            "execution_record_id": p4_execution.execution_record_id,
            "execution_record_sha256": p4_execution.content_hash,
            "started_at": p4_execution.started_at.isoformat(),
            "finished_at": p4_execution.finished_at.isoformat(),
            "kernel_name": p4_execution.kernel_name,
            "cells_executed": p4_execution.cells_executed,
            "timeout_seconds": p4_execution.timeout_seconds,
            "environment": _normalise_hash_map(p4_execution.environment),
            "mathematical_adapters_invoked": p4_execution.mathematical_adapters_invoked,
            "network_used": p4_execution.network_used,
            "shell_used": p4_execution.shell_used,
            "retries": p4_execution.retries,
        },
    }


def build_evidence_identity(
    repo_root: Path,
    p2_bundle: Path,
    p3_bundle: Path,
    p4_bundle: Path,
    *,
    notebook_plan_path: Path,
) -> EvidenceIdentityBundle:
    root = repo_root.resolve()
    p2_root = _repo_dir(root, p2_bundle, "P2 bundle")
    p3_root = _repo_dir(root, p3_bundle, "P3 bundle")
    p4_root = _repo_dir(root, p4_bundle, "P4 bundle")

    try:
        p3_index = verify_dossier_bundle(root, p3_root)
        p4_index = verify_notebook_bundle(
            root,
            p4_root,
            dossier_bundle=p3_root,
            plan_path=notebook_plan_path,
            reexecute=False,
        )
    except (OSError, ValueError) as exc:
        raise EvidenceIdentityError(f"evidence bundle verification failed: {exc}") from exc

    p2_report_path = p2_root / "report.json"
    if p2_report_path.is_symlink() or not p2_report_path.is_file():
        raise EvidenceIdentityError("P2 report is missing or not regular")
    p2_report_sha256 = sha256_file(p2_report_path)
    if p2_report_sha256 != p3_index.p2_report_sha256:
        raise EvidenceIdentityError("P2 report hash does not match the P3 index")
    try:
        p2_report = QualificationReport.model_validate_json(
            p2_report_path.read_text(encoding="utf-8")
        )
        p4_execution = NotebookExecutionRecord.model_validate_json(
            (p4_root / "notebook-execution.json").read_text(encoding="utf-8")
        )
        dossiers = {
            entry.case_id: ValidationDossier.model_validate_json(
                (p3_root / "dossiers" / f"{entry.case_id}.dossier.json").read_text(
                    encoding="utf-8"
                )
            )
            for entry in p3_index.entries
        }
    except (OSError, ValueError) as exc:
        raise EvidenceIdentityError(f"cannot load identity inputs: {exc}") from exc

    cases = []
    for case_id in sorted(dossiers):
        dossier = dossiers[case_id]
        claim = dossier.communication.claim
        contract_payload = _contract_payload(
            case_id, dossier, dossier.communication, dossier.profile
        )
        contract = EvidenceContractIdentity(
            case_id=case_id,
            claim_id=claim.claim_id,
            claim_version=claim.version,
            claim_fingerprint=claim.fingerprint,
            payload=contract_payload,
        )
        result = EvidenceResultIdentity(
            case_id=case_id,
            claim_fingerprint=claim.fingerprint,
            contract_id=contract.contract_id,
            payload=_result_payload(case_id, dossier, contract.contract_id),
        )
        cases.append(
            CaseEvidenceIdentity(
                case_id=case_id,
                claim_id=claim.claim_id,
                claim_version=claim.version,
                claim_fingerprint=claim.fingerprint,
                contract=contract,
                result=result,
            )
        )

    execution = ExecutionIdentity(
        payload=_execution_payload(
            p2_report, p2_report_sha256, p3_index, p4_index, p4_execution
        )
    )
    bundle = EvidenceIdentityBundle(execution=execution, cases=tuple(cases))
    assert_public_safe(bundle.model_dump(mode="json"), "evidence-identity")
    return bundle


def verify_evidence_identity(
    repo_root: Path,
    bundle_path: Path,
    p2_bundle: Path,
    p3_bundle: Path,
    p4_bundle: Path,
    *,
    notebook_plan_path: Path,
) -> EvidenceIdentityBundle:
    loaded = load_evidence_identity(bundle_path)
    rebuilt = build_evidence_identity(
        repo_root,
        p2_bundle,
        p3_bundle,
        p4_bundle,
        notebook_plan_path=notebook_plan_path,
    )
    if canonical_json(loaded.model_dump(mode="json")) != canonical_json(
        rebuilt.model_dump(mode="json")
    ):
        raise EvidenceIdentityError("evidence identity sidecar does not match its sources")
    return rebuilt


def _raw_execution_ids(bundle: EvidenceIdentityBundle) -> tuple[str, str, str]:
    payload = bundle.execution.payload
    return (
        str(payload["p3"]["index_id"]),
        str(payload["p4"]["index_id"]),
        str(payload["p4"]["projection_id"]),
    )


def compare_evidence_identities(
    accepted: EvidenceIdentityBundle,
    fresh: EvidenceIdentityBundle,
) -> EvidenceReconciliation:
    accepted_cases = {item.case_id: item for item in accepted.cases}
    fresh_cases = {item.case_id: item for item in fresh.cases}
    common = sorted(set(accepted_cases) & set(fresh_cases))
    case_reports = []
    for case_id in common:
        left = accepted_cases[case_id]
        right = fresh_cases[case_id]
        case_reports.append(
            CaseReconciliation(
                case_id=case_id,
                contract_id_match=left.contract.contract_id == right.contract.contract_id,
                result_id_match=left.result.result_id == right.result.result_id,
                contract_payload_match=canonical_json(left.contract.payload)
                == canonical_json(right.contract.payload),
                result_payload_match=canonical_json(left.result.payload)
                == canonical_json(right.result.payload),
            )
        )
    publication_match = (
        accepted.publication_contract_id == fresh.publication_contract_id
    )
    execution_distinct = accepted.execution.execution_id != fresh.execution.execution_id
    raw_match = _raw_execution_ids(accepted) == _raw_execution_ids(fresh)
    reconciled = (
        publication_match
        and set(accepted_cases) == set(fresh_cases)
        and all(
            item.contract_id_match
            and item.result_id_match
            and item.contract_payload_match
            and item.result_payload_match
            for item in case_reports
        )
    )
    return EvidenceReconciliation(
        reconciled=reconciled,
        publication_contract_id_match=publication_match,
        execution_distinct=execution_distinct,
        raw_identity_match=raw_match,
        accepted_execution_id=accepted.execution.execution_id,
        fresh_execution_id=fresh.execution.execution_id,
        accepted_publication_contract_id=accepted.publication_contract_id,
        fresh_publication_contract_id=fresh.publication_contract_id,
        accepted_case_ids=tuple(sorted(accepted_cases)),
        fresh_case_ids=tuple(sorted(fresh_cases)),
        cases=tuple(case_reports),
        limitations=(
            "Stable contract/result identity establishes the versioned evidence identity, not fresh proof execution.",
            "Historical P2/P3/P4 raw identities remain distinct execution provenance.",
            "A contract/result identity match does not establish Lean/Rocq semantic equivalence or physical validity.",
            "Raw identity differences are expected between fresh executions and are not rewritten.",
        ),
    )
