"""Strict contracts for P8 external formalization qualification.

P8 qualifies a pinned external Lean formalization without editing it.  The
records keep artifact integrity, wrapper placeholders, kernel acceptance,
dependency scope, comparator behaviour, catalogue metadata, and human review
as separate evidence layers.
"""

from __future__ import annotations

import re
from datetime import datetime
from enum import StrEnum
from pathlib import Path
from typing import Literal

from pydantic import Field, field_validator, model_validator

from math_engine.canonical import (
    content_hash,
    derived_id,
    is_sha256,
    safe_relative_path,
)
from math_engine.models import FrozenModel
from math_engine.notebook_plans import NotebookExecutionPolicy


class P8ContractError(ValueError):
    """Raised when a P8 record cannot be qualified safely."""


class ArtifactIntegrity(StrEnum):
    VERIFIED = "verified"
    FAILED = "failed"
    NOT_EVALUATED = "not_evaluated"


class ChallengePlaceholderState(StrEnum):
    PRESENT = "present"
    ABSENT = "absent"
    NOT_EVALUATED = "not_evaluated"


class PlaceholderInterpretation(StrEnum):
    WRAPPER_ONLY = "wrapper_only"
    PROOF_BEARING = "proof_bearing"
    UNRESOLVED = "unresolved"


class KernelStanding(StrEnum):
    ACCEPTED = "accepted"
    REJECTED = "rejected"
    TIMED_OUT = "timed_out"
    NOT_EXECUTED = "not_executed"


class DependencyStanding(StrEnum):
    PASSED = "passed"
    FAILED = "failed"
    INCONCLUSIVE = "inconclusive"
    NOT_RUN = "not_run"


class ComparatorStanding(StrEnum):
    ACCEPTED = "accepted"
    REJECTED = "rejected"
    INCONCLUSIVE = "inconclusive"
    NOT_RUN = "not_run"


class CatalogueStanding(StrEnum):
    CONSISTENT = "consistent"
    INCONSISTENT = "inconsistent"
    UNRESOLVED = "unresolved"


class StatementCorrespondence(StrEnum):
    ALIGNED = "aligned"
    QUALIFIED = "qualified"
    MISMATCH = "mismatch"
    NOT_ESTABLISHED = "not_established"
    NOT_EVALUATED = "not_evaluated"


class ProofDigestion(StrEnum):
    COMPLETED = "completed"
    PARTIAL = "partial"
    NOT_EVALUATED = "not_evaluated"


class HistoricalCorrespondence(StrEnum):
    ESTABLISHED = "established"
    QUALIFIED = "qualified"
    NOT_ESTABLISHED = "not_established"
    NOT_EVALUATED = "not_evaluated"


class CrossKernelEquivalence(StrEnum):
    ESTABLISHED = "established"
    NOT_ESTABLISHED = "not_established"
    NOT_EVALUATED = "not_evaluated"


class AuthorshipDisclosure(StrEnum):
    HUMAN = "human"
    AI = "ai"
    MIXED = "mixed"
    UNKNOWN = "unknown"


class AssessmentOutcome(StrEnum):
    PASSED = "passed"
    QUALIFIED = "qualified"
    PLAUSIBLE_NOT_CHECKED = "plausible_not_checked"
    REPORTED = "reported"
    PENDING = "pending"
    FAILED = "failed"
    NOT_EVALUATED = "not_evaluated"


class ApprovalState(StrEnum):
    NOT_APPROVED = "not_approved"
    PENDING = "pending"
    APPROVED = "approved"
    NOT_APPLICABLE = "not_applicable"


class ReviewDimension(StrEnum):
    STATEMENT_CORRESPONDENCE = "statement_correspondence"
    COMPARATOR = "comparator"
    CATALOGUE = "catalogue"
    PROOF_DIGESTION = "proof_digestion"
    GOVERNANCE = "governance"


class ReconciliationKind(StrEnum):
    GENUINELY_CONTRADICTORY = "genuinely_contradictory"
    DIFFERENTLY_SCOPED = "differently_scoped"
    STALE = "stale"
    UNRESOLVED = "unresolved"


class SourceRole(StrEnum):
    CHALLENGE = "challenge"
    CHALLENGE_CONFIG = "challenge_config"
    SOLUTION = "solution"
    MODEL = "model"
    DOCUMENTATION = "documentation"
    CATALOGUE = "catalogue"
    TOOLCHAIN = "toolchain"
    LAKE_MANIFEST = "lake_manifest"
    LICENSE = "license"
    README = "readme"
    COMPARATOR_README = "comparator_readme"
    COMPARATOR_STATUS = "comparator_status"
    COMPARATOR_PROTOCOL = "comparator_protocol"
    COMPARATOR_EVIDENCE = "comparator_evidence"


class P8SourceFilePin(FrozenModel):
    path: str
    git_blob: str
    sha256: str
    role: SourceRole
    byte_length: int = Field(gt=0)

    @field_validator("path")
    @classmethod
    def _path(cls, value: str) -> str:
        return safe_relative_path(value)

    @field_validator("git_blob")
    @classmethod
    def _blob(cls, value: str) -> str:
        if len(value) != 40 or any(c not in "0123456789abcdef" for c in value):
            raise ValueError("git_blob must be a lowercase 40-character object ID")
        return value

    @field_validator("sha256")
    @classmethod
    def _sha(cls, value: str) -> str:
        if not is_sha256(value):
            raise ValueError("source file SHA-256 must be lowercase")
        return value


class P8RepositoryPin(FrozenModel):
    source_id: Literal["oai-math", "mathvet"]
    repository_url: str
    commit: str
    tree: str
    license: str
    license_file: str
    files: tuple[P8SourceFilePin, ...]
    sparse_paths: tuple[str, ...] = ()
    toolchain_path: str | None = None
    manifest_path: str | None = None
    acquisition_method: Literal["git_clone_sparse", "git_clone_full", "local_cache"]
    network_required: bool
    limitations: tuple[str, ...] = ()

    @field_validator("repository_url")
    @classmethod
    def _url(cls, value: str) -> str:
        if not value.startswith("https://github.com/"):
            raise ValueError("P8 only accepts pinned GitHub HTTPS repositories")
        return value

    @field_validator("commit", "tree")
    @classmethod
    def _git_id(cls, value: str) -> str:
        if len(value) != 40 or any(c not in "0123456789abcdef" for c in value):
            raise ValueError("repository pins must be lowercase 40-character IDs")
        return value

    @field_validator("license_file")
    @classmethod
    def _license_path(cls, value: str) -> str:
        return safe_relative_path(value)

    @field_validator("sparse_paths")
    @classmethod
    def _sparse(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if len(value) != len(set(value)):
            raise ValueError("sparse paths must be unique")
        return tuple(safe_relative_path(item) for item in value)

    @field_validator("files")
    @classmethod
    def _files(cls, value: tuple[P8SourceFilePin, ...]) -> tuple[P8SourceFilePin, ...]:
        paths = [item.path for item in value]
        if not value or len(paths) != len(set(paths)):
            raise ValueError("repository files must be unique and non-empty")
        return value

    @model_validator(mode="after")
    def _roles(self) -> P8RepositoryPin:
        roles = {item.role for item in self.files}
        if self.source_id == "oai-math":
            required = {
                SourceRole.CHALLENGE,
                SourceRole.CHALLENGE_CONFIG,
                SourceRole.SOLUTION,
                SourceRole.MODEL,
                SourceRole.DOCUMENTATION,
                SourceRole.CATALOGUE,
                SourceRole.TOOLCHAIN,
                SourceRole.LAKE_MANIFEST,
                SourceRole.LICENSE,
            }
        else:
            required = {
                SourceRole.COMPARATOR_STATUS,
                SourceRole.COMPARATOR_PROTOCOL,
                SourceRole.LICENSE,
            }
        missing = required - roles
        if missing:
            raise ValueError(f"{self.source_id} pin is missing roles: {sorted(missing)}")
        return self


class P8ChallengePin(FrozenModel):
    challenge_module: str
    challenge_theorem: str
    solution_module: str
    solution_theorem: str
    expected_placeholder_count: Literal[1] = 1
    permitted_axioms: tuple[str, ...]
    disallowed_axioms: tuple[str, ...]
    expected_challenge_sha256: str
    expected_solution_sha256: str

    @field_validator(
        "challenge_module",
        "challenge_theorem",
        "solution_module",
        "solution_theorem",
    )
    @classmethod
    def _text(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("challenge pin fields must be non-empty")
        return value

    @field_validator("expected_challenge_sha256", "expected_solution_sha256", mode="before")
    @classmethod
    def _sha(cls, value: str) -> str:
        if not is_sha256(value):
            raise ValueError("challenge pin SHA-256 must be lowercase")
        return value

    @field_validator("permitted_axioms", "disallowed_axioms")
    @classmethod
    def _axioms(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if not value or len(value) != len(set(value)):
            raise ValueError("axiom sets must be non-empty and unique")
        if tuple(sorted(value)) != value:
            raise ValueError("axiom sets must be sorted")
        return value

    @model_validator(mode="after")
    def _axioms_disjoint(self) -> P8ChallengePin:
        if set(self.permitted_axioms) & set(self.disallowed_axioms):
            raise ValueError("permitted and disallowed axiom sets overlap")
        return self


class P8ToolPins(FrozenModel):
    lean_version: str
    lean_commit: str
    comparator_repository: str
    comparator_commit: str
    comparator_tree: str
    lean4export_repository: str
    lean4export_commit: str
    lean4export_tag: str
    landrun_version: str
    build_timeout_seconds: int = Field(gt=0, le=3600)
    comparator_timeout_seconds: int = Field(gt=0, le=3600)
    audit_timeout_seconds: int = Field(gt=0, le=600)

    @field_validator("lean_commit", "comparator_commit", "comparator_tree", "lean4export_commit")
    @classmethod
    def _git_id(cls, value: str) -> str:
        if len(value) != 40 or any(c not in "0123456789abcdef" for c in value):
            raise ValueError("tool pins must be lowercase 40-character IDs")
        return value

    @field_validator("comparator_repository", "lean4export_repository", "lean_version")
    @classmethod
    def _text(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("tool pin fields must be non-empty")
        return value


class P8CommandSpec(FrozenModel):
    executable_role: Literal["lake", "comparator"]
    args: tuple[str, ...]
    cwd: str
    timeout_seconds: int = Field(gt=0, le=3600)

    @field_validator("cwd")
    @classmethod
    def _cwd(cls, value: str) -> str:
        return safe_relative_path(value)

    @field_validator("args")
    @classmethod
    def _args(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if any(not item for item in value):
            raise ValueError("command arguments must be non-empty")
        return value


class P8SnapshotPin(FrozenModel):
    snapshot_id: str
    path: str
    sha256: str

    @field_validator("snapshot_id")
    @classmethod
    def _id(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("snapshot_id must be non-empty")
        return value

    @field_validator("path")
    @classmethod
    def _path(cls, value: str) -> str:
        return safe_relative_path(value)

    @field_validator("sha256")
    @classmethod
    def _sha(cls, value: str) -> str:
        if not is_sha256(value):
            raise ValueError("snapshot SHA-256 must be lowercase")
        return value


class P8ProtectedPath(FrozenModel):
    path: str
    sha256: str

    @field_validator("path")
    @classmethod
    def _path(cls, value: str) -> str:
        return safe_relative_path(value)

    @field_validator("sha256")
    @classmethod
    def _sha(cls, value: str) -> str:
        if not is_sha256(value):
            raise ValueError("protected path SHA-256 must be lowercase")
        return value


class P8NotebookPlan(FrozenModel):
    schema_version: Literal["math-p8-notebook-plan-v1"] = "math-p8-notebook-plan-v1"
    notebook_plan_id: str = ""
    investigation_id: str
    title: str
    subtitle: str
    output_filename: str = "math-val01-p8.ipynb"
    execution_policy: NotebookExecutionPolicy = Field(default_factory=NotebookExecutionPolicy)
    limitations: tuple[str, ...] = ()

    @field_validator("investigation_id", "title", "subtitle")
    @classmethod
    def _text(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("notebook plan fields must be non-empty")
        return value

    @field_validator("output_filename")
    @classmethod
    def _filename(cls, value: str) -> str:
        if (
            not value
            or "/" in value
            or "\\" in value
            or value.startswith(".")
            or not value.endswith(".ipynb")
        ):
            raise ValueError("notebook output must be a bare .ipynb filename")
        return value

    @model_validator(mode="after")
    def _id(self) -> P8NotebookPlan:
        expected = self.semantic_id
        if self.notebook_plan_id and self.notebook_plan_id != expected:
            raise ValueError("notebook_plan_id does not match semantic identity")
        object.__setattr__(self, "notebook_plan_id", expected)
        return self

    def semantic_payload(self) -> dict[str, object]:
        return self.model_dump(mode="json", exclude={"notebook_plan_id"})

    @property
    def semantic_id(self) -> str:
        return derived_id("p8-notebook-plan", self.semantic_payload())

    @property
    def content_hash(self) -> str:
        return content_hash(self)


class P8Plan(FrozenModel):
    schema_version: Literal["math-p8-external-qualification-plan-v1"] = (
        "math-p8-external-qualification-plan-v1"
    )
    plan_id: str = ""
    investigation_id: str
    case_id: str
    title: str
    repositories: tuple[P8RepositoryPin, ...]
    challenge: P8ChallengePin
    tools: P8ToolPins
    commands: dict[str, P8CommandSpec]
    snapshots: tuple[P8SnapshotPin, ...]
    protected_paths: tuple[P8ProtectedPath, ...]
    notebook_plan_path: str
    expected_notebook_plan_id: str
    limitations: tuple[str, ...] = ()
    provenance: tuple[str, ...] = ()

    @field_validator("investigation_id", "case_id", "title", "expected_notebook_plan_id")
    @classmethod
    def _text(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("plan identity fields must be non-empty")
        return value

    @field_validator("notebook_plan_path")
    @classmethod
    def _path(cls, value: str) -> str:
        return safe_relative_path(value)

    @field_validator("repositories")
    @classmethod
    def _repos(cls, value: tuple[P8RepositoryPin, ...]) -> tuple[P8RepositoryPin, ...]:
        source_ids = [item.source_id for item in value]
        if set(source_ids) != {"oai-math", "mathvet"} or len(source_ids) != 2:
            raise ValueError("P8 plan must pin exactly oai-math and mathvet")
        return value

    @model_validator(mode="after")
    def _closure(self) -> P8Plan:
        if set(self.commands) != {"solution_build", "solution_audit", "comparator"}:
            raise ValueError("P8 plan must define exactly three commands")
        if self.commands["solution_build"].executable_role != "lake":
            raise ValueError("solution build must use lake")
        if self.commands["solution_audit"].executable_role != "lake":
            raise ValueError("solution audit must use lake")
        if self.commands["comparator"].executable_role != "comparator":
            raise ValueError("comparator must use the comparator executable")
        expected = self.semantic_id
        if self.plan_id and self.plan_id != expected:
            raise ValueError("plan_id does not match semantic identity")
        object.__setattr__(self, "plan_id", expected)
        return self

    def semantic_payload(self) -> dict[str, object]:
        return self.model_dump(mode="json", exclude={"plan_id"})

    @property
    def semantic_id(self) -> str:
        return derived_id("p8-external-plan", self.semantic_payload())

    @property
    def content_hash(self) -> str:
        return content_hash(self)


class P8SourceFileRecord(FrozenModel):
    source_id: Literal["oai-math", "mathvet"]
    path: str
    git_blob: str
    sha256: str
    role: SourceRole
    byte_length: int = Field(gt=0)
    local_path: str

    @field_validator("path", "local_path")
    @classmethod
    def _path(cls, value: str) -> str:
        return safe_relative_path(value)

    @field_validator("git_blob")
    @classmethod
    def _blob(cls, value: str) -> str:
        if len(value) != 40 or any(c not in "0123456789abcdef" for c in value):
            raise ValueError("source blob must be a lowercase 40-character ID")
        return value

    @field_validator("sha256")
    @classmethod
    def _sha(cls, value: str) -> str:
        if not is_sha256(value):
            raise ValueError("source SHA-256 must be lowercase")
        return value


class P8RepositoryRecord(FrozenModel):
    source_id: Literal["oai-math", "mathvet"]
    repository_url: str
    commit: str
    tree: str
    license: str
    license_file: str
    files: tuple[P8SourceFileRecord, ...]
    acquisition_method: Literal["git_clone_sparse", "git_clone_full", "local_cache"]
    network_used: bool
    captured_at: datetime
    limitations: tuple[str, ...] = ()

    @field_validator("commit", "tree")
    @classmethod
    def _git_id(cls, value: str) -> str:
        if len(value) != 40 or any(c not in "0123456789abcdef" for c in value):
            raise ValueError("repository record IDs must be lowercase 40-character")
        return value

    @field_validator("files")
    @classmethod
    def _files(cls, value: tuple[P8SourceFileRecord, ...]) -> tuple[P8SourceFileRecord, ...]:
        if not value:
            raise ValueError("repository record needs files")
        paths = [item.path for item in value]
        if len(paths) != len(set(paths)):
            raise ValueError("repository record file paths must be unique")
        return value


class P8DiscussionComment(FrozenModel):
    comment_id: str
    author: str
    author_association: str
    created_at: datetime
    updated_at: datetime
    html_url: str
    body_sha256: str
    body_excerpt: str
    authorship_disclosure: AuthorshipDisclosure
    quotes: tuple[str, ...] = ()
    limitations: tuple[str, ...] = ()

    @field_validator("comment_id", "author", "author_association", "html_url")
    @classmethod
    def _text(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("discussion comment fields must be non-empty")
        return value

    @field_validator("body_sha256")
    @classmethod
    def _sha(cls, value: str) -> str:
        if not is_sha256(value):
            raise ValueError("comment body hash must be lowercase SHA-256")
        return value


class P8DiscussionSnapshot(FrozenModel):
    schema_version: Literal["math-p8-discussion-snapshot-v1"] = "math-p8-discussion-snapshot-v1"
    snapshot_id: str = ""
    source_id: str
    kind: Literal["issue", "pull_request", "comparator_status"]
    repository: str
    number: int = Field(gt=0)
    html_url: str
    title: str
    state: Literal["open", "closed", "merged"]
    author: str
    created_at: datetime
    updated_at: datetime
    captured_at: datetime
    raw_response_sha256: str
    body_sha256: str
    body_excerpt: str
    merged_at: datetime | None = None
    head_sha: str | None = None
    comments: tuple[P8DiscussionComment, ...] = ()
    limitations: tuple[str, ...] = ()

    @field_validator("source_id", "repository", "html_url", "title", "author")
    @classmethod
    def _text(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("discussion snapshot fields must be non-empty")
        return value

    @field_validator("raw_response_sha256", "body_sha256")
    @classmethod
    def _sha(cls, value: str) -> str:
        if not is_sha256(value):
            raise ValueError("snapshot hashes must be lowercase SHA-256")
        return value

    @field_validator("head_sha")
    @classmethod
    def _head(cls, value: str | None) -> str | None:
        if value is not None and (
            len(value) != 40 or any(c not in "0123456789abcdef" for c in value)
        ):
            raise ValueError("head_sha must be a lowercase 40-character ID")
        return value

    @model_validator(mode="after")
    def _id(self) -> P8DiscussionSnapshot:
        expected = self.semantic_id
        if self.snapshot_id and self.snapshot_id != expected:
            raise ValueError("snapshot_id does not match semantic identity")
        object.__setattr__(self, "snapshot_id", expected)
        return self

    def semantic_payload(self) -> dict[str, object]:
        return self.model_dump(mode="json", exclude={"snapshot_id"})

    @property
    def semantic_id(self) -> str:
        return derived_id("p8-discussion-snapshot", self.semantic_payload())

    @property
    def content_hash(self) -> str:
        return content_hash(self)


class P8RightsRecord(FrozenModel):
    schema_version: Literal["math-p8-rights-record-v1"] = "math-p8-rights-record-v1"
    rights_id: str = ""
    sources: tuple[dict[str, str], ...]
    redistribution_scope: str
    discussion_snapshot_scope: str
    excluded_material: tuple[str, ...]
    limitations: tuple[str, ...]
    disclaimer: Literal["This is a rights assessment, not legal advice."] = (
        "This is a rights assessment, not legal advice."
    )

    @model_validator(mode="after")
    def _id(self) -> P8RightsRecord:
        expected = self.semantic_id
        if self.rights_id and self.rights_id != expected:
            raise ValueError("rights_id does not match semantic identity")
        object.__setattr__(self, "rights_id", expected)
        return self

    def semantic_payload(self) -> dict[str, object]:
        return self.model_dump(mode="json", exclude={"rights_id"})

    @property
    def semantic_id(self) -> str:
        return derived_id("p8-rights", self.semantic_payload())

    @property
    def content_hash(self) -> str:
        return content_hash(self)


class P8AcquisitionManifest(FrozenModel):
    schema_version: Literal["math-p8-acquisition-manifest-v1"] = "math-p8-acquisition-manifest-v1"
    acquisition_id: str = ""
    plan_id: str
    repositories: tuple[P8RepositoryRecord, ...]
    discussions: tuple[P8DiscussionSnapshot, ...]
    rights: P8RightsRecord
    network_used: bool
    acquisition_method: Literal["git_clone_sparse", "local_cache", "mixed"]
    captured_at: datetime
    limitations: tuple[str, ...] = ()

    @model_validator(mode="after")
    def _id(self) -> P8AcquisitionManifest:
        expected = self.semantic_id
        if self.acquisition_id and self.acquisition_id != expected:
            raise ValueError("acquisition_id does not match semantic identity")
        object.__setattr__(self, "acquisition_id", expected)
        return self

    def semantic_payload(self) -> dict[str, object]:
        payload = self.model_dump(
            mode="json", exclude={"acquisition_id", "captured_at", "repositories"}
        )
        payload["repositories"] = [
            {
                **item.model_dump(mode="json"),
                "captured_at": None,
                "network_used": False,
            }
            for item in self.repositories
        ]
        return payload

    @property
    def semantic_id(self) -> str:
        return derived_id("p8-acquisition", self.semantic_payload())

    @property
    def content_hash(self) -> str:
        return content_hash(self)


def _stable_path(value: str) -> str:
    if re.match(r"^[A-Za-z]:[\\/]", value) or value.startswith("/"):
        return Path(value.replace("\\", "/")).name
    return value


def _stable_command_payload(record: P8CommandRecord) -> dict[str, object]:
    payload = record.model_dump(mode="json")
    for key in (
        "command_id",
        "executable_path",
        "duration_seconds",
        "started_at",
        "finished_at",
        "stdout_sha256",
        "stderr_sha256",
        "stdout_excerpt",
        "stderr_excerpt",
    ):
        payload.pop(key, None)
    payload["argv"] = [_stable_path(item) for item in record.argv]
    payload["cwd"] = _stable_path(record.cwd)
    return payload


class P8CommandRecord(FrozenModel):
    command_id: str = ""
    argv: tuple[str, ...]
    cwd: str
    executable_role: Literal["lake", "comparator", "lean4export", "landrun"]
    executable_path: str
    tool_version: str
    returncode: int
    duration_seconds: float = Field(ge=0)
    timed_out: bool
    started_at: datetime
    finished_at: datetime
    stdout_sha256: str
    stderr_sha256: str
    stdout_excerpt: str
    stderr_excerpt: str
    execution_mode: Literal["actual"] = "actual"
    limitations: tuple[str, ...] = ()

    @field_validator("argv")
    @classmethod
    def _argv(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if not value or any(not item for item in value):
            raise ValueError("command argv must be non-empty")
        return value

    @field_validator("stdout_sha256", "stderr_sha256")
    @classmethod
    def _sha(cls, value: str) -> str:
        if not is_sha256(value):
            raise ValueError("command stream hashes must be lowercase SHA-256")
        return value

    @model_validator(mode="after")
    def _id(self) -> P8CommandRecord:
        expected = self.semantic_id
        if self.command_id and self.command_id != expected:
            raise ValueError("command_id does not match semantic identity")
        object.__setattr__(self, "command_id", expected)
        return self

    def semantic_payload(self) -> dict[str, object]:
        return _stable_command_payload(self)

    @property
    def semantic_id(self) -> str:
        return derived_id("p8-command", self.semantic_payload())

    @property
    def content_hash(self) -> str:
        return content_hash(self)


class P8PlaceholderSpan(FrozenModel):
    line: int = Field(gt=0)
    column: int = Field(gt=0)
    length: int = Field(gt=0)
    kind: Literal["sorry", "admit", "other"]


class P8ChallengePlaceholderAudit(FrozenModel):
    schema_version: Literal["math-p8-challenge-placeholder-audit-v1"] = (
        "math-p8-challenge-placeholder-audit-v1"
    )
    audit_id: str = ""
    challenge_path: str
    challenge_sha256: str
    challenge_module: str
    challenge_theorem: str
    theorem_header: str
    placeholder_state: ChallengePlaceholderState
    placeholder_spans: tuple[P8PlaceholderSpan, ...]
    expected_placeholder_count: int
    additional_placeholders: tuple[P8PlaceholderSpan, ...]
    interpretation: PlaceholderInterpretation
    proof_evidence: Literal[False] = False
    compilation_warning: str | None = None
    limitations: tuple[str, ...] = ()

    @field_validator("challenge_path")
    @classmethod
    def _path(cls, value: str) -> str:
        return safe_relative_path(value)

    @field_validator("challenge_sha256")
    @classmethod
    def _sha(cls, value: str) -> str:
        if not is_sha256(value):
            raise ValueError("challenge SHA-256 must be lowercase")
        return value

    @model_validator(mode="after")
    def _closure(self) -> P8ChallengePlaceholderAudit:
        if self.placeholder_state is ChallengePlaceholderState.PRESENT:
            if not self.placeholder_spans:
                raise ValueError("present placeholder needs spans")
            if self.interpretation is PlaceholderInterpretation.PROOF_BEARING:
                raise ValueError("challenge wrapper cannot be proof-bearing")
        if self.placeholder_state is ChallengePlaceholderState.ABSENT:
            if self.placeholder_spans or self.additional_placeholders:
                raise ValueError("absent placeholder cannot carry spans")
            if self.interpretation is PlaceholderInterpretation.WRAPPER_ONLY:
                raise ValueError("absent placeholder cannot be wrapper-only")
        if self.additional_placeholders:
            raise ValueError("P8 challenge must have no unexpected placeholders")
        expected = self.semantic_id
        if self.audit_id and self.audit_id != expected:
            raise ValueError("challenge audit_id does not match semantic identity")
        object.__setattr__(self, "audit_id", expected)
        return self

    def semantic_payload(self) -> dict[str, object]:
        return self.model_dump(mode="json", exclude={"audit_id"})

    @property
    def semantic_id(self) -> str:
        return derived_id("p8-challenge-audit", self.semantic_payload())

    @property
    def content_hash(self) -> str:
        return content_hash(self)


class P8StaticDependencyScan(FrozenModel):
    schema_version: Literal["math-p8-static-dependency-scan-v1"] = (
        "math-p8-static-dependency-scan-v1"
    )
    scan_id: str = ""
    scanned_files: tuple[str, ...]
    scanned_count: int = Field(ge=0)
    sorry_hits: tuple[str, ...] = ()
    admit_hits: tuple[str, ...] = ()
    custom_axiom_hits: tuple[str, ...] = ()
    unsafe_hits: tuple[str, ...] = ()
    native_decide_hits: tuple[str, ...] = ()
    import_closure_count: int = Field(ge=0)
    limitations: tuple[str, ...] = ()

    @model_validator(mode="after")
    def _id(self) -> P8StaticDependencyScan:
        expected = self.semantic_id
        if self.scan_id and self.scan_id != expected:
            raise ValueError("scan_id does not match semantic identity")
        object.__setattr__(self, "scan_id", expected)
        return self

    def semantic_payload(self) -> dict[str, object]:
        return self.model_dump(mode="json", exclude={"scan_id"})

    @property
    def semantic_id(self) -> str:
        return derived_id("p8-static-scan", self.semantic_payload())

    @property
    def content_hash(self) -> str:
        return content_hash(self)


class P8SolutionKernelResult(FrozenModel):
    schema_version: Literal["math-p8-solution-kernel-result-v1"] = (
        "math-p8-solution-kernel-result-v1"
    )
    result_id: str = ""
    solution_path: str
    solution_sha256: str
    solution_module: str
    solution_theorem: str
    command: P8CommandRecord
    kernel_status: KernelStanding
    theorem_signature: str
    axiom_dependencies: tuple[str, ...]
    permitted_axioms: tuple[str, ...]
    dependency_status: DependencyStanding
    unexpected_axioms: tuple[str, ...]
    static_scan_id: str
    lean_binary_sha256: str
    process_isolation: Literal["landrun_best_effort", "none"] = "landrun_best_effort"
    limitations: tuple[str, ...] = ()

    @field_validator("solution_path")
    @classmethod
    def _path(cls, value: str) -> str:
        return safe_relative_path(value)

    @field_validator("solution_sha256", "lean_binary_sha256")
    @classmethod
    def _sha(cls, value: str) -> str:
        if not is_sha256(value):
            raise ValueError("solution SHA-256 must be lowercase")
        return value

    @field_validator("axiom_dependencies", "permitted_axioms", "unexpected_axioms")
    @classmethod
    def _axioms(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if len(value) != len(set(value)) or tuple(sorted(value)) != value:
            raise ValueError("axiom lists must be sorted and unique")
        return value

    @model_validator(mode="after")
    def _closure(self) -> P8SolutionKernelResult:
        if self.kernel_status is KernelStanding.ACCEPTED:
            if self.command.returncode != 0 or self.command.timed_out:
                raise ValueError("accepted kernel result needs a successful non-timeout command")
            if not self.theorem_signature.strip():
                raise ValueError("accepted kernel result needs a theorem signature")
        if self.dependency_status is DependencyStanding.PASSED:
            if self.kernel_status is not KernelStanding.ACCEPTED:
                raise ValueError("dependency pass requires kernel acceptance")
            if self.unexpected_axioms:
                raise ValueError("dependency pass cannot have unexpected axioms")
        expected = self.semantic_id
        if self.result_id and self.result_id != expected:
            raise ValueError("solution result_id does not match semantic identity")
        object.__setattr__(self, "result_id", expected)
        return self

    def semantic_payload(self) -> dict[str, object]:
        payload = self.model_dump(mode="json", exclude={"result_id", "command"})
        payload["command"] = _stable_command_payload(self.command)
        return payload

    @property
    def semantic_id(self) -> str:
        return derived_id("p8-solution-kernel", self.semantic_payload())

    @property
    def content_hash(self) -> str:
        return content_hash(self)


class P8ComparatorStatusRecord(FrozenModel):
    schema_version: Literal["math-p8-comparator-status-record-v1"] = (
        "math-p8-comparator-status-record-v1"
    )
    status_record_id: str = ""
    source_id: Literal["mathvet"] = "mathvet"
    repository_url: str
    commit: str
    path: str
    git_blob: str
    file_sha256: str
    row_sha256: str
    row_fields: dict[str, str]
    used_as_substitute: Literal[False] = False
    pre_referee: bool = True
    limitations: tuple[str, ...] = ()

    @field_validator("commit")
    @classmethod
    def _commit(cls, value: str) -> str:
        if len(value) != 40 or any(c not in "0123456789abcdef" for c in value):
            raise ValueError("status record commit must be a lowercase 40-character ID")
        return value

    @field_validator("path")
    @classmethod
    def _path(cls, value: str) -> str:
        return safe_relative_path(value)

    @field_validator("git_blob")
    @classmethod
    def _blob(cls, value: str) -> str:
        if len(value) != 40 or any(c not in "0123456789abcdef" for c in value):
            raise ValueError("status record blob must be a lowercase 40-character ID")
        return value

    @field_validator("file_sha256", "row_sha256")
    @classmethod
    def _sha(cls, value: str) -> str:
        if not is_sha256(value):
            raise ValueError("status record hashes must be lowercase SHA-256")
        return value

    @model_validator(mode="after")
    def _id(self) -> P8ComparatorStatusRecord:
        expected = self.semantic_id
        if self.status_record_id and self.status_record_id != expected:
            raise ValueError("status_record_id does not match semantic identity")
        object.__setattr__(self, "status_record_id", expected)
        return self

    def semantic_payload(self) -> dict[str, object]:
        return self.model_dump(mode="json", exclude={"status_record_id"})

    @property
    def semantic_id(self) -> str:
        return derived_id("p8-comparator-status", self.semantic_payload())

    @property
    def content_hash(self) -> str:
        return content_hash(self)


class P8ComparatorResult(FrozenModel):
    schema_version: Literal["math-p8-comparator-result-v1"] = "math-p8-comparator-result-v1"
    comparator_id: str = ""
    command: P8CommandRecord
    comparator_commit: str
    comparator_tree: str
    lean4export_commit: str
    comparator_binary_sha256: str
    lean4export_binary_sha256: str
    landrun_binary_sha256: str
    landrun_version: str
    config_path: str
    config_sha256: str
    challenge_module: str
    solution_module: str
    theorem_names: tuple[str, ...]
    standing: ComparatorStanding
    acceptance_phrases: tuple[str, ...]
    status_record_id: str
    status_record_used_as_substitute: Literal[False] = False
    limitations: tuple[str, ...] = ()

    @field_validator("comparator_commit", "comparator_tree", "lean4export_commit")
    @classmethod
    def _git_id(cls, value: str) -> str:
        if len(value) != 40 or any(c not in "0123456789abcdef" for c in value):
            raise ValueError("comparator tool IDs must be lowercase 40-character")
        return value

    @field_validator("config_path")
    @classmethod
    def _path(cls, value: str) -> str:
        return safe_relative_path(value)

    @field_validator(
        "config_sha256",
        "comparator_binary_sha256",
        "lean4export_binary_sha256",
        "landrun_binary_sha256",
    )
    @classmethod
    def _sha(cls, value: str) -> str:
        if not is_sha256(value):
            raise ValueError("comparator config SHA-256 must be lowercase")
        return value

    @model_validator(mode="after")
    def _closure(self) -> P8ComparatorResult:
        if self.standing is ComparatorStanding.ACCEPTED:
            if self.command.returncode != 0 or self.command.timed_out:
                raise ValueError("accepted comparator needs a successful non-timeout command")
            if not self.acceptance_phrases:
                raise ValueError("accepted comparator needs acceptance phrases")
        if self.status_record_used_as_substitute:
            raise ValueError("status record cannot substitute for comparator execution")
        expected = self.semantic_id
        if self.comparator_id and self.comparator_id != expected:
            raise ValueError("comparator_id does not match semantic identity")
        object.__setattr__(self, "comparator_id", expected)
        return self

    def semantic_payload(self) -> dict[str, object]:
        payload = self.model_dump(mode="json", exclude={"comparator_id", "command"})
        payload["command"] = _stable_command_payload(self.command)
        return payload

    @property
    def semantic_id(self) -> str:
        return derived_id("p8-comparator", self.semantic_payload())

    @property
    def content_hash(self) -> str:
        return content_hash(self)


# The remaining records are defined in the same module to keep the P8 schema
# in one place.


class P8ExecutionRecord(FrozenModel):
    schema_version: Literal["math-p8-execution-record-v1"] = "math-p8-execution-record-v1"
    execution_id: str = ""
    plan_id: str
    acquisition_id: str
    challenge_audit: P8ChallengePlaceholderAudit
    solution: P8SolutionKernelResult
    static_scan: P8StaticDependencyScan
    comparator: P8ComparatorResult
    status_record: P8ComparatorStatusRecord
    commands: tuple[P8CommandRecord, ...]
    mathematical_executions: int = Field(ge=0)
    comparator_executions: int = Field(ge=0)
    notebook_executions: int = 0
    generated_at: datetime
    limitations: tuple[str, ...] = ()

    @model_validator(mode="after")
    def _closure(self) -> P8ExecutionRecord:
        if self.mathematical_executions < 1:
            raise ValueError("P8 execution must record the external mathematical execution")
        if self.comparator_executions < 1:
            raise ValueError("P8 execution must record the comparator execution")
        if self.notebook_executions != 0:
            raise ValueError("qualification execution cannot invoke the notebook")
        expected = self.semantic_id
        if self.execution_id and self.execution_id != expected:
            raise ValueError("execution_id does not match semantic identity")
        object.__setattr__(self, "execution_id", expected)
        return self

    def semantic_payload(self) -> dict[str, object]:
        payload = self.model_dump(mode="json", exclude={"execution_id", "generated_at", "commands"})
        payload["challenge_audit"] = self.challenge_audit.semantic_payload()
        payload["solution"] = self.solution.semantic_payload()
        payload["static_scan"] = self.static_scan.semantic_payload()
        payload["comparator"] = self.comparator.semantic_payload()
        payload["status_record"] = self.status_record.semantic_payload()
        payload["commands"] = [_stable_command_payload(item) for item in self.commands]
        return payload

    @property
    def semantic_id(self) -> str:
        return derived_id("p8-execution", self.semantic_payload())

    @property
    def content_hash(self) -> str:
        return content_hash(self)


class P8FormalizationScope(FrozenModel):
    schema_version: Literal["math-p8-formalization-scope-v1"] = "math-p8-formalization-scope-v1"
    scope_id: str = ""
    challenge_path: str
    challenge_sha256: str
    challenge_module: str
    challenge_theorem: str
    solution_path: str
    solution_sha256: str
    solution_module: str
    solution_theorem: str
    placeholder_state: ChallengePlaceholderState
    placeholder_interpretation: PlaceholderInterpretation
    import_closure_count: int = Field(ge=0)
    toolchain: str
    lake_manifest_sha256: str
    kernel_result_id: str
    kernel_status: KernelStanding
    axiom_dependencies: tuple[str, ...]
    comparator_result_id: str
    comparator_status: ComparatorStanding
    natural_language_target: str
    catalogue_claim: str
    documentation_claim: str
    statement_correspondence: StatementCorrespondence
    proof_digestion: ProofDigestion
    historical_correspondence: HistoricalCorrespondence
    cross_kernel_equivalence: CrossKernelEquivalence
    limitations: tuple[str, ...] = ()

    @field_validator("challenge_path", "solution_path")
    @classmethod
    def _path(cls, value: str) -> str:
        return safe_relative_path(value)

    @field_validator(
        "challenge_sha256",
        "solution_sha256",
        "lake_manifest_sha256",
    )
    @classmethod
    def _sha(cls, value: str) -> str:
        if not is_sha256(value):
            raise ValueError("scope hashes must be lowercase SHA-256")
        return value

    @field_validator("axiom_dependencies")
    @classmethod
    def _axioms(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if len(value) != len(set(value)) or tuple(sorted(value)) != value:
            raise ValueError("scope axiom list must be sorted and unique")
        return value

    @model_validator(mode="after")
    def _id(self) -> P8FormalizationScope:
        expected = self.semantic_id
        if self.scope_id and self.scope_id != expected:
            raise ValueError("scope_id does not match semantic identity")
        object.__setattr__(self, "scope_id", expected)
        return self

    def semantic_payload(self) -> dict[str, object]:
        return self.model_dump(mode="json", exclude={"scope_id"})

    @property
    def semantic_id(self) -> str:
        return derived_id("p8-scope", self.semantic_payload())

    @property
    def content_hash(self) -> str:
        return content_hash(self)


class P8StatementComparison(FrozenModel):
    schema_version: Literal["math-p8-statement-comparison-v1"] = "math-p8-statement-comparison-v1"
    comparison_id: str = ""
    challenge_signature: str
    solution_signature: str
    normalized_signature: str
    source_header_match: bool
    parser_coverage: Literal["partial"] = "partial"
    quantifiers: tuple[str, ...]
    definition_symbols: tuple[str, ...]
    correspondence_standing: StatementCorrespondence
    supporting_evidence_ids: tuple[str, ...]
    obligations: tuple[str, ...]
    limitations: tuple[str, ...] = ()

    @model_validator(mode="after")
    def _closure(self) -> P8StatementComparison:
        if not self.challenge_signature.strip() or not self.solution_signature.strip():
            raise ValueError("statement comparison needs both signatures")
        if self.correspondence_standing is StatementCorrespondence.ALIGNED:
            if not self.supporting_evidence_ids:
                raise ValueError("aligned correspondence needs supporting evidence")
            raise ValueError(
                "P8 must not claim aligned correspondence without an independent "
                "semantic proof; use qualified or a weaker standing"
            )
        expected = self.semantic_id
        if self.comparison_id and self.comparison_id != expected:
            raise ValueError("comparison_id does not match semantic identity")
        object.__setattr__(self, "comparison_id", expected)
        return self

    def semantic_payload(self) -> dict[str, object]:
        return self.model_dump(mode="json", exclude={"comparison_id"})

    @property
    def semantic_id(self) -> str:
        return derived_id("p8-statement-comparison", self.semantic_payload())

    @property
    def content_hash(self) -> str:
        return content_hash(self)


class P8CatalogueConsistency(FrozenModel):
    schema_version: Literal["math-p8-catalogue-consistency-v1"] = "math-p8-catalogue-consistency-v1"
    consistency_id: str = ""
    docs_path: str
    docs_sha256: str
    docs_claim: str
    catalogue_path: str
    catalogue_sha256: str
    catalogue_contains_cannon: bool
    comparator_config_path: str
    comparator_status_record_id: str
    issue_snapshot_id: str
    standing: CatalogueStanding
    explanation: str
    safe_statement: str
    prohibited_statements: tuple[str, ...]
    limitations: tuple[str, ...] = ()

    @field_validator("docs_path", "catalogue_path", "comparator_config_path")
    @classmethod
    def _path(cls, value: str) -> str:
        return safe_relative_path(value)

    @field_validator("docs_sha256", "catalogue_sha256")
    @classmethod
    def _sha(cls, value: str) -> str:
        if not is_sha256(value):
            raise ValueError("catalogue hashes must be lowercase SHA-256")
        return value

    @model_validator(mode="after")
    def _closure(self) -> P8CatalogueConsistency:
        if self.catalogue_contains_cannon and self.standing is CatalogueStanding.INCONSISTENT:
            raise ValueError("catalogue containing Cannon cannot be an omission inconsistency")
        expected = self.semantic_id
        if self.consistency_id and self.consistency_id != expected:
            raise ValueError("consistency_id does not match semantic identity")
        object.__setattr__(self, "consistency_id", expected)
        return self

    def semantic_payload(self) -> dict[str, object]:
        return self.model_dump(mode="json", exclude={"consistency_id"})

    @property
    def semantic_id(self) -> str:
        return derived_id("p8-catalogue", self.semantic_payload())

    @property
    def content_hash(self) -> str:
        return content_hash(self)


class P8ExternalAssessment(FrozenModel):
    schema_version: Literal["math-p8-external-assessment-v1"] = "math-p8-external-assessment-v1"
    assessment_id: str = ""
    snapshot_id: str
    comment_id: str | None = None
    source_url: str
    author: str
    role_claimed: str
    role_inference: str
    authorship_disclosure: AuthorshipDisclosure
    review_target: str
    dimension: ReviewDimension
    outcome: AssessmentOutcome
    qualification_language: str
    approval_state: ApprovalState
    assessed_at: datetime
    revision: str
    evidence_sha256: str
    limitations: tuple[str, ...] = ()

    @field_validator(
        "snapshot_id",
        "source_url",
        "author",
        "role_claimed",
        "role_inference",
        "review_target",
        "qualification_language",
        "revision",
    )
    @classmethod
    def _text(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("assessment fields must be non-empty")
        return value

    @field_validator("evidence_sha256")
    @classmethod
    def _sha(cls, value: str) -> str:
        if not is_sha256(value):
            raise ValueError("assessment evidence hash must be lowercase SHA-256")
        return value

    @model_validator(mode="after")
    def _closure(self) -> P8ExternalAssessment:
        if (
            self.outcome is AssessmentOutcome.PLAUSIBLE_NOT_CHECKED
            and self.approval_state is ApprovalState.APPROVED
        ):
            raise ValueError("a plausible-not-checked review cannot be approved")
        if (
            self.authorship_disclosure is AuthorshipDisclosure.AI
            and self.dimension is ReviewDimension.STATEMENT_CORRESPONDENCE
            and self.outcome in {AssessmentOutcome.PASSED, AssessmentOutcome.QUALIFIED}
        ):
            raise ValueError("AI authorship cannot pass statement correspondence")
        expected = self.semantic_id
        if self.assessment_id and self.assessment_id != expected:
            raise ValueError("assessment_id does not match semantic identity")
        object.__setattr__(self, "assessment_id", expected)
        return self

    def semantic_payload(self) -> dict[str, object]:
        return self.model_dump(mode="json", exclude={"assessment_id"})

    @property
    def semantic_id(self) -> str:
        return derived_id("p8-assessment", self.semantic_payload())

    @property
    def content_hash(self) -> str:
        return content_hash(self)


class P8ReconciliationRecord(FrozenModel):
    schema_version: Literal["math-p8-reconciliation-record-v1"] = "math-p8-reconciliation-record-v1"
    reconciliation_id: str = ""
    propositions: tuple[str, ...]
    evidence_item_ids: tuple[str, ...]
    kind: ReconciliationKind
    rule: Literal[
        "wrapper_vs_solution_scope",
        "catalogue_omission_is_not_refutation",
        "comparator_is_not_semantic_equivalence",
        "qualified_review_is_not_approval",
        "ai_report_is_not_independent_review",
        "unresolved_boundary_equivalence",
    ]
    supporting_source_ids: tuple[str, ...]
    residual_uncertainty: tuple[str, ...]
    safe_statement: str
    prohibited_statements: tuple[str, ...]
    limitations: tuple[str, ...] = ()

    @model_validator(mode="after")
    def _closure(self) -> P8ReconciliationRecord:
        expected = self.semantic_id
        if self.reconciliation_id and self.reconciliation_id != expected:
            raise ValueError("reconciliation_id does not match semantic identity")
        object.__setattr__(self, "reconciliation_id", expected)
        return self

    def semantic_payload(self) -> dict[str, object]:
        return self.model_dump(mode="json", exclude={"reconciliation_id"})

    @property
    def semantic_id(self) -> str:
        return derived_id("p8-reconciliation", self.semantic_payload())

    @property
    def content_hash(self) -> str:
        return content_hash(self)


class P8InvalidationScenario(FrozenModel):
    scenario_id: str = ""
    changed_node_id: str
    affected_node_ids: tuple[str, ...]
    safe_note: str

    @model_validator(mode="after")
    def _id(self) -> P8InvalidationScenario:
        expected = self.semantic_id
        if self.scenario_id and self.scenario_id != expected:
            raise ValueError("scenario_id does not match semantic identity")
        object.__setattr__(self, "scenario_id", expected)
        return self

    def semantic_payload(self) -> dict[str, object]:
        return self.model_dump(mode="json", exclude={"scenario_id"})

    @property
    def semantic_id(self) -> str:
        return derived_id("p8-invalidation-scenario", self.semantic_payload())

    @property
    def content_hash(self) -> str:
        return content_hash(self)


class P8ValidationVector(FrozenModel):
    schema_version: Literal["math-p8-validation-vector-v1"] = "math-p8-validation-vector-v1"
    vector_id: str = ""
    artifact_integrity: ArtifactIntegrity
    challenge_placeholder: ChallengePlaceholderState
    placeholder_interpretation: PlaceholderInterpretation
    solution_kernel: KernelStanding
    dependency_audit: DependencyStanding
    comparator: ComparatorStanding
    catalogue_consistency: CatalogueStanding
    statement_correspondence: StatementCorrespondence
    proof_digestion: ProofDigestion
    proof_digestion_artifact_id: str | None = None
    historical_correspondence: HistoricalCorrespondence
    cross_kernel_equivalence: CrossKernelEquivalence
    overall_publication_standing: str
    prohibited_conclusions: tuple[str, ...]
    limitations: tuple[str, ...] = ()

    @model_validator(mode="after")
    def _closure(self) -> P8ValidationVector:
        text = self.overall_publication_standing.lower()
        prohibited = (
            "fully verified",
            "cannon's conjecture is proved",
            "cannons conjecture is proved",
            "paper is verified",
            "theorem is proved in its ordinary mathematical meaning",
            "approved the formalization",
            "challenge file is complete",
            "free of all placeholders",
            "independently verified in multiple kernels",
            "independent peer review",
        )
        for phrase in prohibited:
            if phrase in text:
                raise ValueError(f"overall standing contains prohibited claim: {phrase}")
        if (
            self.solution_kernel is not KernelStanding.ACCEPTED
            and self.dependency_audit is DependencyStanding.PASSED
        ):
            raise ValueError("dependency audit cannot pass without kernel acceptance")
        if (
            self.comparator is ComparatorStanding.ACCEPTED
            and self.solution_kernel is not KernelStanding.ACCEPTED
        ):
            raise ValueError("comparator cannot pass without kernel acceptance")
        if self.statement_correspondence is StatementCorrespondence.ALIGNED:
            raise ValueError("P8 must not upgrade statement correspondence to aligned")
        if (
            self.proof_digestion is ProofDigestion.COMPLETED
            and not self.proof_digestion_artifact_id
        ):
            raise ValueError("completed proof digestion needs an artifact ID")
        if (
            self.proof_digestion is not ProofDigestion.COMPLETED
            and self.proof_digestion_artifact_id
        ):
            raise ValueError("proof digestion artifact requires completed digestion")
        if self.cross_kernel_equivalence is CrossKernelEquivalence.ESTABLISHED:
            raise ValueError("P8 has no second-kernel representation")
        expected = self.semantic_id
        if self.vector_id and self.vector_id != expected:
            raise ValueError("vector_id does not match semantic identity")
        object.__setattr__(self, "vector_id", expected)
        return self

    def semantic_payload(self) -> dict[str, object]:
        return self.model_dump(mode="json", exclude={"vector_id"})

    @property
    def semantic_id(self) -> str:
        return derived_id("p8-validation-vector", self.semantic_payload())

    @property
    def content_hash(self) -> str:
        return content_hash(self)


class P8Dossier(FrozenModel):
    schema_version: Literal["math-p8-dossier-v1"] = "math-p8-dossier-v1"
    dossier_id: str = ""
    plan_id: str
    acquisition_id: str
    execution_id: str
    scope_id: str
    statement_comparison_id: str
    catalogue_consistency_id: str
    assessment_ids: tuple[str, ...]
    reconciliation_ids: tuple[str, ...]
    vector_id: str
    conclusion: str
    limitations: tuple[str, ...] = ()
    provenance: tuple[str, ...] = ()

    @model_validator(mode="after")
    def _closure(self) -> P8Dossier:
        if not self.assessment_ids or len(self.assessment_ids) != len(set(self.assessment_ids)):
            raise ValueError("dossier needs unique assessments")
        if not self.reconciliation_ids or len(self.reconciliation_ids) != len(
            set(self.reconciliation_ids)
        ):
            raise ValueError("dossier needs unique reconciliations")
        expected = self.semantic_id
        if self.dossier_id and self.dossier_id != expected:
            raise ValueError("dossier_id does not match semantic identity")
        object.__setattr__(self, "dossier_id", expected)
        return self

    def semantic_payload(self) -> dict[str, object]:
        return self.model_dump(mode="json", exclude={"dossier_id"})

    @property
    def semantic_id(self) -> str:
        return derived_id("p8-dossier", self.semantic_payload())

    @property
    def content_hash(self) -> str:
        return content_hash(self)


class P8ExecutionCounts(FrozenModel):
    external_solution_builds: int = Field(ge=0)
    external_axiom_audits: int = Field(ge=0)
    comparator_executions: int = Field(ge=0)
    notebook_executions: int = Field(ge=0)
    verification_external_executions: Literal[0] = 0
    dossier_external_executions: Literal[0] = 0
    reporting_external_executions: Literal[0] = 0

    @model_validator(mode="after")
    def _reconciled(self) -> P8ExecutionCounts:
        if self.external_solution_builds != 1:
            raise ValueError("P8 records exactly one external solution build")
        if self.external_axiom_audits != 1:
            raise ValueError("P8 records exactly one external axiom audit")
        if self.comparator_executions != 1:
            raise ValueError("P8 records exactly one comparator execution")
        return self


class P8QualificationIndex(FrozenModel):
    schema_version: Literal["math-p8-qualification-index-v1"] = "math-p8-qualification-index-v1"
    index_id: str = ""
    classification: Literal["external-formalization-qualification"] = (
        "external-formalization-qualification"
    )
    plan_id: str
    plan_content_hash: str
    acquisition_id: str
    acquisition_content_hash: str
    source_manifest_id: str
    rights_id: str
    execution_id: str
    execution_content_hash: str
    challenge_audit_id: str
    solution_result_id: str
    static_scan_id: str
    comparator_result_id: str
    status_record_id: str
    scope_id: str
    statement_comparison_id: str
    catalogue_consistency_id: str
    assessment_ids: tuple[str, ...]
    reconciliation_ids: tuple[str, ...]
    vector_id: str
    dossier_id: str
    dependency_graph_id: str
    invalidation_projection_id: str
    notebook_data_sha256: str
    source_notebook_sha256: str
    executed_notebook_sha256: str
    canonical_executed_sha256: str
    execution_record_id: str
    execution_record_sha256: str
    execution_counts: P8ExecutionCounts
    protected_hashes: tuple[P8ProtectedPath, ...]
    validation_summary: dict[str, str]
    limitations: tuple[str, ...] = ()
    provenance: tuple[str, ...] = ()
    generated_at: datetime

    @field_validator(
        "plan_id",
        "acquisition_id",
        "source_manifest_id",
        "rights_id",
        "execution_id",
        "challenge_audit_id",
        "solution_result_id",
        "static_scan_id",
        "comparator_result_id",
        "status_record_id",
        "scope_id",
        "statement_comparison_id",
        "catalogue_consistency_id",
        "vector_id",
        "dossier_id",
        "dependency_graph_id",
        "invalidation_projection_id",
        "execution_record_id",
    )
    @classmethod
    def _text(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("P8 index identity fields must be non-empty")
        return value

    @field_validator(
        "plan_content_hash",
        "acquisition_content_hash",
        "execution_content_hash",
        "notebook_data_sha256",
        "source_notebook_sha256",
        "executed_notebook_sha256",
        "canonical_executed_sha256",
        "execution_record_sha256",
    )
    @classmethod
    def _sha(cls, value: str) -> str:
        if not is_sha256(value):
            raise ValueError("P8 index hashes must be lowercase SHA-256")
        return value

    @model_validator(mode="after")
    def _id(self) -> P8QualificationIndex:
        expected = self.semantic_id
        if self.index_id and self.index_id != expected:
            raise ValueError("index_id does not match semantic identity")
        object.__setattr__(self, "index_id", expected)
        return self

    def semantic_payload(self) -> dict[str, object]:
        return self.model_dump(
            mode="json",
            exclude={
                "index_id",
                "generated_at",
                "acquisition_content_hash",
                "execution_content_hash",
                "notebook_data_sha256",
                "source_notebook_sha256",
                "executed_notebook_sha256",
                "canonical_executed_sha256",
                "execution_record_id",
                "execution_record_sha256",
            },
        )

    @property
    def semantic_id(self) -> str:
        return derived_id("p8-qualification-index", self.semantic_payload())

    @property
    def content_hash(self) -> str:
        return content_hash(self)


class P8StageOwner(FrozenModel):
    schema_version: Literal["math-p8-stage-owner-v1"] = "math-p8-stage-owner-v1"
    stage: Literal["acquisition", "execution"]
    owned_files: tuple[str, ...]

    @field_validator("owned_files")
    @classmethod
    def _files(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if not value or len(value) != len(set(value)):
            raise ValueError("stage owner files must be unique and non-empty")
        return tuple(safe_relative_path(item) for item in value)

    @model_validator(mode="after")
    def _sorted(self) -> P8StageOwner:
        if self.owned_files != tuple(sorted(self.owned_files)):
            raise ValueError("stage owner files must be sorted")
        return self


class P8BundleOwner(FrozenModel):
    schema_version: Literal["math-p8-bundle-owner-v1"] = "math-p8-bundle-owner-v1"
    owned_files: tuple[str, ...]
    classification: Literal["P8 external formalization qualification bundle"] = (
        "P8 external formalization qualification bundle"
    )

    @field_validator("owned_files")
    @classmethod
    def _files(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if not value or len(value) != len(set(value)):
            raise ValueError("P8 owner files must be unique and non-empty")
        return tuple(safe_relative_path(item) for item in value)

    @model_validator(mode="after")
    def _sorted(self) -> P8BundleOwner:
        if self.owned_files != tuple(sorted(self.owned_files)):
            raise ValueError("P8 owner files must be sorted")
        return self


def load_p8_plan(path: Path) -> P8Plan:
    try:
        return P8Plan.model_validate_json(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise P8ContractError(f"cannot load P8 plan {path}: {exc}") from exc


def load_p8_notebook_plan(path: Path) -> P8NotebookPlan:
    try:
        return P8NotebookPlan.model_validate_json(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise P8ContractError(f"cannot load P8 notebook plan {path}: {exc}") from exc


def load_model(path: Path, model, label: str):
    try:
        return model.model_validate_json(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise P8ContractError(f"cannot load {label} {path}: {exc}") from exc


def assert_safe_text(text: str) -> None:
    """Reject report text that overclaims the external evidence."""

    lowered = text.lower()
    prohibited = (
        "cannon's conjecture is proved",
        "cannons conjecture is proved",
        "theorem is proved in its ordinary mathematical meaning",
        "paper is verified",
        "formalization is semantically equivalent to",
        "human expert approved the formalization",
        "challenge file is complete",
        "catalogue proves there is no formalization",
        "independently verified in multiple kernels",
        "external project is free of all placeholders",
        "ai review is independent peer review",
        "fully verified",
    )
    for phrase in prohibited:
        if phrase in lowered:
            raise P8ContractError(f"prohibited overclaim appears in text: {phrase}")


__all__ = [
    "ApprovalState",
    "ArtifactIntegrity",
    "AssessmentOutcome",
    "AuthorshipDisclosure",
    "CatalogueStanding",
    "ChallengePlaceholderState",
    "ComparatorStanding",
    "CrossKernelEquivalence",
    "DependencyStanding",
    "HistoricalCorrespondence",
    "KernelStanding",
    "P8AcquisitionManifest",
    "P8BundleOwner",
    "P8CatalogueConsistency",
    "P8ChallengePin",
    "P8ChallengePlaceholderAudit",
    "P8CommandRecord",
    "P8CommandSpec",
    "P8ComparatorResult",
    "P8ComparatorStatusRecord",
    "P8ContractError",
    "P8DiscussionComment",
    "P8DiscussionSnapshot",
    "P8Dossier",
    "P8ExecutionCounts",
    "P8ExecutionRecord",
    "P8ExternalAssessment",
    "P8FormalizationScope",
    "P8InvalidationScenario",
    "P8NotebookPlan",
    "P8PlaceholderSpan",
    "P8Plan",
    "P8ProtectedPath",
    "P8QualificationIndex",
    "P8ReconciliationRecord",
    "P8RepositoryPin",
    "P8RepositoryRecord",
    "P8RightsRecord",
    "P8SnapshotPin",
    "P8SolutionKernelResult",
    "P8SourceFilePin",
    "P8SourceFileRecord",
    "P8StageOwner",
    "P8StatementComparison",
    "P8StaticDependencyScan",
    "P8ToolPins",
    "P8ValidationVector",
    "PlaceholderInterpretation",
    "ProofDigestion",
    "ReconciliationKind",
    "ReviewDimension",
    "SourceRole",
    "StatementCorrespondence",
    "assert_safe_text",
    "load_model",
    "load_p8_notebook_plan",
    "load_p8_plan",
]
