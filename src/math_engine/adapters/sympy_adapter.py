"""Actual SymPy experiments used by MATH01."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime

import sympy
from sympy import Rational, expand, factor, simplify, sqrt, symbols, together

from math_engine.models import (
    Claim,
    Counterexample,
    EvidenceResult,
    EvidenceStatus,
    ExecutionMode,
    ExecutionStatus,
    ToolCapability,
)


class SymPyAdapter:
    system = "sympy"

    def __init__(self, clock: Callable[[], datetime] | None = None) -> None:
        self._clock = clock or (lambda: datetime.now(UTC))

    def probe(self) -> ToolCapability:
        return ToolCapability(
            system=self.system,
            executable="python import sympy",
            available=True,
            version=sympy.__version__,
        )

    def verify_physical_lorentz_claim(self, claim: Claim) -> EvidenceResult:
        """Substitute the physical gamma definition and simplify the residual."""

        started = self._clock()
        t, x, v, gamma_symbol = symbols("t x v gamma", real=True)
        interval = t**2 - x**2
        transformed_with_symbol = (gamma_symbol * (t - v * x)) ** 2 - (
            gamma_symbol * (x - v * t)
        ) ** 2
        algebraic_residual = factor(transformed_with_symbol - interval)

        gamma_definition = 1 / sqrt(1 - v**2)
        transformed_physical = transformed_with_symbol.subs(gamma_symbol, gamma_definition)
        physical_residual = simplify(together(transformed_physical - interval))
        succeeded = physical_residual == 0
        finished = self._clock()

        return EvidenceResult(
            result_id="math01-sympy-physical-invariance-v1",
            claim_id=claim.claim_id,
            claim_version=claim.version,
            claim_fingerprint=claim.fingerprint,
            system=self.system,
            status=(
                EvidenceStatus.COMPUTATION_VERIFIED_WITHIN_DOMAIN
                if succeeded
                else EvidenceStatus.INCONCLUSIVE
            ),
            execution_status=(ExecutionStatus.SUCCEEDED if succeeded else ExecutionStatus.FAILED),
            execution_mode=ExecutionMode.ACTUAL,
            summary=(
                "SymPy reduced the interval residual to zero after substituting the stated "
                "Lorentz factor."
                if succeeded
                else "SymPy did not reduce the encoded interval residual to zero."
            ),
            encoded_domain="real t, x, v with |v| < 1 and c = 1",
            assumption_ids=tuple(item.assumption_id for item in claim.assumptions),
            tool_version=sympy.__version__,
            command=("math-engine", "math01", "run"),
            started_at=started,
            finished_at=finished,
            inputs={
                "gamma": "1/sqrt(1-v**2)",
                "t_prime": "gamma*(t-v*x)",
                "x_prime": "gamma*(x-v*t)",
                "target": "t_prime**2-x_prime**2 == t**2-x**2",
                "domain_assumption": "Abs(v) < 1",
            },
            outputs={
                "residual_before_gamma_definition": str(algebraic_residual),
                "residual_after_gamma_definition": str(physical_residual),
                "simplified_to_zero": succeeded,
            },
            limitations=(
                "This is symbolic computation, not acceptance by a theorem-prover kernel.",
                "The domain condition |v| < 1 is recorded by the claim contract; SymPy's "
                "simplifier does not itself prove that physical side condition.",
                "This result addresses the mathematical encoding, not empirical adequacy.",
            ),
            artifact_paths=("experiments/relativity/special/lorentz-physical.claim.json",),
        )

    def verify_gamma_relation(self, claim: Claim) -> EvidenceResult:
        """Check the bridge from the physical gamma definition to its algebraic relation."""

        started = self._clock()
        v = symbols("v", real=True)
        gamma = 1 / sqrt(1 - v**2)
        residual = simplify(together(gamma**2 * (1 - v**2) - 1))
        succeeded = residual == 0
        finished = self._clock()
        return EvidenceResult(
            result_id="math01-sympy-gamma-relation-v1",
            claim_id=claim.claim_id,
            claim_version=claim.version,
            claim_fingerprint=claim.fingerprint,
            system=self.system,
            status=(
                EvidenceStatus.COMPUTATION_VERIFIED_WITHIN_DOMAIN
                if succeeded
                else EvidenceStatus.INCONCLUSIVE
            ),
            execution_status=(ExecutionStatus.SUCCEEDED if succeeded else ExecutionStatus.FAILED),
            execution_mode=ExecutionMode.ACTUAL,
            summary=(
                "SymPy reduced gamma^2*(1-v^2)-1 to zero after substituting the definition."
                if succeeded
                else "SymPy did not reduce the gamma-relation residual to zero."
            ),
            encoded_domain="real v with |v| < 1",
            assumption_ids=tuple(item.assumption_id for item in claim.assumptions),
            tool_version=sympy.__version__,
            command=("math-engine", "math01", "run"),
            started_at=started,
            finished_at=finished,
            inputs={"gamma": "1/sqrt(1-v**2)", "domain_assumption": "Abs(v) < 1"},
            outputs={"residual": str(residual), "simplified_to_zero": succeeded},
            limitations=(
                "The simplification is computational and does not itself certify the "
                "real-square-root side conditions in a proof kernel.",
            ),
            artifact_paths=("experiments/relativity/special/gamma-relation.claim.json",),
        )

    def refute_incorrect_transform(self, claim: Claim) -> EvidenceResult:
        """Validate an exact rational counterexample to a false transformation."""

        started = self._clock()
        t, x, v = symbols("t x v", real=True)
        original = t**2 - x**2
        transformed = t**2 - (x + v * t) ** 2
        residual = factor(transformed - original)
        assignment = {t: Rational(1), x: Rational(0), v: Rational(1, 2)}
        original_value = simplify(original.subs(assignment))
        transformed_value = simplify(transformed.subs(assignment))
        residual_value = simplify(residual.subs(assignment))
        valid = residual_value != 0 and transformed_value != original_value
        finished = self._clock()

        return EvidenceResult(
            result_id="math01-sympy-incorrect-transform-counterexample-v1",
            claim_id=claim.claim_id,
            claim_version=claim.version,
            claim_fingerprint=claim.fingerprint,
            system=self.system,
            status=(
                EvidenceStatus.REFUTED_BY_VALID_COUNTEREXAMPLE
                if valid
                else EvidenceStatus.INCONCLUSIVE
            ),
            execution_status=(ExecutionStatus.SUCCEEDED if valid else ExecutionStatus.FAILED),
            execution_mode=ExecutionMode.ACTUAL,
            summary=(
                "The exact assignment t=1, x=0, v=1/2 violates interval preservation."
                if valid
                else "The proposed assignment did not validate as a counterexample."
            ),
            encoded_domain="real t, x, v with |v| < 1 and c = 1",
            assumption_ids=tuple(item.assumption_id for item in claim.assumptions),
            tool_version=sympy.__version__,
            command=("math-engine", "math01", "run"),
            started_at=started,
            finished_at=finished,
            inputs={
                "t_prime": "t",
                "x_prime": "x+v*t",
                "candidate_assignment": {"t": "1", "x": "0", "v": "1/2"},
            },
            outputs={
                "general_residual": str(residual),
                "original_interval": str(original_value),
                "transformed_interval": str(transformed_value),
                "residual": str(residual_value),
            },
            counterexample=(
                Counterexample(
                    assignment={"t": "1", "x": "0", "v": "1/2"},
                    expected_expression=f"t^2-x^2 = {original_value}",
                    actual_expression=f"t'^2-x'^2 = {transformed_value}",
                    residual=str(residual_value),
                    validation="Exact SymPy rational substitution; residual is non-zero.",
                )
                if valid
                else None
            ),
            limitations=(
                "One counterexample refutes this universal transformation claim only; it says "
                "nothing against the actual Lorentz transformation.",
            ),
            artifact_paths=("experiments/relativity/special/incorrect-transform.claim.json",),
        )

    def verify_pythagorean_coordinate(self, claim: Claim) -> EvidenceResult:
        """Establish the exact coordinate residual and the orthogonality corollary."""

        started = self._clock()
        a_x, a_y, b_x, b_y, c_x, c_y = symbols("a_x a_y b_x b_y c_x c_y", real=True)
        dot = (b_x - a_x) * (c_x - a_x) + (b_y - a_y) * (c_y - a_y)
        ab2 = (b_x - a_x) ** 2 + (b_y - a_y) ** 2
        ac2 = (c_x - a_x) ** 2 + (c_y - a_y) ** 2
        bc2 = (c_x - b_x) ** 2 + (c_y - b_y) ** 2
        residual = bc2 - ab2 - ac2
        residual_identity = expand(residual + 2 * dot)
        orthogonal_residual = expand((residual + 2 * dot).subs(dot, 0))
        succeeded = residual_identity == 0 and orthogonal_residual == 0
        finished = self._clock()
        return EvidenceResult(
            result_id="p6-sympy-coordinate-residual-v1",
            claim_id=claim.claim_id,
            claim_version=claim.version,
            claim_fingerprint=claim.fingerprint,
            system=self.system,
            status=(
                EvidenceStatus.COMPUTATION_VERIFIED_WITHIN_DOMAIN
                if succeeded
                else EvidenceStatus.INCONCLUSIVE
            ),
            execution_status=(ExecutionStatus.SUCCEEDED if succeeded else ExecutionStatus.FAILED),
            execution_mode=ExecutionMode.ACTUAL,
            summary=(
                "SymPy expanded the coordinate residual to -2*dot and to zero "
                "under the explicit orthogonality hypothesis."
                if succeeded
                else "SymPy did not establish the encoded coordinate residual."
            ),
            encoded_domain="six real Cartesian coordinates; one length unit",
            assumption_ids=tuple(item.assumption_id for item in claim.assumptions),
            tool_version=sympy.__version__,
            command=("math-engine", "case", "run"),
            started_at=started,
            finished_at=finished,
            inputs={
                "dot": "(b_x-a_x)*(c_x-a_x)+(b_y-a_y)*(c_y-a_y)",
                "ab2": "(b_x-a_x)^2+(b_y-a_y)^2",
                "ac2": "(c_x-a_x)^2+(c_y-a_y)^2",
                "bc2": "(c_x-b_x)^2+(c_y-b_y)^2",
                "orthogonality_hypothesis": "dot = 0",
            },
            outputs={
                "dot": str(dot),
                "ab2": str(ab2),
                "ac2": str(ac2),
                "bc2": str(bc2),
                "residual": str(residual),
                "residual_plus_two_dot_expanded": str(residual_identity),
                "residual_under_orthogonality": str(orthogonal_residual),
                "residual_identity_verified": residual_identity == 0,
                "orthogonality_corollary_verified": orthogonal_residual == 0,
            },
            limitations=(
                "SymPy computation is not a theorem-prover kernel result.",
                "The result addresses the exact polynomial encoding, not the "
                "historical source claim.",
            ),
            artifact_paths=(
                "experiments/external/euclid-i47/reconstruction/pythagorean-coordinate.claim.json",
            ),
        )

    def refute_pythagorean_all_triangles(self, claim: Claim) -> EvidenceResult:
        """Validate the fixed counterexample to the no-orthogonality claim."""

        started = self._clock()
        assignment = {
            "a_x": Rational(0),
            "a_y": Rational(0),
            "b_x": Rational(1),
            "b_y": Rational(0),
            "c_x": Rational(1),
            "c_y": Rational(1),
        }
        a_x, a_y, b_x, b_y, c_x, c_y = symbols("a_x a_y b_x b_y c_x c_y", real=True)
        dot = (b_x - a_x) * (c_x - a_x) + (b_y - a_y) * (c_y - a_y)
        ab2 = (b_x - a_x) ** 2 + (b_y - a_y) ** 2
        ac2 = (c_x - a_x) ** 2 + (c_y - a_y) ** 2
        bc2 = (c_x - b_x) ** 2 + (c_y - b_y) ** 2
        residual = bc2 - ab2 - ac2
        values = {
            a_x: Rational(0),
            a_y: Rational(0),
            b_x: Rational(1),
            b_y: Rational(0),
            c_x: Rational(1),
            c_y: Rational(1),
        }
        dot_value = simplify(dot.subs(values))
        left_value = simplify(bc2.subs(values))
        right_value = simplify(ab2.subs(values) + ac2.subs(values))
        residual_value = simplify(residual.subs(values))
        valid = dot_value == 1 and left_value == 1 and right_value == 3 and residual_value == -2
        finished = self._clock()
        return EvidenceResult(
            result_id="p6-sympy-false-witness-v1",
            claim_id=claim.claim_id,
            claim_version=claim.version,
            claim_fingerprint=claim.fingerprint,
            system=self.system,
            status=(
                EvidenceStatus.REFUTED_BY_VALID_COUNTEREXAMPLE
                if valid
                else EvidenceStatus.INCONCLUSIVE
            ),
            execution_status=(ExecutionStatus.SUCCEEDED if valid else ExecutionStatus.FAILED),
            execution_mode=ExecutionMode.ACTUAL,
            summary=(
                "The exact assignment A=(0,0), B=(1,0), C=(1,1) gives "
                "residual -2 without the orthogonality hypothesis."
                if valid
                else "The fixed assignment did not validate as a counterexample."
            ),
            encoded_domain="six real Cartesian coordinates; same length unit",
            assumption_ids=tuple(item.assumption_id for item in claim.assumptions),
            tool_version=sympy.__version__,
            command=("math-engine", "case", "run"),
            started_at=started,
            finished_at=finished,
            inputs={
                "witness": {
                    "a_x": "0",
                    "a_y": "0",
                    "b_x": "1",
                    "b_y": "0",
                    "c_x": "1",
                    "c_y": "1",
                },
                "residual_convention": "d2(B,C) - d2(A,B) - d2(A,C)",
            },
            outputs={
                "dot_at_witness": str(dot_value),
                "bc2": str(left_value),
                "ab2_plus_ac2": str(right_value),
                "residual": str(residual_value),
                "counterexample_valid": valid,
            },
            counterexample=(
                Counterexample(
                    assignment={name: str(value) for name, value in assignment.items()},
                    expected_expression=f"d2(B,C) = d2(A,B)+d2(A,C) = {right_value}",
                    actual_expression=f"d2(B,C) = {left_value}",
                    residual=str(residual_value),
                    validation=(
                        "Exact SymPy rational substitution; residual is non-zero and "
                        "the orthogonality hypothesis is absent."
                    ),
                )
                if valid
                else None
            ),
            limitations=(
                "The counterexample refutes only the exact no-orthogonality claim.",
                "It is not a claim about any historical source theorem.",
            ),
            artifact_paths=(
                "experiments/external/euclid-i47/reconstruction/pythagorean-all-triangles.claim.json",
            ),
        )

    def verify_repair_conclusion_identity(self, claim: Claim) -> EvidenceResult:
        """Candidate B: verify the corrected universal identity exactly."""

        started = self._clock()
        a_x, a_y, b_x, b_y, c_x, c_y = symbols("a_x a_y b_x b_y c_x c_y", real=True)
        dot = (b_x - a_x) * (c_x - a_x) + (b_y - a_y) * (c_y - a_y)
        ab2 = (b_x - a_x) ** 2 + (b_y - a_y) ** 2
        ac2 = (c_x - a_x) ** 2 + (c_y - a_y) ** 2
        bc2 = (c_x - b_x) ** 2 + (c_y - b_y) ** 2
        corrected = bc2 - (ab2 + ac2 - 2 * dot)
        expanded = expand(corrected)
        seed = {
            a_x: Rational(0),
            a_y: Rational(0),
            b_x: Rational(1),
            b_y: Rational(0),
            c_x: Rational(1),
            c_y: Rational(1),
        }
        seed_dot = simplify(dot.subs(seed))
        seed_residual = simplify(corrected.subs(seed))
        succeeded = expanded == 0 and seed_dot == 1 and seed_residual == 0
        finished = self._clock()
        return EvidenceResult(
            result_id="p7-sympy-repair-conclusion-v1",
            claim_id=claim.claim_id,
            claim_version=claim.version,
            claim_fingerprint=claim.fingerprint,
            system=self.system,
            status=(
                EvidenceStatus.COMPUTATION_VERIFIED_WITHIN_DOMAIN
                if succeeded
                else EvidenceStatus.INCONCLUSIVE
            ),
            execution_status=(ExecutionStatus.SUCCEEDED if succeeded else ExecutionStatus.FAILED),
            execution_mode=ExecutionMode.ACTUAL,
            summary=(
                "SymPy expanded the corrected residual to zero and verified the "
                "P6 seed witness against the corrected identity."
                if succeeded
                else "SymPy did not establish the corrected identity."
            ),
            encoded_domain="six real Cartesian coordinates; exact polynomial domain",
            assumption_ids=tuple(item.assumption_id for item in claim.assumptions),
            tool_version=sympy.__version__,
            command=("math-engine", "case", "run"),
            started_at=started,
            finished_at=finished,
            inputs={
                "dot": "(b_x-a_x)*(c_x-a_x)+(b_y-a_y)*(c_y-a_y)",
                "corrected": ("d2(B,C) - (d2(A,B) + d2(A,C) - 2*dot)"),
                "seed_witness": {
                    "a_x": "0",
                    "a_y": "0",
                    "b_x": "1",
                    "b_y": "0",
                    "c_x": "1",
                    "c_y": "1",
                },
            },
            outputs={
                "dot": str(dot),
                "corrected_residual": str(corrected),
                "corrected_expanded": str(expanded),
                "seed_dot": str(seed_dot),
                "seed_residual": str(seed_residual),
                "identity_verified": expanded == 0,
                "seed_satisfies_corrected_identity": seed_residual == 0,
            },
            limitations=(
                "SymPy computation is not a theorem-prover kernel result.",
                "The seed witness demonstrates one model, not universal non-vacuity.",
            ),
            artifact_paths=(
                "experiments/repairs/pythagorean-negative-control/candidate-claims/candidate-conclusion.claim.json",
            ),
        )

    def verify_repair_assumption_witness(self, claim: Claim) -> EvidenceResult:
        """Candidate A: verify an exact nondegenerate orthogonality witness."""

        started = self._clock()
        a_x, a_y, b_x, b_y, c_x, c_y = symbols("a_x a_y b_x b_y c_x c_y", real=True)
        dot = (b_x - a_x) * (c_x - a_x) + (b_y - a_y) * (c_y - a_y)
        ab2 = (b_x - a_x) ** 2 + (b_y - a_y) ** 2
        ac2 = (c_x - a_x) ** 2 + (c_y - a_y) ** 2
        bc2 = (c_x - b_x) ** 2 + (c_y - b_y) ** 2
        residual = bc2 - ab2 - ac2
        witness = {
            a_x: Rational(0),
            a_y: Rational(0),
            b_x: Rational(1),
            b_y: Rational(0),
            c_x: Rational(0),
            c_y: Rational(1),
        }
        dot_value = simplify(dot.subs(witness))
        residual_value = simplify(residual.subs(witness))
        bc_value = simplify(bc2.subs(witness))
        sum_value = simplify((ab2 + ac2).subs(witness))
        succeeded = dot_value == 0 and residual_value == 0 and bc_value == 2
        finished = self._clock()
        return EvidenceResult(
            result_id="p7-sympy-assumption-witness-v1",
            claim_id=claim.claim_id,
            claim_version=claim.version,
            claim_fingerprint=claim.fingerprint,
            system=self.system,
            status=(
                EvidenceStatus.COMPUTATION_VERIFIED_WITHIN_DOMAIN
                if succeeded
                else EvidenceStatus.INCONCLUSIVE
            ),
            execution_status=(ExecutionStatus.SUCCEEDED if succeeded else ExecutionStatus.FAILED),
            execution_mode=ExecutionMode.ACTUAL,
            summary=(
                "SymPy verified the exact orthogonality witness A=(0,0), B=(1,0), C=(0,1)."
                if succeeded
                else "SymPy did not validate the orthogonality witness."
            ),
            encoded_domain="six real Cartesian coordinates; exact witness",
            assumption_ids=tuple(item.assumption_id for item in claim.assumptions),
            tool_version=sympy.__version__,
            command=("math-engine", "case", "run"),
            started_at=started,
            finished_at=finished,
            inputs={
                "witness": {
                    "a_x": "0",
                    "a_y": "0",
                    "b_x": "1",
                    "b_y": "0",
                    "c_x": "0",
                    "c_y": "1",
                }
            },
            outputs={
                "dot": str(dot_value),
                "bc2": str(bc_value),
                "ab2_plus_ac2": str(sum_value),
                "residual": str(residual_value),
                "nondegenerate": True,
            },
            limitations=(
                "One witness establishes only that the encoded premise is satisfiable.",
                "It does not establish broad meaningfulness or historical intent.",
            ),
            artifact_paths=(
                "experiments/external/euclid-i47/reconstruction/pythagorean-coordinate.claim.json",
            ),
        )

    def verify_repair_overfit_witness(self, claim: Claim) -> EvidenceResult:
        """Validate the second witness that defeats a one-witness exclusion."""

        started = self._clock()
        a_x, a_y, b_x, b_y, c_x, c_y = symbols("a_x a_y b_x b_y c_x c_y", real=True)
        dot = (b_x - a_x) * (c_x - a_x) + (b_y - a_y) * (c_y - a_y)
        ab2 = (b_x - a_x) ** 2 + (b_y - a_y) ** 2
        ac2 = (c_x - a_x) ** 2 + (c_y - a_y) ** 2
        bc2 = (c_x - b_x) ** 2 + (c_y - b_y) ** 2
        residual = bc2 - ab2 - ac2
        condition = (dot - 1) ** 2
        first = {
            a_x: Rational(0),
            a_y: Rational(0),
            b_x: Rational(1),
            b_y: Rational(0),
            c_x: Rational(1),
            c_y: Rational(1),
        }
        second = {
            a_x: Rational(0),
            a_y: Rational(0),
            b_x: Rational(1),
            b_y: Rational(0),
            c_x: Rational(2),
            c_y: Rational(1),
        }
        first_dot = simplify(dot.subs(first))
        first_condition = simplify(condition.subs(first))
        first_residual = simplify(residual.subs(first))
        second_dot = simplify(dot.subs(second))
        second_condition = simplify(condition.subs(second))
        second_residual = simplify(residual.subs(second))
        valid = (
            first_condition <= 0
            and second_condition > 0
            and first_residual == -2
            and second_dot == 2
            and second_residual == -4
        )
        finished = self._clock()
        return EvidenceResult(
            result_id="p7-sympy-overfit-witness-v1",
            claim_id=claim.claim_id,
            claim_version=claim.version,
            claim_fingerprint=claim.fingerprint,
            system=self.system,
            status=(
                EvidenceStatus.REFUTED_BY_VALID_COUNTEREXAMPLE
                if valid
                else EvidenceStatus.INCONCLUSIVE
            ),
            execution_status=(ExecutionStatus.SUCCEEDED if valid else ExecutionStatus.FAILED),
            execution_mode=ExecutionMode.ACTUAL,
            summary=(
                "The dot != 1 patch excludes the seed witness but the second "
                "witness has dot 2 and residual -4."
                if valid
                else "The overfitting control did not validate."
            ),
            encoded_domain="exact rational witnesses under 0 < (dot - 1)^2",
            assumption_ids=tuple(item.assumption_id for item in claim.assumptions),
            tool_version=sympy.__version__,
            command=("math-engine", "case", "run"),
            started_at=started,
            finished_at=finished,
            inputs={
                "excluded_condition": "0 < (dot - 1)^2",
                "first_witness": {str(name): str(value) for name, value in first.items()},
                "second_witness": {str(name): str(value) for name, value in second.items()},
            },
            outputs={
                "first_dot": str(first_dot),
                "first_condition_value": str(first_condition),
                "first_residual": str(first_residual),
                "second_dot": str(second_dot),
                "second_condition_value": str(second_condition),
                "second_residual": str(second_residual),
                "patch_removes_seed_only": valid,
            },
            counterexample=(
                Counterexample(
                    assignment={str(name): str(value) for name, value in second.items()},
                    expected_expression="d2(B,C) = d2(A,B)+d2(A,C)",
                    actual_expression=f"d2(B,C) = {bc2.subs(second)}",
                    residual=str(second_residual),
                    validation=(
                        "Exact SymPy rational substitution; the second witness "
                        "satisfies the patch condition and refutes the conclusion."
                    ),
                )
                if valid
                else None
            ),
            limitations=(
                "This refutes the exact one-witness exclusion patch.",
                "It does not select another repair.",
            ),
            artifact_paths=(
                "experiments/repairs/pythagorean-negative-control/candidate-claims/candidate-overfit.claim.json",
            ),
        )
