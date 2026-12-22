"""Honest subprocess integration for external proof systems.

The adapter never upgrades a mock, missing executable, timeout, placeholder, or
non-zero exit into formal evidence.
"""

from __future__ import annotations

import hashlib
import re
import shutil
import subprocess
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from math_engine.models import (
    Claim,
    EvidenceResult,
    EvidenceStatus,
    ExecutionMode,
    ExecutionStatus,
    ToolCapability,
)
from math_engine.validation_profiles import MAX_EXTERNAL_TIMEOUT_SECONDS


@dataclass(frozen=True)
class ExternalToolSpec:
    system: str
    candidates: tuple[str, ...]
    version_args: tuple[str, ...]
    source_path: str | None = None
    working_directory: str | None = None
    commands: dict[str, tuple[str, ...]] | None = None
    placeholder_patterns: tuple[str, ...] = ()
    version_pattern: str | None = None
    claim_id: str | None = None
    result_slug: str = ""
    result_prefix: str = "math01"


def default_tool_specs(
    *, include_p6: bool = False, include_p7: bool = False
) -> tuple[ExternalToolSpec, ...]:
    """Return one proof target per (system, claim) obligation.

    Capabilities are probed once per system by the experiment runner; duplicate
    specs only represent distinct formal obligations checked by the same
    executable.
    """

    algebraic = "lorentz-interval-invariance-1d-algebraic"
    gamma_bridge = "lorentz-gamma-relation-1d"
    coordinate = "pythagorean-coordinate-2d"
    repair_conclusion = "squared-distance-decomposition-2d"
    repair_vacuous = "pythagorean-vacuous-premise-2d"
    specs = (
        ExternalToolSpec(
            system="lean4",
            candidates=("lake", "lean"),
            version_args=("--version",),
            source_path="formal/lean/LorentzInterval.lean",
            working_directory="formal/lean",
            commands={
                "lake": ("env", "lean", "LorentzInterval.lean"),
                "lean": ("LorentzInterval.lean",),
            },
            placeholder_patterns=(r"\bsorry\b", r"\badmit\b", r"^\s*axiom\b"),
            version_pattern=r"\bLean\b",
            claim_id=algebraic,
            result_slug="algebraic",
        ),
        ExternalToolSpec(
            system="lean4",
            candidates=("lake", "lean"),
            version_args=("--version",),
            source_path="formal/lean/GammaBridge.lean",
            working_directory="formal/lean",
            commands={
                "lake": ("env", "lean", "GammaBridge.lean"),
                "lean": ("GammaBridge.lean",),
            },
            placeholder_patterns=(r"\bsorry\b", r"\badmit\b", r"^\s*axiom\b"),
            version_pattern=r"\bLean\b",
            claim_id=gamma_bridge,
            result_slug="gamma-bridge",
        ),
        ExternalToolSpec(
            system="rocq",
            candidates=("rocq", "coqc"),
            version_args=("--version",),
            source_path="formal/rocq/LorentzInterval.v",
            working_directory="formal/rocq",
            commands={
                "rocq": ("compile", "LorentzInterval.v"),
                "coqc": ("LorentzInterval.v",),
            },
            placeholder_patterns=(r"\bAdmitted\s*\.", r"\badmit\b", r"\bAxiom\b"),
            version_pattern=r"\b(Rocq|Coq)\b",
            claim_id=algebraic,
            result_slug="algebraic",
        ),
        ExternalToolSpec(
            system="lean4",
            candidates=("lake", "lean"),
            version_args=("--version",),
            source_path="formal/lean/EuclidI47Coordinate.lean",
            working_directory="formal/lean",
            commands={
                "lake": ("env", "lean", "EuclidI47Coordinate.lean"),
                "lean": ("EuclidI47Coordinate.lean",),
            },
            placeholder_patterns=(r"\bsorry\b", r"\badmit\b", r"^\s*axiom\b"),
            version_pattern=r"\bLean\b",
            claim_id=coordinate,
            result_slug="coordinate",
            result_prefix="p6",
        ),
        ExternalToolSpec(
            system="rocq",
            candidates=("rocq", "coqc"),
            version_args=("--version",),
            source_path="formal/rocq/EuclidI47Coordinate.v",
            working_directory="formal/rocq",
            commands={
                "rocq": ("compile", "EuclidI47Coordinate.v"),
                "coqc": ("EuclidI47Coordinate.v",),
            },
            placeholder_patterns=(r"\bAdmitted\s*\.", r"\badmit\b", r"\bAxiom\b"),
            version_pattern=r"\b(Rocq|Coq)\b",
            claim_id=coordinate,
            result_slug="coordinate",
            result_prefix="p6",
        ),
        ExternalToolSpec(
            system="lean4",
            candidates=("lake", "lean"),
            version_args=("--version",),
            source_path="formal/lean/PythagoreanRepair.lean",
            working_directory="formal/lean",
            commands={
                "lake": ("env", "lean", "PythagoreanRepair.lean"),
                "lean": ("PythagoreanRepair.lean",),
            },
            placeholder_patterns=(r"\bsorry\b", r"\badmit\b", r"^\s*axiom\b"),
            version_pattern=r"\bLean\b",
            claim_id=repair_conclusion,
            result_slug="repair-conclusion",
            result_prefix="p7",
        ),
        ExternalToolSpec(
            system="rocq",
            candidates=("rocq", "coqc"),
            version_args=("--version",),
            source_path="formal/rocq/PythagoreanRepair.v",
            working_directory="formal/rocq",
            commands={
                "rocq": ("compile", "PythagoreanRepair.v"),
                "coqc": ("PythagoreanRepair.v",),
            },
            placeholder_patterns=(r"\bAdmitted\s*\.", r"\badmit\b", r"\bAxiom\b"),
            version_pattern=r"\b(Rocq|Coq)\b",
            claim_id=repair_conclusion,
            result_slug="repair-conclusion",
            result_prefix="p7",
        ),
        ExternalToolSpec(
            system="lean4",
            candidates=("lake", "lean"),
            version_args=("--version",),
            source_path="formal/lean/PythagoreanRepair.lean",
            working_directory="formal/lean",
            commands={
                "lake": ("env", "lean", "PythagoreanRepair.lean"),
                "lean": ("PythagoreanRepair.lean",),
            },
            placeholder_patterns=(r"\bsorry\b", r"\badmit\b", r"^\s*axiom\b"),
            version_pattern=r"\bLean\b",
            claim_id=repair_vacuous,
            result_slug="repair-vacuous",
            result_prefix="p7",
        ),
        ExternalToolSpec(
            system="rocq",
            candidates=("rocq", "coqc"),
            version_args=("--version",),
            source_path="formal/rocq/PythagoreanRepair.v",
            working_directory="formal/rocq",
            commands={
                "rocq": ("compile", "PythagoreanRepair.v"),
                "coqc": ("PythagoreanRepair.v",),
            },
            placeholder_patterns=(r"\bAdmitted\s*\.", r"\badmit\b", r"\bAxiom\b"),
            version_pattern=r"\b(Rocq|Coq)\b",
            claim_id=repair_vacuous,
            result_slug="repair-vacuous",
            result_prefix="p7",
        ),
        ExternalToolSpec(
            system="rocq",
            candidates=("rocq", "coqc"),
            version_args=("--version",),
            source_path="formal/rocq/GammaBridge.v",
            working_directory="formal/rocq",
            commands={
                "rocq": ("compile", "GammaBridge.v"),
                "coqc": ("GammaBridge.v",),
            },
            placeholder_patterns=(r"\bAdmitted\s*\.", r"\badmit\b", r"\bAxiom\b"),
            version_pattern=r"\b(Rocq|Coq)\b",
            claim_id=gamma_bridge,
            result_slug="gamma-bridge",
        ),
        ExternalToolSpec(
            system="isabelle",
            candidates=("isabelle",),
            version_args=("version",),
            source_path="formal/isabelle/Lorentz_Interval.thy",
            working_directory="formal/isabelle",
            commands={"isabelle": ("build", "-D", ".")},
            placeholder_patterns=(r"\bsorry\b", r"\boops\b"),
            version_pattern=r"\bIsabelle\b",
            claim_id=algebraic,
            result_slug="algebraic",
        ),
        ExternalToolSpec(
            system="sagemath",
            candidates=("sage",),
            version_args=("--version",),
            version_pattern=r"\bSageMath\b",
        ),
    )
    if not include_p6:
        specs = tuple(spec for spec in specs if spec.claim_id != coordinate)
    if not include_p7:
        specs = tuple(
            spec for spec in specs if spec.claim_id not in {repair_conclusion, repair_vacuous}
        )
    return specs


class ExternalProofAdapter:
    def __init__(
        self,
        spec: ExternalToolSpec,
        *,
        clock: Callable[[], datetime] | None = None,
        timeout_seconds: int = 120,
        which: Callable[[str], str | None] = shutil.which,
        runner: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
        execution_mode: ExecutionMode = ExecutionMode.ACTUAL,
    ) -> None:
        self.spec = spec
        self._clock = clock or (lambda: datetime.now(UTC))
        if (
            isinstance(timeout_seconds, bool)
            or not isinstance(timeout_seconds, int)
            or timeout_seconds <= 0
            or timeout_seconds > MAX_EXTERNAL_TIMEOUT_SECONDS
        ):
            raise ValueError(
                "timeout_seconds must be a positive integer no greater than "
                f"{MAX_EXTERNAL_TIMEOUT_SECONDS}"
            )
        self.timeout_seconds = timeout_seconds
        self._which = which
        self._runner = runner
        self.execution_mode = execution_mode

    def _find_executable(self) -> tuple[str, str] | None:
        for candidate in self.spec.candidates:
            path = self._which(candidate)
            if path:
                return candidate, path
        return None

    def _result_id(self, outcome: str) -> str:
        slug = f"-{self.spec.result_slug}" if self.spec.result_slug else ""
        return f"{self.spec.result_prefix}-{self.spec.system}{slug}-{outcome}-v1"

    def probe(self) -> ToolCapability:
        found = self._find_executable()
        if found is None:
            return ToolCapability(
                system=self.spec.system,
                executable=None,
                available=False,
                reason=f"none of {', '.join(self.spec.candidates)} was found on PATH",
            )
        candidate, executable = found
        try:
            completed = self._runner(
                [executable, *self.spec.version_args],
                capture_output=True,
                text=True,
                timeout=15,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            return ToolCapability(
                system=self.spec.system,
                executable=executable,
                available=False,
                reason=f"version probe failed: {type(exc).__name__}",
            )
        combined_text = (completed.stdout or completed.stderr).strip()
        combined = combined_text.splitlines()
        version = combined[0][:500] if combined else f"{candidate}: version not reported"
        available = completed.returncode == 0
        reason = None if available else "version command returned non-zero"
        if (
            available
            and self.spec.version_pattern
            and not re.search(self.spec.version_pattern, combined_text)
        ):
            available = False
            reason = f"version output did not identify {self.spec.system}"
        return ToolCapability(
            system=self.spec.system,
            executable=executable,
            available=available,
            version=version,
            reason=reason,
        )

    def verify(
        self,
        claim: Claim,
        repo_root: Path,
        *,
        capability: ToolCapability | None = None,
    ) -> EvidenceResult:
        started = self._clock()
        capability = capability or self.probe()
        assumption_ids = tuple(item.assumption_id for item in claim.assumptions)
        if not capability.available:
            finished = self._clock()
            return EvidenceResult(
                result_id=self._result_id("not-installed"),
                claim_id=claim.claim_id,
                claim_version=claim.version,
                claim_fingerprint=claim.fingerprint,
                system=self.spec.system,
                status=EvidenceStatus.NOT_EVALUATED,
                execution_status=ExecutionStatus.NOT_INSTALLED,
                execution_mode=self.execution_mode,
                summary=capability.reason or "The external tool is unavailable.",
                encoded_domain="tool-specific formal proposition; not executed",
                assumption_ids=assumption_ids,
                started_at=started,
                finished_at=finished,
                limitations=("No proof-kernel execution occurred in this environment.",),
                artifact_paths=((self.spec.source_path,) if self.spec.source_path else ()),
            )

        if self.spec.source_path is None or self.spec.commands is None:
            finished = self._clock()
            return EvidenceResult(
                result_id=self._result_id("probe-only"),
                claim_id=claim.claim_id,
                claim_version=claim.version,
                claim_fingerprint=claim.fingerprint,
                system=self.spec.system,
                status=EvidenceStatus.NOT_EVALUATED,
                execution_status=ExecutionStatus.SKIPPED,
                execution_mode=self.execution_mode,
                summary="The tool was probed but MATH01 defines no proof execution for it.",
                encoded_domain="not executed",
                assumption_ids=assumption_ids,
                tool_version=capability.version,
                started_at=started,
                finished_at=finished,
                limitations=("Availability is not evidence for any mathematical claim.",),
            )

        source = repo_root / self.spec.source_path
        if not source.is_file():
            finished = self._clock()
            return EvidenceResult(
                result_id=self._result_id("missing-source"),
                claim_id=claim.claim_id,
                claim_version=claim.version,
                claim_fingerprint=claim.fingerprint,
                system=self.spec.system,
                status=EvidenceStatus.NOT_EVALUATED,
                execution_status=ExecutionStatus.FAILED,
                execution_mode=self.execution_mode,
                summary=f"Expected formal source is missing: {self.spec.source_path}",
                encoded_domain="not executed",
                assumption_ids=assumption_ids,
                tool_version=capability.version,
                started_at=started,
                finished_at=finished,
            )

        try:
            source_bytes = source.read_bytes()
        except OSError as exc:
            finished = self._clock()
            return EvidenceResult(
                result_id=self._result_id("source-unreadable"),
                claim_id=claim.claim_id,
                claim_version=claim.version,
                claim_fingerprint=claim.fingerprint,
                system=self.spec.system,
                status=EvidenceStatus.NOT_EVALUATED,
                execution_status=ExecutionStatus.FAILED,
                execution_mode=self.execution_mode,
                summary=f"Formal source could not be read: {type(exc).__name__}",
                encoded_domain="not executed",
                assumption_ids=assumption_ids,
                tool_version=capability.version,
                started_at=started,
                finished_at=finished,
                outputs={"error": str(exc)},
                artifact_paths=(self.spec.source_path,),
            )

        try:
            source_text = source_bytes.decode("utf-8")
        except UnicodeDecodeError as exc:
            finished = self._clock()
            return EvidenceResult(
                result_id=self._result_id("source-not-utf8"),
                claim_id=claim.claim_id,
                claim_version=claim.version,
                claim_fingerprint=claim.fingerprint,
                system=self.spec.system,
                status=EvidenceStatus.UNSUPPORTED,
                execution_status=ExecutionStatus.UNSUPPORTED,
                execution_mode=self.execution_mode,
                summary="Formal source is not valid UTF-8.",
                encoded_domain="static source audit",
                assumption_ids=assumption_ids,
                tool_version=capability.version,
                started_at=started,
                finished_at=finished,
                outputs={"error": str(exc)},
                limitations=("The proof command was not run.",),
                artifact_paths=(self.spec.source_path,),
            )

        normalized_bytes = source_text.replace("\r\n", "\n").replace("\r", "\n").encode()
        source_sha256 = hashlib.sha256(normalized_bytes).hexdigest()
        source_inputs = {
            "source_sha256": source_sha256,
            "source_bytes": len(source_bytes),
            "source_bytes_normalized": len(normalized_bytes),
        }
        placeholders = [
            pattern
            for pattern in self.spec.placeholder_patterns
            if re.search(pattern, source_text, flags=re.MULTILINE)
        ]
        if placeholders:
            finished = self._clock()
            return EvidenceResult(
                result_id=self._result_id("placeholders-rejected"),
                claim_id=claim.claim_id,
                claim_version=claim.version,
                claim_fingerprint=claim.fingerprint,
                system=self.spec.system,
                status=EvidenceStatus.UNSUPPORTED,
                execution_status=ExecutionStatus.UNSUPPORTED,
                execution_mode=self.execution_mode,
                summary="Formal source contains prohibited proof placeholders or added axioms.",
                encoded_domain="static source audit",
                assumption_ids=assumption_ids,
                tool_version=capability.version,
                started_at=started,
                finished_at=finished,
                inputs=source_inputs,
                outputs={"matched_patterns": placeholders},
                limitations=("The proof command was not run because the source was incomplete.",),
                artifact_paths=(self.spec.source_path,),
            )

        assert capability.executable is not None
        executable_name = Path(capability.executable).stem
        arguments = self.spec.commands.get(executable_name)
        if arguments is None:
            arguments = self.spec.commands.get(self.spec.candidates[0], ())
        command = (capability.executable, *arguments)
        workdir = repo_root / (self.spec.working_directory or ".")

        try:
            completed = self._runner(
                list(command),
                cwd=workdir,
                capture_output=True,
                text=True,
                timeout=self.timeout_seconds,
                check=False,
            )
        except subprocess.TimeoutExpired as exc:
            finished = self._clock()
            return EvidenceResult(
                result_id=self._result_id("timeout"),
                claim_id=claim.claim_id,
                claim_version=claim.version,
                claim_fingerprint=claim.fingerprint,
                system=self.spec.system,
                status=EvidenceStatus.INCONCLUSIVE,
                execution_status=ExecutionStatus.TIMED_OUT,
                execution_mode=self.execution_mode,
                summary=f"Proof command timed out after {self.timeout_seconds} seconds.",
                encoded_domain="tool-specific formal proposition",
                assumption_ids=assumption_ids,
                tool_version=capability.version,
                command=tuple(str(item) for item in command),
                started_at=started,
                finished_at=finished,
                inputs=source_inputs,
                outputs={
                    "timeout": str(exc),
                    "duration_seconds": round((finished - started).total_seconds(), 6),
                },
                artifact_paths=(self.spec.source_path,),
            )
        except OSError as exc:
            finished = self._clock()
            return EvidenceResult(
                result_id=self._result_id("execution-error"),
                claim_id=claim.claim_id,
                claim_version=claim.version,
                claim_fingerprint=claim.fingerprint,
                system=self.spec.system,
                status=EvidenceStatus.INCONCLUSIVE,
                execution_status=ExecutionStatus.FAILED,
                execution_mode=self.execution_mode,
                summary=f"Proof command could not start: {type(exc).__name__}",
                encoded_domain="tool-specific formal proposition",
                assumption_ids=assumption_ids,
                tool_version=capability.version,
                command=tuple(str(item) for item in command),
                started_at=started,
                finished_at=finished,
                inputs=source_inputs,
                outputs={
                    "error": str(exc),
                    "duration_seconds": round((finished - started).total_seconds(), 6),
                },
                artifact_paths=(self.spec.source_path,),
            )

        finished = self._clock()
        passed = completed.returncode == 0
        status = EvidenceStatus.FORMALLY_VERIFIED if passed else EvidenceStatus.INCONCLUSIVE
        if self.execution_mode is ExecutionMode.SIMULATED and passed:
            status = EvidenceStatus.NOT_EVALUATED
        return EvidenceResult(
            result_id=self._result_id("kernel-check"),
            claim_id=claim.claim_id,
            claim_version=claim.version,
            claim_fingerprint=claim.fingerprint,
            system=self.spec.system,
            status=status,
            execution_status=(ExecutionStatus.SUCCEEDED if passed else ExecutionStatus.FAILED),
            execution_mode=self.execution_mode,
            summary=(
                "The configured proof command accepted the placeholder-free formal source."
                if passed and self.execution_mode is ExecutionMode.ACTUAL
                else "The proof command did not establish an actual kernel-verified result."
            ),
            encoded_domain="tool-specific formal proposition",
            assumption_ids=assumption_ids,
            tool_version=capability.version,
            command=tuple(str(item) for item in command),
            started_at=started,
            finished_at=finished,
            inputs=source_inputs,
            outputs={
                "returncode": completed.returncode,
                "stdout": completed.stdout[-8000:],
                "stderr": completed.stderr[-8000:],
                "duration_seconds": round((finished - started).total_seconds(), 6),
                "cwd": str(workdir),
            },
            unresolved_obligations=claim.unresolved_obligations,
            limitations=(
                "Kernel acceptance applies to the tool-specific proposition and assumptions, not "
                "automatically to another encoding or to physical reality.",
            ),
            artifact_paths=(self.spec.source_path,),
        )
