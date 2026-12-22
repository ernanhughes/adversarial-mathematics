"""Canonical JSON, hashing, identifiers, and repository-safe paths.

These helpers are Math-owned.  They do not redefine the Language Runtime
canonicalizer and do not establish truth.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
from collections.abc import Mapping
from datetime import datetime
from enum import Enum
from pathlib import Path, PurePosixPath
from typing import Any

from pydantic import BaseModel

_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")

_VOLATILE_KEYS = frozenset(
    {
        "retrieved_at",
        "generated_at",
        "started_at",
        "finished_at",
        "recorded_at",
        "duration",
        "duration_seconds",
        "elapsed_seconds",
        "runtime_seconds",
        "stdout",
        "stderr",
        "cwd",
        "working_directory",
        "environment",
        "executable",
        "source_bytes",
        "source_bytes_normalized",
        "solver_statistics",
        "solver_stats",
    }
)

_ABSOLUTE_PATH_RE = re.compile(r"^(?:[A-Za-z]:[\\/]|/)")


class CanonicalizationError(ValueError):
    """Raised when a value cannot be canonically encoded."""


class ArtifactVerificationError(ValueError):
    """Raised when a repository artifact fails integrity verification."""


def _normalize(value: Any) -> Any:
    if isinstance(value, BaseModel):
        return _normalize(value.model_dump(mode="json"))
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, Mapping):
        return {str(key): _normalize(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_normalize(item) for item in value]
    if isinstance(value, float):
        if not math.isfinite(value):
            raise CanonicalizationError("non-finite numbers are not canonical JSON")
        if value == 0:
            return 0
        if value.is_integer() and abs(value) <= 2**53 - 1:
            return int(value)
        return value
    if isinstance(value, (str, int, bool)) or value is None:
        return value
    if isinstance(value, PurePosixPath):
        return str(value)
    raise CanonicalizationError(f"unsupported canonical JSON value: {type(value)!r}")


def _semantic_node(value: Any) -> Any:
    if isinstance(value, list):
        return [_semantic_node(item) for item in value]
    if not isinstance(value, dict):
        return value
    projected: dict[str, Any] = {}
    for key, item in value.items():
        if key in _VOLATILE_KEYS:
            continue
        if key == "command" and isinstance(item, list):
            parts = []
            for index, part in enumerate(item):
                if index == 0 and isinstance(part, str):
                    name = (
                        PurePosixPath(part.replace("\\", "/")).name
                        if _ABSOLUTE_PATH_RE.match(part)
                        else part
                    )
                    if name.lower().endswith(".exe"):
                        name = name[:-4]
                    parts.append(name.lower())
                else:
                    parts.append(_semantic_node(part))
            projected[key] = parts
            continue
        projected[key] = _semantic_node(item)
    return projected


def semantic_projection(value: Any) -> Any:
    """Remove volatile, machine-local execution details from a record.

    The projection is used for semantic fingerprints.  The complete record is
    still covered by :func:`content_hash`.
    """

    return _semantic_node(_normalize(value))


def canonical_json(value: Any) -> str:
    """Return compact, recursively key-sorted UTF-8 JSON."""

    normalized = _normalize(value)
    return json.dumps(
        normalized,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    )


def semantic_fingerprint(value: Any) -> str:
    """Return the SHA-256 of the canonical semantic encoding."""

    return hashlib.sha256(canonical_json(value).encode("utf-8")).hexdigest()


def semantic_identity(value: Any) -> str:
    """Return the semantic fingerprint after removing volatile details."""

    return hashlib.sha256(
        canonical_json(semantic_projection(value)).encode("utf-8")
    ).hexdigest()


def content_hash(value: Any) -> str:
    """Hash the complete record, excluding only its own content hash field."""

    if isinstance(value, BaseModel):
        payload = value.model_dump(mode="json")
    elif isinstance(value, Mapping):
        payload = dict(value)
    else:
        raise CanonicalizationError("content hash requires an object")
    payload.pop("content_sha256", None)
    return hashlib.sha256(canonical_json(payload).encode("utf-8")).hexdigest()


def sha256_text(text: str, *, normalize_lf: bool = False) -> str:
    """Hash UTF-8 text, optionally normalizing CRLF/CR to LF first."""

    if normalize_lf:
        text = text.replace("\r\n", "\n").replace("\r", "\n")
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path, *, normalize_lf: bool = False) -> str:
    data = path.read_bytes()
    if normalize_lf:
        return sha256_text(data.decode("utf-8"), normalize_lf=True)
    return sha256_bytes(data)


def is_sha256(value: str) -> bool:
    return isinstance(value, str) and bool(_SHA256_RE.fullmatch(value))


def safe_relative_path(value: str) -> str:
    """Validate and normalize a repository-relative POSIX path."""

    if not isinstance(value, str) or not value:
        raise CanonicalizationError("path must be a non-empty string")
    if "\\" in value or "\x00" in value:
        raise CanonicalizationError("path must use POSIX separators")
    if ":" in value:
        raise CanonicalizationError("drive-qualified paths are not allowed")
    if value.startswith("/") or value.startswith("~"):
        raise CanonicalizationError("absolute paths are not allowed")
    parts = value.split("/")
    if any(part in {"", ".", ".."} for part in parts):
        raise CanonicalizationError("path traversal or empty segments are not allowed")
    normalized = str(PurePosixPath(*parts))
    if normalized in {"", "."}:
        raise CanonicalizationError("path must identify a file")
    return normalized


def resolve_repo_path(repo_root: Path, relative: str) -> Path:
    """Resolve a safe repository-relative path and reject escapes."""

    normalized = safe_relative_path(relative)
    root = repo_root.resolve()
    candidate = (root / normalized).resolve()
    if candidate != root and root not in candidate.parents:
        raise CanonicalizationError("path resolves outside the repository")
    return candidate


def verify_artifact(
    repo_root: Path,
    relative: str,
    expected_sha256: str,
    *,
    normalize_lf: bool = False,
) -> Path:
    """Verify that a repository file exists and matches its declared hash."""

    if not is_sha256(expected_sha256):
        raise ArtifactVerificationError("expected SHA-256 is not lowercase hex")
    path = resolve_repo_path(repo_root, relative)
    if not path.is_file():
        raise ArtifactVerificationError(f"artifact does not exist: {relative}")
    observed = sha256_file(path, normalize_lf=normalize_lf)
    if observed != expected_sha256:
        raise ArtifactVerificationError(
            f"artifact hash mismatch for {relative}: {observed} != {expected_sha256}"
        )
    return path


def derived_id(prefix: str, value: Any) -> str:
    """Return a stable identifier derived from a semantic fingerprint."""

    if not prefix or not re.fullmatch(r"[a-z][a-z0-9-]*", prefix):
        raise CanonicalizationError("identifier prefix must be lowercase kebab-case")
    return f"{prefix}-{semantic_identity(value)}"
