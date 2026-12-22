"""Book investigations: one command per proof, with an evidence-bound notebook."""

from math_engine.proofs.runner import (
    REGISTRY,
    ProofError,
    Tools,
    run_investigation,
    verify_output,
)

__all__ = ["REGISTRY", "ProofError", "Tools", "run_investigation", "verify_output"]
