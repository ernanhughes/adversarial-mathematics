"""Actual Python-kernel execution and deterministic notebook sanitization."""

from __future__ import annotations

import hashlib
import importlib.metadata
import json
import platform
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from pydantic import field_validator, model_validator

from math_engine.canonical import content_hash, derived_id, is_sha256, semantic_identity
from math_engine.models import FrozenModel
from math_engine.notebook_plans import NotebookExecutionPolicy, NotebookPlan
from math_engine.notebook_policy import audit_code_cells

_ABSOLUTE_PATH_PATTERNS = (
    re.compile(r"(?:^|[\s\"'=])(?:[A-Za-z]:[\\/])"),
    re.compile(r"(?:^|[\s\"'=])/(?:home|Users|tmp|var|opt)/"),
    re.compile(r"file://"),
)


class NotebookDependencyError(RuntimeError):
    """Raised when notebook execution tooling is unavailable."""


class NotebookExecutionError(RuntimeError):
    """Raised when actual notebook execution or sanitization fails."""


class NotebookExecutionRecord(FrozenModel):
    schema_version: Literal["math-notebook-execution-v1"] = (
        "math-notebook-execution-v1"
    )
    execution_record_id: str = ""
    classification: Literal["actual-python-kernel-execution"] = (
        "actual-python-kernel-execution"
    )
    status: Literal["succeeded"] = "succeeded"
    source_notebook_sha256: str
    notebook_data_sha256: str
    executed_notebook_sha256: str
    canonical_executed_sha256: str
    kernel_name: str
    cells_executed: int
    timeout_seconds: int
    started_at: datetime
    finished_at: datetime
    environment: dict[str, str]
    errors: tuple[str, ...] = ()
    mathematical_adapters_invoked: Literal[0] = 0
    network_used: Literal[False] = False
    shell_used: Literal[False] = False
    retries: Literal[0] = 0

    @field_validator(
        "source_notebook_sha256",
        "notebook_data_sha256",
        "executed_notebook_sha256",
        "canonical_executed_sha256",
    )
    @classmethod
    def _hash(cls, value: str) -> str:
        if not is_sha256(value):
            raise ValueError("execution record hashes must be lowercase SHA-256")
        return value

    @field_validator("kernel_name")
    @classmethod
    def _kernel_name(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("kernel_name must be non-empty")
        return value

    @field_validator("cells_executed")
    @classmethod
    def _cells(cls, value: int) -> int:
        if isinstance(value, bool) or value <= 0:
            raise ValueError("cells_executed must be positive")
        return value

    @field_validator("timeout_seconds")
    @classmethod
    def _timeout(cls, value: int) -> int:
        if isinstance(value, bool) or value <= 0:
            raise ValueError("timeout_seconds must be positive")
        return value

    @field_validator("environment")
    @classmethod
    def _environment(cls, value: dict[str, str]) -> dict[str, str]:
        required = {"python", "implementation", "platform", "ipykernel"}
        if not required <= set(value):
            raise ValueError(
                "execution environment must record Python, platform, and kernel versions"
            )
        if any(not key.strip() or not item.strip() for key, item in value.items()):
            raise ValueError("execution environment entries must be non-empty")
        return value

    def semantic_payload(self) -> dict[str, object]:
        return self.model_dump(
            mode="json",
            exclude={
                "execution_record_id",
                "started_at",
                "finished_at",
                "environment",
            },
        )

    @property
    def semantic_id(self) -> str:
        return derived_id("notebook-execution", self.semantic_payload())

    @property
    def content_hash(self) -> str:
        return content_hash(self)

    @model_validator(mode="after")
    def _derived_id(self) -> NotebookExecutionRecord:
        expected = self.semantic_id
        if self.execution_record_id and self.execution_record_id != expected:
            raise ValueError("execution_record_id does not match semantic identity")
        object.__setattr__(self, "execution_record_id", expected)
        if self.finished_at < self.started_at:
            raise ValueError("execution finish time precedes start time")
        if self.started_at.tzinfo is None or self.finished_at.tzinfo is None:
            raise ValueError("execution timestamps must be timezone-aware")
        return self


@dataclass(frozen=True)
class ExecutedNotebook:
    notebook: object
    executed_bytes: bytes
    executed_sha256: str
    canonical_sha256: str
    record: NotebookExecutionRecord


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _fixed_notebook_metadata() -> dict[str, object]:
    return {
        "kernelspec": {
            "display_name": "Python 3",
            "language": "python",
            "name": "python3",
        },
        "language_info": {"name": "python"},
    }


def _version(name: str) -> str:
    try:
        return importlib.metadata.version(name)
    except importlib.metadata.PackageNotFoundError:  # pragma: no cover
        return "unknown"


def _execution_environment() -> dict[str, str]:
    return {
        "python": platform.python_version(),
        "implementation": platform.python_implementation(),
        "platform": platform.platform(),
        "ipykernel": _version("ipykernel"),
        "nbclient": _version("nbclient"),
        "nbformat": _version("nbformat"),
        "jupyter_client": _version("jupyter-client"),
    }


def _reject_absolute_paths(label: str, text: str) -> None:
    for pattern in _ABSOLUTE_PATH_PATTERNS:
        if pattern.search(text):
            raise NotebookExecutionError(
                f"{label}: absolute machine paths are not allowed in executed output"
            )


def sanitize_executed_notebook(executed, source) -> object:
    """Return a deterministic executed notebook with only trusted text outputs."""

    import nbformat

    if len(executed.cells) != len(source.cells):
        raise NotebookExecutionError("executed notebook cell count changed")
    code_index = 0
    for original, cell in zip(source.cells, executed.cells, strict=True):
        if cell.cell_type != original.cell_type or cell.id != original.id:
            raise NotebookExecutionError("executed notebook cell identity changed")
        cell.source = original.source
        if cell.cell_type == "markdown":
            cell.metadata = {}
            if getattr(cell, "attachments", None):
                raise NotebookExecutionError(
                    f"{cell.id}: Markdown attachments are not allowed"
                )
            continue
        if cell.cell_type != "code":
            raise NotebookExecutionError(
                f"{cell.id}: unexpected executed cell type {cell.cell_type!r}"
            )
        role = original.metadata.get("p4_role")
        if role not in {"integrity", "summary"}:
            raise NotebookExecutionError(f"{cell.id}: untrusted code-cell role")
        cell.metadata = {"p4_role": role}
        code_index += 1
        cell.execution_count = code_index
        if not cell.outputs:
            raise NotebookExecutionError(
                f"{cell.id}: executed code cell produced no output"
            )
        sanitized_outputs = []
        for output in cell.outputs:
            if output.output_type != "stream":
                raise NotebookExecutionError(
                    f"{cell.id}: unexpected output type {output.output_type!r}"
                )
            if output.name == "stderr":
                if str(output.text).strip():
                    raise NotebookExecutionError(
                        f"{cell.id}: stderr output is not allowed"
                    )
                continue
            if output.name != "stdout":
                raise NotebookExecutionError(
                    f"{cell.id}: unexpected stream {output.name!r}"
                )
            text = str(output.text).replace("\r\n", "\n").replace("\r", "\n")
            if "\x1b[" in text:
                raise NotebookExecutionError(
                    f"{cell.id}: terminal control sequences are not allowed"
                )
            _reject_absolute_paths(cell.id, text)
            sanitized_outputs.append(
                nbformat.v4.new_output(
                    output_type="stream",
                    name="stdout",
                    text=text,
                )
            )
        if not sanitized_outputs:
            raise NotebookExecutionError(f"{cell.id}: no deterministic text output")
        cell.outputs = sanitized_outputs
    executed.metadata = _fixed_notebook_metadata()
    executed.nbformat = 4
    executed.nbformat_minor = 5
    return executed


def canonical_executed_hash(notebook) -> str:
    try:
        import nbformat
    except ImportError as exc:  # pragma: no cover
        raise NotebookDependencyError("nbformat is unavailable") from exc
    payload = json.loads(nbformat.writes(notebook, version=4))
    return semantic_identity(payload)


def execute_notebook(
    plan: NotebookPlan | NotebookExecutionPolicy,
    source_bytes: bytes,
    workdir: Path,
    *,
    data_filename: str = "notebook-data.json",
) -> ExecutedNotebook:
    """Execute a notebook in a real Python kernel and sanitize its outputs."""

    try:
        import nbformat
        from nbclient import NotebookClient
        from nbclient.exceptions import (
            CellExecutionError,
            CellTimeoutError,
            DeadKernelError,
        )
    except ImportError as exc:  # pragma: no cover - exercised without tooling
        raise NotebookDependencyError(
            "notebook execution tooling is unavailable; install the 'notebook' "
            "dependency group"
        ) from exc

    try:
        source = nbformat.reads(source_bytes.decode("utf-8"), as_version=4)
    except Exception as exc:
        raise NotebookExecutionError(f"source notebook is invalid: {exc}") from exc
    policy_errors = audit_code_cells(source)
    if policy_errors:
        raise NotebookExecutionError(
            "forbidden code-cell policy: " + "; ".join(policy_errors)
        )
    executed = nbformat.reads(source_bytes.decode("utf-8"), as_version=4)
    policy = getattr(plan, "execution_policy", plan)
    workdir = workdir.resolve()
    if not workdir.is_dir():
        raise NotebookExecutionError("notebook execution working directory is missing")
    data_path = workdir / data_filename
    if not data_path.is_file():
        raise NotebookExecutionError("notebook data snapshot is missing")
    data_sha256 = _sha256(data_path.read_bytes())
    started = datetime.now(UTC)
    try:
        client = NotebookClient(
            executed,
            timeout=policy.timeout_seconds,
            kernel_name=policy.kernel_name,
            allow_errors=policy.allow_errors,
            record_timing=False,
            resources={"metadata": {"path": str(workdir)}},
        )
        client.execute()
    except (
        CellExecutionError,
        CellTimeoutError,
        DeadKernelError,
        TimeoutError,
        OSError,
    ) as exc:
        raise NotebookExecutionError(
            f"notebook execution failed: {type(exc).__name__}: {exc}"
        ) from exc
    except Exception as exc:  # pragma: no cover - kernel discovery failures
        raise NotebookExecutionError(
            f"notebook execution failed: {type(exc).__name__}: {exc}"
        ) from exc
    finished = datetime.now(UTC)
    executed = sanitize_executed_notebook(executed, source)
    executed_bytes = nbformat.writes(executed, version=4).encode("utf-8")
    code_cells = [cell for cell in executed.cells if cell.cell_type == "code"]
    record = NotebookExecutionRecord(
        execution_record_id="",
        source_notebook_sha256=_sha256(source_bytes),
        notebook_data_sha256=data_sha256,
        executed_notebook_sha256=_sha256(executed_bytes),
        canonical_executed_sha256=canonical_executed_hash(executed),
        kernel_name=policy.kernel_name,
        cells_executed=len(code_cells),
        timeout_seconds=policy.timeout_seconds,
        started_at=started,
        finished_at=finished,
        environment=_execution_environment(),
        errors=(),
    )
    return ExecutedNotebook(
        notebook=executed,
        executed_bytes=executed_bytes,
        executed_sha256=_sha256(executed_bytes),
        canonical_sha256=record.canonical_executed_sha256,
        record=record,
    )
