"""Trusted built-in adapters wrapping the existing MATH01 implementations."""

from __future__ import annotations

import shutil
import subprocess
from collections.abc import Callable
from datetime import datetime

from math_engine.adapters.external import (
    ExternalProofAdapter,
    ExternalToolSpec,
    default_tool_specs,
)
from math_engine.adapters.protocol import (
    AdapterDescriptor,
    AdapterError,
    AdapterRequest,
)
from math_engine.adapters.registry import AdapterRegistry
from math_engine.adapters.sympy_adapter import SymPyAdapter
from math_engine.adapters.z3_adapter import Z3Adapter
from math_engine.models import EvidenceResult, ToolCapability
from math_engine.validation_profiles import (
    DependencyFamily,
    ValidationPurpose,
)

PHYSICAL_CLAIM = "lorentz-interval-invariance-1d-physical"
GAMMA_CLAIM = "lorentz-gamma-relation-1d"
ALGEBRAIC_CLAIM = "lorentz-interval-invariance-1d-algebraic"
INCORRECT_CLAIM = "incorrect-transform-preserves-interval"
P6_COORDINATE_CLAIM = "pythagorean-coordinate-2d"
P6_FALSE_CLAIM = "pythagorean-all-triangles-2d"
P7_A_CLAIM = "pythagorean-coordinate-2d"
P7_B_CLAIM = "squared-distance-decomposition-2d"
P7_C_CLAIM = "pythagorean-vacuous-premise-2d"
P7_CONTROL_CLAIM = "pythagorean-dot-not-one-overfit-2d"


class SymPyOperationAdapter:
    def __init__(
        self,
        descriptor: AdapterDescriptor,
        operation: str,
        *,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self.descriptor = descriptor
        self._operation = operation
        self._adapter = SymPyAdapter(clock=clock)

    def probe(self) -> ToolCapability:
        return self._adapter.probe()

    def execute(self, request: AdapterRequest) -> EvidenceResult:
        method = getattr(self._adapter, self._operation)
        return method(request.claim)


class Z3OperationAdapter:
    def __init__(
        self,
        descriptor: AdapterDescriptor,
        operation: str,
        *,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self.descriptor = descriptor
        self._operation = operation
        self._adapter = Z3Adapter(clock=clock)

    def probe(self) -> ToolCapability:
        return self._adapter.probe()

    def execute(self, request: AdapterRequest) -> EvidenceResult:
        method = getattr(self._adapter, self._operation)
        return method(request.claim)


class ExternalOperationAdapter:
    def __init__(
        self,
        descriptor: AdapterDescriptor,
        spec: ExternalToolSpec,
        *,
        clock: Callable[[], datetime] | None = None,
        which: Callable[[str], str | None] = shutil.which,
        runner: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
    ) -> None:
        self.descriptor = descriptor
        self._spec = spec
        self._clock = clock
        self._which = which
        self._runner = runner
        self._probe_adapter = ExternalProofAdapter(
            spec,
            clock=clock,
            which=which,
            runner=runner,
        )

    def probe(self) -> ToolCapability:
        return self._probe_adapter.probe()

    def execute(self, request: AdapterRequest) -> EvidenceResult:
        adapter = ExternalProofAdapter(
            self._spec,
            clock=self._clock,
            timeout_seconds=request.timeout_seconds,
            which=self._which,
            runner=self._runner,
        )
        return adapter.verify(
            request.claim,
            request.repo_root,
            capability=request.capability,
        )


class ProbeOnlyAdapter:
    def __init__(
        self,
        descriptor: AdapterDescriptor,
        spec: ExternalToolSpec,
        *,
        clock: Callable[[], datetime] | None = None,
        which: Callable[[str], str | None] = shutil.which,
        runner: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
    ) -> None:
        self.descriptor = descriptor
        self._adapter = ExternalProofAdapter(
            spec,
            clock=clock,
            which=which,
            runner=runner,
        )

    def probe(self) -> ToolCapability:
        return self._adapter.probe()

    def execute(self, request: AdapterRequest) -> EvidenceResult:
        raise AdapterError(
            f"{self.descriptor.adapter_id} is a capability probe and cannot produce evidence"
        )


def _spec(system: str, claim_id: str | None, result_slug: str) -> ExternalToolSpec:
    matches = [
        spec
        for spec in default_tool_specs(include_p6=True, include_p7=True)
        if spec.system == system and spec.claim_id == claim_id and spec.result_slug == result_slug
    ]
    if len(matches) != 1:
        raise AdapterError(
            f"expected exactly one external spec for {system}/{claim_id}/{result_slug}"
        )
    return matches[0]


def _descriptor(
    adapter_id: str,
    *,
    system: str,
    dependency_family: DependencyFamily,
    purposes: tuple[ValidationPurpose, ...],
    claim_ids: tuple[str, ...],
    probe_key: str,
    description: str,
    produces_evidence: bool = True,
) -> AdapterDescriptor:
    return AdapterDescriptor(
        adapter_id=adapter_id,
        system=system,
        dependency_family=dependency_family,
        supported_purposes=purposes,
        supported_claim_ids=claim_ids,
        probe_key=probe_key,
        produces_evidence=produces_evidence,
        description=description,
    )


def build_default_registry(
    *,
    clock: Callable[[], datetime] | None = None,
    which: Callable[[str], str | None] = shutil.which,
    runner: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
) -> AdapterRegistry:
    """Build the explicit trusted registry used by the case runner."""

    registry = AdapterRegistry()
    registry.register(
        SymPyOperationAdapter(
            _descriptor(
                "sympy.lorentz-physical.v1",
                system="sympy",
                dependency_family=DependencyFamily.SYMPY,
                purposes=(ValidationPurpose.COMPUTATION,),
                claim_ids=(PHYSICAL_CLAIM,),
                probe_key="sympy",
                description="SymPy physical Lorentz interval substitution.",
            ),
            "verify_physical_lorentz_claim",
            clock=clock,
        )
    )
    registry.register(
        SymPyOperationAdapter(
            _descriptor(
                "sympy.gamma-relation.v1",
                system="sympy",
                dependency_family=DependencyFamily.SYMPY,
                purposes=(ValidationPurpose.COMPUTATION,),
                claim_ids=(GAMMA_CLAIM,),
                probe_key="sympy",
                description="SymPy gamma-relation simplification.",
            ),
            "verify_gamma_relation",
            clock=clock,
        )
    )
    registry.register(
        SymPyOperationAdapter(
            _descriptor(
                "sympy.incorrect-transform-counterexample.v1",
                system="sympy",
                dependency_family=DependencyFamily.SYMPY,
                purposes=(ValidationPurpose.COUNTEREXAMPLE,),
                claim_ids=(INCORRECT_CLAIM,),
                probe_key="sympy",
                description="SymPy exact rational counterexample validation.",
            ),
            "refute_incorrect_transform",
            clock=clock,
        )
    )
    registry.register(
        Z3OperationAdapter(
            _descriptor(
                "z3.lorentz-algebraic.v1",
                system="z3",
                dependency_family=DependencyFamily.Z3,
                purposes=(ValidationPurpose.COMPUTATION,),
                claim_ids=(ALGEBRAIC_CLAIM,),
                probe_key="z3",
                description="Z3 unsat encoding of the algebraic Lorentz identity.",
            ),
            "verify_algebraic_lorentz_claim",
            clock=clock,
        )
    )
    registry.register(
        Z3OperationAdapter(
            _descriptor(
                "z3.incorrect-transform-counterexample.v1",
                system="z3",
                dependency_family=DependencyFamily.Z3,
                purposes=(ValidationPurpose.COUNTEREXAMPLE,),
                claim_ids=(INCORRECT_CLAIM,),
                probe_key="z3",
                description="Z3 model search for the incorrect transform.",
            ),
            "discover_incorrect_transform_counterexample",
            clock=clock,
        )
    )

    registry.register(
        SymPyOperationAdapter(
            _descriptor(
                "sympy.p6-coordinate-residual.v1",
                system="sympy",
                dependency_family=DependencyFamily.SYMPY,
                purposes=(ValidationPurpose.COMPUTATION,),
                claim_ids=(P6_COORDINATE_CLAIM,),
                probe_key="sympy",
                description="SymPy exact coordinate residual and orthogonality simplification.",
            ),
            "verify_pythagorean_coordinate",
            clock=clock,
        )
    )
    registry.register(
        SymPyOperationAdapter(
            _descriptor(
                "sympy.p6-false-witness.v1",
                system="sympy",
                dependency_family=DependencyFamily.SYMPY,
                purposes=(ValidationPurpose.COUNTEREXAMPLE,),
                claim_ids=(P6_FALSE_CLAIM,),
                probe_key="sympy",
                description="SymPy fixed counterexample for the no-orthogonality claim.",
            ),
            "refute_pythagorean_all_triangles",
            clock=clock,
        )
    )
    registry.register(
        Z3OperationAdapter(
            _descriptor(
                "z3.p6-coordinate-unsat.v1",
                system="z3",
                dependency_family=DependencyFamily.Z3,
                purposes=(ValidationPurpose.COMPUTATION,),
                claim_ids=(P6_COORDINATE_CLAIM,),
                probe_key="z3",
                description="Z3 unsat encoding of the coordinate theorem under orthogonality.",
            ),
            "verify_pythagorean_coordinate",
            clock=clock,
        )
    )
    registry.register(
        Z3OperationAdapter(
            _descriptor(
                "z3.p6-false-witness.v1",
                system="z3",
                dependency_family=DependencyFamily.Z3,
                purposes=(ValidationPurpose.COUNTEREXAMPLE,),
                claim_ids=(P6_FALSE_CLAIM,),
                probe_key="z3",
                description="Z3 fixed-witness check for the no-orthogonality claim.",
            ),
            "discover_pythagorean_counterexample",
            clock=clock,
        )
    )

    registry.register(
        SymPyOperationAdapter(
            _descriptor(
                "sympy.p7-assumption-witness.v1",
                system="sympy",
                dependency_family=DependencyFamily.SYMPY,
                purposes=(ValidationPurpose.COMPUTATION,),
                claim_ids=(P7_A_CLAIM,),
                probe_key="sympy",
                description="Exact non-vacuity witness for the assumption repair.",
            ),
            "verify_repair_assumption_witness",
            clock=clock,
        )
    )
    registry.register(
        SymPyOperationAdapter(
            _descriptor(
                "sympy.p7-repair-conclusion.v1",
                system="sympy",
                dependency_family=DependencyFamily.SYMPY,
                purposes=(ValidationPurpose.COMPUTATION,),
                claim_ids=(P7_B_CLAIM,),
                probe_key="sympy",
                description="Exact corrected universal distance identity.",
            ),
            "verify_repair_conclusion_identity",
            clock=clock,
        )
    )
    registry.register(
        SymPyOperationAdapter(
            _descriptor(
                "sympy.p7-overfit-witness.v1",
                system="sympy",
                dependency_family=DependencyFamily.SYMPY,
                purposes=(
                    ValidationPurpose.COUNTEREXAMPLE,
                    ValidationPurpose.NEGATIVE_CONTROL,
                ),
                claim_ids=(P7_CONTROL_CLAIM,),
                probe_key="sympy",
                description="Second-witness control for a one-witness exclusion patch.",
            ),
            "verify_repair_overfit_witness",
            clock=clock,
        )
    )
    registry.register(
        Z3OperationAdapter(
            _descriptor(
                "z3.p7-assumption-sat.v1",
                system="z3",
                dependency_family=DependencyFamily.Z3,
                purposes=(ValidationPurpose.COMPUTATION,),
                claim_ids=(P7_A_CLAIM,),
                probe_key="z3",
                description="Satisfiability of the orthogonality premise.",
            ),
            "check_repair_assumption_sat",
            clock=clock,
        )
    )
    registry.register(
        Z3OperationAdapter(
            _descriptor(
                "z3.p7-repair-conclusion-unsat.v1",
                system="z3",
                dependency_family=DependencyFamily.Z3,
                purposes=(ValidationPurpose.COMPUTATION,),
                claim_ids=(P7_B_CLAIM,),
                probe_key="z3",
                description="Unsat check for the corrected universal identity.",
            ),
            "verify_repair_conclusion_unsat",
            clock=clock,
        )
    )
    registry.register(
        Z3OperationAdapter(
            _descriptor(
                "z3.p7-vacuous-premise-unsat.v1",
                system="z3",
                dependency_family=DependencyFamily.Z3,
                purposes=(ValidationPurpose.COMPUTATION,),
                claim_ids=(P7_C_CLAIM,),
                probe_key="z3",
                description="Unsatisfiability of the inconsistent vacuous premise.",
            ),
            "check_repair_vacuous_premise",
            clock=clock,
        )
    )
    registry.register(
        Z3OperationAdapter(
            _descriptor(
                "z3.p7-overfit-witness.v1",
                system="z3",
                dependency_family=DependencyFamily.Z3,
                purposes=(
                    ValidationPurpose.COUNTEREXAMPLE,
                    ValidationPurpose.NEGATIVE_CONTROL,
                ),
                claim_ids=(P7_CONTROL_CLAIM,),
                probe_key="z3",
                description="Second-witness solver control for the overfitting patch.",
            ),
            "discover_repair_overfit_counterexample",
            clock=clock,
        )
    )

    external_adapters = (
        (
            "lean4.lorentz-algebraic.v1",
            "lean4",
            DependencyFamily.LEAN_KERNEL,
            ALGEBRAIC_CLAIM,
            "algebraic",
            "lean4",
            "Lean algebraic Lorentz theorem.",
        ),
        (
            "lean4.gamma-bridge.v1",
            "lean4",
            DependencyFamily.LEAN_KERNEL,
            GAMMA_CLAIM,
            "gamma-bridge",
            "lean4",
            "Lean gamma-definition bridge.",
        ),
        (
            "rocq.lorentz-algebraic.v1",
            "rocq",
            DependencyFamily.ROCQ_KERNEL,
            ALGEBRAIC_CLAIM,
            "algebraic",
            "rocq",
            "Rocq algebraic Lorentz theorem.",
        ),
        (
            "rocq.gamma-bridge.v1",
            "rocq",
            DependencyFamily.ROCQ_KERNEL,
            GAMMA_CLAIM,
            "gamma-bridge",
            "rocq",
            "Rocq gamma-definition bridge.",
        ),
        (
            "lean4.p6-coordinate.v1",
            "lean4",
            DependencyFamily.LEAN_KERNEL,
            P6_COORDINATE_CLAIM,
            "coordinate",
            "lean4",
            "Lean coordinate Pythagorean theorem.",
        ),
        (
            "rocq.p6-coordinate.v1",
            "rocq",
            DependencyFamily.ROCQ_KERNEL,
            P6_COORDINATE_CLAIM,
            "coordinate",
            "rocq",
            "Rocq coordinate Pythagorean theorem.",
        ),
        (
            "lean4.p7-repair-conclusion.v1",
            "lean4",
            DependencyFamily.LEAN_KERNEL,
            P7_B_CLAIM,
            "repair-conclusion",
            "lean4",
            "Lean corrected universal distance identity.",
        ),
        (
            "rocq.p7-repair-conclusion.v1",
            "rocq",
            DependencyFamily.ROCQ_KERNEL,
            P7_B_CLAIM,
            "repair-conclusion",
            "rocq",
            "Rocq corrected universal distance identity.",
        ),
        (
            "lean4.p7-repair-vacuous.v1",
            "lean4",
            DependencyFamily.LEAN_KERNEL,
            P7_C_CLAIM,
            "repair-vacuous",
            "lean4",
            "Lean vacuous-premise implication control.",
        ),
        (
            "rocq.p7-repair-vacuous.v1",
            "rocq",
            DependencyFamily.ROCQ_KERNEL,
            P7_C_CLAIM,
            "repair-vacuous",
            "rocq",
            "Rocq vacuous-premise implication control.",
        ),
        (
            "isabelle.lorentz-algebraic.v1",
            "isabelle",
            DependencyFamily.ISABELLE_KERNEL,
            ALGEBRAIC_CLAIM,
            "algebraic",
            "isabelle",
            "Isabelle algebraic Lorentz candidate.",
        ),
    )
    for (
        adapter_id,
        system,
        family,
        claim_id,
        result_slug,
        probe_key,
        description,
    ) in external_adapters:
        registry.register(
            ExternalOperationAdapter(
                _descriptor(
                    adapter_id,
                    system=system,
                    dependency_family=family,
                    purposes=(ValidationPurpose.PROOF,),
                    claim_ids=(claim_id,),
                    probe_key=probe_key,
                    description=description,
                ),
                _spec(system, claim_id, result_slug),
                clock=clock,
                which=which,
                runner=runner,
            )
        )

    registry.register(
        ProbeOnlyAdapter(
            _descriptor(
                "sagemath.probe.v1",
                system="sagemath",
                dependency_family=DependencyFamily.OTHER,
                purposes=(),
                claim_ids=(),
                probe_key="sagemath",
                description="SageMath availability probe; no MATH01 proof target.",
                produces_evidence=False,
            ),
            _spec("sagemath", None, ""),
            clock=clock,
            which=which,
            runner=runner,
        )
    )
    return registry
