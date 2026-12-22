"""Compute P7 repair evaluations from validated evidence."""

from __future__ import annotations

from math_engine.dossiers import ConclusionStatus, ValidationDossier
from math_engine.models import EvidenceStatus, QualificationReport
from math_engine.reconstruction import KernelStatementAudit
from math_engine.repairs import (
    CANDIDATE_A_KEY,
    CANDIDATE_B_KEY,
    CANDIDATE_C_KEY,
    ClaimRepairProposal,
    PremiseSatisfiability,
    RepairComparison,
    RepairComparisonEntry,
    RepairCounterexample,
    RepairDecision,
    RepairEvaluation,
    RepairKernelStatementAudit,
    RepairOverfitControl,
    RepairTargetReference,
)

A_SYMPY = "p7-sympy-assumption-witness-v1"
A_Z3 = "p7-z3-assumption-sat-v1"
B_SYMPY = "p7-sympy-repair-conclusion-v1"
B_Z3 = "p7-z3-repair-conclusion-unsat-v1"
C_Z3 = "p7-z3-vacuous-premise-unsat-v1"
CONTROL_SYMPY = "p7-sympy-overfit-witness-v1"
CONTROL_Z3 = "p7-z3-overfit-witness-v1"
P6_SYMPY_FALSE = "p6-sympy-false-witness-v1"
P6_Z3_FALSE = "p6-z3-false-witness-v1"
P6_Z3_COORDINATE = "p6-z3-coordinate-unsat-v1"


class RepairEvaluationError(ValueError):
    """Raised when repair evidence cannot be reconciled."""


def _result(report: QualificationReport, result_id: str):
    matches = [item for item in report.results if item.result_id == result_id]
    if len(matches) != 1:
        raise RepairEvaluationError(f"expected exactly one result {result_id!r}")
    return matches[0]


def _premise_a(report: QualificationReport) -> PremiseSatisfiability:
    sympy = _result(report, A_SYMPY)
    z3 = _result(report, A_Z3)
    witness = z3.outputs.get("witness")
    if not isinstance(witness, dict):
        raise RepairEvaluationError("A witness is missing from the Z3 result")
    return PremiseSatisfiability(
        premise_id="",
        candidate_key=CANDIDATE_A_KEY,
        standing="satisfiable",
        result_ids=(sympy.result_id, z3.result_id),
        witness={str(key): str(value) for key, value in witness.items()},
        limitations=(
            "One exact witness establishes satisfiability only.",
            "It does not establish broad meaningfulness or historical intent.",
        ),
        provenance=("evaluation:premise-satisfiability",),
    )


def _premise_b() -> PremiseSatisfiability:
    return PremiseSatisfiability(
        premise_id="",
        candidate_key=CANDIDATE_B_KEY,
        standing="not_applicable",
        result_ids=(),
        witness={},
        limitations=(
            "Candidate B has no extra premise beyond the six-coordinate domain.",
        ),
        provenance=("evaluation:premise-satisfiability",),
    )


def _premise_c(report: QualificationReport) -> PremiseSatisfiability:
    result = _result(report, C_Z3)
    if result.outputs.get("solver_outcome") != "unsat":
        raise RepairEvaluationError("Candidate C premise check is not unsat")
    return PremiseSatisfiability(
        premise_id="",
        candidate_key=CANDIDATE_C_KEY,
        standing="unsatisfiable",
        result_ids=(result.result_id,),
        witness={},
        limitations=(
            "The premise 0 = 1 has no real model.",
            "The implication may still be kernel-proved; repair eligibility must reject it.",
        ),
        provenance=("evaluation:premise-satisfiability",),
    )


def _overfit_control(report: QualificationReport) -> RepairOverfitControl:
    sympy = _result(report, CONTROL_SYMPY)
    z3 = _result(report, CONTROL_Z3)
    first = sympy.outputs.get("first_dot")
    second = sympy.outputs.get("second_dot")
    if first != "1" or second != "2":
        raise RepairEvaluationError("overfitting witness outputs are inconsistent")
    return RepairOverfitControl(
        control_id="",
        excluded_condition="0 < (dot - 1)^2",
        excluded_witness=RepairCounterexample(
            assignment={
                "a_x": "0",
                "a_y": "0",
                "b_x": "1",
                "b_y": "0",
                "c_x": "1",
                "c_y": "1",
            },
            residual_convention="d2(B,C) - d2(A,B) - d2(A,C)",
            dot="1",
            residual="-2",
            validation="The seed witness is excluded because 0 < 0 is false.",
        ),
        second_witness=RepairCounterexample(
            assignment={
                "a_x": "0",
                "a_y": "0",
                "b_x": "1",
                "b_y": "0",
                "c_x": "2",
                "c_y": "1",
            },
            residual_convention="d2(B,C) - d2(A,B) - d2(A,C)",
            dot=str(second),
            residual=str(sympy.outputs.get("second_residual")),
            validation=(
                "The second witness satisfies 0 < 1 but still has residual -4."
            ),
        ),
        sympy_result_id=sympy.result_id,
        z3_result_id=z3.result_id,
        limitations=(
            "The control refutes one seed-exclusion patch, not every possible repair.",
            "It does not select a replacement candidate.",
        ),
        provenance=("evaluation:overfit-control",),
    )


def build_repair_evaluations(
    *,
    target: RepairTargetReference,
    proposals: dict[str, ClaimRepairProposal],
    p6_report: QualificationReport,
    p6_target_dossier: ValidationDossier,
    p6_modern_dossier: ValidationDossier,
    p6_kernel_audit: KernelStatementAudit,
    p7_report: QualificationReport,
    p7_dossiers: dict[str, ValidationDossier],
    p7_audits: dict[str, RepairKernelStatementAudit],
) -> tuple[
    tuple[PremiseSatisfiability, ...],
    tuple[RepairEvaluation, ...],
    RepairOverfitControl,
    RepairComparison,
    RepairDecision,
]:
    if p6_target_dossier.conclusion.status is not ConclusionStatus.REFUTED_BY_VALID_COUNTEREXAMPLE:
        raise RepairEvaluationError("P6 target dossier is not refuted")
    if p6_target_dossier.conclusion.claim_fingerprint != target.target_claim_fingerprint:
        raise RepairEvaluationError("P6 target dossier does not bind the target claim")
    for result_id in target.refutation_result_ids:
        result = _result(p6_report, result_id)
        if result.status is not EvidenceStatus.REFUTED_BY_VALID_COUNTEREXAMPLE:
            raise RepairEvaluationError(f"P6 refutation result {result_id} is not valid")
    if p6_modern_dossier.conclusion.status is not ConclusionStatus.FORMAL_STATEMENT_VERIFIED:
        raise RepairEvaluationError("P6 modern dossier is not formally verified")
    if p6_kernel_audit.status != "structurally_aligned":
        raise RepairEvaluationError("P6 kernel audit is not structurally aligned")

    premise_a = _premise_a(p7_report)
    premise_b = _premise_b()
    premise_c = _premise_c(p7_report)
    premises = (premise_a, premise_b, premise_c)
    overfit = _overfit_control(p7_report)

    a_sympy = _result(p7_report, A_SYMPY)
    b_sympy = _result(p7_report, B_SYMPY)
    b_z3 = _result(p7_report, B_Z3)
    p6_z3 = _result(p6_report, P6_Z3_COORDINATE)
    if a_sympy.outputs.get("dot") != "0":
        raise RepairEvaluationError("Candidate A witness is not orthogonal")
    if b_sympy.outputs.get("seed_satisfies_corrected_identity") is not True:
        raise RepairEvaluationError(
            "Candidate B seed witness does not satisfy the corrected identity"
        )
    if b_z3.outputs.get("solver_outcome") != "unsat":
        raise RepairEvaluationError("Candidate B universal negation is not unsat")
    if p6_z3.outputs.get("solver_outcome") != "unsat":
        raise RepairEvaluationError("P6 orthogonality theorem check is not unsat")

    evaluations = (
        RepairEvaluation(
            evaluation_id="",
            proposal_id=proposals[CANDIDATE_A_KEY].proposal_id,
            candidate_key=CANDIDATE_A_KEY,
            repair_kind="assumption_narrowing",
            candidate_claim_id=proposals[CANDIDATE_A_KEY].candidate_claim.claim_id,
            candidate_claim_version=proposals[CANDIDATE_A_KEY].candidate_claim.version,
            candidate_claim_fingerprint=proposals[CANDIDATE_A_KEY].candidate_claim.fingerprint,
            mathematical_dossier_id=p6_modern_dossier.dossier_id,
            mathematical_dossier_content_hash=p6_modern_dossier.content_hash,
            mathematical_conclusion=p6_modern_dossier.conclusion.status,
            kernel_statement_audit_ids=(p6_kernel_audit.audit_id,),
            premise_satisfiability="satisfiable",
            premise_satisfiability_result_ids=premise_a.result_ids,
            seed_counterexample_disposition="excluded_by_valid_side_condition",
            fresh_counterexample_status="none_found",
            fresh_counterexample_result_id=p6_z3.result_id,
            non_vacuity_standing="satisfied",
            repair_eligibility="mathematically_qualified_candidate",
            unresolved_obligations=(
                "One witness does not establish broad meaningfulness of the assumption.",
                "The repair is not accepted by the project or any external party.",
            ),
            prohibited_inferences=(
                "Do not infer historical correspondence from the assumption repair.",
                "Do not infer that Candidate A is the preferred repair.",
            ),
            limitations=(
                "Candidate A inherits the P6 mathematical dossier and evidence.",
                "The P7 witness revalidates premise satisfiability only.",
            ),
            provenance=("evaluation:candidate-a",),
        ),
        RepairEvaluation(
            evaluation_id="",
            proposal_id=proposals[CANDIDATE_B_KEY].proposal_id,
            candidate_key=CANDIDATE_B_KEY,
            repair_kind="conclusion_correction",
            candidate_claim_id=proposals[CANDIDATE_B_KEY].candidate_claim.claim_id,
            candidate_claim_version=proposals[CANDIDATE_B_KEY].candidate_claim.version,
            candidate_claim_fingerprint=proposals[CANDIDATE_B_KEY].candidate_claim.fingerprint,
            mathematical_dossier_id=p7_dossiers["candidate-b-conclusion"].dossier_id,
            mathematical_dossier_content_hash=p7_dossiers[
                "candidate-b-conclusion"
            ].content_hash,
            mathematical_conclusion=p7_dossiers["candidate-b-conclusion"].conclusion.status,
            kernel_statement_audit_ids=(p7_audits[CANDIDATE_B_KEY].audit_id,),
            premise_satisfiability="not_applicable",
            premise_satisfiability_result_ids=(),
            seed_counterexample_disposition="satisfies_corrected_identity",
            fresh_counterexample_status="none_found",
            fresh_counterexample_result_id=b_z3.result_id,
            non_vacuity_standing="satisfied",
            repair_eligibility="mathematically_qualified_candidate",
            unresolved_obligations=(
                "The candidate is project-authored and not accepted.",
                "Cross-kernel semantic equivalence remains not_established.",
            ),
            prohibited_inferences=(
                "Do not claim Candidate B is preferred over Candidate A.",
                "Do not infer historical correspondence from the universal identity.",
            ),
            limitations=(
                "The corrected identity preserves the broad coordinate domain.",
                "Kernel acceptance is bounded by the exact formalization.",
            ),
            provenance=("evaluation:candidate-b",),
        ),
        RepairEvaluation(
            evaluation_id="",
            proposal_id=proposals[CANDIDATE_C_KEY].proposal_id,
            candidate_key=CANDIDATE_C_KEY,
            repair_kind="vacuous_premise",
            candidate_claim_id=proposals[CANDIDATE_C_KEY].candidate_claim.claim_id,
            candidate_claim_version=proposals[CANDIDATE_C_KEY].candidate_claim.version,
            candidate_claim_fingerprint=proposals[CANDIDATE_C_KEY].candidate_claim.fingerprint,
            mathematical_dossier_id=p7_dossiers["candidate-c-vacuous"].dossier_id,
            mathematical_dossier_content_hash=p7_dossiers[
                "candidate-c-vacuous"
            ].content_hash,
            mathematical_conclusion=p7_dossiers["candidate-c-vacuous"].conclusion.status,
            kernel_statement_audit_ids=(p7_audits[CANDIDATE_C_KEY].audit_id,),
            premise_satisfiability="unsatisfiable",
            premise_satisfiability_result_ids=premise_c.result_ids,
            seed_counterexample_disposition="excluded_vacuously",
            fresh_counterexample_status="not_applicable",
            fresh_counterexample_result_id=None,
            non_vacuity_standing="failed",
            repair_eligibility="rejected_vacuous",
            unresolved_obligations=(
                "The premise has no real model.",
                "Kernel acceptance of the implication does not establish a meaningful repair.",
            ),
            prohibited_inferences=(
                "Do not describe the kernel as wrong.",
                "Do not treat formal_statement_verified as repair eligibility.",
            ),
            limitations=(
                "Candidate C is a deliberately vacuous control.",
                "Its rejection must not be promoted to Candidate A or B.",
            ),
            provenance=("evaluation:candidate-c",),
        ),
    )
    comparison = RepairComparison(
        comparison_id="",
        entries=(
            RepairComparisonEntry(
                candidate_key=CANDIDATE_A_KEY,
                proposal_id=proposals[CANDIDATE_A_KEY].proposal_id,
                repair_kind="assumption_narrowing",
                domain="narrowed",
                conclusion="preserved",
                premise_satisfiable="satisfiable",
                kernel_evidence="inherited P6 Lean/Rocq dossier, revalidated",
                seed_witness="excluded_by_valid_side_condition",
                repair_eligibility="mathematically_qualified_candidate",
            ),
            RepairComparisonEntry(
                candidate_key=CANDIDATE_B_KEY,
                proposal_id=proposals[CANDIDATE_B_KEY].proposal_id,
                repair_kind="conclusion_correction",
                domain="preserved",
                conclusion="corrected",
                premise_satisfiable="not_applicable",
                kernel_evidence="new P7 Lean/Rocq executions",
                seed_witness="satisfies_corrected_identity",
                repair_eligibility="mathematically_qualified_candidate",
            ),
            RepairComparisonEntry(
                candidate_key=CANDIDATE_C_KEY,
                proposal_id=proposals[CANDIDATE_C_KEY].proposal_id,
                repair_kind="vacuous_premise",
                domain="empty_or_inconsistent",
                conclusion="preserved",
                premise_satisfiable="unsatisfiable",
                kernel_evidence="kernel-accepted implication; insufficient for repair",
                seed_witness="excluded_vacuously",
                repair_eligibility="rejected_vacuous",
            ),
        ),
        overfit_control_id=overfit.control_id,
        limitations=(
            "The comparison is a vector of trade-offs, not a scalar ranking.",
            "No automatic selection is performed.",
        ),
        provenance=("evaluation:comparison",),
    )
    decision = RepairDecision(
        decision_id="",
        proposal_ids=tuple(
            proposals[key].proposal_id
            for key in (CANDIDATE_A_KEY, CANDIDATE_B_KEY, CANDIDATE_C_KEY)
        ),
        comparison_id=comparison.comparison_id,
        rationale=(
            "Mathematical qualification is recorded separately from project, author, "
            "and publisher acceptance. No human decision is fabricated."
        ),
        limitations=(
            "Both Candidate A and Candidate B remain qualified but unselected.",
            "Candidate C remains visible as a rejected vacuous control.",
        ),
        provenance=("evaluation:decision-not-decided",),
    )
    return premises, evaluations, overfit, comparison, decision
