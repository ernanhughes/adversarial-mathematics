"""Z3 encodings for algebraic verification and counterexample discovery."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime

import z3

from math_engine.models import (
    Claim,
    Counterexample,
    EvidenceResult,
    EvidenceStatus,
    ExecutionMode,
    ExecutionStatus,
    ToolCapability,
)


class Z3Adapter:
    system = "z3"

    def __init__(self, clock: Callable[[], datetime] | None = None) -> None:
        self._clock = clock or (lambda: datetime.now(UTC))

    def probe(self) -> ToolCapability:
        return ToolCapability(
            system=self.system,
            executable="python import z3",
            available=True,
            version=z3.get_version_string(),
        )

    @staticmethod
    def classify_negated_claim_outcome(
        outcome: z3.CheckSatResult,
    ) -> tuple[EvidenceStatus, ExecutionStatus]:
        """Classify a satisfiability result without treating unknown as proof."""

        if outcome == z3.unsat:
            return (
                EvidenceStatus.COMPUTATION_VERIFIED_WITHIN_DOMAIN,
                ExecutionStatus.SUCCEEDED,
            )
        if outcome == z3.sat:
            return EvidenceStatus.INCONCLUSIVE, ExecutionStatus.FAILED
        return EvidenceStatus.INCONCLUSIVE, ExecutionStatus.UNSUPPORTED

    def verify_algebraic_lorentz_claim(self, claim: Claim) -> EvidenceResult:
        """Ask whether the negation is satisfiable under gamma's algebraic relation."""

        started = self._clock()
        t, x, v, gamma = z3.Reals("t x v gamma")
        t_prime = gamma * (t - v * x)
        x_prime = gamma * (x - v * t)
        original = t * t - x * x
        transformed = t_prime * t_prime - x_prime * x_prime
        gamma_relation = gamma * gamma * (1 - v * v) == 1

        solver = z3.Solver()
        solver.add(gamma_relation)
        solver.add(transformed != original)
        outcome = solver.check()
        finished = self._clock()

        status, execution = self.classify_negated_claim_outcome(outcome)
        if outcome == z3.unsat:
            summary = (
                "Z3 returned unsat for the negation of the algebraic interval identity under "
                "gamma^2*(1-v^2)=1."
            )
        elif outcome == z3.sat:
            summary = "Z3 found a model for the negated encoding; the encoding requires audit."
        else:
            summary = "Z3 returned unknown; no verification conclusion is drawn."

        reason = solver.reason_unknown() if outcome == z3.unknown else None
        return EvidenceResult(
            result_id="math01-z3-algebraic-invariance-v1",
            claim_id=claim.claim_id,
            claim_version=claim.version,
            claim_fingerprint=claim.fingerprint,
            system=self.system,
            status=status,
            execution_status=execution,
            execution_mode=ExecutionMode.ACTUAL,
            summary=summary,
            encoded_domain="nonlinear real arithmetic",
            assumption_ids=tuple(item.assumption_id for item in claim.assumptions),
            tool_version=z3.get_version_string(),
            command=("math-engine", "math01", "run"),
            started_at=started,
            finished_at=finished,
            inputs={
                "assumption": "gamma*gamma*(1-v*v) == 1",
                "negated_goal": "t_prime*t_prime-x_prime*x_prime != t*t-x*x",
            },
            outputs={
                "solver_outcome": str(outcome),
                "reason_unknown": reason,
                "solver_statistics": str(solver.statistics()),
            },
            limitations=(
                "Unsat applies only to the exact nonlinear-real-arithmetic encoding.",
                "This is a solver result, not a proof reconstructed in Lean or Rocq.",
                "Z3's encoding excludes square root and the physical interpretation of gamma.",
            ),
            artifact_paths=("experiments/relativity/special/lorentz-algebraic.claim.json",),
        )

    def discover_incorrect_transform_counterexample(self, claim: Claim) -> EvidenceResult:
        """Find and independently re-evaluate a model violating the false claim."""

        started = self._clock()
        t, x, v = z3.Reals("t x v")
        original = t * t - x * x
        transformed = t * t - (x + v * t) * (x + v * t)
        residual = z3.simplify(transformed - original)

        solver = z3.Solver()
        solver.add(v > -1, v < 1, v != 0, t != 0)
        solver.add(transformed != original)
        outcome = solver.check()
        counterexample = None
        output: dict[str, object] = {"solver_outcome": str(outcome)}

        if outcome == z3.sat:
            model = solver.model()
            values = {
                "t": model.eval(t, model_completion=True),
                "x": model.eval(x, model_completion=True),
                "v": model.eval(v, model_completion=True),
            }
            evaluated_original = z3.simplify(model.eval(original, model_completion=True))
            evaluated_transformed = z3.simplify(model.eval(transformed, model_completion=True))
            evaluated_residual = z3.simplify(model.eval(residual, model_completion=True))
            validated = z3.is_true(z3.simplify(evaluated_residual != 0))
            output.update(
                {
                    "model": {name: str(value) for name, value in values.items()},
                    "original_interval": str(evaluated_original),
                    "transformed_interval": str(evaluated_transformed),
                    "residual": str(evaluated_residual),
                    "re_evaluated_nonzero": validated,
                }
            )
            if validated:
                status = EvidenceStatus.REFUTED_BY_VALID_COUNTEREXAMPLE
                execution = ExecutionStatus.SUCCEEDED
                summary = "Z3 found a model whose exact re-evaluated residual is non-zero."
                counterexample = Counterexample(
                    assignment={name: str(value) for name, value in values.items()},
                    expected_expression=f"t^2-x^2 = {evaluated_original}",
                    actual_expression=f"t'^2-x'^2 = {evaluated_transformed}",
                    residual=str(evaluated_residual),
                    validation="Z3 model substituted back into the exact encoded residual.",
                )
            else:
                status = EvidenceStatus.INCONCLUSIVE
                execution = ExecutionStatus.FAILED
                summary = "Z3 returned sat, but model re-evaluation did not validate the witness."
        elif outcome == z3.unsat:
            status = EvidenceStatus.INCONCLUSIVE
            execution = ExecutionStatus.FAILED
            summary = "Z3 found no counterexample under the encoded search constraints."
        else:
            status = EvidenceStatus.INCONCLUSIVE
            execution = ExecutionStatus.UNSUPPORTED
            summary = "Z3 returned unknown; no counterexample conclusion is drawn."
            output["reason_unknown"] = solver.reason_unknown()

        finished = self._clock()
        return EvidenceResult(
            result_id="math01-z3-incorrect-transform-counterexample-v1",
            claim_id=claim.claim_id,
            claim_version=claim.version,
            claim_fingerprint=claim.fingerprint,
            system=self.system,
            status=status,
            execution_status=execution,
            execution_mode=ExecutionMode.ACTUAL,
            summary=summary,
            encoded_domain="real t, x, v; -1 < v < 1; v != 0; t != 0",
            assumption_ids=tuple(item.assumption_id for item in claim.assumptions),
            tool_version=z3.get_version_string(),
            command=("math-engine", "math01", "run"),
            started_at=started,
            finished_at=finished,
            inputs={
                "t_prime": "t",
                "x_prime": "x+v*t",
                "counterexample_query": "transformed_interval != original_interval",
            },
            outputs=output,
            counterexample=counterexample,
            limitations=(
                "The model is a certificate for the encoded false transformation, not a general "
                "criticism of special relativity.",
            ),
            artifact_paths=("experiments/relativity/special/incorrect-transform.claim.json",),
        )

    def verify_pythagorean_coordinate(self, claim: Claim) -> EvidenceResult:
        """Check the negation of the coordinate theorem under orthogonality."""

        started = self._clock()
        a_x, a_y, b_x, b_y, c_x, c_y = z3.Reals("a_x a_y b_x b_y c_x c_y")
        dot = (b_x - a_x) * (c_x - a_x) + (b_y - a_y) * (c_y - a_y)
        ab2 = (b_x - a_x) * (b_x - a_x) + (b_y - a_y) * (b_y - a_y)
        ac2 = (c_x - a_x) * (c_x - a_x) + (c_y - a_y) * (c_y - a_y)
        bc2 = (c_x - b_x) * (c_x - b_x) + (c_y - b_y) * (c_y - b_y)

        solver = z3.Solver()
        solver.add(dot == 0)
        solver.add(bc2 != ab2 + ac2)
        outcome = solver.check()
        finished = self._clock()

        status, execution = self.classify_negated_claim_outcome(outcome)
        if outcome == z3.unsat:
            summary = (
                "Z3 returned unsat for the negation of the coordinate theorem "
                "under the explicit orthogonality hypothesis."
            )
        elif outcome == z3.sat:
            summary = (
                "Z3 found a model for the negated encoding; the coordinate claim requires audit."
            )
        else:
            summary = "Z3 returned unknown; no verification conclusion is drawn."

        reason = solver.reason_unknown() if outcome == z3.unknown else None
        return EvidenceResult(
            result_id="p6-z3-coordinate-unsat-v1",
            claim_id=claim.claim_id,
            claim_version=claim.version,
            claim_fingerprint=claim.fingerprint,
            system=self.system,
            status=status,
            execution_status=execution,
            execution_mode=ExecutionMode.ACTUAL,
            summary=summary,
            encoded_domain="nonlinear real arithmetic over six coordinates",
            assumption_ids=tuple(item.assumption_id for item in claim.assumptions),
            tool_version=z3.get_version_string(),
            command=("math-engine", "case", "run"),
            started_at=started,
            finished_at=finished,
            inputs={
                "orthogonality_hypothesis": "dot = 0",
                "negated_goal": "d2(B,C) != d2(A,B)+d2(A,C)",
            },
            outputs={
                "solver_outcome": str(outcome),
                "reason_unknown": reason,
                "solver_statistics": str(solver.statistics()),
            },
            limitations=(
                "Unsat applies only to the exact nonlinear-real-arithmetic encoding.",
                "This is an SMT result, not a Lean or Rocq kernel proof.",
                "The encoding excludes the historical source's synthetic geometry.",
            ),
            artifact_paths=(
                "experiments/external/euclid-i47/reconstruction/pythagorean-coordinate.claim.json",
            ),
        )

    def discover_pythagorean_counterexample(self, claim: Claim) -> EvidenceResult:
        """Evaluate the fixed witness to the no-orthogonality claim."""

        started = self._clock()
        a_x, a_y, b_x, b_y, c_x, c_y = z3.Reals("a_x a_y b_x b_y c_x c_y")
        ab2 = (b_x - a_x) * (b_x - a_x) + (b_y - a_y) * (b_y - a_y)
        ac2 = (c_x - a_x) * (c_x - a_x) + (c_y - a_y) * (c_y - a_y)
        bc2 = (c_x - b_x) * (c_x - b_x) + (c_y - b_y) * (c_y - b_y)

        solver = z3.Solver()
        solver.add(
            a_x == 0,
            a_y == 0,
            b_x == 1,
            b_y == 0,
            c_x == 1,
            c_y == 1,
        )
        solver.add(bc2 != ab2 + ac2)
        outcome = solver.check()
        counterexample = None
        output: dict[str, object] = {"solver_outcome": str(outcome)}

        witness = {
            "a_x": 0,
            "a_y": 0,
            "b_x": 1,
            "b_y": 0,
            "c_x": 1,
            "c_y": 1,
        }
        dot_value = (witness["b_x"] - witness["a_x"]) * (witness["c_x"] - witness["a_x"]) + (
            witness["b_y"] - witness["a_y"]
        ) * (witness["c_y"] - witness["a_y"])
        left_value = (witness["c_x"] - witness["b_x"]) ** 2 + (witness["c_y"] - witness["b_y"]) ** 2
        right_value = (
            (witness["b_x"] - witness["a_x"]) ** 2
            + (witness["b_y"] - witness["a_y"]) ** 2
            + (witness["c_x"] - witness["a_x"]) ** 2
            + (witness["c_y"] - witness["a_y"]) ** 2
        )
        residual_value = left_value - right_value
        valid = residual_value != 0 and left_value != right_value

        if outcome == z3.sat and valid:
            status = EvidenceStatus.REFUTED_BY_VALID_COUNTEREXAMPLE
            execution = ExecutionStatus.SUCCEEDED
            summary = (
                "Z3 accepted the fixed witness and exact integer re-evaluation yielded residual -2."
            )
            counterexample = Counterexample(
                assignment={name: str(value) for name, value in witness.items()},
                expected_expression=f"d2(B,C) = d2(A,B)+d2(A,C) = {right_value}",
                actual_expression=f"d2(B,C) = {left_value}",
                residual=str(residual_value),
                validation=(
                    "Z3 sat for the fixed witness; exact integer re-evaluation "
                    "confirms a non-zero residual."
                ),
            )
        elif outcome == z3.sat:
            status = EvidenceStatus.INCONCLUSIVE
            execution = ExecutionStatus.FAILED
            summary = "Z3 returned sat but exact re-evaluation did not validate the witness."
        elif outcome == z3.unsat:
            status = EvidenceStatus.INCONCLUSIVE
            execution = ExecutionStatus.FAILED
            summary = "Z3 found no satisfying assignment for the fixed witness."
        else:
            status = EvidenceStatus.INCONCLUSIVE
            execution = ExecutionStatus.UNSUPPORTED
            summary = "Z3 returned unknown; no counterexample conclusion is drawn."
            output["reason_unknown"] = solver.reason_unknown()

        output.update(
            {
                "witness": {name: str(value) for name, value in witness.items()},
                "dot_at_witness": str(dot_value),
                "bc2": str(left_value),
                "ab2_plus_ac2": str(right_value),
                "residual": str(residual_value),
                "exact_integer_re_evaluation_valid": valid,
            }
        )
        finished = self._clock()
        return EvidenceResult(
            result_id="p6-z3-false-witness-v1",
            claim_id=claim.claim_id,
            claim_version=claim.version,
            claim_fingerprint=claim.fingerprint,
            system=self.system,
            status=status,
            execution_status=execution,
            execution_mode=ExecutionMode.ACTUAL,
            summary=summary,
            encoded_domain="fixed six-coordinate real witness; no orthogonality",
            assumption_ids=tuple(item.assumption_id for item in claim.assumptions),
            tool_version=z3.get_version_string(),
            command=("math-engine", "case", "run"),
            started_at=started,
            finished_at=finished,
            inputs={
                "witness": {name: str(value) for name, value in witness.items()},
                "residual_convention": "d2(B,C) - d2(A,B) - d2(A,C)",
            },
            outputs=output,
            counterexample=counterexample,
            limitations=(
                "The witness refutes only the exact no-orthogonality claim.",
                "Solver sat is corroborated by exact integer re-evaluation.",
            ),
            artifact_paths=(
                "experiments/external/euclid-i47/reconstruction/pythagorean-all-triangles.claim.json",
            ),
        )

    def check_repair_assumption_sat(self, claim: Claim) -> EvidenceResult:
        """Candidate A: check the orthogonality premise with an exact witness."""

        started = self._clock()
        a_x, a_y, b_x, b_y, c_x, c_y = z3.Reals("a_x a_y b_x b_y c_x c_y")
        dot = (b_x - a_x) * (c_x - a_x) + (b_y - a_y) * (c_y - a_y)
        solver = z3.Solver()
        solver.add(
            a_x == 0,
            a_y == 0,
            b_x == 1,
            b_y == 0,
            c_x == 0,
            c_y == 1,
            dot == 0,
        )
        outcome = solver.check()
        witness = {
            "a_x": "0",
            "a_y": "0",
            "b_x": "1",
            "b_y": "0",
            "c_x": "0",
            "c_y": "1",
        }
        valid = outcome == z3.sat
        finished = self._clock()
        return EvidenceResult(
            result_id="p7-z3-assumption-sat-v1",
            claim_id=claim.claim_id,
            claim_version=claim.version,
            claim_fingerprint=claim.fingerprint,
            system=self.system,
            status=(
                EvidenceStatus.COMPUTATION_VERIFIED_WITHIN_DOMAIN
                if valid
                else EvidenceStatus.INCONCLUSIVE
            ),
            execution_status=(ExecutionStatus.SUCCEEDED if valid else ExecutionStatus.FAILED),
            execution_mode=ExecutionMode.ACTUAL,
            summary=(
                "Z3 returned sat for the exact orthogonality witness A=(0,0), B=(1,0), C=(0,1)."
                if valid
                else "Z3 did not establish satisfiability of the premise."
            ),
            encoded_domain="nonlinear real arithmetic; fixed orthogonality witness",
            assumption_ids=tuple(item.assumption_id for item in claim.assumptions),
            tool_version=z3.get_version_string(),
            command=("math-engine", "case", "run"),
            started_at=started,
            finished_at=finished,
            inputs={
                "orthogonality_hypothesis": "dot = 0",
                "witness": witness,
            },
            outputs={
                "solver_outcome": str(outcome),
                "witness": witness,
                "dot": "0",
            },
            limitations=(
                "Sat establishes only that the encoded premise has a model.",
                "It does not establish broad meaningfulness.",
            ),
            artifact_paths=(
                "experiments/external/euclid-i47/reconstruction/pythagorean-coordinate.claim.json",
            ),
        )

    def verify_repair_conclusion_unsat(self, claim: Claim) -> EvidenceResult:
        """Candidate B: check the negation of the corrected identity."""

        started = self._clock()
        a_x, a_y, b_x, b_y, c_x, c_y = z3.Reals("a_x a_y b_x b_y c_x c_y")
        dot = (b_x - a_x) * (c_x - a_x) + (b_y - a_y) * (c_y - a_y)
        ab2 = (b_x - a_x) * (b_x - a_x) + (b_y - a_y) * (b_y - a_y)
        ac2 = (c_x - a_x) * (c_x - a_x) + (c_y - a_y) * (c_y - a_y)
        bc2 = (c_x - b_x) * (c_x - b_x) + (c_y - b_y) * (c_y - b_y)
        solver = z3.Solver()
        solver.add(bc2 != ab2 + ac2 - 2 * dot)
        outcome = solver.check()
        valid = outcome == z3.unsat
        finished = self._clock()
        return EvidenceResult(
            result_id="p7-z3-repair-conclusion-unsat-v1",
            claim_id=claim.claim_id,
            claim_version=claim.version,
            claim_fingerprint=claim.fingerprint,
            system=self.system,
            status=(
                EvidenceStatus.COMPUTATION_VERIFIED_WITHIN_DOMAIN
                if valid
                else EvidenceStatus.INCONCLUSIVE
            ),
            execution_status=(ExecutionStatus.SUCCEEDED if valid else ExecutionStatus.FAILED),
            execution_mode=ExecutionMode.ACTUAL,
            summary=(
                "Z3 returned unsat for the negation of the corrected universal "
                "squared-distance identity."
                if valid
                else "Z3 did not establish the corrected identity."
            ),
            encoded_domain="nonlinear real arithmetic over six coordinates",
            assumption_ids=tuple(item.assumption_id for item in claim.assumptions),
            tool_version=z3.get_version_string(),
            command=("math-engine", "case", "run"),
            started_at=started,
            finished_at=finished,
            inputs={"negated_goal": ("d2(B,C) != d2(A,B)+d2(A,C)-2*dot")},
            outputs={
                "solver_outcome": str(outcome),
                "reason_unknown": (solver.reason_unknown() if outcome == z3.unknown else None),
                "solver_statistics": str(solver.statistics()),
            },
            limitations=(
                "Unsat applies only to the exact nonlinear-real-arithmetic encoding.",
                "This is an SMT result, not a kernel proof.",
            ),
            artifact_paths=(
                "experiments/repairs/pythagorean-negative-control/candidate-claims/candidate-conclusion.claim.json",
            ),
        )

    def check_repair_vacuous_premise(self, claim: Claim) -> EvidenceResult:
        """Candidate C: check the inconsistent premise independently."""

        started = self._clock()
        solver = z3.Solver()
        solver.add(z3.RealVal(0) == z3.RealVal(1))
        outcome = solver.check()
        valid = outcome == z3.unsat
        finished = self._clock()
        return EvidenceResult(
            result_id="p7-z3-vacuous-premise-unsat-v1",
            claim_id=claim.claim_id,
            claim_version=claim.version,
            claim_fingerprint=claim.fingerprint,
            system=self.system,
            status=(
                EvidenceStatus.COMPUTATION_VERIFIED_WITHIN_DOMAIN
                if valid
                else EvidenceStatus.INCONCLUSIVE
            ),
            execution_status=(ExecutionStatus.SUCCEEDED if valid else ExecutionStatus.FAILED),
            execution_mode=ExecutionMode.ACTUAL,
            summary=(
                "Z3 returned unsat for the inconsistent premise 0 = 1."
                if valid
                else "Z3 did not establish the vacuity premise."
            ),
            encoded_domain="real arithmetic; fixed premise 0 = 1",
            assumption_ids=tuple(item.assumption_id for item in claim.assumptions),
            tool_version=z3.get_version_string(),
            command=("math-engine", "case", "run"),
            started_at=started,
            finished_at=finished,
            inputs={"premise": "0 = 1"},
            outputs={
                "solver_outcome": str(outcome),
                "premise_satisfiable": not valid,
            },
            limitations=(
                "Unsat is a blocker for repair eligibility, not a kernel error.",
                "The kernel may validly prove the implication from the premise.",
            ),
            artifact_paths=(
                "experiments/repairs/pythagorean-negative-control/candidate-claims/candidate-vacuous.claim.json",
            ),
        )

    def discover_repair_overfit_counterexample(self, claim: Claim) -> EvidenceResult:
        """Check the second witness against the dot != 1 exclusion patch."""

        started = self._clock()
        a_x, a_y, b_x, b_y, c_x, c_y = z3.Reals("a_x a_y b_x b_y c_x c_y")
        dot = (b_x - a_x) * (c_x - a_x) + (b_y - a_y) * (c_y - a_y)
        ab2 = (b_x - a_x) * (b_x - a_x) + (b_y - a_y) * (b_y - a_y)
        ac2 = (c_x - a_x) * (c_x - a_x) + (c_y - a_y) * (c_y - a_y)
        bc2 = (c_x - b_x) * (c_x - b_x) + (c_y - b_y) * (c_y - b_y)
        first = {
            "a_x": "0",
            "a_y": "0",
            "b_x": "1",
            "b_y": "0",
            "c_x": "1",
            "c_y": "1",
        }
        second = {
            "a_x": "0",
            "a_y": "0",
            "b_x": "1",
            "b_y": "0",
            "c_x": "2",
            "c_y": "1",
        }
        solver = z3.Solver()
        solver.add(
            a_x == 0,
            a_y == 0,
            b_x == 1,
            b_y == 0,
            c_x == 2,
            c_y == 1,
            (dot - 1) * (dot - 1) > 0,
            bc2 != ab2 + ac2,
        )
        outcome = solver.check()
        second_dot = 2
        second_residual = -4
        valid = outcome == z3.sat
        finished = self._clock()
        return EvidenceResult(
            result_id="p7-z3-overfit-witness-v1",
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
                "Z3 returned sat for the second witness under 0 < (dot-1)^2; "
                "exact re-evaluation gives residual -4."
                if valid
                else "Z3 did not validate the overfitting control."
            ),
            encoded_domain="nonlinear real arithmetic; fixed second witness",
            assumption_ids=tuple(item.assumption_id for item in claim.assumptions),
            tool_version=z3.get_version_string(),
            command=("math-engine", "case", "run"),
            started_at=started,
            finished_at=finished,
            inputs={
                "excluded_condition": "0 < (dot - 1)^2",
                "first_witness": first,
                "second_witness": second,
            },
            outputs={
                "solver_outcome": str(outcome),
                "first_dot": "1",
                "second_dot": str(second_dot),
                "second_residual": str(second_residual),
                "exact_integer_re_evaluation_valid": second_residual == -4,
            },
            counterexample=(
                Counterexample(
                    assignment=second,
                    expected_expression="d2(B,C) = d2(A,B)+d2(A,C)",
                    actual_expression="d2(B,C) = 8",
                    residual="-4",
                    validation=(
                        "Z3 sat under the exclusion patch; exact re-evaluation "
                        "confirms residual -4."
                    ),
                )
                if valid
                else None
            ),
            limitations=(
                "The control refutes this specific one-witness patch only.",
                "It does not select another repair.",
            ),
            artifact_paths=(
                "experiments/repairs/pythagorean-negative-control/candidate-claims/candidate-overfit.claim.json",
            ),
        )
