"""Deterministic structural correspondence evaluation for P3 dossiers."""

from __future__ import annotations

from pathlib import Path

from math_engine.canonical import canonical_json, sha256_file
from math_engine.communication import (
    CommunicationStanding,
    InterpretationStanding,
    TheoremCommunication,
)
from math_engine.correspondence import (
    CorrespondenceAudit,
    CorrespondenceCheck,
    CorrespondenceMethod,
    CorrespondenceStatus,
    build_correspondence_audit,
)
from math_engine.dossier_plans import CorrespondenceSpec
from math_engine.models import Claim, FormalizationBinding
from math_engine.statement_ast import (
    StatementParseError,
    canonical_dict,
    parse_lean_source,
    parse_rocq_source,
    parse_signature,
    translate,
)
from math_engine.validation_profiles import ValidationCheck, ValidationPurpose


class CorrespondenceEvaluationError(ValueError):
    """Raised when a correspondence spec cannot be reconciled."""


def _field_aligned(
    communication: TheoremCommunication,
    field: str,
    source_value: str,
    claim_value: str,
) -> bool:
    if source_value == claim_value:
        return True
    return any(
        item.field == field
        and item.source_value == source_value
        and item.claim_value == claim_value
        and bool(item.explanation.strip())
        for item in communication.claim_normalizations
    )


def _used_translation_rules(parsed) -> set[str]:
    rules: set[str] = set()
    if parsed.domains:
        rules.add("domain.real")
    if parsed.functions & {"sqrt", "\u221a", "Real.sqrt"}:
        rules.add("function.sqrt")
    if parsed.functions & {"abs", "Rabs", "|"} or parsed.abs_delimiters:
        rules.add("function.abs")
    return rules


def _formal_source_hash(path: Path) -> str:
    return sha256_file(path, normalize_lf=True)


def _source_check_status(
    repo_root: Path,
    communication: TheoremCommunication,
    claim: Claim,
    spec: CorrespondenceSpec,
    check: ValidationCheck,
    binding: FormalizationBinding,
    results_by_binding: dict[str, tuple[object, ...]],
) -> tuple[CorrespondenceStatus, str, tuple[str, ...], dict[str, str]]:
    span_by_id = {span.span_id: span for span in communication.source_spans}
    artifact_by_id = {
        artifact.artifact_id: artifact for artifact in communication.source_artifacts
    }
    if not spec.source_span_ids or not set(spec.source_span_ids) <= set(span_by_id):
        return (
            CorrespondenceStatus.MISMATCH,
            "The correspondence spec references an unknown source span.",
            spec.source_span_ids,
            {},
        )
    source_hashes: dict[str, str] = {}
    for span_id in spec.source_span_ids:
        span = span_by_id[span_id]
        artifact = artifact_by_id.get(span.artifact_id)
        if artifact is None:
            return (
                CorrespondenceStatus.MISMATCH,
                "The source span does not resolve to a declared source artifact.",
                spec.source_span_ids,
                source_hashes,
            )
        source_path = repo_root / artifact.snapshot_path
        if not source_path.is_file():
            return (
                CorrespondenceStatus.MISMATCH,
                f"The source artifact is missing: {artifact.snapshot_path}.",
                spec.source_span_ids,
                source_hashes,
            )
        if sha256_file(source_path) != artifact.content_sha256:
            return (
                CorrespondenceStatus.MISMATCH,
                f"The source artifact hash is stale: {artifact.snapshot_path}.",
                spec.source_span_ids,
                source_hashes,
            )
        source_hashes[span_id] = artifact.content_sha256

    if (
        communication.standing is not CommunicationStanding.CONTRACTED
        or communication.selected_interpretation_id is None
    ):
        return (
            CorrespondenceStatus.UNRESOLVED,
            "The communication has no contracted selected interpretation.",
            spec.source_span_ids,
            source_hashes,
        )
    selected = next(
        (
            item
            for item in communication.interpretations
            if item.interpretation_id == communication.selected_interpretation_id
        ),
        None,
    )
    if selected is None or selected.standing is not InterpretationStanding.SELECTED:
        return (
            CorrespondenceStatus.UNRESOLVED,
            "The selected interpretation is missing or unresolved.",
            spec.source_span_ids,
            source_hashes,
        )
    if communication.claim_fingerprint != claim.fingerprint:
        return (
            CorrespondenceStatus.MISMATCH,
            "The communication claim fingerprint does not match the claim.",
            spec.source_span_ids,
            source_hashes,
        )
    if (
        communication.claim.claim_id != claim.claim_id
        or communication.claim.version != claim.version
    ):
        return (
            CorrespondenceStatus.MISMATCH,
            "The communication claim identity does not match the claim version.",
            spec.source_span_ids,
            source_hashes,
        )
    comparisons = {
        "statement": (selected.statement, claim.canonical_formulation),
        "definitions": (canonical_json(selected.definitions), canonical_json(claim.definitions)),
        "assumptions": (
            canonical_json(selected.assumptions),
            canonical_json(tuple(item.canonical_formulation for item in claim.assumptions)),
        ),
        "quantifiers": (
            canonical_json(selected.quantifiers),
            canonical_json(claim.quantifiers),
        ),
    }
    for field, (source_value, claim_value) in comparisons.items():
        if not _field_aligned(communication, field, source_value, claim_value):
            return (
                CorrespondenceStatus.MISMATCH,
                f"The selected interpretation field {field!r} is not closed to the claim.",
                spec.source_span_ids,
                source_hashes,
            )

    selected_span = span_by_id.get(selected.span_id)
    if selected_span is None:
        return (
            CorrespondenceStatus.MISMATCH,
            "The selected interpretation references an unknown source span.",
            spec.source_span_ids,
            source_hashes,
        )
    if selected_span.span_id not in spec.source_span_ids:
        return (
            CorrespondenceStatus.MISMATCH,
            "The correspondence spec does not audit the selected source span.",
            spec.source_span_ids,
            source_hashes,
        )
    if selected_span.text.strip() != selected.statement.strip():
        return (
            CorrespondenceStatus.MISMATCH,
            "The selected source span text does not exactly match the interpretation.",
            spec.source_span_ids,
            source_hashes,
        )

    claim_binding = next(
        (
            item
            for item in claim.formalizations
            if item.binding_id == spec.formalization_binding_id
        ),
        None,
    )
    if claim_binding is None or claim_binding != binding:
        return (
            CorrespondenceStatus.MISMATCH,
            "The formalization binding does not belong to the exact claim.",
            spec.source_span_ids,
            source_hashes,
        )
    formal_path = repo_root / binding.artifact_path
    if not formal_path.is_file():
        return (
            CorrespondenceStatus.MISMATCH,
            f"The formal source is missing: {binding.artifact_path}.",
            spec.source_span_ids,
            source_hashes,
        )
    observed_formal_hash = _formal_source_hash(formal_path)
    recorded_hashes = {
        str(result.inputs.get("source_sha256"))
        for result in results_by_binding.get(binding.binding_id, ())
        if result.inputs.get("source_sha256")
    }
    if not recorded_hashes:
        return (
            CorrespondenceStatus.UNRESOLVED,
            "No recorded formal execution hash is available for this binding.",
            spec.source_span_ids,
            source_hashes,
        )
    if recorded_hashes != {observed_formal_hash}:
        return (
            CorrespondenceStatus.MISMATCH,
            "The formal source hash does not match the recorded P2 execution.",
            spec.source_span_ids,
            source_hashes,
        )

    try:
        source_parsed = parse_signature(selected.statement)
        claim_parsed = parse_signature(claim.canonical_formulation)
        if binding.system == "lean4":
            formal_parsed = parse_lean_source(
                formal_path.read_text(encoding="utf-8"), binding.proposition
            )
        elif binding.system == "rocq":
            formal_parsed = parse_rocq_source(
                formal_path.read_text(encoding="utf-8"), binding.proposition
            )
        else:
            return (
                CorrespondenceStatus.UNRESOLVED,
                f"Structural correspondence is unavailable for system {binding.system!r}.",
                spec.source_span_ids,
                source_hashes,
            )
    except (OSError, StatementParseError) as exc:
        return (
            CorrespondenceStatus.UNRESOLVED,
            f"Statement parsing failed closed: {type(exc).__name__}: {exc}.",
            spec.source_span_ids,
            source_hashes,
        )

    used_rules = (
        _used_translation_rules(source_parsed)
        | _used_translation_rules(claim_parsed)
        | _used_translation_rules(formal_parsed)
    )
    declared_rules = set(spec.translation_rules)
    if declared_rules != used_rules:
        return (
            CorrespondenceStatus.MISMATCH,
            "The declared translation rules do not exactly match those exercised.",
            spec.source_span_ids,
            source_hashes,
        )
    try:
        source_theorem = translate(source_parsed.theorem)
        claim_theorem = translate(claim_parsed.theorem)
        formal_theorem = translate(formal_parsed.theorem)
    except StatementParseError as exc:
        return (
            CorrespondenceStatus.UNRESOLVED,
            f"Translation failed closed: {exc}.",
            spec.source_span_ids,
            source_hashes,
        )
    source_structure = canonical_dict(source_theorem)
    claim_structure = canonical_dict(claim_theorem)
    formal_structure = canonical_dict(formal_theorem)
    if source_structure != claim_structure:
        return (
            CorrespondenceStatus.MISMATCH,
            "The source statement does not match the claim formulation.",
            spec.source_span_ids,
            source_hashes,
        )
    if formal_structure != claim_structure:
        return (
            CorrespondenceStatus.MISMATCH,
            f"The {binding.system} formal header does not match the claim formulation.",
            spec.source_span_ids,
            source_hashes,
        )
    rules = ", ".join(sorted(used_rules))
    return (
        CorrespondenceStatus.ALIGNED,
        f"Source, claim, and {binding.system} header align structurally under: {rules}. "
        "Semantic equivalence is not established.",
        spec.source_span_ids,
        source_hashes,
    )


def evaluate_correspondence(
    repo_root: Path,
    communication: TheoremCommunication,
    claim: Claim,
    specs: tuple[CorrespondenceSpec, ...],
    profile_checks: tuple[ValidationCheck, ...],
    results_by_binding: dict[str, tuple[object, ...]],
) -> tuple[CorrespondenceAudit, ...]:
    if not specs:
        return ()
    audits: list[CorrespondenceAudit] = []
    for spec in specs:
        check = next(
            (item for item in profile_checks if item.check_id == spec.check_id),
            None,
        )
        if check is None or check.purpose is not ValidationPurpose.CORRESPONDENCE:
            raise CorrespondenceEvaluationError(
                f"correspondence spec {spec.check_id!r} has no profile check"
            )
        if check.formalization_binding_id != spec.formalization_binding_id:
            raise CorrespondenceEvaluationError(
                f"correspondence spec {spec.check_id!r} binding mismatch"
            )
        binding = next(
            (
                item
                for item in claim.formalizations
                if item.binding_id == spec.formalization_binding_id
            ),
            None,
        )
        if binding is None:
            raise CorrespondenceEvaluationError(
                f"correspondence spec {spec.check_id!r} has unknown binding"
            )
        status, details, span_ids, source_hashes = _source_check_status(
            repo_root,
            communication,
            claim,
            spec,
            check,
            binding,
            results_by_binding,
        )
        audit = build_correspondence_audit(
            communication_id=communication.communication_id,
            claim_fingerprint=claim.fingerprint,
            method=CorrespondenceMethod.STRUCTURAL,
            status=status,
            checks=(
                CorrespondenceCheck(
                    check_id=check.check_id,
                    method=CorrespondenceMethod.STRUCTURAL,
                    status=status,
                    communication_id=communication.communication_id,
                    claim_fingerprint=claim.fingerprint,
                    formalization_binding_id=binding.binding_id,
                    source_span_ids=span_ids,
                    source_hashes=source_hashes,
                    details=details,
                    limitations=(
                        "Structural alignment only; semantic equivalence is not established.",
                    ),
                ),
            ),
            reviewer_attestation=None,
            limitations=(
                "No reviewer attestation exists.",
                "Structural alignment does not establish unrestricted semantic equivalence.",
            ),
        )
        audits.append(audit)
    return tuple(audits)
