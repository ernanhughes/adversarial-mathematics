"""Source artifacts, exact spans, and Language references."""

from __future__ import annotations

import re
from datetime import datetime
from typing import Literal
from urllib.parse import urlparse

from pydantic import field_validator, model_validator

from math_engine.canonical import (
    derived_id,
    is_sha256,
    safe_relative_path,
    sha256_text,
)
from math_engine.models import FrozenModel


class SourceArtifact(FrozenModel):
    """Exact source material and its redistribution boundary."""

    schema_version: Literal["math-source-artifact-v1"] = "math-source-artifact-v1"
    artifact_id: str
    title: str
    source_type: Literal[
        "paper", "book", "web", "repository", "language_state", "other"
    ]
    version: str | None = None
    authors: tuple[str, ...] = ()
    canonical_url: str | None = None
    locator: str
    snapshot_path: str
    media_type: str
    content_sha256: str
    retrieved_at: datetime
    license: str | None = None
    redistribution: Literal["allowed", "restricted", "unknown"]
    limitations: tuple[str, ...] = ()
    provenance: tuple[str, ...] = ()

    @field_validator("title", "locator", "media_type")
    @classmethod
    def _non_empty(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("source artifact fields must be non-empty")
        return value

    @field_validator("snapshot_path")
    @classmethod
    def _safe_path(cls, value: str) -> str:
        return safe_relative_path(value)

    @field_validator("content_sha256")
    @classmethod
    def _hash(cls, value: str) -> str:
        if not is_sha256(value):
            raise ValueError("content_sha256 must be lowercase SHA-256")
        return value

    @field_validator("media_type")
    @classmethod
    def _media_type(cls, value: str) -> str:
        if not re.fullmatch(r"[a-z0-9.+-]+/[a-z0-9.+-]+", value):
            raise ValueError("media_type must be an IANA-style lowercase type")
        return value

    @field_validator("canonical_url")
    @classmethod
    def _url(cls, value: str | None) -> str | None:
        if value is None:
            return value
        parsed = urlparse(value)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            raise ValueError("canonical_url must be an http(s) URL")
        return value

    def semantic_payload(self) -> dict[str, object]:
        payload = self.model_dump(mode="json", exclude={"artifact_id", "retrieved_at"})
        return payload

    @property
    def semantic_id(self) -> str:
        return derived_id("source", self.semantic_payload())

    @model_validator(mode="after")
    def _derived_id(self) -> SourceArtifact:
        expected = self.semantic_id
        if self.artifact_id and self.artifact_id != expected:
            raise ValueError("artifact_id does not match semantic identity")
        object.__setattr__(self, "artifact_id", expected)
        return self


class SourceSpan(FrozenModel):
    """A locator-bound span inside one source artifact."""

    schema_version: Literal["math-source-span-v1"] = "math-source-span-v1"
    span_id: str
    artifact_id: str
    locator: str
    text: str = ""
    text_sha256: str
    normalization: str | None = None
    limitations: tuple[str, ...] = ()

    @field_validator("locator")
    @classmethod
    def _locator(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("span locator must be non-empty")
        return value

    @field_validator("text_sha256")
    @classmethod
    def _hash(cls, value: str) -> str:
        if not is_sha256(value):
            raise ValueError("text_sha256 must be lowercase SHA-256")
        return value

    def semantic_payload(self) -> dict[str, object]:
        return self.model_dump(mode="json", exclude={"span_id"})

    @property
    def semantic_id(self) -> str:
        return derived_id("span", self.semantic_payload())

    @model_validator(mode="after")
    def _derived_id_and_text(self) -> SourceSpan:
        expected = self.semantic_id
        if self.span_id and self.span_id != expected:
            raise ValueError("span_id does not match semantic identity")
        object.__setattr__(self, "span_id", expected)
        if self.text_sha256 != sha256_text(self.text, normalize_lf=True):
            raise ValueError("text_sha256 does not match LF-normalized span text")
        return self


class LanguageSourceRef(FrozenModel):
    """A reference to a portable ``language/0.1`` message."""

    schema_version: Literal["math-language-source-ref-v1"] = (
        "math-language-source-ref-v1"
    )
    source_schema: Literal["language/0.1"] = "language/0.1"
    message_id: str
    canonical_sha256: str
    artifact_ids: tuple[str, ...] = ()

    @field_validator("message_id")
    @classmethod
    def _message_id(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("message_id must be non-empty")
        return value

    @field_validator("artifact_ids")
    @classmethod
    def _unique_artifacts(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if len(value) != len(set(value)):
            raise ValueError("language source artifact IDs must be unique")
        return value

    @field_validator("canonical_sha256")
    @classmethod
    def _hash(cls, value: str) -> str:
        if not is_sha256(value):
            raise ValueError("canonical_sha256 must be lowercase SHA-256")
        return value


class LanguageStateRef(FrozenModel):
    """A pinned Project Language ``language.state/v1`` revision."""

    schema_version: Literal["math-language-state-ref-v1"] = (
        "math-language-state-ref-v1"
    )
    state_schema: Literal["language.state/v1"] = "language.state/v1"
    state_id: str
    repository: str
    commit: str
    path: str
    content_sha256: str

    @field_validator("path")
    @classmethod
    def _safe_path(cls, value: str) -> str:
        return safe_relative_path(value)

    @field_validator("commit")
    @classmethod
    def _commit(cls, value: str) -> str:
        if len(value) != 40 or any(char not in "0123456789abcdef" for char in value):
            raise ValueError("commit must be a full lowercase Git SHA")
        return value

    @field_validator("content_sha256")
    @classmethod
    def _hash(cls, value: str) -> str:
        if not is_sha256(value):
            raise ValueError("content_sha256 must be lowercase SHA-256")
        return value

    def semantic_payload(self) -> dict[str, object]:
        return self.model_dump(mode="json", exclude={"state_id"})

    @property
    def semantic_id(self) -> str:
        return derived_id("language-state", self.semantic_payload())

    @model_validator(mode="after")
    def _derived_id(self) -> LanguageStateRef:
        expected = self.semantic_id
        if self.state_id and self.state_id != expected:
            raise ValueError("state_id does not match semantic identity")
        object.__setattr__(self, "state_id", expected)
        return self


def build_source_artifact(**data: object) -> SourceArtifact:
    """Build a source artifact with a derived identifier."""

    payload = dict(data)
    payload["artifact_id"] = ""
    return SourceArtifact.model_validate(payload)


def build_source_span(**data: object) -> SourceSpan:
    """Build a source span with a derived identifier."""

    payload = dict(data)
    payload["span_id"] = ""
    if "text" not in payload:
        payload["text"] = ""
    payload["text_sha256"] = sha256_text(
        str(payload["text"]), normalize_lf=True
    )
    return SourceSpan.model_validate(payload)


def build_language_state_ref(**data: object) -> LanguageStateRef:
    """Build a pinned Language state reference with a derived identifier."""

    payload = dict(data)
    payload["state_id"] = ""
    return LanguageStateRef.model_validate(payload)
