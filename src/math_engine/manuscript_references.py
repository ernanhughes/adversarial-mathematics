"""Stage 02 manuscript-to-evidence reference contracts.

The reference is editorial metadata. It binds a chapter and its canonical
derivation to an exact claim, formal declarations, source fingerprints and the
P3 plan that owns the notebook evidence. It is not a new evidence record and it
does not establish semantic equivalence.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Literal

from pydantic import Field, field_validator, model_validator

from math_engine.canonical import (
    content_hash,
    derived_id,
    is_sha256,
    resolve_repo_path,
    safe_relative_path,
    sha256_file,
)
from math_engine.models import Claim, FrozenModel


class ManuscriptReferenceError(ValueError):
    """Raised when a manuscript reference cannot be loaded or validated."""


def archived_source(
    root: Path, relative_path: str, expected_sha256: str
) -> Path | None:
    """Resolve a historical path through an explicit legacy archive manifest.

    A reader-tree path can legitimately stop naming the bytes a historical
    record pins after a new edition replaces it.  The archive is the only
    fallback: the active path is preferred whenever it still matches, and an
    archive entry is accepted only when its bytes match the pinned hash.
    """
    if not relative_path or ".." in Path(relative_path).parts:
        return None
    for manifest_path in sorted(root.glob("editorial/*/archive/*/manifest.json")):
        try:
            payload = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        for entry in payload.get("files", []):
            if entry.get("original_path") != relative_path:
                continue
            archived = root / entry.get("archive_path", "")
            if not archived.is_file():
                continue
            if sha256_file(archived, normalize_lf=True) == expected_sha256:
                return archived
    return None


class FormalDeclarationReference(FrozenModel):
    system: Literal["lean4", "rocq"]
    declaration: str
    source_path: str
    source_sha256: str
    statement: str
    toolchain: str

    @field_validator("declaration", "statement", "toolchain")
    @classmethod
    def _non_empty(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("formal declaration reference fields must be non-empty")
        return value

    @field_validator("source_path")
    @classmethod
    def _safe_path(cls, value: str) -> str:
        return safe_relative_path(value)

    @field_validator("source_sha256")
    @classmethod
    def _hash(cls, value: str) -> str:
        if not is_sha256(value):
            raise ValueError("formal source hash must be lowercase SHA-256")
        return value

    @model_validator(mode="after")
    def _declaration_in_statement(self) -> FormalDeclarationReference:
        short = self.declaration.rsplit(".", 1)[-1]
        if short not in self.statement:
            raise ValueError("declaration name is absent from the statement excerpt")
        return self


class ManuscriptPublicationPolicy(FrozenModel):
    display: Literal["worked_proof"] = "worked_proof"
    expose_assumptions: Literal[True] = True
    expose_dependencies: Literal[True] = True


class ManuscriptReference(FrozenModel):
    schema_version: Literal["math-manuscript-evidence-reference-v1"] = (
        "math-manuscript-evidence-reference-v1"
    )
    reference_id: str = ""
    chapter: int = Field(ge=1)
    chapter_path: str
    chapter_sha256: str
    derivation_id: str
    derivation_sha256: str
    derivation_text: str
    derivation_source_path: str
    derivation_source_sha256: str
    claim_id: str
    claim_version: str
    claim_fingerprint: str
    claim_path: str
    p3_case_id: str
    p3_plan_id: str
    p3_plan_content_hash: str
    assumption_ids: tuple[str, ...]
    formal: tuple[FormalDeclarationReference, ...]
    publication: ManuscriptPublicationPolicy = Field(
        default_factory=ManuscriptPublicationPolicy
    )
    limitations: tuple[str, ...] = ()
    provenance: tuple[str, ...] = ()

    @field_validator(
        "chapter_path",
        "derivation_id",
        "derivation_text",
        "derivation_source_path",
        "claim_id",
        "claim_version",
        "p3_case_id",
        "p3_plan_id",
    )
    @classmethod
    def _non_empty(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("manuscript reference fields must be non-empty")
        return value

    @field_validator("chapter_path", "derivation_source_path", "claim_path")
    @classmethod
    def _safe_path(cls, value: str) -> str:
        return safe_relative_path(value)

    @field_validator(
        "chapter_sha256",
        "derivation_sha256",
        "derivation_source_sha256",
        "claim_fingerprint",
        "p3_plan_content_hash",
    )
    @classmethod
    def _hash(cls, value: str) -> str:
        if not is_sha256(value):
            raise ValueError("manuscript reference hashes must be lowercase SHA-256")
        return value

    @field_validator("assumption_ids")
    @classmethod
    def _assumptions(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if not value or len(value) != len(set(value)):
            raise ValueError("assumption_ids must be non-empty and unique")
        return value

    @field_validator("limitations", "provenance")
    @classmethod
    def _texts(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if any(not item.strip() for item in value):
            raise ValueError("manuscript reference text lists must be non-empty")
        if len(value) != len(set(value)):
            raise ValueError("manuscript reference text lists must be unique")
        return value

    @model_validator(mode="after")
    def _derived_identity(self) -> ManuscriptReference:
        systems = [item.system for item in self.formal]
        if len(systems) != len(set(systems)):
            raise ValueError("formal declaration systems must be unique")
        if set(systems) != {"lean4", "rocq"}:
            raise ValueError("manuscript reference needs lean4 and rocq declarations")
        expected = self.semantic_id
        if self.reference_id and self.reference_id != expected:
            raise ValueError("reference_id does not match semantic identity")
        object.__setattr__(self, "reference_id", expected)
        return self

    def semantic_payload(self) -> dict[str, object]:
        return self.model_dump(mode="json", exclude={"reference_id"})

    @property
    def semantic_id(self) -> str:
        return derived_id("manuscript-reference", self.semantic_payload())

    @property
    def content_hash(self) -> str:
        return content_hash(self)


def _normalize_text(value: str) -> str:
    return value.replace("\r\n", "\n").replace("\r", "\n")


def _normalized_text_hash(value: str) -> str:
    import hashlib

    text = "\n".join(line.rstrip() for line in _normalize_text(value).splitlines())
    return hashlib.sha256((text + "\n").encode("utf-8")).hexdigest()


def load_manuscript_reference(path: Path) -> ManuscriptReference:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ManuscriptReferenceError(
            f"cannot load manuscript reference {path}: {exc}"
        ) from exc
    try:
        return ManuscriptReference.model_validate(payload)
    except ValueError as exc:
        raise ManuscriptReferenceError(
            f"manuscript reference failed validation: {exc}"
        ) from exc


def manuscript_reference_bytes(reference: ManuscriptReference) -> bytes:
    return (
        json.dumps(
            reference.model_dump(mode="json"),
            indent=2,
            sort_keys=True,
            ensure_ascii=False,
        )
        + "\n"
    ).encode("utf-8")


def validate_manuscript_reference(
    repo_root: Path,
    reference: ManuscriptReference,
) -> None:
    """Validate internal paths, source hashes, claim identity and declarations."""

    root = repo_root.resolve()
    chapter_path = resolve_repo_path(root, reference.chapter_path)
    if sha256_file(chapter_path, normalize_lf=True) != reference.chapter_sha256:
        chapter_path = archived_source(
            root, reference.chapter_path, reference.chapter_sha256
        )
        if chapter_path is None:
            raise ManuscriptReferenceError("chapter source hash does not match")

    derivation_source = resolve_repo_path(root, reference.derivation_source_path)
    if (
        sha256_file(derivation_source, normalize_lf=True)
        != reference.derivation_source_sha256
    ):
        raise ManuscriptReferenceError("derivation source hash does not match")
    if _normalized_text_hash(reference.derivation_text) != reference.derivation_sha256:
        raise ManuscriptReferenceError("canonical derivation hash does not match")

    claim_path = resolve_repo_path(root, reference.claim_path)
    try:
        claim = Claim.model_validate_json(claim_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ManuscriptReferenceError(f"cannot load referenced claim: {exc}") from exc
    if claim.key != f"{reference.claim_id}@{reference.claim_version}":
        raise ManuscriptReferenceError("referenced claim version does not match")
    if claim.fingerprint != reference.claim_fingerprint:
        raise ManuscriptReferenceError("referenced claim fingerprint does not match")
    if tuple(item.assumption_id for item in claim.assumptions) != (
        reference.assumption_ids
    ):
        raise ManuscriptReferenceError("referenced assumption IDs do not match")

    bindings = {
        (binding.system, binding.artifact_path, binding.proposition)
        for binding in claim.formalizations
    }
    for formal in reference.formal:
        source = resolve_repo_path(root, formal.source_path)
        normalized = _normalize_text(source.read_text(encoding="utf-8"))
        if sha256_file(source, normalize_lf=True) != formal.source_sha256:
            raise ManuscriptReferenceError(
                f"{formal.source_path}: formal source hash does not match"
            )
        short = formal.declaration.rsplit(".", 1)[-1]
        if formal.statement not in normalized:
            raise ManuscriptReferenceError(
                f"{formal.source_path}: statement excerpt is not present verbatim"
            )
        if short not in normalized:
            raise ManuscriptReferenceError(
                f"{formal.source_path}: declaration is not present"
            )
        if (
            formal.system,
            formal.source_path,
            short,
        ) not in bindings:
            raise ManuscriptReferenceError(
                f"{formal.declaration}: declaration is not bound by the claim"
            )


def validate_manuscript_reference_against_projection(
    reference: ManuscriptReference,
    *,
    p3_plan_id: str,
    p3_plan_content_hash: str,
    cases,
) -> None:
    """Check that the reference selects the exact P3 case and claim."""

    if reference.p3_plan_id != p3_plan_id:
        raise ManuscriptReferenceError("reference P3 plan ID does not match")
    if reference.p3_plan_content_hash != p3_plan_content_hash:
        raise ManuscriptReferenceError("reference P3 plan content hash does not match")
    case = next(
        (item for item in cases if item.case_id == reference.p3_case_id),
        None,
    )
    if case is None:
        raise ManuscriptReferenceError("reference P3 case is absent from the projection")
    expected = f"{reference.claim_id}@{reference.claim_version}"
    if case.claim.key != expected:
        raise ManuscriptReferenceError("reference claim is not the projected P3 claim")
    if case.claim.fingerprint != reference.claim_fingerprint:
        raise ManuscriptReferenceError("reference claim fingerprint is not projected")
