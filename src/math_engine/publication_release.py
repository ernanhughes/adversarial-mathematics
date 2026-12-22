"""Stage 03B release-candidate packaging and release policy verification.

This module is a release qualification layer above the Stage 03A publication.
It does not execute proofs or create evidence. It packages only the files
authorized by the publication manifest and verifies them against a separately
pinned release policy.
"""

# ruff: noqa: E501

from __future__ import annotations

import json
import re
import shutil
from pathlib import Path
from typing import Literal

from pydantic import ValidationError, field_validator, model_validator

from math_engine.canonical import (
    content_hash,
    derived_id,
    is_sha256,
    resolve_repo_path,
    safe_relative_path,
    sha256_bytes,
    sha256_file,
)
from math_engine.dossier_reporting import DossierIndex
from math_engine.models import Claim, FrozenModel
from math_engine.publication import (
    PublicationError,
    PublicationFile,
    PublicationManifest,
    assert_public_safe,
    load_publication_plan,
    verify_publication,
)

RELEASE_POLICY_PATH = (
    "experiments/relativity/publications/chapter20-explorer.release-policy.json"
)
RELEASE_SCHEMA_VERSION = "math-publication-release-candidate-v1"
POLICY_SCHEMA_VERSION = "math-publication-release-policy-v1"
RELEASE_MANIFEST_SUFFIX = ".release.json"
_COMMIT_RE = re.compile(r"^[0-9a-f]{40}$")
_FORBIDDEN_RELEASE_DIRS = (
    ".git",
    "artifacts",
    "book",
    "docs",
    "experiments",
    "formal",
    "resources",
    "schemas",
    "scripts",
    "src",
    "tests",
)


class ReleaseError(ValueError):
    """Raised when a release candidate cannot be packaged or verified."""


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


def _repo_file(repo_root: Path, relative: str, label: str) -> Path:
    path = resolve_repo_path(repo_root, relative)
    if not path.is_file() or path.is_symlink():
        raise ReleaseError(f"{label} is missing or is not a regular file")
    return path


class ReleaseFile(FrozenModel):
    path: str
    sha256: str
    media_type: str
    role: Literal["page", "stylesheet", "data", "manifest"]

    @field_validator("path")
    @classmethod
    def _path(cls, value: str) -> str:
        return safe_relative_path(value)

    @field_validator("sha256")
    @classmethod
    def _hash(cls, value: str) -> str:
        if not is_sha256(value):
            raise ValueError("release file hash must be lowercase SHA-256")
        return value


class ReleasePolicy(FrozenModel):
    schema_version: Literal[POLICY_SCHEMA_VERSION] = POLICY_SCHEMA_VERSION
    policy_id: str = ""
    publication_id: str
    expected_plan_id: str
    expected_plan_content_hash: str
    expected_publication_manifest_id: str
    expected_publication_manifest_sha256: str
    expected_p3_index_id: str
    expected_p4_index_id: str
    expected_projection_id: str
    expected_p3_case_id: str
    expected_p3_conclusion_status: str
    accepted_claim_artifact_path: str
    accepted_claim_artifact_sha256: str
    accepted_claim_fingerprint: str
    formal_dependencies_path: str
    expected_formal_dependencies_sha256: str
    expected_files: tuple[ReleaseFile, ...]

    @field_validator(
        "publication_id",
        "expected_plan_id",
        "expected_publication_manifest_id",
        "expected_p3_index_id",
        "expected_p4_index_id",
        "expected_projection_id",
        "expected_p3_case_id",
        "expected_p3_conclusion_status",
        "accepted_claim_fingerprint",
    )
    @classmethod
    def _non_empty(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("release policy fields must be non-empty")
        return value

    @field_validator("accepted_claim_artifact_path", "formal_dependencies_path")
    @classmethod
    def _path(cls, value: str) -> str:
        return safe_relative_path(value)

    @field_validator(
        "expected_plan_content_hash",
        "expected_publication_manifest_sha256",
        "accepted_claim_artifact_sha256",
        "accepted_claim_fingerprint",
        "expected_formal_dependencies_sha256",
    )
    @classmethod
    def _hash(cls, value: str) -> str:
        if not is_sha256(value):
            raise ValueError("release policy hashes must be lowercase SHA-256")
        return value

    @model_validator(mode="after")
    def _derived_id(self) -> ReleasePolicy:
        paths = [item.path for item in self.expected_files]
        if len(paths) != len(set(paths)):
            raise ValueError("release policy file paths must be unique")
        expected = self.semantic_id
        if self.policy_id and self.policy_id != expected:
            raise ValueError("release policy ID does not match semantic identity")
        object.__setattr__(self, "policy_id", expected)
        return self

    def semantic_payload(self) -> dict[str, object]:
        return self.model_dump(mode="json", exclude={"policy_id"})

    @property
    def semantic_id(self) -> str:
        return derived_id("publication-release-policy", self.semantic_payload())

    @property
    def content_hash(self) -> str:
        return content_hash(self)


class ReleaseCandidateManifest(FrozenModel):
    schema_version: Literal[RELEASE_SCHEMA_VERSION] = RELEASE_SCHEMA_VERSION
    release_id: str = ""
    source_commit: str
    reproduction_method: Literal[
        "fresh_source_reproduction",
        "accepted_evidence_bundle",
    ]
    fresh_mathematical_execution: bool
    ci_run_id: str | None = None
    publication_id: str
    publication_plan_id: str
    publication_plan_content_hash: str
    publication_manifest_id: str
    publication_model_id: str
    claim_id: str
    claim_version: str
    claim_fingerprint: str
    manuscript_reference_id: str
    p3_index_id: str
    p4_index_id: str
    projection_id: str
    release_policy_id: str
    release_policy_content_hash: str
    accepted_claim_artifact_sha256: str
    files: tuple[ReleaseFile, ...]
    toolchains: tuple[str, ...]
    engineering_qualification: Literal[
        "implementation_complete",
        "locally_verified",
        "ci_reproduced",
        "release_candidate_qualified",
        "pending",
        "failed",
    ]
    mathematical_approval: Literal["pending", "approved", "rejected"]
    publication_authorization: Literal["not_authorized", "authorized"]
    notes: tuple[str, ...] = ()

    @field_validator("source_commit")
    @classmethod
    def _commit(cls, value: str) -> str:
        if not _COMMIT_RE.fullmatch(value):
            raise ValueError("source_commit must be a 40-character lowercase commit")
        return value

    @field_validator(
        "publication_id",
        "publication_plan_id",
        "publication_manifest_id",
        "publication_model_id",
        "claim_id",
        "claim_version",
        "claim_fingerprint",
        "manuscript_reference_id",
        "p3_index_id",
        "p4_index_id",
        "projection_id",
        "release_policy_id",
    )
    @classmethod
    def _non_empty(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("release candidate fields must be non-empty")
        return value

    @field_validator(
        "publication_plan_content_hash",
        "release_policy_content_hash",
        "accepted_claim_artifact_sha256",
        "claim_fingerprint",
    )
    @classmethod
    def _hash(cls, value: str) -> str:
        if not is_sha256(value):
            raise ValueError("release candidate hashes must be lowercase SHA-256")
        return value

    @field_validator("files")
    @classmethod
    def _files(cls, value: tuple[ReleaseFile, ...]) -> tuple[ReleaseFile, ...]:
        if not value:
            raise ValueError("release candidate needs files")
        paths = [item.path for item in value]
        if len(paths) != len(set(paths)):
            raise ValueError("release candidate file paths must be unique")
        return value

    @field_validator("toolchains", "notes")
    @classmethod
    def _unique_text(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if any(not item.strip() for item in value):
            raise ValueError("release candidate text lists must be non-empty")
        if len(value) != len(set(value)):
            raise ValueError("release candidate text lists must be unique")
        return value

    @model_validator(mode="after")
    def _cross_fields(self) -> ReleaseCandidateManifest:
        if self.reproduction_method == "accepted_evidence_bundle":
            if self.fresh_mathematical_execution:
                raise ValueError(
                    "an accepted evidence bundle cannot claim fresh mathematical execution"
                )
        elif not self.fresh_mathematical_execution:
            raise ValueError(
                "fresh source reproduction must record mathematical execution"
            )
        if self.engineering_qualification in {
            "ci_reproduced",
            "release_candidate_qualified",
        } and not self.ci_run_id:
            raise ValueError("CI qualification requires a CI run identifier")
        expected = self.semantic_id
        if self.release_id and self.release_id != expected:
            raise ValueError("release_id does not match semantic identity")
        object.__setattr__(self, "release_id", expected)
        return self

    def semantic_payload(self) -> dict[str, object]:
        return self.model_dump(mode="json", exclude={"release_id"})

    @property
    def semantic_id(self) -> str:
        return derived_id("publication-release-candidate", self.semantic_payload())

    @property
    def content_hash(self) -> str:
        return content_hash(self)


def load_release_policy(path: Path) -> ReleasePolicy:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
        return ReleasePolicy.model_validate(payload)
    except (OSError, json.JSONDecodeError, ValidationError) as exc:
        raise ReleaseError(f"release policy failed validation: {_validation_summary(exc) if isinstance(exc, ValidationError) else 'cannot load'}") from exc


def load_release_manifest(path: Path) -> ReleaseCandidateManifest:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
        return ReleaseCandidateManifest.model_validate(payload)
    except (OSError, json.JSONDecodeError, ValidationError) as exc:
        raise ReleaseError(f"release manifest failed validation: {_validation_summary(exc) if isinstance(exc, ValidationError) else 'cannot load'}") from exc


def _expected_file_map(files: tuple[PublicationFile, ...]) -> dict[str, str]:
    return {item.path: item.sha256 for item in files}


def _policy_file_map(policy: ReleasePolicy) -> dict[str, str]:
    return {item.path: item.sha256 for item in policy.expected_files}


def _check_policy_anchor(
    repo_root: Path,
    policy: ReleasePolicy,
    publication: PublicationManifest,
) -> Claim:
    if publication.publication_id != policy.publication_id:
        raise ReleaseError("publication ID does not match the release policy")
    if publication.plan_id != policy.expected_plan_id:
        raise ReleaseError("publication plan ID does not match the release policy")
    if publication.plan_content_hash != policy.expected_plan_content_hash:
        raise ReleaseError("publication plan content hash does not match the release policy")
    if publication.manifest_id != policy.expected_publication_manifest_id:
        raise ReleaseError("publication manifest ID does not match the release policy")
    if publication.source.p3_index_id != policy.expected_p3_index_id:
        raise ReleaseError("publication P3 index ID does not match the release policy")
    if publication.source.p4_index_id != policy.expected_p4_index_id:
        raise ReleaseError("publication P4 index ID does not match the release policy")
    if publication.source.projection_id != policy.expected_projection_id:
        raise ReleaseError("publication projection ID does not match the release policy")
    if _expected_file_map(publication.files) != _policy_file_map(policy):
        raise ReleaseError("publication file hashes do not match the release policy")

    accepted_path = _repo_file(
        repo_root, policy.accepted_claim_artifact_path, "accepted claim artifact"
    )
    if sha256_file(accepted_path) != policy.accepted_claim_artifact_sha256:
        raise ReleaseError("accepted claim artifact hash does not match the release policy")
    try:
        accepted = Claim.model_validate_json(accepted_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ReleaseError("accepted claim artifact is invalid") from exc
    if accepted.key != f"{publication.source.claim_id}@{publication.source.claim_version}":
        raise ReleaseError("accepted claim artifact version does not match the publication")
    if accepted.fingerprint != policy.accepted_claim_fingerprint:
        raise ReleaseError("accepted claim fingerprint does not match the release policy")
    if accepted.fingerprint != publication.source.claim_fingerprint:
        raise ReleaseError("publication claim fingerprint does not match the accepted artifact")

    deps_path = _repo_file(
        repo_root,
        policy.formal_dependencies_path,
        "accepted formal dependency inventory",
    )
    if sha256_file(deps_path) != policy.expected_formal_dependencies_sha256:
        raise ReleaseError(
            "accepted formal dependency inventory hash does not match the release policy"
        )
    return accepted


def check_release_policy_anchor(
    repo_root: Path,
    policy: ReleasePolicy,
    publication: PublicationManifest,
) -> Claim:
    """Public entry point for release-policy anchor verification."""

    return _check_policy_anchor(repo_root, policy, publication)


def _check_p3_case(
    repo_root: Path, plan_path: Path, policy: ReleasePolicy
) -> None:
    plan = load_publication_plan(plan_path if plan_path.is_absolute() else repo_root / plan_path)
    p3_root = resolve_repo_path(repo_root, plan.p3_bundle_path)
    try:
        index = DossierIndex.model_validate_json(
            (p3_root / "dossier-index.json").read_text(encoding="utf-8")
        )
    except (OSError, ValueError) as exc:
        raise ReleaseError("release policy P3 index cannot be loaded") from exc
    entry = next(
        (item for item in index.entries if item.case_id == policy.expected_p3_case_id),
        None,
    )
    if entry is None:
        raise ReleaseError("release policy P3 case is absent")
    if entry.conclusion_status.value != policy.expected_p3_conclusion_status:
        raise ReleaseError("release policy P3 conclusion status changed")


def _ensure_release_output(repo_root: Path, package_dir: Path) -> Path:
    root = repo_root.resolve()
    path = package_dir if package_dir.is_absolute() else root / package_dir
    path = path.resolve()
    if path == root or root not in path.parents:
        raise ReleaseError("release package must be a repository subdirectory")
    for protected in _FORBIDDEN_RELEASE_DIRS:
        protected_path = (root / protected).resolve()
        if path == protected_path or protected_path in path.parents:
            raise ReleaseError(f"release package may not be written under {protected}")
    if path.exists() and not path.is_dir():
        raise ReleaseError("release package path exists and is not a directory")
    if path.exists() and any(path.iterdir()):
        raise ReleaseError("release package output is not empty; remove it before rebuilding")
    return path


def _check_package_inventory(
    package_dir: Path, files: tuple[ReleaseFile, ...]
) -> None:
    if package_dir.is_symlink():
        raise ReleaseError("release package may not be a symbolic link")
    expected = {item.path: item.sha256 for item in files}
    actual: dict[str, str] = {}
    for path in package_dir.rglob("*"):
        if path.is_symlink():
            raise ReleaseError("release package contains a symbolic link")
        if path.is_dir():
            if path.relative_to(package_dir).as_posix() != "assets":
                raise ReleaseError("release package contains an unexpected directory")
            continue
        if not path.is_file():
            raise ReleaseError("release package contains a non-regular file")
        relative = path.relative_to(package_dir).as_posix()
        actual[relative] = sha256_bytes(path.read_bytes())
    if actual != expected:
        raise ReleaseError("release package inventory or hashes are not exact")


def _copy_package(
    publication_dir: Path,
    package_dir: Path,
    files: tuple[ReleaseFile, ...],
) -> None:
    if package_dir.exists():
        shutil.rmtree(package_dir)
    package_dir.mkdir(parents=True, exist_ok=True)
    for item in files:
        source = publication_dir / item.path
        if source.is_symlink() or not source.is_file():
            raise ReleaseError(f"publication file is not regular: {item.path}")
        destination = package_dir / item.path
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(source.read_bytes())
        if sha256_bytes(destination.read_bytes()) != item.sha256:
            raise ReleaseError(f"release copy hash mismatch: {item.path}")


def _release_manifest_path(
    repo_root: Path, package_dir: Path, release_manifest_path: Path
) -> Path:
    path = (
        release_manifest_path
        if release_manifest_path.is_absolute()
        else repo_root / release_manifest_path
    )
    path = path.resolve()
    root = repo_root.resolve()
    if root not in path.parents:
        raise ReleaseError("release manifest must be inside the repository")
    if path == package_dir or package_dir in path.parents:
        raise ReleaseError("release manifest may not be inside the release package")
    if path.suffix != ".json":
        raise ReleaseError("release manifest must be a JSON file")
    return path


def build_release_candidate(
    repo_root: Path,
    plan_path: Path,
    publication_dir: Path,
    package_dir: Path,
    release_manifest_path: Path,
    *,
    source_commit: str,
    reproduction_method: Literal[
        "fresh_source_reproduction", "accepted_evidence_bundle"
    ],
    fresh_mathematical_execution: bool,
    policy_path: Path = Path(RELEASE_POLICY_PATH),
    ci_run_id: str | None = None,
    engineering_qualification: str = "locally_verified",
    mathematical_approval: Literal["pending", "approved", "rejected"] = "pending",
    publication_authorization: Literal["not_authorized", "authorized"] = (
        "not_authorized"
    ),
    toolchains: tuple[str, ...] = (),
    notes: tuple[str, ...] = (),
) -> ReleaseCandidateManifest:
    root = repo_root.resolve()
    policy_file = policy_path if policy_path.is_absolute() else root / policy_path
    policy = load_release_policy(policy_file)
    try:
        publication = verify_publication(root, publication_dir, plan_path)
    except PublicationError as exc:
        raise ReleaseError(str(exc)) from exc
    accepted = _check_policy_anchor(root, policy, publication)
    _check_p3_case(root, plan_path, policy)
    package = _ensure_release_output(root, package_dir)
    manifest_file = _release_manifest_path(root, package, release_manifest_path)

    publication_root = (
        publication_dir if publication_dir.is_absolute() else root / publication_dir
    )
    publication_manifest_file = publication_root / "publication-manifest.json"
    if publication_manifest_file.is_symlink() or not publication_manifest_file.is_file():
        raise ReleaseError("publication manifest is missing or not regular")
    if (
        sha256_file(publication_manifest_file)
        != policy.expected_publication_manifest_sha256
    ):
        raise ReleaseError("publication manifest hash does not match the release policy")
    release_files = tuple(
        ReleaseFile(
            path=item.path,
            sha256=item.sha256,
            media_type=item.media_type,
            role=item.role,
        )
        for item in publication.files
    )
    release_files = (
        *release_files,
        ReleaseFile(
            path="publication-manifest.json",
            sha256=sha256_file(publication_manifest_file),
            media_type="application/json",
            role="manifest",
        ),
    )
    _copy_package(publication_root, package, release_files)
    file_models = release_files
    _check_package_inventory(package, file_models)

    manifest = ReleaseCandidateManifest(
        source_commit=source_commit,
        reproduction_method=reproduction_method,
        fresh_mathematical_execution=fresh_mathematical_execution,
        ci_run_id=ci_run_id,
        publication_id=publication.publication_id,
        publication_plan_id=publication.plan_id,
        publication_plan_content_hash=publication.plan_content_hash,
        publication_manifest_id=publication.manifest_id,
        publication_model_id=publication.model_id,
        claim_id=accepted.claim_id,
        claim_version=accepted.version,
        claim_fingerprint=accepted.fingerprint,
        manuscript_reference_id=publication.source.manuscript_reference_id,
        p3_index_id=publication.source.p3_index_id,
        p4_index_id=publication.source.p4_index_id,
        projection_id=publication.source.projection_id,
        release_policy_id=policy.policy_id,
        release_policy_content_hash=policy.content_hash,
        accepted_claim_artifact_sha256=policy.accepted_claim_artifact_sha256,
        files=file_models,
        toolchains=toolchains,
        engineering_qualification=engineering_qualification,
        mathematical_approval=mathematical_approval,
        publication_authorization=publication_authorization,
        notes=notes,
    )
    assert_public_safe(manifest.model_dump(mode="json"), "release-candidate")
    manifest_file.parent.mkdir(parents=True, exist_ok=True)
    manifest_file.write_bytes(_json_bytes(manifest))
    verify_release_candidate(
        root,
        package,
        manifest_file,
        plan_path,
        policy_path=policy_file,
    )
    return manifest


def verify_release_candidate(
    repo_root: Path,
    package_dir: Path,
    release_manifest_path: Path,
    plan_path: Path,
    *,
    policy_path: Path = Path(RELEASE_POLICY_PATH),
) -> ReleaseCandidateManifest:
    root = repo_root.resolve()
    package = package_dir if package_dir.is_absolute() else root / package_dir
    if package.is_symlink():
        raise ReleaseError("release package may not be a symbolic link")
    package = package.resolve()
    manifest_file = (
        release_manifest_path
        if release_manifest_path.is_absolute()
        else root / release_manifest_path
    )
    manifest = load_release_manifest(manifest_file)
    policy_file = policy_path if policy_path.is_absolute() else root / policy_path
    policy = load_release_policy(policy_file)
    if manifest.release_policy_id != policy.policy_id:
        raise ReleaseError("release manifest policy ID does not match the policy")
    if manifest.release_policy_content_hash != policy.content_hash:
        raise ReleaseError("release manifest policy hash does not match the policy")
    try:
        publication = verify_publication(root, package, plan_path)
    except PublicationError as exc:
        raise ReleaseError(str(exc)) from exc
    _check_policy_anchor(root, policy, publication)
    _check_p3_case(root, plan_path, policy)
    package_manifest = package / "publication-manifest.json"
    if not package_manifest.is_file() or package_manifest.is_symlink():
        raise ReleaseError("release package publication manifest is missing")
    if sha256_file(package_manifest) != policy.expected_publication_manifest_sha256:
        raise ReleaseError("release package publication manifest hash is not pinned")
    if manifest.publication_manifest_id != publication.manifest_id:
        raise ReleaseError("release manifest publication ID does not match the package")
    if manifest.publication_plan_id != publication.plan_id:
        raise ReleaseError("release manifest plan ID does not match the package")
    if manifest.publication_plan_content_hash != publication.plan_content_hash:
        raise ReleaseError("release manifest plan hash does not match the package")
    if manifest.publication_model_id != publication.model_id:
        raise ReleaseError("release manifest model ID does not match the package")
    if manifest.claim_fingerprint != publication.source.claim_fingerprint:
        raise ReleaseError("release manifest claim fingerprint does not match the package")
    if manifest.accepted_claim_artifact_sha256 != policy.accepted_claim_artifact_sha256:
        raise ReleaseError("release manifest accepted claim pin does not match the policy")
    _check_package_inventory(package, manifest.files)
    if _policy_file_map(policy) != {
        item.path: item.sha256
        for item in manifest.files
        if item.path != "publication-manifest.json"
    }:
        raise ReleaseError("release manifest files do not match the release policy")
    return manifest
