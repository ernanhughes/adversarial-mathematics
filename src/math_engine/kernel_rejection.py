"""Real kernel-rejection controls with no prohibited placeholders."""

from __future__ import annotations

from math_engine.adapters.external import ExternalProofAdapter, ExternalToolSpec


def lean_rejection_spec() -> ExternalToolSpec:
    return ExternalToolSpec(
        system="lean4-rejection",
        candidates=("lake", "lean"),
        version_args=("--version",),
        source_path="formal/lean/fixtures/KernelRejected.lean",
        working_directory="formal/lean",
        commands={
            "lake": ("env", "lean", "fixtures/KernelRejected.lean"),
            "lean": ("fixtures/KernelRejected.lean",),
        },
        placeholder_patterns=(r"\bsorry\b", r"\badmit\b", r"^\s*axiom\b"),
        version_pattern=r"\bLean\b",
    )


def rocq_rejection_spec() -> ExternalToolSpec:
    return ExternalToolSpec(
        system="rocq-rejection",
        candidates=("rocq", "coqc"),
        version_args=("--version",),
        source_path="formal/rocq/fixtures/KernelRejected.v",
        working_directory="formal/rocq",
        commands={
            "rocq": ("compile", "fixtures/KernelRejected.v"),
            "coqc": ("fixtures/KernelRejected.v",),
        },
        placeholder_patterns=(r"\bAdmitted\s*\.", r"\badmit\b", r"\bAxiom\b"),
        version_pattern=r"\b(Rocq|Coq)\b",
    )


def verify_rejection(spec: ExternalToolSpec, claim, repo_root):
    adapter = ExternalProofAdapter(spec)
    capability = adapter.probe()
    if not capability.available:
        return None, capability
    return adapter.verify(claim, repo_root), capability
