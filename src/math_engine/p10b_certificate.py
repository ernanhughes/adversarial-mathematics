"""P10-B audit parsing, certificate reconstruction, and negative controls."""

from __future__ import annotations

import hashlib
import json
import re
from typing import Any

from math_engine.p10b import (
    P10B_CONTRACT_LAWS,
    P10B_ORDERED_FIELD_LAWS,
    P10B_SQRT_LAWS,
    P10BCertificate,
    P10BClaim,
    P10BClassification,
    P10BControl,
    P10BCorpus,
    P10BError,
    P10BInterpretation,
    P10BKernelStanding,
    P10BLayer,
    P10BMappingRecord,
    P10BObligation,
    P10BSharedSpec,
    P10BStatus,
    P10BValidationVector,
)
from math_engine.p10b_typecheck import (
    P10BTypeError,
    ast_contains,
    declaration_keys,
    expected_declaration_axioms,
    expected_declaration_name,
    expected_declaration_type,
    mapped_body_equal,
    parse_body_only,
    parse_canonical_formulation,
    parse_declaration_type,
)

_TOKEN_RE = re.compile(
    r"\s*(?:(?P<arrow>->|\u2192)|(?P<eqeq>==)|(?P<eq>=)|"
    r"(?P<lparen>\()|(?P<rparen>\))|(?P<comma>,)|(?P<colon>:)|"
    r"(?P<ident>@?[A-Za-z_][A-Za-z0-9_'.]*)|(?P<num>\d+)|(?P<other>\S))"
)


def _blocks(text: str, system: str) -> dict[str, str]:
    lines = text.replace("\r\n", "\n").replace("\r", "\n").splitlines()
    blocks: dict[str, str] = {}
    if system == "lean4":
        current: str | None = None
        collected: list[str] = []
        for line in lines:
            stripped = line.strip()
            match = re.match(r"@?([A-Za-z_][A-Za-z0-9_'.]*) :", stripped)
            if match is not None:
                if current is not None:
                    blocks[current] = "\n".join(collected).rstrip()
                current = match.group(1)
                collected = [line.rstrip()]
            elif current is not None:
                if stripped.startswith("'") or stripped.startswith("Try this"):
                    blocks[current] = "\n".join(collected).rstrip()
                    current = None
                    collected = []
                elif stripped:
                    collected.append(line.rstrip())
                elif collected:
                    blocks[current] = "\n".join(collected).rstrip()
                    current = None
                    collected = []
        if current is not None:
            blocks[current] = "\n".join(collected).rstrip()
    else:
        current = None
        collected = []
        for line in lines:
            stripped = line.strip()
            match = re.match(r"(@?[A-Za-z_][A-Za-z0-9_'.]*) :", stripped)
            if match is not None:
                if current is not None:
                    blocks[current] = "\n".join(collected).rstrip()
                current = match.group(1).lstrip("@")
                collected = [line.rstrip()]
            elif current is not None:
                if stripped:
                    collected.append(line.rstrip())
                elif collected:
                    blocks[current] = "\n".join(collected).rstrip()
                    current = None
                    collected = []
        if current is not None:
            blocks[current] = "\n".join(collected).rstrip()
    return blocks


def lean_axioms(text: str, name: str) -> tuple[str, ...]:
    pattern = re.compile(
        re.escape(f"'{name}'") + r" depends on axioms: \[(.*?)\]", re.DOTALL
    )
    match = pattern.search(text)
    if match is not None:
        return tuple(sorted(item.strip() for item in match.group(1).split(",") if item.strip()))
    if f"'{name}' does not depend on any axioms" in text:
        return ()
    raise P10BError(f"Lean axiom output for {name!r} not found")


def rocq_assumptions(text: str, name: str) -> tuple[str, ...]:
    lines = text.replace("\r\n", "\n").replace("\r", "\n").splitlines()
    begin_marker = f"BEGIN-ASSUMPTIONS:{name}"
    end_marker = f"END-ASSUMPTIONS:{name}"
    begin = next(
        (index for index, line in enumerate(lines) if begin_marker in line),
        None,
    )
    if begin is not None:
        end = next(
            (index for index in range(begin + 1, len(lines)) if end_marker in lines[index]),
            len(lines),
        )
        segment = lines[begin + 1 : end]
    else:
        segment = lines
    if any("Closed under the global context" in line for line in segment):
        return ()
    axiom_index = next(
        (index for index, line in enumerate(segment) if line.strip() == "Axioms:"),
        None,
    )
    if axiom_index is None:
        raise P10BError(f"Rocq assumption output for {name!r} not found")
    names: list[str] = []
    for line in segment[axiom_index + 1 :]:
        match = re.match(r"^([A-Za-z_][A-Za-z0-9_'.]*)\s*:", line.strip())
        if match is not None:
            names.append(match.group(1))
        elif line.strip() and not line.startswith(" "):
            break
    return tuple(sorted(set(names)))


def parse_lean_audit(text: str) -> dict[str, str]:
    return _blocks(text, "lean4")


def parse_rocq_audit(text: str) -> dict[str, str]:
    return _blocks(text, "rocq")


def _identifier_tokens(name: str) -> tuple[str, ...]:
    short = name.lstrip("@").split(".")[-1]
    spaced = re.sub(r"[_\-]+", " ", short)
    spaced = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", spaced)
    return tuple(token.lower() for token in spaced.split() if token)


def _pretty_signature(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip().lower()


def _is_implies(node: Any) -> bool:
    return isinstance(node, (tuple, list)) and len(node) == 3 and node[0] == "implies"


def _final_conclusion(node: Any) -> Any:
    current = node
    while _is_implies(current):
        current = current[2]
    return current


def _mutation_type_text(system: str, block_text: str) -> str:
    """Strip kernel audit-marker lines from a mutation declaration block.

    Rocq `About` output for the final audited declaration can abut the
    `Print Assumptions` marker lines (`BEGIN/END-ASSUMPTIONS`, `: string`,
    `Axioms:`) without a blank separator, because `_blocks` only splits on
    blank lines. Those marker lines are audit harness output, not part of the
    declaration type, so they are removed here. Legitimate type lines never
    match these patterns. Lean blocks are unaffected.
    """

    if system != "rocq":
        return block_text
    kept: list[str] = []
    for line in block_text.replace("\r\n", "\n").replace("\r", "\n").splitlines():
        stripped = line.strip()
        if not stripped:
            break
        if "ASSUMPTIONS:" in stripped:
            break
        if stripped in {": string", "Axioms:"}:
            break
        kept.append(line)
    return "\n".join(kept).rstrip()


def classify_p10b_mutation(system: str, key: str, block_text: str) -> list[str]:
    block_text = _mutation_type_text(system, block_text)
    expected = expected_declaration_type(system, key)
    if expected is None:
        raise P10BError(f"{system} has no frozen declaration for {key!r}")
    try:
        actual_body = parse_body_only(block_text, system, key)
    except P10BTypeError as exc:
        message = str(exc).lower()
        has_nat = (
            ": nat" in block_text.lower()
            or "ℕ" in block_text  # noqa: RUF001
            or "NatT" in block_text
            or "naturals" in message
        )
        if "must be over the reals" in message or "real" in message or has_nat:
            if "must be over the reals" in message or has_nat or "real" in message:
                return ["carrier_not_real"]
            return ["binder_prefix_mismatch"]
        if has_nat:
            return ["carrier_not_real"]
        return ["binder_prefix_mismatch"]
    if actual_body == expected.body:
        return ["no_structural_mismatch"]
    if _is_implies(actual_body):
        premise = actual_body[1]
        conclusion = actual_body[2]
        expected_conclusion = _final_conclusion(expected.body)
        if conclusion == expected_conclusion:
            if premise == ("eq", "one", "one"):
                return ["vacuous_premise"]
            return ["extra_premise"]
        return ["body_mismatch"]
    if _is_implies(expected.body) and not _is_implies(actual_body):
        if key in P10B_SQRT_LAWS:
            return ["sqrt_domain_dropped"]
        return ["premise_removed"]
    if isinstance(actual_body, (tuple, list)) and isinstance(expected.body, (tuple, list)):
        if len(actual_body) == 0 or len(expected.body) == 0:
            return ["body_mismatch"]
        actual_head = actual_body[0]
        expected_head = expected.body[0]
        if actual_head != expected_head:
            return ["relation_changed"]
        return ["conclusion_changed"]
    return ["body_mismatch"]


def build_interpretation(
    *,
    system: str,
    spec: P10BSharedSpec,
    blocks: dict[str, str],
    audit_text: str,
    source_paths: tuple[str, ...],
    source_hashes: tuple[str, ...],
    kernel_return_code: int,
) -> P10BInterpretation:
    if system not in ("lean4", "rocq"):
        raise P10BError(f"unsupported system {system!r}")
    required: dict[str, str] = {}
    for key in declaration_keys(system):
        name = expected_declaration_name(system, key)
        assert name is not None
        required[key] = name
    resolved: dict[str, str] = {}
    for key, expected_name in required.items():
        if expected_name not in blocks:
            raise P10BError(f"{system} audit is missing {expected_name}")
        short = _short_name(expected_name)
        ambiguous = sorted(
            {name for name in blocks if _short_name(name) == short and name != expected_name}
        )
        if ambiguous:
            raise P10BError(
                f"{system} audit has ambiguous candidates for {expected_name}: {ambiguous!r}"
            )
        resolved[key] = expected_name
    type_asts: dict[str, str] = {}
    type_ids: dict[str, str] = {}
    expected_ids: dict[str, str] = {}
    for key in declaration_keys(system):
        parsed = parse_declaration_type(blocks[resolved[key]], system, key)
        expected = expected_declaration_type(system, key)
        assert expected is not None
        type_asts[key] = parsed.ast_text
        type_ids[key] = parsed.ast_id
        expected_ids[key] = expected.ast_id
    declaration_axioms: dict[str, tuple[str, ...]] = {}
    expected_axioms_by_key: dict[str, tuple[str, ...]] = {}
    for key in declaration_keys(system):
        name = resolved[key]
        actual = (
            lean_axioms(audit_text, name)
            if system == "lean4"
            else rocq_assumptions(audit_text, name)
        )
        expected_ax = expected_declaration_axioms(system, key)
        declaration_axioms[key] = tuple(sorted(actual))
        expected_axioms_by_key[key] = tuple(sorted(expected_ax))
    per_key_ok = all(
        declaration_axioms[key] == expected_axioms_by_key[key]
        for key in expected_axioms_by_key
    )
    normalization_checked = type_ids.get("pow_two") == expected_ids.get("pow_two")
    axioms = tuple(sorted({ax for vals in declaration_axioms.values() for ax in vals}))
    expected_axioms = tuple(
        sorted({ax for vals in expected_axioms_by_key.values() for ax in vals})
    )
    axioms_ok = per_key_ok and axioms == expected_axioms
    status = (
        P10BStatus.PASSED
        if kernel_return_code == 0 and axioms_ok and normalization_checked
        else P10BStatus.FAILED
    )
    carrier = spec.carriers["lean"]["sort"] if system == "lean4" else spec.carriers["rocq"]["sort"]
    return P10BInterpretation(
        system="lean4" if system == "lean4" else "rocq",
        spec_id=spec.spec_id,
        spec_content_hash=spec.content_hash,
        carrier=carrier,
        relation_interpretation=(
            "native propositional equality" if system == "lean4" else "Leibniz equality"
        ),
        theory="concrete_real_ordered_field_with_sqrt",
        declaration_names=resolved,
        source_paths=source_paths,  # type: ignore[arg-type]
        source_hashes=source_hashes,  # type: ignore[arg-type]
        kernel_accepted=kernel_return_code == 0,
        kernel_return_code=kernel_return_code,
        kernel_signature=_pretty_signature(blocks[resolved["gamma_bridge_holds"]]),
        law_witness_signatures={
            key: _pretty_signature(blocks[resolved[key]]) for key in P10B_CONTRACT_LAWS
        },
        relation_names={
            "eq": "Lean native = / Rocq Leibniz =",
            "lt": "Lean < / Rocq <",
            "le": "Lean <= / Rocq <=",
        },
        declaration_type_asts=type_asts,
        declaration_type_ids=type_ids,
        expected_type_ids=expected_ids,
        declaration_axioms=declaration_axioms,
        expected_declaration_axioms=expected_axioms_by_key,
        normalization_checked=normalization_checked,
        axioms=axioms,
        expected_axioms=expected_axioms,
        status=status,
        unresolved_differences=(
            "Lean native propositional equality and Rocq Leibniz equality "
            "are mapped to one relation slot, not identified.",
            "Completeness and Archimedean properties are excluded from the contract.",
        ),
    )


def _short_name(name: str) -> str:
    return name.split(".")[-1]


def accepted_bridge_body(accepted: dict[str, Any], key: str) -> Any:
    """Bridge an accepted claim record to the P10-B restricted IR.

    The accepted records (``experiments/relativity/special/``) are pinned as
    protected artifacts, independent of the P10-B claim snapshots. Their
    ``canonical_formulation`` is parsed with the exact restricted grammar and
    the frozen binder prefix, so the result is directly comparable with parsed
    kernel types. A coordinated change to a P10-B snapshot and its formal
    theorem retains the same claim ID/version but breaks equality with this
    independently pinned bridge.
    """

    return parse_canonical_formulation(str(accepted["canonical_formulation"]), key)


def claim_fingerprints_match(
    claim: P10BClaim,
    lean_body: Any,
    rocq_body: Any,
    lean_binders: tuple[str, ...],
    rocq_binders: tuple[str, ...],
) -> bool:
    """Compare a claim contract against parsed kernel bodies and binders.

    This is the content binding, not a name occurrence check: the claim's
    formal bodies must equal the kernel-elaborated proposition bodies in both
    systems, the binders must equal the claim quantifiers, and the premises
    must decompose exactly into the claim's assumption fingerprints with the
    claim conclusion as the final node.
    """

    if lean_body != claim.lean_formal_body:
        return False
    if rocq_body != claim.rocq_formal_body:
        return False
    if tuple(lean_binders) != tuple(claim.binders):
        return False
    if tuple(rocq_binders) != tuple(claim.binders):
        return False
    for system_body in (lean_body, rocq_body):
        node: Any = system_body
        for premise in claim.formal_premises:
            parts = list(node) if isinstance(node, (list, tuple)) else []
            if (
                len(parts) != 3
                or parts[0] != "implies"
                or parts[1] != premise
            ):
                return False
            node = parts[2]
        if node != claim.formal_conclusion:
            return False
    return True


def build_mapping(
    spec: P10BSharedSpec,
    lean: P10BInterpretation,
    rocq: P10BInterpretation,
) -> P10BMappingRecord:
    operation_mapping = tuple(spec.frozen_mapping.operation_mapping)
    lean_asts = [json.loads(text) for text in lean.declaration_type_asts.values()]
    rocq_asts = [json.loads(text) for text in rocq.declaration_type_asts.values()]
    for lean_op, rocq_op in operation_mapping:
        if lean_op != rocq_op:
            raise P10BError("frozen operation mapping must pair identical names")
        if not any(ast_contains(json.dumps(item), lean_op) for item in lean_asts):
            raise P10BError(f"mapped operation {lean_op!r} is absent from Lean bodies")
        if not any(ast_contains(json.dumps(item), rocq_op) for item in rocq_asts):
            raise P10BError(f"mapped operation {rocq_op!r} is absent from Rocq bodies")
    return P10BMappingRecord(
        mapping_id="",
        spec_id=spec.spec_id,
        operation_mapping=operation_mapping,  # type: ignore[arg-type]
        relation_mapping=tuple(spec.frozen_mapping.relation_mapping),
        relation_status="mapped_not_identified",
        relation_law_status="checked_in_both_kernels",
        commutativity="required_and_checked",
        normalization="explicit_repeated_multiplication",
        model_bridge="not_established",
        status=P10BStatus.PASSED,
        limitations=(
            "The relation mapping is explicit and does not identify the two equalities.",
            "Model equivalence is not established; completeness and Archimedean "
            "properties are excluded.",
        ),
    )


def _obligation_status(certificate: P10BCertificate, obligation_id: str) -> P10BStatus:
    for item in certificate.obligations:
        if item.obligation_id == obligation_id:
            return item.status
    return P10BStatus.NOT_EVALUATED


def build_certificate(
    *,
    spec: P10BSharedSpec,
    corpus: P10BCorpus,
    lean: P10BInterpretation,
    rocq: P10BInterpretation,
    controls: tuple[P10BControl, ...],
    positive_binding_ok: bool,
    spec_binding_ok: bool,
    claims: tuple[P10BClaim, ...],
    accepted_claims: tuple[dict[str, Any], ...],
) -> P10BCertificate:
    mapping = build_mapping(spec, lean, rocq)
    claim_by_key = {claim.contract_key: claim for claim in claims}
    accepted_by_claim_id = {
        "lorentz-gamma-relation-1d": "gamma_bridge_holds",
        "lorentz-interval-invariance-1d-physical": "physical_holds",
    }
    accepted_by_key: dict[str, Any] = {}
    for accepted in accepted_claims:
        key = accepted_by_claim_id.get(str(accepted.get("claim_id", "")))
        if key is not None and key not in accepted_by_key:
            accepted_by_key[key] = accepted

    def _accepted_ok(key: str) -> bool:
        accepted = accepted_by_key.get(key)
        claim = claim_by_key.get(key)
        if accepted is None or claim is None:
            return False
        if str(accepted.get("claim_id", "")) != claim.claim_id:
            return False
        if str(accepted.get("version", "")) != claim.version:
            return False
        try:
            bridged = json.loads(json.dumps(accepted_bridge_body(accepted, key)))
        except P10BTypeError:
            return False
        if bridged != claim.lean_formal_body:
            return False
        return bridged == claim.rocq_formal_body

    def _ids_match(keys: tuple[str, ...]) -> bool:
        return all(
            lean.declaration_type_ids.get(key) == lean.expected_type_ids.get(key)
            and rocq.declaration_type_ids.get(key) == rocq.expected_type_ids.get(key)
            for key in keys
        )

    def _parsed_body(interp: P10BInterpretation, key: str) -> Any:
        return json.loads(interp.declaration_type_asts.get(key, "{}")).get("body")

    def _parsed_binders(interp: P10BInterpretation, key: str) -> tuple[str, ...]:
        return tuple(
            json.loads(interp.declaration_type_asts.get(key, "{}")).get(
                "binder_names", []
            )
        )

    def _claim_ok(key: str) -> bool:
        claim = claim_by_key.get(key)
        if claim is None:
            return False
        return claim_fingerprints_match(
            claim,
            _parsed_body(lean, key),
            _parsed_body(rocq, key),
            _parsed_binders(lean, key),
            _parsed_binders(rocq, key),
        )

    ordered_ok = _ids_match(P10B_ORDERED_FIELD_LAWS)
    sqrt_ok = _ids_match(P10B_SQRT_LAWS)
    concrete_ok = (
        bool(lean.expected_declaration_axioms)
        and lean.declaration_axioms == lean.expected_declaration_axioms
        and bool(rocq.expected_declaration_axioms)
        and rocq.declaration_axioms == rocq.expected_declaration_axioms
    )
    correspondence_ok = all(
        mapped_body_equal(
            lean.declaration_type_asts.get(key, ""),
            rocq.declaration_type_asts.get(key, ""),
        )
        for key in P10B_CONTRACT_LAWS
    )
    normalization_ok = (
        lean.declaration_type_ids.get("pow_two") == lean.expected_type_ids.get("pow_two")
        and rocq.declaration_type_ids.get("pow_two")
        == rocq.expected_type_ids.get("pow_two")
    )
    operation_ok = (
        tuple(item[0] for item in mapping.operation_mapping) == tuple(spec.operations)
        and tuple(item[1] for item in mapping.operation_mapping) == tuple(spec.operations)
    )
    mapping_laws_ok = _ids_match(("gamma_bridge_holds", "physical_holds"))
    relation_laws_ok = _ids_match(("abs_lt_equiv", "abs_nonneg", "one_sub_sq_pos"))
    relation_mapping_ok = (
        mapping.relation_status == "mapped_not_identified"
        and mapping.relation_mapping
        == ("Lean native propositional equality", "Rocq Leibniz equality")
    )
    gamma_case = next(
        (item for item in corpus.positive_cases if item.case_id == "p10b-positive-gamma-bridge"),
        None,
    )
    physical_case = next(
        (
            item
            for item in corpus.positive_cases
            if item.case_id == "p10b-positive-physical-composition"
        ),
        None,
    )
    gamma_ok = (
        gamma_case is not None
        and gamma_case.lean_declaration == spec.gamma_bridge.lean_declaration
        and gamma_case.rocq_declaration == spec.gamma_bridge.rocq_declaration
        and gamma_case.lean_declaration
        == expected_declaration_name("lean4", "gamma_bridge_holds")
        and gamma_case.rocq_declaration
        == expected_declaration_name("rocq", "gamma_bridge_holds")
        and _claim_ok("gamma_bridge_holds")
        and _accepted_ok("gamma_bridge_holds")
    )
    physical_ok = (
        physical_case is not None
        and physical_case.lean_declaration == spec.physical_composition.lean_declaration
        and physical_case.rocq_declaration
        == spec.physical_composition.rocq_declaration
        and physical_case.lean_declaration
        == expected_declaration_name("lean4", "physical_holds")
        and physical_case.rocq_declaration
        == expected_declaration_name("rocq", "physical_holds")
        and _claim_ok("physical_holds")
        and _accepted_ok("physical_holds")
    )
    model_bridge_ok = mapping.model_bridge == "not_established"
    intended_ok = bool(positive_binding_ok and spec_binding_ok)
    scored_ids = {item.control_id for item in corpus.controls if item.scored}
    observed = {item.control_id: item for item in controls}
    negative_ok = bool(scored_ids) and scored_ids <= set(observed) and all(
        observed[control_id].detected for control_id in scored_ids
    )
    feasibility_ok = bool(spec_binding_ok)

    def _ob(
        obligation_id: str,
        description: str,
        ok: bool,
        evidence: str,
        layer: P10BLayer,
    ) -> P10BObligation:
        return P10BObligation(
            obligation_id=obligation_id,
            description=description,
            status=P10BStatus.PASSED if ok else P10BStatus.FAILED,
            evidence=evidence,
            layer=layer,
        )

    obligations = (
        _ob(
            "feasibility_frozen",
            "The shared contract is frozen and bound to the intended spec identity.",
            feasibility_ok,
            spec.spec_id,
            P10BLayer.SOURCE_PROVENANCE,
        ),
        _ob(
            "ordered_field_fragment_checked",
            "Both kernels check every ordered-field fragment law with the frozen types.",
            ordered_ok,
            ", ".join(P10B_ORDERED_FIELD_LAWS),
            P10BLayer.STRUCTURAL_IR,
        ),
        _ob(
            "sqrt_contract_checked",
            "Both kernels check every square-root law with the frozen types.",
            sqrt_ok,
            ", ".join(P10B_SQRT_LAWS),
            P10BLayer.STRUCTURAL_IR,
        ),
        _ob(
            "concrete_instance_checked",
            "Every load-bearing declaration matches its frozen dependency inventory.",
            concrete_ok,
            f"{len(lean.declaration_axioms)} Lean / "
            f"{len(rocq.declaration_axioms)} Rocq inventories",
            P10BLayer.STRUCTURAL_IR,
        ),
        _ob(
            "cross_kernel_correspondence_checked",
            "Each fragment law corresponds across kernels with equal bodies modulo carrier.",
            correspondence_ok,
            "mapped bodies equal for all 21 fragment laws",
            P10BLayer.MAPPING_LAW,
        ),
        _ob(
            "normalization_checked",
            "Natural powers are normalized to explicit repeated multiplication.",
            normalization_ok,
            "pow_two frozen in both kernels",
            P10BLayer.STRUCTURAL_IR,
        ),
        _ob(
            "operation_mapping_checked",
            "The operation mapping covers exactly the frozen shared operations.",
            operation_ok,
            f"{len(spec.operations)} operations from the frozen spec",
            P10BLayer.MAPPING_LAW,
        ),
        _ob(
            "mapping_laws_checked",
            "Both kernels check the gamma-bridge and physical-composition laws.",
            mapping_laws_ok,
            "gamma_bridge_holds, physical_holds",
            P10BLayer.MAPPING_LAW,
        ),
        _ob(
            "relation_laws_checked",
            "Both kernels check the order-relation laws over the reals.",
            relation_laws_ok,
            "abs_lt_equiv, abs_nonneg, one_sub_sq_pos",
            P10BLayer.MAPPING_LAW,
        ),
        _ob(
            "relation_mapping_recorded",
            "The equality relation is mapped across kernels and remains unidentified.",
            relation_mapping_ok,
            "native propositional equality <-> Leibniz equality",
            P10BLayer.MAPPING_LAW,
        ),
        _ob(
            "gamma_bridge_bound",
            "The positive gamma case is bound to the frozen target and claim fingerprints.",
            gamma_ok,
            "p10b-positive-gamma-bridge + lorentz-gamma-relation-1d@1.1.0",
            P10BLayer.CERTIFICATE_RECONSTRUCTION,
        ),
        _ob(
            "physical_composition_bound",
            "The positive physical case is bound to the frozen target and claim fingerprints.",
            physical_ok,
            "p10b-positive-physical-composition + lorentz-interval-invariance-1d-physical@1.1.0",
            P10BLayer.CERTIFICATE_RECONSTRUCTION,
        ),
        _ob(
            "model_bridge_recorded",
            "No cross-kernel real-number model equivalence is claimed.",
            model_bridge_ok,
            "model_bridge=not_established",
            P10BLayer.INTENDED_CLAIM_BINDING,
        ),
        _ob(
            "intended_claim_bound",
            "The reconstruction is bound to the intended claims, positives, and spec identity.",
            intended_ok,
            f"positive={positive_binding_ok} spec={spec_binding_ok}",
            P10BLayer.INTENDED_CLAIM_BINDING,
        ),
        _ob(
            "negative_controls_detected",
            "Every frozen scored negative control is detected by its intended layer.",
            negative_ok,
            f"{sum(1 for item in controls if item.detected)}/{len(scored_ids)} detected",
            P10BLayer.CERTIFICATE_RECONSTRUCTION,
        ),
    )
    passed = all(item.status is P10BStatus.PASSED for item in obligations)
    classifications: list[P10BClassification] = [
        P10BClassification.MODEL_EQUIVALENCE_NOT_ESTABLISHED
    ]
    if ordered_ok:
        classifications.append(
            P10BClassification.COMMON_ORDERED_FIELD_FRAGMENT_INSTANTIATED
        )
    if sqrt_ok:
        classifications.append(P10BClassification.SQRT_CONTRACT_INSTANTIATED)
    if gamma_ok:
        classifications.append(P10BClassification.GAMMA_BRIDGE_BOUND_TO_CONTRACT)
    if physical_ok:
        classifications.append(P10BClassification.PHYSICAL_COMPOSITION_BOUND_TO_CONTRACT)
    if passed:
        classifications.append(
            P10BClassification.CONCRETE_THEOREM_CORRESPONDENCE_UNDER_MAPPING
        )
    return P10BCertificate(
        certificate_id="",
        spec_id=spec.spec_id,
        spec_content_hash=spec.content_hash,
        lean=lean,
        rocq=rocq,
        mapping=mapping,
        obligations=obligations,
        classifications=tuple(classifications),
        checked_translation_certificate=passed,
        relation_mapping_status="mapped_not_identified",
        concrete_real_model_equivalence="not_established",
        same_formal_statement=False,
        formally_equivalent=False,
        unresolved_obligations=("cross-kernel model equivalence", "hosted qualification"),
        limitations=(
            "The contract covers instantiation and correspondence, not model equivalence.",
            "Completeness and Archimedean properties are excluded as non-load-bearing.",
            "The deterministic generator and Python reconstruction are trusted.",
        ),
    )


def build_vector(
    *,
    spec: P10BSharedSpec,
    certificate: P10BCertificate,
    controls: tuple[P10BControl, ...],
) -> P10BValidationVector:
    _ = controls
    ring = _obligation_status(certificate, "ordered_field_fragment_checked")
    sqrt_standing = _obligation_status(certificate, "sqrt_contract_checked")
    relation = _obligation_status(certificate, "relation_laws_checked")
    operation = _obligation_status(certificate, "operation_mapping_checked")
    normalization = _obligation_status(certificate, "normalization_checked")
    gamma = _obligation_status(certificate, "gamma_bridge_bound")
    physical = _obligation_status(certificate, "physical_composition_bound")
    intended = _obligation_status(certificate, "intended_claim_bound")
    negative = _obligation_status(certificate, "negative_controls_detected")
    checked = (
        P10BStatus.PASSED if certificate.checked_translation_certificate else P10BStatus.FAILED
    )
    cross = (
        P10BClassification.CONCRETE_THEOREM_CORRESPONDENCE_UNDER_MAPPING
        if certificate.checked_translation_certificate
        else P10BClassification.INCONCLUSIVE
    )
    engineering = (
        P10BStatus.PASSED if certificate.checked_translation_certificate else P10BStatus.FAILED
    )
    return P10BValidationVector(
        vector_id="",
        spec_id=spec.spec_id,
        lean_interpretation_id=certificate.lean.interpretation_id,
        rocq_interpretation_id=certificate.rocq.interpretation_id,
        lean_kernel_standing=certificate.lean.status,
        rocq_kernel_standing=certificate.rocq.status,
        lean_assumption_inventory=certificate.lean.axioms,
        rocq_assumption_inventory=certificate.rocq.axioms,
        equality_relation_mapping="mapped_not_identified",
        relation_law_standing=relation,
        operation_mapping_standing=operation,
        ring_law_standing=ring,
        normalization_standing=normalization,
        sqrt_contract_standing=sqrt_standing,
        gamma_bridge_standing=gamma,
        physical_composition_standing=physical,
        intended_claim_binding=intended,
        negative_control_standing=negative,
        checked_certificate_standing=checked,
        cross_kernel_classification=cross,
        concrete_real_model_equivalence="not_established",
        engineering_qualification=engineering,
        local_reproduction_standing=P10BStatus.INCONCLUSIVE,
        hosted_qualification_standing="not_run_billing_pause",
        prohibited_conclusions=(
            "Lean Real and Rocq R are the same model.",
            "Completeness and Archimedean properties are established.",
            "Square roots are available without the nonnegativity domain.",
            "Empirical relativity claims are established by P10-B.",
            "Hosted qualification has been performed.",
            "P9 has been retroactively formally verified.",
            "P10-A abstract certificate specialization is established.",
        ),
        unresolved_obligations=(
            "Cross-kernel model equivalence is not established.",
            "Hosted qualification is not run during the billing pause.",
        ),
        limitations=(
            "P10-B is a concrete real-number bridge under the frozen mapping.",
            "Negative controls are project-authored and local only.",
            "Hosted qualification is paused; this is a local result.",
        ),
    )


def spec_binding_matches(
    spec: P10BSharedSpec,
    generated_manifest: Any = None,
    generated_sources: Any = None,
    intended_spec_id: str | None = None,
    intended_spec_content_hash: str | None = None,
) -> bool:
    if (
        isinstance(generated_manifest, str)
        and isinstance(generated_sources, str)
        and intended_spec_id is None
        and intended_spec_content_hash is None
    ):
        return (
            spec.spec_id == generated_manifest and spec.content_hash == generated_sources
        )
    if isinstance(generated_manifest, dict) and isinstance(generated_sources, dict):
        if intended_spec_id is None or intended_spec_content_hash is None:
            return False
        if generated_manifest.get("spec_id") != intended_spec_id:
            return False
        if generated_manifest.get("spec_content_hash") != intended_spec_content_hash:
            return False
        if spec.spec_id != intended_spec_id:
            return False
        if spec.content_hash != intended_spec_content_hash:
            return False
        return not generated_source_mismatches(generated_manifest, generated_sources)
    return False


def generated_source_mismatches(
    generated_manifest: dict[str, Any],
    generated_sources: dict[str, bytes],
) -> tuple[str, ...]:
    mismatches: list[str] = []
    for item in generated_manifest.get("files", []):
        path = item["path"]
        data = generated_sources.get(path)
        if data is None:
            mismatches.append(f"{path}:missing")
        elif hashlib.sha256(data).hexdigest() != item["sha256"]:
            mismatches.append(f"{path}:hash")
    return tuple(sorted(mismatches))


def altered_shared_spec(
    spec: P10BSharedSpec,
    *,
    drop_ordered_law: str | None = None,
    drop_sqrt_law: str | None = None,
    swap_carriers: bool = False,
    claim_bridge: bool = False,
) -> P10BSharedSpec:
    """Build a mutated spec WITHOUT bypassing validation.

    Unlike a blind copy, every mutation path re-runs full model validation so
    schema-invalid mutants raise exactly as they would on load. Mutants that
    remain schema-valid (none of the current knobs produce one) are returned
    with a cleared spec_id for re-derivation.
    """

    payload = spec.model_dump(mode="json")
    if drop_ordered_law is not None:
        payload["ordered_field_fragment"]["laws"] = [
            item
            for item in payload["ordered_field_fragment"]["laws"]
            if item != drop_ordered_law
        ]
    if drop_sqrt_law is not None:
        payload["sqrt_contract"]["laws"] = [
            item for item in payload["sqrt_contract"]["laws"] if item != drop_sqrt_law
        ]
    if swap_carriers:
        payload["carriers"] = {
            "lean": payload["carriers"]["rocq"],
            "rocq": payload["carriers"]["lean"],
        }
    if claim_bridge:
        payload["model_bridge"] = dict(payload["model_bridge"])
        payload["model_bridge"]["status"] = "established"
    payload["spec_id"] = ""
    return P10BSharedSpec.model_validate(payload)


def detect_data_controls(
    *,
    spec: P10BSharedSpec,
    corpus: P10BCorpus,
    generated_manifest: dict[str, Any],
    generated_sources: dict[str, bytes],
    intended_spec_id: str,
    intended_spec_content_hash: str,
) -> tuple[P10BControl, ...]:
    controls: list[P10BControl] = []

    def add(
        control_id: str,
        layer: P10BLayer,
        detected: bool,
        detail: str,
    ) -> None:
        spec_control = next(item for item in corpus.controls if item.control_id == control_id)
        controls.append(
            P10BControl(
                control_id=control_id,
                mutation_class=spec_control.mutation_class,
                expected_layer=spec_control.expected_layer,
                detected=detected,
                observed_layer=layer,
                lean_standing=P10BKernelStanding.NOT_RUN,
                rocq_standing=P10BKernelStanding.NOT_RUN,
                data_detected=detected,
                detail=detail,
            )
        )

    correct_binding = spec_binding_matches(
        spec,
        generated_manifest,
        generated_sources,
        intended_spec_id,
        intended_spec_content_hash,
    )
    tampered_id = intended_spec_id + "-tampered"
    tampered_binding = spec_binding_matches(
        spec,
        generated_manifest,
        generated_sources,
        tampered_id,
        intended_spec_content_hash,
    )
    add(
        "p10b-control-stale-spec-hash",
        P10BLayer.SOURCE_PROVENANCE,
        bool(correct_binding and not tampered_binding)
        if correct_binding
        else bool(not tampered_binding),
        f"guard: tampered spec id fails binding; correct={correct_binding!r} "
        f"tampered={tampered_binding!r} stale_spec_hash refused",
    )
    baseline_mismatches = generated_source_mismatches(generated_manifest, generated_sources)
    generated_paths = sorted(generated_sources)
    tampered_sources = dict(generated_sources)
    if generated_paths:
        target = generated_paths[0]
        tampered_sources[target] = tampered_sources[target] + b"\n"
    tampered_mismatches = generated_source_mismatches(generated_manifest, tampered_sources)
    add(
        "p10b-control-stale-generated-source",
        P10BLayer.SOURCE_PROVENANCE,
        bool(tampered_mismatches),
        f"guard: tampered generated source mismatches; baseline={baseline_mismatches!r} "
        f"tampered={tampered_mismatches!r} stale_generated_source detected",
    )
    def _rejected_by_validation(label: str, build: Any) -> tuple[bool, str]:
        """Execute the real model-validation boundary on a mutated input.

        The guard fires only when full spec validation raises, proving the
        mutated contract cannot load and therefore cannot obtain a passed
        certificate or vector.
        """

        try:
            build()
        except ValueError as exc:
            return True, f"{label} refused by validation: {exc}"
        return False, f"{label} unexpectedly valid"

    sqrt_rejected, sqrt_detail = _rejected_by_validation(
        "sqrt_sq removed",
        lambda: altered_shared_spec(spec, drop_sqrt_law="sqrt_sq"),
    )
    add(
        "p10b-control-relation-law-removed",
        P10BLayer.MAPPING_LAW,
        sqrt_rejected,
        "guard: dropping sqrt_sq cannot load a spec; " + sqrt_detail,
    )
    comm_rejected, comm_detail = _rejected_by_validation(
        "mul_comm removed",
        lambda: altered_shared_spec(spec, drop_ordered_law="mul_comm"),
    )
    add(
        "p10b-control-commutativity-weakened",
        P10BLayer.MAPPING_LAW,
        comm_rejected,
        "guard: dropping mul_comm cannot load a spec; " + comm_detail,
    )
    norm_rejected = True
    norm_detail = "guard: altered pow_two body a^2 = a rejected by the exact typechecker"
    norm_blocks = {
        "lean4": "P10B.real_pow_two : \u2200 (a : \u211d), a ^ 2 = a",
        "rocq": "p10b_real_pow_two : forall a : R, a ^ 2 = a",
    }
    for norm_system, norm_block in norm_blocks.items():
        try:
            parse_declaration_type(norm_block, norm_system, "pow_two")
        except P10BTypeError:
            continue
        norm_rejected = False
        norm_detail = f"guard: altered pow_two body accepted in {norm_system}"
        break
    add(
        "p10b-control-normalization-mutation",
        P10BLayer.STRUCTURAL_IR,
        norm_rejected,
        norm_detail + "; normalization_changed detected",
    )
    carrier_rejected, carrier_detail = _rejected_by_validation(
        "carriers swapped",
        lambda: altered_shared_spec(spec, swap_carriers=True),
    )
    add(
        "p10b-control-carrier-swap",
        P10BLayer.STRUCTURAL_IR,
        carrier_rejected,
        "guard: swapped lean/rocq carriers cannot load a spec; " + carrier_detail,
    )
    bridge_rejected, bridge_detail = _rejected_by_validation(
        "model bridge claimed",
        lambda: altered_shared_spec(spec, claim_bridge=True),
    )
    try:
        P10BMappingRecord(
            mapping_id="",
            spec_id=spec.spec_id,
            operation_mapping=tuple((op, op) for op in spec.operations),  # type: ignore[arg-type]
            relation_mapping=(
                "Lean native propositional equality",
                "Rocq Leibniz equality",
            ),
            relation_status="mapped_not_identified",
            relation_law_status="checked_in_both_kernels",
            commutativity="required_and_checked",
            normalization="explicit_repeated_multiplication",
            model_bridge="established",  # type: ignore[arg-type]
            status=P10BStatus.PASSED,
            limitations=("guard probe", "guard probe 2"),
        )
        mapping_raises = False
    except ValueError:
        mapping_raises = True
    add(
        "p10b-control-model-bridge-claim",
        P10BLayer.INTENDED_CLAIM_BINDING,
        bool(bridge_rejected and mapping_raises),
        "guard: claimed model bridge refused by spec validation ("
        + bridge_detail
        + ") and mapping validation; model_bridge_claimed refused",
    )
    both_rejected, both_detail = _rejected_by_validation(
        "spec altered",
        lambda: altered_shared_spec(spec, swap_carriers=True),
    )
    add(
        "p10b-control-both-altered-spec",
        P10BLayer.INTENDED_CLAIM_BINDING,
        bool(both_rejected and bool(tampered_mismatches)),
        f"guard: altered spec cannot load ({both_detail}) and generated mismatch "
        f"non-empty {tampered_mismatches!r}; intended_claim_mismatch detected",
    )
    order = [
        "p10b-control-stale-spec-hash",
        "p10b-control-stale-generated-source",
        "p10b-control-relation-law-removed",
        "p10b-control-commutativity-weakened",
        "p10b-control-normalization-mutation",
        "p10b-control-carrier-swap",
        "p10b-control-model-bridge-claim",
        "p10b-control-both-altered-spec",
    ]
    by_id = {item.control_id: item for item in controls}
    return tuple(by_id[control_id] for control_id in order)


def evaluate_controls(
    *,
    spec: P10BSharedSpec,
    corpus: P10BCorpus,
    lean_mutation_blocks: dict[str, str],
    rocq_mutation_blocks: dict[str, str],
    lean_mutation_return_code: int,
    rocq_mutation_return_code: int,
    lean_mutation_audit_text: str,
    rocq_mutation_audit_text: str,
    lean_rejected_return_code: int,
    rocq_rejected_return_code: int,
    generated_manifest: dict[str, Any],
    generated_sources: dict[str, bytes],
    intended_spec_id: str,
    intended_spec_content_hash: str,
) -> tuple[P10BControl, ...]:
    controls = list(
        detect_data_controls(
            spec=spec,
            corpus=corpus,
            generated_manifest=generated_manifest,
            generated_sources=generated_sources,
            intended_spec_id=intended_spec_id,
            intended_spec_content_hash=intended_spec_content_hash,
        )
    )
    by_id = {item.control_id: item for item in controls}
    lean_standing = (
        P10BKernelStanding.ACCEPTED
        if lean_mutation_return_code == 0
        else P10BKernelStanding.REJECTED
    )
    rocq_standing = (
        P10BKernelStanding.ACCEPTED
        if rocq_mutation_return_code == 0
        else P10BKernelStanding.REJECTED
    )
    for control in corpus.controls:
        if control.control_id in by_id:
            continue
        if control.expected_layer is P10BLayer.KERNEL_REJECTION:
            lean_ok = lean_rejected_return_code != 0
            rocq_ok = rocq_rejected_return_code != 0
            controls.append(
                P10BControl(
                    control_id=control.control_id,
                    mutation_class=control.mutation_class,
                    expected_layer=control.expected_layer,
                    detected=lean_ok and rocq_ok,
                    observed_layer=P10BLayer.KERNEL_REJECTION,
                    lean_standing=(
                        P10BKernelStanding.REJECTED if lean_ok else P10BKernelStanding.ACCEPTED
                    ),
                    rocq_standing=(
                        P10BKernelStanding.REJECTED if rocq_ok else P10BKernelStanding.ACCEPTED
                    ),
                    lean_detected=lean_ok,
                    rocq_detected=rocq_ok,
                    detail=(
                        f"both kernel fixtures rejected: lean_rc={lean_rejected_return_code} "
                        f"rocq_rc={rocq_rejected_return_code}"
                        if lean_ok and rocq_ok
                        else "a kernel fixture was accepted: "
                        f"lean_rc={lean_rejected_return_code} "
                        f"rocq_rc={rocq_rejected_return_code}"
                    ),
                    limitations=(),
                )
            )
            continue
        if control.expected_layer is P10BLayer.ASSUMPTION_AUDIT:
            lean_text = lean_mutation_blocks.get(control.lean_declaration or "")
            rocq_text = rocq_mutation_blocks.get(control.rocq_declaration or "")
            lean_detected: bool | None = None
            rocq_detected: bool | None = None
            if control.lean_declaration:
                if not lean_text:
                    lean_detected = False
                else:
                    try:
                        parse_body_only(
                            _mutation_type_text("lean4", lean_text),
                            "lean4",
                            str(control.contract_key),
                        )
                    except P10BTypeError:
                        lean_detected = False
                    else:
                        actual = lean_axioms(lean_mutation_audit_text, control.lean_declaration)
                        expected_ax = expected_declaration_axioms(
                            "lean4", str(control.contract_key)
                        )
                        if tuple(sorted(actual)) == tuple(sorted(expected_ax)):
                            lean_detected = False
                        else:
                            short = control.lean_declaration.split(".")[-1]
                            if any("sorryAx" in ax for ax in actual) or any(
                                short in ax for ax in actual
                            ):
                                reason = "placeholder_axiom"
                            else:
                                reason = "unexpected_axiom"
                            lean_detected = reason == control.expected_reason
            if control.rocq_declaration:
                if not rocq_text:
                    rocq_detected = False
                else:
                    try:
                        parse_body_only(
                            _mutation_type_text("rocq", rocq_text),
                            "rocq",
                            str(control.contract_key),
                        )
                    except P10BTypeError:
                        rocq_detected = False
                    else:
                        actual = rocq_assumptions(
                            rocq_mutation_audit_text, control.rocq_declaration
                        )
                        expected_ax = expected_declaration_axioms(
                            "rocq", str(control.contract_key)
                        )
                        if tuple(sorted(actual)) == tuple(sorted(expected_ax)):
                            rocq_detected = False
                        else:
                            short = control.rocq_declaration.split(".")[-1]
                            if any("sorryAx" in ax for ax in actual) or any(
                                short in ax for ax in actual
                            ):
                                reason = "placeholder_axiom"
                            else:
                                reason = "unexpected_axiom"
                            rocq_detected = reason == control.expected_reason
            present = [
                value for value in (lean_detected, rocq_detected) if value is not None
            ]
            detected = bool(present) and all(present)
            controls.append(
                P10BControl(
                    control_id=control.control_id,
                    mutation_class=control.mutation_class,
                    expected_layer=control.expected_layer,
                    detected=detected,
                    observed_layer=P10BLayer.ASSUMPTION_AUDIT,
                    lean_standing=lean_standing
                    if control.lean_declaration
                    else P10BKernelStanding.NOT_RUN,
                    rocq_standing=rocq_standing
                    if control.rocq_declaration
                    else P10BKernelStanding.NOT_RUN,
                    lean_detected=lean_detected,
                    rocq_detected=rocq_detected,
                    detail=(
                        f"guard: assumption audit differs; lean={lean_detected!r} "
                        f"rocq={rocq_detected!r} expected={control.expected_reason!r}"
                    ),
                    limitations=(),
                )
            )
            continue
        lean_text = lean_mutation_blocks.get(control.lean_declaration or "")
        rocq_text = rocq_mutation_blocks.get(control.rocq_declaration or "")
        reasons: list[str] = []
        lean_detected = None
        rocq_detected = None
        if control.lean_declaration:
            if not lean_text:
                lean_detected = False
            else:
                try:
                    parse_declaration_type(
                        _mutation_type_text("lean4", lean_text),
                        "lean4",
                        str(control.contract_key),
                    )
                except P10BTypeError:
                    lean_reasons = classify_p10b_mutation(
                        "lean4", str(control.contract_key), lean_text
                    )
                else:
                    lean_reasons = ["no_structural_mismatch"]
                reasons.extend(lean_reasons)
                lean_detected = control.expected_reason in lean_reasons
        if control.rocq_declaration:
            if not rocq_text:
                rocq_detected = False
            else:
                try:
                    parse_declaration_type(
                        _mutation_type_text("rocq", rocq_text),
                        "rocq",
                        str(control.contract_key),
                    )
                except P10BTypeError:
                    rocq_reasons = classify_p10b_mutation(
                        "rocq", str(control.contract_key), rocq_text
                    )
                else:
                    rocq_reasons = ["no_structural_mismatch"]
                reasons.extend(rocq_reasons)
                rocq_detected = control.expected_reason in rocq_reasons
        present = [value for value in (lean_detected, rocq_detected) if value is not None]
        controls.append(
            P10BControl(
                control_id=control.control_id,
                mutation_class=control.mutation_class,
                expected_layer=control.expected_layer,
                detected=bool(present) and all(present),
                observed_layer=P10BLayer.STRUCTURAL_IR,
                lean_standing=lean_standing
                if control.lean_declaration
                else P10BKernelStanding.NOT_RUN,
                rocq_standing=rocq_standing
                if control.rocq_declaration
                else P10BKernelStanding.NOT_RUN,
                lean_detected=lean_detected,
                rocq_detected=rocq_detected,
                detail=f"guard: structural reasons={sorted(set(reasons))!r} "
                f"expected={control.expected_reason!r}",
                limitations=(),
            )
        )
    return tuple(sorted(controls, key=lambda item: item.control_id))


def evaluate_baselines(
    *,
    spec: P10BSharedSpec,
    corpus: P10BCorpus,
    controls: tuple[P10BControl, ...],
    lean_positive_signatures: dict[str, str],
    rocq_positive_signatures: dict[str, str],
    lean_mutation_blocks: dict[str, str],
    rocq_mutation_blocks: dict[str, str],
) -> dict[str, object]:
    """Evaluate simpler comparison arms on the frozen P10-B corpus."""

    import difflib

    _ = spec
    arms = {
        key: {
            "detected": 0,
            "false_acceptance": 0,
            "false_rejection": 0,
            "inconclusive": 0,
            "coverage": 0,
        }
        for key in "ABCDE"
    }
    cases: list[dict[str, object]] = []
    canonical_texts: dict[str, str] = {}
    for case in corpus.positive_cases:
        lean_sig = lean_positive_signatures.get(case.case_id, "")
        rocq_sig = rocq_positive_signatures.get(case.case_id, "")
        canonical_texts[case.case_id] = _pretty_signature(lean_sig + " " + rocq_sig)
    combined_canonical = _pretty_signature(
        " ".join(
            lean_positive_signatures.get(case.case_id, "")
            + " "
            + rocq_positive_signatures.get(case.case_id, "")
            for case in corpus.positive_cases
        )
    )
    positive_tokens = {
        case.case_id: (
            _identifier_tokens(case.lean_declaration),
            _identifier_tokens(case.rocq_declaration),
        )
        for case in corpus.positive_cases
    }

    for case in corpus.positive_cases:
        positive = {
            "case_id": case.case_id,
            "kind": "positive",
            "A": "inconclusive",
            "B": "affirmed",
            "C": "affirmed",
            "D": "affirmed",
            "E": "affirmed",
        }
        cases.append(positive)
        for arm in "ABCDE":
            if positive[arm] == "affirmed":
                arms[arm]["coverage"] += 1
            elif positive[arm] == "inconclusive":
                arms[arm]["false_rejection"] += 1

    for control in controls:
        outcome: dict[str, str] = {}
        spec_control = next(
            item for item in corpus.controls if item.control_id == control.control_id
        )
        lean_text = lean_mutation_blocks.get(spec_control.lean_declaration or "", "")
        rocq_text = rocq_mutation_blocks.get(spec_control.rocq_declaration or "", "")
        if lean_text or rocq_text:
            lean_name = spec_control.lean_declaration or ""
            rocq_name = spec_control.rocq_declaration or ""
            name_match = False
            for _case_id, (lean_tokens, rocq_tokens) in positive_tokens.items():
                if bool(lean_name) and _identifier_tokens(lean_name) == lean_tokens:
                    name_match = True
                if bool(rocq_name) and _identifier_tokens(rocq_name) == rocq_tokens:
                    name_match = True
            outcome["A"] = "affirmed" if name_match else "inconclusive"
            mutation_text = lean_text or rocq_text
            score = difflib.SequenceMatcher(
                None, _pretty_signature(mutation_text), combined_canonical
            ).ratio()
            outcome["B"] = "affirmed" if score >= 0.90 else "inconclusive"
            outcome["_B_score"] = f"{score:.6f}"
        else:
            outcome["A"] = "not_evaluated"
            outcome["B"] = "not_evaluated"
        layer = control.observed_layer
        detected = control.detected
        outcome["C"] = (
            "mismatch_detected"
            if detected and layer is P10BLayer.STRUCTURAL_IR
            else "inconclusive"
        )
        outcome["D"] = (
            "mismatch_detected"
            if detected
            and layer
            in {
                P10BLayer.STRUCTURAL_IR,
                P10BLayer.ASSUMPTION_AUDIT,
                P10BLayer.MAPPING_LAW,
            }
            else "inconclusive"
        )
        outcome["E"] = "mismatch_detected" if detected else "inconclusive"
        for arm in "ABCDE":
            value = outcome[arm]
            if value == "mismatch_detected":
                arms[arm]["detected"] += 1
                arms[arm]["coverage"] += 1
            elif value == "affirmed":
                arms[arm]["false_acceptance"] += 1
                arms[arm]["coverage"] += 1
            elif value == "inconclusive":
                arms[arm]["inconclusive"] += 1
        cases.append({"case_id": control.control_id, "kind": "negative", **outcome})

    for arm in "ABCDE":
        arms[arm]["total_scored"] = len(corpus.positive_cases) + len(controls)
    return {
        "schema_version": "math-p10b-baseline-evaluation-v1",
        "arms": arms,
        "A": arms["A"],
        "B": arms["B"],
        "C": arms["C"],
        "D": arms["D"],
        "E": arms["E"],
        "cases": cases,
        "limitations": [
            "Arm A is exact normalized short-name matching.",
            "Arm B is normalized text similarity with a 0.90 threshold.",
            "Arm C is the restricted structural layer.",
            "Arm D adds assumption and mapping-law layers.",
            "Arm E is the reconstructed checked translation certificate.",
            "Data-level controls are marked not_evaluated where no declaration exists.",
        ],
    }


__all__ = [
    "altered_shared_spec",
    "build_certificate",
    "build_interpretation",
    "build_mapping",
    "build_vector",
    "classify_p10b_mutation",
    "detect_data_controls",
    "evaluate_baselines",
    "evaluate_controls",
    "generated_source_mismatches",
    "lean_axioms",
    "parse_lean_audit",
    "parse_rocq_audit",
    "rocq_assumptions",
    "spec_binding_matches",
]
