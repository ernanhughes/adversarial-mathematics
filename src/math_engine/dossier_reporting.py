"""P3 dossier bundle index, Markdown, owned output, and verification."""

from __future__ import annotations

import contextlib
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Literal

from pydantic import field_validator, model_validator

from math_engine.canonical import (
    content_hash,
    derived_id,
    safe_relative_path,
    sha256_file,
)
from math_engine.communication import TheoremCommunication
from math_engine.dossier_plans import DossierPlan
from math_engine.dossiers import ConclusionStatus, ValidationDossier
from math_engine.models import FrozenModel, QualificationReport
from math_engine.validation_profiles import ValidationProfile

if TYPE_CHECKING:
    from math_engine.dossier_pipeline import AssembledCase, DossierBuild

OWNER_FILE = ".p3-bundle-owner.json"
ROOT_FILES = (
    "dossier-index.json",
    "dossier-report.md",
    "plan.snapshot.json",
)
PROTECTED_OUTPUT_DIRS = (
    "artifacts/math01",
    "artifacts/math01-r3",
    "artifacts/math01-r4",
)


class DossierOutputError(ValueError):
    """Raised when a P3 output path or bundle is unsafe."""


class DossierIndexEntry(FrozenModel):
    case_id: str
    dossier_id: str
    dossier_content_hash: str
    communication_id: str
    profile_id: str
    audit_ids: tuple[str, ...]
    conclusion_status: ConclusionStatus
    unresolved_obligations: tuple[str, ...]

    @field_validator("case_id", "dossier_id", "communication_id", "profile_id")
    @classmethod
    def _non_empty(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("dossier index fields must be non-empty")
        return value

    @field_validator("dossier_content_hash")
    @classmethod
    def _hash(cls, value: str) -> str:
        if len(value) != 64 or any(char not in "0123456789abcdef" for char in value):
            raise ValueError("dossier content hash must be lowercase SHA-256")
        return value


class DossierIndex(FrozenModel):
    schema_version: Literal["math-dossier-index-v1"] = "math-dossier-index-v1"
    index_id: str
    plan_id: str
    plan_content_hash: str
    p2_manifest_id: str
    p2_execution_map_id: str
    p2_report_sha256: str
    entries: tuple[DossierIndexEntry, ...]
    generated_at: datetime
    limitations: tuple[str, ...] = ()

    def semantic_payload(self) -> dict[str, object]:
        return self.model_dump(
            mode="json", exclude={"index_id", "generated_at"}
        )

    @property
    def semantic_id(self) -> str:
        return derived_id("dossier-index", self.semantic_payload())

    @property
    def content_hash(self) -> str:
        return content_hash(self)

    @model_validator(mode="after")
    def _validate_index(self) -> DossierIndex:
        expected = self.semantic_id
        if self.index_id and self.index_id != expected:
            raise ValueError("index_id does not match semantic identity")
        object.__setattr__(self, "index_id", expected)
        if not self.entries:
            raise ValueError("dossier index needs at least one entry")
        case_ids = [entry.case_id for entry in self.entries]
        if len(case_ids) != len(set(case_ids)):
            raise ValueError("dossier index case IDs must be unique")
        dossier_ids = [entry.dossier_id for entry in self.entries]
        if len(dossier_ids) != len(set(dossier_ids)):
            raise ValueError("dossier index dossier IDs must be unique")
        return self


def ensure_dossier_output(
    repo_root: Path, output_dir: Path, *, case_bundle: Path | None = None
) -> Path:
    root = repo_root.resolve()
    path = output_dir if output_dir.is_absolute() else root / output_dir
    path = path.resolve()
    if path == root or root not in path.parents:
        raise DossierOutputError("dossier output must be a dedicated repository subdirectory")
    for protected in PROTECTED_OUTPUT_DIRS:
        protected_path = (root / protected).resolve()
        if path == protected_path or protected_path in path.parents:
            raise DossierOutputError(
                f"dossier output may not be written under {protected}"
            )
    if case_bundle is not None:
        bundle = case_bundle if case_bundle.is_absolute() else root / case_bundle
        bundle = bundle.resolve()
        if path == bundle or bundle in path.parents:
            raise DossierOutputError("dossier output may not contain the P2 input bundle")
        if path in bundle.parents:
            raise DossierOutputError("dossier output may not be inside the P2 input bundle")
    return path


def _write_json(path: Path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = value.model_dump(mode="json") if hasattr(value, "model_dump") else value
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(
        json.dumps(payload, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    temporary.replace(path)


def _read_owned_files(output_dir: Path) -> tuple[str, ...]:
    owner = output_dir / OWNER_FILE
    if not owner.is_file():
        return ()
    try:
        payload = json.loads(owner.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise DossierOutputError(f"cannot read P3 owner manifest: {exc}") from exc
    files = payload.get("owned_files")
    if not isinstance(files, list) or not all(isinstance(item, str) for item in files):
        raise DossierOutputError("P3 owner manifest has an invalid owned_files list")
    return tuple(files)


def clean_dossier_bundle(output_dir: Path) -> None:
    if not output_dir.is_dir():
        return
    for relative in _read_owned_files(output_dir):
        safe = safe_relative_path(relative)
        candidate = (output_dir / safe).resolve()
        root = output_dir.resolve()
        if candidate != root and root not in candidate.parents:
            raise DossierOutputError("owned file escapes the P3 bundle")
        if candidate.is_file():
            candidate.unlink()
    for name in (*ROOT_FILES, OWNER_FILE):
        (output_dir / name).unlink(missing_ok=True)
    for subdirectory in (
        "communications",
        "profiles",
        "claim-reports",
        "correspondence-audits",
        "dossiers",
    ):
        directory = output_dir / subdirectory
        if directory.is_dir():
            with contextlib.suppress(OSError):
                directory.rmdir()


def build_index(build: DossierBuild, *, generated_at: datetime) -> DossierIndex:
    entries = tuple(
        DossierIndexEntry(
            case_id=item.context.case.case_id,
            dossier_id=item.dossier.dossier_id,
            dossier_content_hash=item.dossier.content_hash,
            communication_id=item.dossier.communication.communication_id,
            profile_id=item.dossier.profile.profile_id,
            audit_ids=tuple(audit.audit_id for audit in item.audits),
            conclusion_status=item.dossier.conclusion.status,
            unresolved_obligations=item.dossier.conclusion.unresolved_obligations,
        )
        for item in build.cases
    )
    return DossierIndex(
        index_id="",
        plan_id=build.plan_context.plan.plan_id,
        plan_content_hash=build.plan_context.plan.content_hash,
        p2_manifest_id=build.bundle.manifest.manifest_id,
        p2_execution_map_id=build.bundle.execution_map.execution_map_id,
        p2_report_sha256=sha256_file(build.bundle.root / "report.json"),
        entries=entries,
        generated_at=generated_at,
        limitations=(
            "The dossier index is a projection over a P2 execution bundle.",
            "It does not create new mathematical evidence.",
        ),
    )


def _render_results(item: AssembledCase) -> list[str]:
    lines = [
        "| Result | System | Evidence status | Execution | Summary |",
        "| --- | --- | --- | --- | --- |",
    ]
    for result in item.claim_report.results:
        summary = result.summary.replace("|", "\\|")
        lines.append(
            f"| `{result.result_id}` | `{result.system}` | `{result.status.value}` | "
            f"`{result.execution_status.value}` | {summary} |"
        )
    for result in item.claim_report.results:
        if result.limitations:
            lines.extend(
                [
                    "",
                    f"- `{result.result_id}` limitations:",
                    *(f"  - {limitation}" for limitation in result.limitations),
                ]
            )
    return lines


def render_dossier_markdown(build: DossierBuild, index: DossierIndex) -> str:
    lines = [
        "# MATH-VAL01-P3 validation dossiers",
        "",
        f"- Plan: `{build.plan_context.plan.plan_id}`",
        f"- Plan content hash: `{build.plan_context.plan.content_hash}`",
        f"- P2 manifest: `{build.bundle.manifest.manifest_id}`",
        f"- P2 execution map: `{build.bundle.execution_map.execution_map_id}`",
        f"- P2 report SHA-256: `{sha256_file(build.bundle.root / 'report.json')}`",
        f"- Index: `{index.index_id}`",
        "",
        "## Bounded conclusions",
        "",
        "| Case | Conclusion |",
        "| --- | --- |",
    ]
    for item in build.cases:
        lines.append(
            f"| `{item.context.case.case_id}` | `{item.dossier.conclusion.status.value}` |"
        )
    for item in build.cases:
        dossier = item.dossier
        claim = item.context.claim
        lines.extend(
            [
                "",
                f"## {item.context.case.case_id}",
                "",
                claim.human_statement,
                "",
                f"- Claim: `{claim.claim_id}@{claim.version}`",
                f"- Claim fingerprint: `{claim.fingerprint}`",
                f"- Communication: `{dossier.communication.communication_id}`",
                f"- Communication role: `{dossier.communication.claim_role.value}`",
                f"- Communication standing: `{dossier.communication.standing.value}`",
                f"- Profile: `{dossier.profile.profile_id}`",
                f"- Conclusion: `{dossier.conclusion.status.value}`",
                "",
                "### Source and interpretation",
                "",
            ]
        )
        for artifact in dossier.communication.source_artifacts:
            lines.append(
                f"- Source artifact: `{artifact.snapshot_path}` "
                f"(SHA-256 `{artifact.content_sha256}`)"
            )
        for span in dossier.communication.source_spans:
            lines.append(
                f"- Source span: `{span.span_id}` at `{span.locator}` "
                f"(text SHA-256 `{span.text_sha256}`)"
            )
        selected = next(
            (
                interpretation
                for interpretation in dossier.communication.interpretations
                if interpretation.interpretation_id
                == dossier.communication.selected_interpretation_id
            ),
            None,
        )
        if selected is not None:
            lines.extend(
                [
                    f"- Selected interpretation: `{selected.interpretation_id}`",
                    f"- Interpretation statement: {selected.statement}",
                    f"- Interpretation rationale: {selected.rationale}",
                ]
            )
        if dossier.communication.claim_normalizations:
            lines.append("- Recorded normalizations:")
            for normalization in dossier.communication.claim_normalizations:
                lines.append(
                    f"  - `{normalization.field}`: "
                    f"`{normalization.source_value}` -> "
                    f"`{normalization.claim_value}`: {normalization.explanation}"
                )
        else:
            lines.append("- Recorded normalizations: none (exact contract statement).")

        lines.extend(["", "### Validation coverage", ""])
        lines.extend(
            [
                "| Check | Classification | Outcome | Result/Audit |",
                "| --- | --- | --- | --- |",
            ]
        )
        checks = {check.check_id: check for check in dossier.profile.checks}
        for coverage in dossier.check_coverage:
            check = checks[coverage.check_id]
            reference = ", ".join(
                [*coverage.result_ids, *coverage.audit_ids]
            ) or "none"
            lines.append(
                f"| `{coverage.check_id}` | `{check.classification.value}` | "
                f"`{coverage.outcome.value}` | `{reference}` |"
            )

        lines.extend(["", "### Evidence", ""])
        lines.extend(_render_results(item))
        for result in item.claim_report.results:
            if result.counterexample is not None:
                counterexample = result.counterexample
                lines.extend(
                    [
                        "",
                        f"#### Counterexample for `{result.result_id}`",
                        "",
                        "- Assignment: "
                        + ", ".join(
                            f"{name}={value}"
                            for name, value in counterexample.assignment.items()
                        ),
                        f"- Expected: `{counterexample.expected_expression}`",
                        f"- Actual: `{counterexample.actual_expression}`",
                        f"- Residual: `{counterexample.residual}`",
                        f"- Validation: {counterexample.validation}",
                    ]
                )

        lines.extend(["", "### Correspondence", ""])
        if not dossier.correspondence_audits:
            lines.append("No correspondence audit is declared for this communication.")
        else:
            lines.extend(
                [
                    "| Audit | Check | Binding | Status | Detail |",
                    "| --- | --- | --- | --- | --- |",
                ]
            )
            for audit in dossier.correspondence_audits:
                for check in audit.checks:
                    details = check.details.replace("|", "\\|")
                    lines.append(
                        f"| `{audit.audit_id}` | `{check.check_id}` | "
                        f"`{check.formalization_binding_id}` | `{check.status.value}` | "
                        f"{details} |"
                    )
            lines.append(
                "- Every audit retains `semantic_equivalence = "
                "not_established`; structural alignment is not model equivalence."
            )

        lines.extend(
            [
                "",
                "### Bounded conclusion",
                "",
                f"- Status: `{dossier.conclusion.status.value}`",
                "- Supporting results: "
                + (
                    ", ".join(f"`{item}`" for item in dossier.conclusion.supporting_result_ids)
                    or "none"
                ),
                "- Supporting audits: "
                + (
                    ", ".join(f"`{item}`" for item in dossier.conclusion.supporting_audit_ids)
                    or "none"
                ),
                "- Required checks: "
                + ", ".join(f"`{item}`" for item in dossier.conclusion.required_check_ids),
            ]
        )
        if dossier.conclusion.unresolved_obligations:
            lines.append("- Unresolved obligations:")
            lines.extend(
                f"  - {item}" for item in dossier.conclusion.unresolved_obligations
            )
        if dossier.conclusion.limitations:
            lines.append("- Limitations:")
            lines.extend(f"  - {item}" for item in dossier.conclusion.limitations)
        if dossier.conclusion.prohibited_inferences:
            lines.append("- Prohibited inferences:")
            lines.extend(
                f"  - {item}" for item in dossier.conclusion.prohibited_inferences
            )

        lines.extend(["", "### Artifacts", ""])
        lines.extend(
            [
                "| Path | Role | SHA-256 |",
                "| --- | --- | --- |",
            ]
        )
        for artifact in dossier.artifact_refs:
            lines.append(
                f"| `{artifact.path}` | `{artifact.role.value}` | `{artifact.sha256}` |"
            )
        lines.extend(
            [
                "",
                "A mathematical proof establishes the encoded proposition under its "
                "recorded assumptions. It does not establish empirical adequacy, "
                "cross-kernel model equivalence, or source truth by itself.",
            ]
        )
    lines.append("")
    return "\n".join(lines)


def write_dossier_bundle(
    build: DossierBuild,
    repo_root: Path,
    output_dir: Path,
    *,
    clean: bool = False,
    clock=datetime.now,
) -> DossierIndex:
    output = ensure_dossier_output(repo_root, output_dir, case_bundle=build.bundle.root)
    index = build_index(build, generated_at=clock(UTC))
    markdown = render_dossier_markdown(build, index)
    if clean:
        clean_dossier_bundle(output)
    output.mkdir(parents=True, exist_ok=True)
    owned: list[str] = []
    _write_json(output / "dossier-index.json", index)
    _write_json(output / "plan.snapshot.json", build.plan_context.plan)
    (output / "dossier-report.md").write_text(markdown, encoding="utf-8")
    owned.extend(ROOT_FILES)
    for item in build.cases:
        case_id = item.context.case.case_id
        communication_path = f"communications/{case_id}.json"
        profile_path = f"profiles/{case_id}.json"
        report_path = f"claim-reports/{case_id}.report.json"
        dossier_path = f"dossiers/{case_id}.dossier.json"
        _write_json(output / communication_path, item.dossier.communication)
        _write_json(output / profile_path, item.dossier.profile)
        _write_json(output / report_path, item.claim_report)
        _write_json(output / dossier_path, item.dossier)
        owned.extend((communication_path, profile_path, report_path, dossier_path))
        for audit in item.audits:
            check_id = audit.checks[0].check_id
            audit_path = f"correspondence-audits/{case_id}__{check_id}.json"
            _write_json(output / audit_path, audit)
            owned.append(audit_path)
    owner = {
        "schema_version": "math-dossier-bundle-owner-v1",
        "owned_files": sorted(owned),
        "classification": "P3 dossier bundle; derived from P2 evidence",
    }
    _write_json(output / OWNER_FILE, owner)
    return index


def verify_dossier_bundle(repo_root: Path, bundle_dir: Path) -> DossierIndex:
    root = repo_root.resolve()
    path = bundle_dir if bundle_dir.is_absolute() else root / bundle_dir
    path = path.resolve()
    if path == root or root not in path.parents:
        raise DossierOutputError("dossier bundle must be inside the repository")
    index = DossierIndex.model_validate_json(
        (path / "dossier-index.json").read_text(encoding="utf-8")
    )
    plan = DossierPlan.model_validate_json(
        (path / "plan.snapshot.json").read_text(encoding="utf-8")
    )
    if plan.plan_id != index.plan_id or plan.content_hash != index.plan_content_hash:
        raise DossierOutputError("index plan identity mismatch")
    if plan.expected_case_manifest_id != index.p2_manifest_id:
        raise DossierOutputError("index P2 manifest ID does not match the plan")
    if set(plan.dossier_order) != {entry.case_id for entry in index.entries}:
        raise DossierOutputError("index cases do not match the dossier plan")
    entries = {entry.case_id: entry for entry in index.entries}
    if len(entries) != len(index.entries):
        raise DossierOutputError("index has duplicate case IDs")
    for entry in index.entries:
        case_id = entry.case_id
        dossier = ValidationDossier.model_validate_json(
            (path / "dossiers" / f"{case_id}.dossier.json").read_text(encoding="utf-8")
        )
        communication = TheoremCommunication.model_validate_json(
            (path / "communications" / f"{case_id}.json").read_text(encoding="utf-8")
        )
        profile = ValidationProfile.model_validate_json(
            (path / "profiles" / f"{case_id}.json").read_text(encoding="utf-8")
        )
        report = QualificationReport.model_validate_json(
            (path / "claim-reports" / f"{case_id}.report.json").read_text(encoding="utf-8")
        )
        if dossier.dossier_id != entry.dossier_id:
            raise DossierOutputError(f"{case_id}: dossier ID mismatch")
        if dossier.content_hash != entry.dossier_content_hash:
            raise DossierOutputError(f"{case_id}: dossier content hash mismatch")
        if dossier.communication != communication:
            raise DossierOutputError(f"{case_id}: communication snapshot mismatch")
        if dossier.profile != profile:
            raise DossierOutputError(f"{case_id}: profile snapshot mismatch")
        if dossier.report != report:
            raise DossierOutputError(f"{case_id}: claim report snapshot mismatch")
        if dossier.conclusion.status is not entry.conclusion_status:
            raise DossierOutputError(f"{case_id}: conclusion status mismatch")
        if tuple(audit.audit_id for audit in dossier.correspondence_audits) != entry.audit_ids:
            raise DossierOutputError(f"{case_id}: audit ID set mismatch")
        if (
            dossier.conclusion.unresolved_obligations
            != entry.unresolved_obligations
        ):
            raise DossierOutputError(f"{case_id}: unresolved obligations mismatch")
        for audit in dossier.correspondence_audits:
            audit_path = (
                path
                / "correspondence-audits"
                / f"{case_id}__{audit.checks[0].check_id}.json"
            )
            if not audit_path.is_file():
                raise DossierOutputError(f"{case_id}: audit file is missing")
            disk_audit = audit_path.read_text(encoding="utf-8")
            if disk_audit != json.dumps(
                audit.model_dump(mode="json"), indent=2, sort_keys=True
            ) + "\n":
                raise DossierOutputError(f"{case_id}: audit file drift")
        dossier.verify_local_artifacts(root)
    return index
