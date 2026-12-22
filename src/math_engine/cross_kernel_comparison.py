"""Deterministic, assumption-aware cross-kernel statement comparison.

The comparison path is shared by positive and negative cases. Case identifiers,
mutation labels, and expected classifications are not visible to the comparison
functions; they are attached only after the comparison result exists.
"""

from __future__ import annotations

import difflib
import json
import re
import time
from dataclasses import dataclass

from math_engine.cross_kernel import (
    P9Arm,
    P9ArmEvaluation,
    P9ArmMetrics,
    P9ArmOutcome,
    P9ArmResult,
    P9AssumptionComparison,
    P9AssumptionStatus,
    P9CaseKind,
    P9CaseResult,
    P9CaseSpec,
    P9ClaimSpec,
    P9Classification,
    P9ComparisonRecord,
    P9Corpus,
    P9CrossKernelStanding,
    P9DeclarationRecord,
    P9DefinitionMapRecord,
    P9Error,
    P9EvidenceLevel,
    P9KernelStanding,
    P9MappingOverallStatus,
    P9MappingStatus,
    P9NegativeControlRecord,
    P9ParseStatus,
    P9System,
    P9SystemAssumptions,
    P9ValidationVector,
)

_TOKEN_RE = re.compile(r"[A-Z]?[a-z]+|[A-Z]+(?![a-z])|\d+")


@dataclass(frozen=True)
class ComparisonBundle:
    definition_map: P9DefinitionMapRecord
    assumptions: tuple[P9AssumptionComparison, ...]
    case_results: tuple[P9CaseResult, ...]
    comparison: P9ComparisonRecord
    arm_evaluation: P9ArmEvaluation
    negative_controls: P9NegativeControlRecord
    vector: P9ValidationVector


def identifier_tokens(name: str) -> tuple[str, ...]:
    short = name.lstrip("@").split(".")[-1]
    spaced = re.sub(r"[_\-]+", " ", short)
    spaced = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", spaced)
    return tuple(
        token.lower() for token in _TOKEN_RE.findall(spaced) if token.strip()
    )


def pretty_normal_form(signature: str) -> str:
    body = signature.split(":", 1)[1] if ":" in signature else signature
    body = body.replace("\u2200", "forall ")
    body = body.replace("\u2192", "->")
    body = body.replace("\u211d", "R")
    body = body.replace("\u211a", "Q")
    body = body.replace("\u2264", "<=")
    body = body.replace("\u2265", ">=")
    body = re.sub(r"\b(?:AdversarialMath|P9Mutated|P9Reflexive)\.", "", body)
    body = re.sub(r"\s+", " ", body)
    return body.strip().lower()


def pretty_similarity(left: str, right: str) -> float:
    return difflib.SequenceMatcher(
        None, pretty_normal_form(left), pretty_normal_form(right)
    ).ratio()


def _rename_expression(expression: dict[str, object], names: dict[str, str]) -> dict[str, object]:
    kind = expression.get("kind")
    if kind == "var":
        name = str(expression.get("name"))
        return {"kind": "var", "name": names.get(name, name)}
    if kind == "num":
        return {"kind": "num", "value": expression.get("value")}
    if kind == "neg":
        return {
            "kind": "neg",
            "arg": _rename_expression(expression["arg"], names),  # type: ignore[arg-type]
        }
    if kind == "pow":
        return {
            "kind": "pow",
            "base": _rename_expression(expression["base"], names),  # type: ignore[arg-type]
            "exponent": expression.get("exponent"),
        }
    if kind == "binop":
        return {
            "kind": "binop",
            "op": expression.get("op"),
            "left": _rename_expression(expression["left"], names),  # type: ignore[arg-type]
            "right": _rename_expression(expression["right"], names),  # type: ignore[arg-type]
        }
    if kind == "rel":
        return {
            "kind": "rel",
            "op": expression.get("op"),
            "left": _rename_expression(expression["left"], names),  # type: ignore[arg-type]
            "right": _rename_expression(expression["right"], names),  # type: ignore[arg-type]
        }
    if kind == "func":
        return {
            "kind": "func",
            "name": expression.get("name"),
            "arg": _rename_expression(expression["arg"], names),  # type: ignore[arg-type]
        }
    raise P9Error(f"unsupported IR expression kind: {kind!r}")


def _variables(expression: dict[str, object]) -> set[str]:
    kind = expression.get("kind")
    if kind == "var":
        return {str(expression.get("name"))}
    if kind == "num":
        return set()
    if kind == "neg":
        return _variables(expression["arg"])  # type: ignore[arg-type]
    if kind == "pow":
        return _variables(expression["base"])  # type: ignore[arg-type]
    if kind == "binop" or kind == "rel":
        return _variables(expression["left"]) | _variables(expression["right"])  # type: ignore[arg-type]
    if kind == "func":
        return _variables(expression["arg"])  # type: ignore[arg-type]
    return set()


def alpha_normalise(ir: dict[str, object]) -> tuple[dict[str, object], tuple[str, ...]]:
    binders = ir.get("binders")
    if not isinstance(binders, list) or not binders:
        raise P9Error("statement IR has no binder list")
    names = {
        str(binder["name"]): f"v{index}" for index, binder in enumerate(binders)
    }
    normalised_binders = [
        {"name": f"v{index}", "domain": binder["domain"]}
        for index, binder in enumerate(binders)
    ]
    hypotheses = [
        _rename_expression(item, names)
        for item in ir.get("hypotheses", [])  # type: ignore[union-attr]
    ]
    conclusion = _rename_expression(ir["conclusion"], names)  # type: ignore[arg-type]
    bound = set(names.values())
    used = set()
    for item in hypotheses:
        used |= _variables(item)
    used |= _variables(conclusion)
    unbound = tuple(sorted(used - bound))
    return (
        {
            "binders": normalised_binders,
            "hypotheses": hypotheses,
            "conclusion": conclusion,
        },
        unbound,
    )


def _expression_key(expression: dict[str, object]) -> str:
    return json.dumps(expression, sort_keys=True, separators=(",", ":"))


def structural_difference(
    lean_record: P9DeclarationRecord, rocq_record: P9DeclarationRecord
) -> tuple[bool, tuple[str, ...], str]:
    if (
        lean_record.parse_status is P9ParseStatus.UNSUPPORTED
        or rocq_record.parse_status is P9ParseStatus.UNSUPPORTED
        or lean_record.statement_ir is None
        or rocq_record.statement_ir is None
    ):
        reasons = ["unsupported_construct"]
        return False, tuple(reasons), (
            "At least one declaration is outside the restricted P9 statement IR."
        )
    try:
        lean_ir, lean_unbound = alpha_normalise(lean_record.statement_ir)
        rocq_ir, rocq_unbound = alpha_normalise(rocq_record.statement_ir)
    except (KeyError, TypeError, P9Error) as exc:
        return False, ("unsupported_construct",), f"IR normalisation failed: {exc}"
    reasons: list[str] = []
    if lean_unbound or rocq_unbound:
        reasons.append("unbound_variable")
    lean_binders = lean_ir["binders"]
    rocq_binders = rocq_ir["binders"]
    if len(lean_binders) != len(rocq_binders):
        reasons.append("binder_structure_changed")
    else:
        lean_domains = [item["domain"] for item in lean_binders]
        rocq_domains = [item["domain"] for item in rocq_binders]
        if lean_domains != rocq_domains:
            reasons.append("binder_domain_changed")
    lean_hypotheses = sorted(_expression_key(item) for item in lean_ir["hypotheses"])
    rocq_hypotheses = sorted(_expression_key(item) for item in rocq_ir["hypotheses"])
    if lean_hypotheses != rocq_hypotheses:
        reasons.append("hypothesis_set_changed")
    lean_conclusion = lean_ir["conclusion"]
    rocq_conclusion = rocq_ir["conclusion"]
    if _expression_key(lean_conclusion) != _expression_key(rocq_conclusion):
        if (
            lean_conclusion.get("kind") == "rel"
            and rocq_conclusion.get("kind") == "rel"
            and lean_conclusion.get("op") != rocq_conclusion.get("op")
            and _expression_key(lean_conclusion.get("left"))  # type: ignore[arg-type]
            == _expression_key(rocq_conclusion.get("left"))  # type: ignore[arg-type]
            and _expression_key(lean_conclusion.get("right"))  # type: ignore[arg-type]
            == _expression_key(rocq_conclusion.get("right"))  # type: ignore[arg-type]
        ):
            reasons.append("relation_strength_changed")
        else:
            reasons.append("conclusion_changed")
    if reasons:
        return False, tuple(sorted(set(reasons))), "The normalised statements differ."
    return True, (), "The normalised statements are alpha-equivalent."


def _declaration_block(text: str, system: P9System, short_name: str) -> str:
    if system is P9System.LEAN4:
        pattern = re.compile(rf"(?m)^\s*(?:theorem|lemma)\s+{re.escape(short_name)}\b")
        end_pattern = re.compile(
            r"(?m)^\s*(?:theorem|lemma|axiom|def)\b|^\s*#check\b|^\s*end\b"
        )
    else:
        pattern = re.compile(
            rf"(?m)^\s*(?:Theorem|Lemma)\s+{re.escape(short_name)}\b"
        )
        end_pattern = re.compile(
            r"(?m)^\s*(?:Theorem|Lemma|Axiom|Parameter|Conjecture|Module|End|Check|Print)\b"
        )
    match = pattern.search(text)
    if match is None:
        return ""
    end = end_pattern.search(text, match.end())
    return text[match.start() : end.start()] if end is not None else text[match.start() :]


def _placeholders(text: str, system: P9System) -> tuple[str, ...]:
    found: set[str] = set()
    if system is P9System.LEAN4:
        if re.search(r"\bsorry\b", text):
            found.add("sorry")
        if re.search(r"\badmit\b", text):
            found.add("admit")
        if re.search(r"(?m)^\s*axiom\b", text):
            found.add("axiom_declaration")
        if re.search(r"\bnative_decide\b", text):
            found.add("native_decide")
    else:
        if re.search(r"\bAdmitted\s*\.", text):
            found.add("Admitted")
        if re.search(r"(?m)^\s*Axiom\b", text):
            found.add("Axiom")
        if re.search(r"(?m)^\s*Parameter\b", text):
            found.add("Parameter")
        if re.search(r"(?m)^\s*Conjecture\b", text):
            found.add("Conjecture")
    return tuple(sorted(found))


def assumption_inventory(
    *,
    claim: P9ClaimSpec,
    record: P9DeclarationRecord,
    source_text: str,
) -> P9SystemAssumptions:
    explicit: tuple[str, ...] = ()
    if record.statement_ir is not None:
        try:
            ir, _ = alpha_normalise(record.statement_ir)
            explicit = tuple(
                sorted(_expression_key(item) for item in ir["hypotheses"])
            )
        except (KeyError, TypeError, P9Error):
            explicit = ()
    baseline = (
        claim.lean_axiom_baseline
        if record.system is P9System.LEAN4
        else claim.rocq_axiom_baseline
    )
    unexpected = tuple(sorted(set(record.axioms) - set(baseline)))
    block = _declaration_block(source_text, record.system, record.short_name)
    placeholders = _placeholders(block, record.system) if block else ()
    if record.parse_status is P9ParseStatus.UNSUPPORTED:
        status = P9AssumptionStatus.INCONCLUSIVE
    elif unexpected or placeholders:
        status = P9AssumptionStatus.MISMATCH
    else:
        status = P9AssumptionStatus.MATCHED
    return P9SystemAssumptions(
        system=record.system,
        declaration_id=record.declaration_id,
        explicit_hypotheses=explicit,
        kernel_axioms=record.axioms,
        baseline_axioms=baseline,
        unexpected_axioms=unexpected,
        typeclass_assumptions=(),
        placeholders=placeholders,
        external_oracles=(),
        status=status,
    )


def compare_assumptions(
    *,
    case_id: str,
    claim: P9ClaimSpec,
    lean_record: P9DeclarationRecord,
    rocq_record: P9DeclarationRecord,
    lean_source_text: str,
    rocq_source_text: str,
    unresolved_mapping_ids: tuple[str, ...],
) -> P9AssumptionComparison:
    lean = assumption_inventory(
        claim=claim, record=lean_record, source_text=lean_source_text
    )
    rocq = assumption_inventory(
        claim=claim, record=rocq_record, source_text=rocq_source_text
    )
    explicit_match = lean.explicit_hypotheses == rocq.explicit_hypotheses
    baseline_match = not lean.unexpected_axioms and not rocq.unexpected_axioms
    notes = [
        "Lean and Rocq kernel-axiom names are recorded separately; they are not "
        "treated as identical because their informal descriptions sound similar.",
        "The observed standard axiom inventories are system-specific trust "
        "assumptions, not a cross-kernel formal translation.",
    ]
    if lean.placeholders or rocq.placeholders:
        notes.append("A placeholder or custom assumption appears in the declaration block.")
    limitations = [
        "The comparison does not prove that the Lean and Rocq real-number "
        "constructions are model-equivalent.",
    ]
    return P9AssumptionComparison(
        comparison_id="",
        case_id=case_id,
        lean=lean,
        rocq=rocq,
        explicit_hypotheses_match=explicit_match,
        baseline_match=baseline_match,
        system_difference_notes=tuple(notes),
        unresolved_mapping_ids=unresolved_mapping_ids,
        overall_status=P9AssumptionStatus.INCONCLUSIVE
        if (
            lean.status is P9AssumptionStatus.INCONCLUSIVE
            or rocq.status is P9AssumptionStatus.INCONCLUSIVE
        )
        else P9AssumptionStatus.MISMATCH
        if (
            not explicit_match
            or not baseline_match
            or lean.status is P9AssumptionStatus.MISMATCH
            or rocq.status is P9AssumptionStatus.MISMATCH
        )
        else P9AssumptionStatus.MATCHED,
        limitations=tuple(limitations),
    )


def _arm_identifier(
    lean_record: P9DeclarationRecord, rocq_record: P9DeclarationRecord
) -> P9ArmResult:
    lean_tokens = identifier_tokens(lean_record.short_name)
    rocq_tokens = identifier_tokens(rocq_record.short_name)
    if lean_tokens and lean_tokens == rocq_tokens:
        return P9ArmResult(
            arm=P9Arm.A_IDENTIFIER,
            outcome=P9ArmOutcome.CORRESPONDENCE_AFFIRMED,
            score=1.0,
            details=f"Normalised short-name tokens match: {list(lean_tokens)!r}",
        )
    return P9ArmResult(
        arm=P9Arm.A_IDENTIFIER,
        outcome=P9ArmOutcome.INCONCLUSIVE,
        score=0.0,
        details=(
            "Normalised short-name tokens differ: "
            f"{list(lean_tokens)!r} vs {list(rocq_tokens)!r}"
        ),
    )


def _arm_pretty(
    lean_record: P9DeclarationRecord,
    rocq_record: P9DeclarationRecord,
    threshold: float,
) -> P9ArmResult:
    score = pretty_similarity(
        lean_record.kernel_signature, rocq_record.kernel_signature
    )
    if score >= threshold:
        return P9ArmResult(
            arm=P9Arm.B_PRETTY_PRINT,
            outcome=P9ArmOutcome.CORRESPONDENCE_AFFIRMED,
            score=round(score, 6),
            details=f"Normalised pretty-print similarity {score:.6f} >= {threshold}",
        )
    return P9ArmResult(
        arm=P9Arm.B_PRETTY_PRINT,
        outcome=P9ArmOutcome.INCONCLUSIVE,
        score=round(score, 6),
        details=f"Normalised pretty-print similarity {score:.6f} < {threshold}",
    )


def _arm_structure(
    lean_record: P9DeclarationRecord, rocq_record: P9DeclarationRecord
) -> P9ArmResult:
    matched, reasons, detail = structural_difference(lean_record, rocq_record)
    if matched:
        return P9ArmResult(
            arm=P9Arm.C_STRUCTURE,
            outcome=P9ArmOutcome.CORRESPONDENCE_AFFIRMED,
            score=1.0,
            details=detail,
        )
    if reasons == ("unsupported_construct",) or "unsupported_construct" in reasons:
        return P9ArmResult(
            arm=P9Arm.C_STRUCTURE,
            outcome=P9ArmOutcome.INCONCLUSIVE,
            score=None,
            reasons=reasons,
            details=detail,
        )
    return P9ArmResult(
        arm=P9Arm.C_STRUCTURE,
        outcome=P9ArmOutcome.MISMATCH_DETECTED,
        score=0.0,
        reasons=reasons,
        details=detail,
    )


def _arm_assumptions(
    structure: P9ArmResult, assumptions: P9AssumptionComparison
) -> P9ArmResult:
    if structure.outcome is P9ArmOutcome.INCONCLUSIVE:
        return P9ArmResult(
            arm=P9Arm.D_ASSUMPTIONS,
            outcome=P9ArmOutcome.INCONCLUSIVE,
            score=None,
            reasons=structure.reasons,
            details="Structural comparison is inconclusive, so assumptions cannot "
            "upgrade the result.",
        )
    if structure.outcome is P9ArmOutcome.MISMATCH_DETECTED:
        return P9ArmResult(
            arm=P9Arm.D_ASSUMPTIONS,
            outcome=P9ArmOutcome.MISMATCH_DETECTED,
            score=0.0,
            reasons=structure.reasons,
            details="Assumption-aware comparison preserves the structural mismatch.",
        )
    if assumptions.overall_status is P9AssumptionStatus.MISMATCH:
        reasons = []
        if not assumptions.explicit_hypotheses_match:
            reasons.append("explicit_hypothesis_mismatch")
        if not assumptions.baseline_match:
            reasons.append("unexpected_kernel_assumption")
        if assumptions.lean.placeholders or assumptions.rocq.placeholders:
            reasons.append("placeholder_or_custom_axiom")
        return P9ArmResult(
            arm=P9Arm.D_ASSUMPTIONS,
            outcome=P9ArmOutcome.MISMATCH_DETECTED,
            score=0.0,
            reasons=tuple(sorted(set(reasons))) or ("assumption_mismatch",),
            details="The normalised statements match, but the assumption "
            "inventories do not close against the claim baseline.",
        )
    if assumptions.overall_status is P9AssumptionStatus.INCONCLUSIVE:
        return P9ArmResult(
            arm=P9Arm.D_ASSUMPTIONS,
            outcome=P9ArmOutcome.INCONCLUSIVE,
            score=None,
            reasons=("assumption_inventory_inconclusive",),
            details="The assumption inventory could not be compared.",
        )
    return P9ArmResult(
        arm=P9Arm.D_ASSUMPTIONS,
        outcome=P9ArmOutcome.CORRESPONDENCE_AFFIRMED,
        score=1.0,
        details="The normalised statements and explicit assumptions match; "
        "definition mappings remain documented, not formally proved.",
    )


def _arm_formal_equivalence() -> P9ArmResult:
    return P9ArmResult(
        arm=P9Arm.E_FORMAL_EQUIVALENCE,
        outcome=P9ArmOutcome.NOT_EVALUATED,
        score=None,
        reasons=("no_cross_kernel_certificate",),
        details="No cross-kernel translation proof or independently checkable "
        "equivalence certificate is present; arm E is not credited.",
    )


def compare_case(
    *,
    case: P9CaseSpec,
    claim: P9ClaimSpec,
    corpus: P9Corpus,
    lean_record: P9DeclarationRecord,
    rocq_record: P9DeclarationRecord,
    lean_source_text: str,
    rocq_source_text: str,
    unresolved_mapping_ids: tuple[str, ...],
) -> tuple[P9CaseResult, P9AssumptionComparison, dict[str, int]]:
    runtimes: dict[str, int] = {}
    start = time.perf_counter_ns()
    arm_a = _arm_identifier(lean_record, rocq_record)
    runtimes[P9Arm.A_IDENTIFIER.value] = max(
        1, (time.perf_counter_ns() - start) // 1_000_000
    )
    start = time.perf_counter_ns()
    arm_b = _arm_pretty(
        lean_record,
        rocq_record,
        corpus.scoring_rules.pretty_print_threshold,
    )
    runtimes[P9Arm.B_PRETTY_PRINT.value] = max(
        1, (time.perf_counter_ns() - start) // 1_000_000
    )
    start = time.perf_counter_ns()
    arm_c = _arm_structure(lean_record, rocq_record)
    runtimes[P9Arm.C_STRUCTURE.value] = max(
        1, (time.perf_counter_ns() - start) // 1_000_000
    )
    assumptions = compare_assumptions(
        case_id=case.case_id,
        claim=claim,
        lean_record=lean_record,
        rocq_record=rocq_record,
        lean_source_text=lean_source_text,
        rocq_source_text=rocq_source_text,
        unresolved_mapping_ids=unresolved_mapping_ids,
    )
    start = time.perf_counter_ns()
    arm_d = _arm_assumptions(arm_c, assumptions)
    runtimes[P9Arm.D_ASSUMPTIONS.value] = max(
        1, (time.perf_counter_ns() - start) // 1_000_000
    )
    arm_e = _arm_formal_equivalence()
    runtimes[P9Arm.E_FORMAL_EQUIVALENCE.value] = 0

    if arm_d.outcome is P9ArmOutcome.MISMATCH_DETECTED:
        classification = P9Classification.MISMATCH_DETECTED
        reason_codes = arm_d.reasons
        evidence_level = (
            P9EvidenceLevel.ASSUMPTIONS
            if set(reason_codes) <= {"unexpected_kernel_assumption"}
            else P9EvidenceLevel.STRUCTURE
        )
        obligations: tuple[str, ...] = (
            "Both kernels accepted their declarations; kernel acceptance does not "
            "remove the detected statement or assumption difference.",
        )
    elif arm_d.outcome is P9ArmOutcome.CORRESPONDENCE_AFFIRMED:
        classification = P9Classification.STRUCTURALLY_CONSISTENT
        reason_codes = ()
        evidence_level = P9EvidenceLevel.DEFINITIONS
        obligations = tuple(
            [
                "The documented real-number model equivalence between Lean's real numbers "
                "and Rocq's R is not formally proved.",
                "No cross-kernel translation or equivalence certificate is present.",
            ]
            + [
                f"Definition mapping {mapping_id} remains documented, not proved."
                for mapping_id in unresolved_mapping_ids
            ]
        )
    elif arm_c.outcome is P9ArmOutcome.INCONCLUSIVE:
        classification = P9Classification.INCONCLUSIVE
        reason_codes = arm_c.reasons or ("unsupported_construct",)
        evidence_level = P9EvidenceLevel.KERNEL
        obligations = (
            "The restricted P9 statement IR does not cover this declaration; "
            "no correspondence classification is made.",
        )
    else:
        classification = P9Classification.INCONCLUSIVE
        reason_codes = ("comparison_inconclusive",)
        evidence_level = P9EvidenceLevel.KERNEL
        obligations = ("The comparison path did not reach a determinate result.",)

    limitations = [
        "Kernel acceptance is not statement correspondence.",
        "Matching identifiers or pretty-printed text would not establish equivalence.",
        "The historical mathematical claim is outside this comparison.",
    ]
    if classification is P9Classification.MISMATCH_DETECTED:
        limitations.append(
            "The negative control is a seeded mutation, not an externally published claim."
        )
    result = P9CaseResult(
        result_id="",
        case_id=case.case_id,
        kind=case.kind,
        lean_declaration_id=lean_record.declaration_id,
        rocq_declaration_id=rocq_record.declaration_id,
        lean_kernel_accepted=lean_record.kernel_accepted,
        rocq_kernel_accepted=rocq_record.kernel_accepted,
        lean_axioms=lean_record.axioms,
        rocq_axioms=rocq_record.axioms,
        classification=classification,
        evidence_level=evidence_level,
        reason_codes=tuple(sorted(set(reason_codes))),
        unresolved_obligations=tuple(obligations),
        formal_equivalence="not_established",
        equivalence_certificate_id=None,
        assumption_comparison_id=assumptions.comparison_id,
        required_mapping_ids=case.required_mapping_ids,
        arm_results=(arm_a, arm_b, arm_c, arm_d, arm_e),
        expected_classification=case.expected_classification,
        expectation_met=classification is case.expected_classification,
        limitations=tuple(limitations),
    )
    return result, assumptions, runtimes


def build_definition_map(claim: P9ClaimSpec, corpus: P9Corpus) -> P9DefinitionMapRecord:
    statuses = {item.status for item in corpus.mappings}
    if P9MappingStatus.MISMATCH in statuses:
        overall = P9MappingOverallStatus.MISMATCH
    elif P9MappingStatus.UNRESOLVED in statuses:
        overall = P9MappingOverallStatus.INCOMPLETE
    elif P9MappingStatus.MAPPED_NOT_PROVED_EQUIVALENT in statuses:
        overall = P9MappingOverallStatus.COMPLETE_WITH_UNPROVED_MODEL_EQUIVALENCE
    else:
        overall = P9MappingOverallStatus.COMPLETE
    limitations = [
        "A mapping records intended structural roles; it is not a formal "
        "translation certificate.",
    ]
    if overall is P9MappingOverallStatus.COMPLETE_WITH_UNPROVED_MODEL_EQUIVALENCE:
        limitations.append(
            "At least one required definition is mapped without a proved model "
            "equivalence between the two kernels."
        )
    return P9DefinitionMapRecord(
        map_id="",
        claim_id=claim.claim_id,
        corpus_id=corpus.corpus_id,
        items=corpus.mappings,
        overall_status=overall,
        limitations=tuple(limitations),
    )


def _metrics_for_arm(
    *,
    arm: P9Arm,
    corpus: P9Corpus,
    results: tuple[P9CaseResult, ...],
    runtimes: dict[str, int],
    reproducible: bool,
) -> P9ArmMetrics:
    scored = [item for item in results if corpus_case_scored(corpus, item.case_id)]
    negatives = [item for item in scored if item.kind is P9CaseKind.NEGATIVE]
    positives = [item for item in scored if item.kind is P9CaseKind.POSITIVE]
    if arm is P9Arm.E_FORMAL_EQUIVALENCE:
        return P9ArmMetrics(
            arm=arm,
            true_mismatch_detection=0,
            false_acceptance=0,
            false_rejection=0,
            inconclusive=0,
            coverage=0,
            total_scored=len(scored),
            runtime_ms=0,
            reproducible=reproducible,
        )
    outcomes = {
        item.case_id: next(result for result in item.arm_results if result.arm is arm).outcome
        for item in scored
    }
    detected = sum(
        1 for item in negatives if outcomes[item.case_id] is P9ArmOutcome.MISMATCH_DETECTED
    )
    false_accept = sum(
        1
        for item in negatives
        if outcomes[item.case_id] is P9ArmOutcome.CORRESPONDENCE_AFFIRMED
    )
    false_reject = sum(
        1
        for item in positives
        if outcomes[item.case_id] is not P9ArmOutcome.CORRESPONDENCE_AFFIRMED
    )
    inconclusive = sum(
        1 for item in scored if outcomes[item.case_id] is P9ArmOutcome.INCONCLUSIVE
    )
    coverage = sum(
        1
        for item in scored
        if outcomes[item.case_id]
        in {P9ArmOutcome.CORRESPONDENCE_AFFIRMED, P9ArmOutcome.MISMATCH_DETECTED}
    )
    return P9ArmMetrics(
        arm=arm,
        true_mismatch_detection=detected,
        false_acceptance=false_accept,
        false_rejection=false_reject,
        inconclusive=inconclusive,
        coverage=coverage,
        total_scored=len(scored),
        runtime_ms=runtimes.get(arm.value, 0),
        reproducible=reproducible,
    )


def corpus_case_scored(corpus: P9Corpus, case_id: str) -> bool:
    return next(case.scored for case in corpus.cases if case.case_id == case_id)


def evaluate_arms(
    *,
    corpus: P9Corpus,
    results: tuple[P9CaseResult, ...],
    runtimes: dict[str, int],
    reproducible: bool,
) -> P9ArmEvaluation:
    metrics = tuple(
        _metrics_for_arm(
            arm=arm,
            corpus=corpus,
            results=results,
            runtimes=runtimes,
            reproducible=reproducible,
        )
        for arm in P9Arm
    )
    negatives = [
        item
        for item in results
        if corpus_case_scored(corpus, item.case_id)
        and item.kind is P9CaseKind.NEGATIVE
    ]
    false_accept_ids: set[str] = set()
    detected_ids: set[str] = set()
    for item in negatives:
        outcomes = {arm.arm: arm.outcome for arm in item.arm_results}
        if any(
            outcome is P9ArmOutcome.CORRESPONDENCE_AFFIRMED
            for arm, outcome in outcomes.items()
            if arm is not P9Arm.E_FORMAL_EQUIVALENCE
        ):
            false_accept_ids.add(item.case_id)
        if outcomes[P9Arm.D_ASSUMPTIONS] is P9ArmOutcome.MISMATCH_DETECTED:
            detected_ids.add(item.case_id)
    return P9ArmEvaluation(
        evaluation_id="",
        corpus_id=corpus.corpus_id,
        metrics=metrics,
        false_acceptance_case_ids=tuple(sorted(false_accept_ids)),
        detected_case_ids=tuple(sorted(detected_ids)),
        reproducible=reproducible,
        limitations=(
            "Arm E is not credited because P9 contains no cross-kernel equivalence "
            "certificate.",
            "Runtime is recorded but excluded from semantic identities.",
        ),
    )


def build_negative_controls(
    corpus: P9Corpus, results: tuple[P9CaseResult, ...]
) -> P9NegativeControlRecord:
    negatives = [
        item
        for item in results
        if item.kind is P9CaseKind.NEGATIVE and corpus_case_scored(corpus, item.case_id)
    ]
    accepted_pairs = tuple(
        item.case_id
        for item in negatives
        if item.lean_kernel_accepted and item.rocq_kernel_accepted
    )
    detected = tuple(
        item.case_id
        for item in negatives
        if next(
            arm for arm in item.arm_results if arm.arm is P9Arm.D_ASSUMPTIONS
        ).outcome
        is P9ArmOutcome.MISMATCH_DETECTED
    )
    detected_set = set(detected)
    undetected = tuple(item.case_id for item in negatives if item.case_id not in detected_set)
    return P9NegativeControlRecord(
        record_id="",
        corpus_id=corpus.corpus_id,
        negative_case_ids=tuple(item.case_id for item in negatives),
        kernel_accepted_pair_ids=accepted_pairs,
        detected_case_ids=detected,
        undetected_case_ids=undetected,
        status="detected" if not undetected else "not_detected",
        limitations=(
            "Negative controls are project-authored seeded mutations; they do not "
            "represent an external adversary's complete strategy.",
            "Detection of these mutations does not prove completeness of the engine.",
        ),
    )


def build_vector(
    *,
    claim: P9ClaimSpec,
    corpus: P9Corpus,
    definition_map: P9DefinitionMapRecord,
    results: tuple[P9CaseResult, ...],
    negative_controls: P9NegativeControlRecord,
    lean_record: P9DeclarationRecord,
    rocq_record: P9DeclarationRecord,
) -> P9ValidationVector:
    primary = next(
        item
        for item in results
        if item.kind is P9CaseKind.POSITIVE
        and item.lean_declaration_id == lean_record.declaration_id
        and item.rocq_declaration_id == rocq_record.declaration_id
    )
    structure = next(
        arm for arm in primary.arm_results if arm.arm is P9Arm.C_STRUCTURE
    )
    structure_status = (
        "matched"
        if structure.outcome is P9ArmOutcome.CORRESPONDENCE_AFFIRMED
        else "mismatch"
        if structure.outcome is P9ArmOutcome.MISMATCH_DETECTED
        else "inconclusive"
    )
    kernel = (
        "passed"
        if lean_record.kernel_accepted and rocq_record.kernel_accepted
        else "failed"
    )
    statement_status = (
        "passed"
        if structure_status == "matched"
        else "failed"
        if structure_status == "mismatch"
        else "partial"
    )
    return P9ValidationVector(
        vector_id="",
        claim_id=claim.claim_id,
        claim_spec_id=claim.claim_spec_id,
        corpus_id=corpus.corpus_id,
        lean_statement_identity=lean_record.record_id,
        rocq_statement_identity=rocq_record.record_id,
        lean_kernel_acceptance=P9KernelStanding.ACCEPTED
        if lean_record.kernel_accepted
        else P9KernelStanding.REJECTED,
        rocq_kernel_acceptance=P9KernelStanding.ACCEPTED
        if rocq_record.kernel_accepted
        else P9KernelStanding.REJECTED,
        lean_assumption_inventory=lean_record.axioms,
        rocq_assumption_inventory=rocq_record.axioms,
        definition_mapping_status=definition_map.overall_status,
        statement_structure_status=structure_status,
        formal_equivalence_status="not_established",
        negative_control_detection=negative_controls.status,
        source_provenance="verified",
        cross_kernel_correspondence=(
            P9CrossKernelStanding.STRUCTURALLY_CONSISTENT
            if primary.classification is P9Classification.STRUCTURALLY_CONSISTENT
            else P9CrossKernelStanding.NOT_ESTABLISHED
        ),
        historical_correspondence="not_evaluated",
        engineering_qualification="passed",
        kernel_qualification=kernel,
        statement_qualification=statement_status,
        correspondence_qualification=(
            "structurally_consistent_not_formally_equivalent"
            if primary.classification is P9Classification.STRUCTURALLY_CONSISTENT
            else "not_evaluated"
        ),
        scientific_interpretation=(
            "Both kernels accept independently authored developments whose "
            "restricted normalised statements and explicit assumptions match under "
            "a documented real-number and field-operation mapping. This supports "
            "structural correspondence, not a formal proof that the two kernels "
            "prove the same theorem. Seeded mutations accepted by both kernels are "
            "detected by the assumption-aware comparison path."
        ),
        prohibited_conclusions=(
            "Lean and Rocq independently proved the exact same theorem.",
            "Cross-kernel formal equivalence is established.",
            "The historical Euclid or Cannon claims are verified.",
            "Kernel acceptance establishes natural-language correspondence.",
        ),
        limitations=(
            "The real-number constructions in Lean and Rocq are not proved model-equivalent.",
            "The statement IR is restricted and does not cover polymorphic or "
            "typeclass-heavy declarations.",
            "Arm E has no cross-kernel equivalence certificate.",
            "Negative controls are seeded project-authored mutations.",
            "Historical correspondence remains not evaluated.",
        ),
    )


def run_comparison(
    *,
    claim: P9ClaimSpec,
    corpus: P9Corpus,
    declarations: tuple[P9DeclarationRecord, ...],
    source_texts: dict[str, str],
) -> ComparisonBundle:
    by_id = {item.declaration_id: item for item in declarations}
    definition_map = build_definition_map(claim, corpus)
    unresolved_mapping_ids = tuple(
        item.mapping_id
        for item in definition_map.items
        if item.status is P9MappingStatus.MAPPED_NOT_PROVED_EQUIVALENT
    )
    assumptions: list[P9AssumptionComparison] = []
    results: list[P9CaseResult] = []
    runtimes: dict[str, int] = {arm.value: 0 for arm in P9Arm}

    def compare_once() -> tuple[list[P9AssumptionComparison], list[P9CaseResult], dict[str, int]]:
        case_assumptions: list[P9AssumptionComparison] = []
        case_results: list[P9CaseResult] = []
        case_runtimes = {arm.value: 0 for arm in P9Arm}
        for case in corpus.cases:
            try:
                lean_record = by_id[case.lean_declaration_id]
                rocq_record = by_id[case.rocq_declaration_id]
            except KeyError as exc:
                raise P9Error(f"case {case.case_id} names an unknown declaration") from exc
            if lean_record.system is not P9System.LEAN4 or rocq_record.system is not P9System.ROCQ:
                raise P9Error(f"case {case.case_id} declaration systems are reversed")
            lean_text = source_texts.get(lean_record.source_id)
            rocq_text = source_texts.get(rocq_record.source_id)
            if lean_text is None or rocq_text is None:
                raise P9Error(f"case {case.case_id} is missing source text")
            result, assumption, timings = compare_case(
                case=case,
                claim=claim,
                corpus=corpus,
                lean_record=lean_record,
                rocq_record=rocq_record,
                lean_source_text=lean_text,
                rocq_source_text=rocq_text,
                unresolved_mapping_ids=unresolved_mapping_ids,
            )
            case_assumptions.append(assumption)
            case_results.append(result)
            for key, value in timings.items():
                case_runtimes[key] += value
        return case_assumptions, case_results, case_runtimes

    assumptions, results, runtimes = compare_once()
    second_assumptions, second_results, _ = compare_once()
    reproducible = (
        [item.model_dump(mode="json") for item in assumptions]
        == [item.model_dump(mode="json") for item in second_assumptions]
        and [item.model_dump(mode="json") for item in results]
        == [item.model_dump(mode="json") for item in second_results]
    )
    if not reproducible:
        raise P9Error("P9 comparison is not deterministic")
    case_results = tuple(sorted(results, key=lambda item: item.case_id))
    assumption_records = tuple(
        sorted(assumptions, key=lambda item: item.case_id)
    )
    comparison = P9ComparisonRecord(
        comparison_id="",
        claim_id=claim.claim_id,
        corpus_id=corpus.corpus_id,
        case_results=case_results,
        semantic_equivalence="not_established",
        limitations=(
            "The comparison establishes at most structural consistency under a "
            "documented mapping.",
            "No cross-kernel equivalence proof is present.",
        ),
    )
    arm_evaluation = evaluate_arms(
        corpus=corpus,
        results=case_results,
        runtimes=runtimes,
        reproducible=reproducible,
    )
    negative_controls = build_negative_controls(corpus, case_results)
    primary_case = next(
        case for case in corpus.cases if case.kind is P9CaseKind.POSITIVE
    )
    lean_primary = by_id[primary_case.lean_declaration_id]
    rocq_primary = by_id[primary_case.rocq_declaration_id]
    vector = build_vector(
        claim=claim,
        corpus=corpus,
        definition_map=definition_map,
        results=case_results,
        negative_controls=negative_controls,
        lean_record=lean_primary,
        rocq_record=rocq_primary,
    )
    return ComparisonBundle(
        definition_map=definition_map,
        assumptions=assumption_records,
        case_results=case_results,
        comparison=comparison,
        arm_evaluation=arm_evaluation,
        negative_controls=negative_controls,
        vector=vector,
    )


__all__ = [
    "ComparisonBundle",
    "alpha_normalise",
    "build_negative_controls",
    "build_vector",
    "compare_assumptions",
    "compare_case",
    "evaluate_arms",
    "identifier_tokens",
    "pretty_normal_form",
    "pretty_similarity",
    "run_comparison",
    "structural_difference",
]
