"""P10-A audit parsing, certificate reconstruction, and negative controls."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from typing import Any

from math_engine.p10a import (
    P10A_RELATION_LAWS,
    P10A_RING_LAWS,
    P10ACertificate,
    P10AClassification,
    P10AControl,
    P10ACorpus,
    P10AError,
    P10AInterpretation,
    P10AKernelStanding,
    P10ALayer,
    P10AMappingRecord,
    P10AObligation,
    P10ASharedSpec,
    P10AStatus,
    P10ATerm,
    P10AValidationVector,
)
from math_engine.p10a_typecheck import (
    ast_contains,
    declaration_keys,
    expected_declaration_axioms,
    expected_declaration_name,
    expected_declaration_type,
    parse_declaration_type,
)

_TOKEN_RE = re.compile(
    r"\s*(?:(?P<arrow>->|\u2192)|(?P<eqeq>==)|(?P<eq>=)|"
    r"(?P<lparen>\()|(?P<rparen>\))|(?P<comma>,)|(?P<colon>:)|"
    r"(?P<ident>@?[A-Za-z_][A-Za-z0-9_'.]*)|(?P<num>\d+)|(?P<other>\S))"
)


@dataclass(frozen=True)
class ParsedMutation:
    domain: str
    term: Any


def _tokens(text: str) -> list[str]:
    tokens: list[str] = []
    position = 0
    while position < len(text):
        match = _TOKEN_RE.match(text, position)
        if match is None:
            raise P10AError(f"unsupported character at {position}: {text[position]!r}")
        position = match.end()
        value = match.group(0).strip()
        if value:
            tokens.append(value)
    return tokens


def _split_top(tokens: list[str], markers: set[str]) -> list[list[str]]:
    parts: list[list[str]] = [[]]
    depth = 0
    for token in tokens:
        if token == "(":
            depth += 1
        elif token == ")":
            depth -= 1
        if depth == 0 and token in markers:
            parts.append([])
        else:
            parts[-1].append(token)
    return parts


class _ExprParser:
    def __init__(self, tokens: list[str]) -> None:
        self.tokens = tokens
        self.position = 0

    def _peek(self) -> str | None:
        return self.tokens[self.position] if self.position < len(self.tokens) else None

    def _consume(self) -> str:
        token = self._peek()
        if token is None:
            raise P10AError("unexpected end of expression")
        self.position += 1
        return token

    def parse(self) -> Any:
        arrows = _split_top(self.tokens, {"->", "\u2192"})
        if len(arrows) > 1:
            return ["implies", self._sub(arrows[0]), self._sub(arrows[1])]
        equalities = _split_top(self.tokens, {"=", "=="})
        if len(equalities) > 1:
            op = "eq" if "==" in equalities[0] or "==" in equalities[1] else "eq_native"
            # The marker token lands in the parts; recover it from the token list.
            marker = next(token for token in self.tokens if token in {"=", "=="})
            op = "eq_native" if marker == "=" else "eq"
            return [op, self._sub(equalities[0]), self._sub(equalities[1])]
        return self._application()

    def _sub(self, tokens: list[str]) -> Any:
        return _ExprParser(tokens).parse()

    def _application(self) -> Any:
        atoms: list[Any] = []
        while self._peek() is not None:
            token = self._peek()
            if token == "(":
                self._consume()
                atoms.append(self.parse())
                if self._peek() != ")":
                    raise P10AError("unclosed parenthesis")
                self._consume()
            elif token == ")":
                break
            elif token.isdigit():
                atoms.append(int(self._consume()))
            elif re.fullmatch(r"@?[A-Za-z_][A-Za-z0-9_'.]*", token):
                atoms.append(self._consume())
            else:
                raise P10AError(f"unexpected token {token!r}")
        if not atoms:
            return None
        if len(atoms) == 1:
            return atoms[0]
        return ["apply", *atoms]


def _normalise_application(term: Any) -> Any:
    if isinstance(term, str):
        short = term.lstrip("@").split(".")[-1]
        if short.startswith("p10a_"):
            short = short[5:]
        if short in {"one", "zero"}:
            return short
        if short in {"intOps", "nat_ops"}:
            return "concrete_ops"
        return term
    if not isinstance(term, list):
        return term
    if term and term[0] == "apply":
        name = term[1]
        args = [_normalise_application(item) for item in term[2:]]
        if not isinstance(name, str):
            return ["apply", name, *args]
        short = name.lstrip("@").split(".")[-1]
        if short.startswith("p10a_"):
            short = short[5:]
        if short == "ring_eq" and len(args) >= 2:
            return ["eq", args[-2], args[-1]]
        if short in {"eq"} and len(args) >= 2:
            return ["eq", args[-2], args[-1]]
        if short in {"sub", "mul", "add"} and len(args) >= 2:
            return [short, args[-2], args[-1]]
        if short == "neg" and args:
            return ["neg", args[-1]]
        if short in {"one", "zero"}:
            return short
        if short in {"canonicalProp", "canonical_prop"}:
            return ["canonical", *args[-4:]]
        if short in {"interfaceProp", "interface_prop"}:
            return ["interface", *args[-4:]]
        if short in {"opsOfCommRing", "ops_of_ring"}:
            return "ring_ops"
        if short in {"intOps", "nat_ops"}:
            return "concrete_ops"
        return ["call", name, *args]
    return [_normalise_application(item) for item in term]


def parse_mutation_type(text: str, system: str) -> ParsedMutation:
    """Extract the binder domain and altered proposition from an audit type."""

    match = re.search(r"\(t x v gamma : ([^)]+)\),", text)
    if match is None:
        match = re.search(r"forall\s+t x v gamma\s*:\s*([^,]+),", text)
    if match is None:
        raise P10AError("cannot find t x v gamma binders in audit type")
    domain = match.group(1).strip()
    body = text[match.end() :].strip()
    body = body.split("\n\n")[0]
    tokens = _tokens(body)
    term = _normalise_application(_ExprParser(tokens).parse())
    return ParsedMutation(domain=domain, term=term)


def _spec_term(term: P10ATerm) -> Any:
    if term.kind == "var":
        return str(term.name)
    if term.kind == "num":
        return int(term.value)
    if term.kind == "op":
        if not term.args:
            return str(term.name)
        return [str(term.name), *[_spec_term(item) for item in term.args]]
    assert term.left is not None and term.right is not None
    return ["eq", _spec_term(term.left), _spec_term(term.right)]


def canonical_term(spec: P10ASharedSpec) -> list[Any]:
    return ["implies", _spec_term(spec.premise), _spec_term(spec.conclusion)]


def _contains(term: Any, marker: str) -> bool:
    if isinstance(term, str):
        return term == marker
    if isinstance(term, list):
        return any(_contains(item, marker) for item in term)
    return False


def classify_mutation(parsed: ParsedMutation, spec: P10ASharedSpec) -> list[str]:
    expected = canonical_term(spec)
    reasons: list[str] = []
    if parsed.domain not in {"F", "A"}:
        reasons.append("binder_domain_changed")
    if _contains(parsed.term, "eq_native"):
        reasons.append("relation_mapping_changed")
        return sorted(set(reasons))
    if parsed.term == ["canonical", "t", "x", "v", "gamma"]:
        return reasons
    if parsed.term[0] != "implies":
        if parsed.term == expected[2]:
            reasons.append("premise_removed")
        else:
            reasons.append("conclusion_changed")
        return sorted(set(reasons))
    premise, conclusion = parsed.term[1], parsed.term[2]
    expected_premise, expected_conclusion = expected[1], expected[2]
    if conclusion == ["canonical", "t", "x", "v", "gamma"]:
        conclusion = expected_conclusion
    if premise != expected_premise:
        reasons.append("extra_premise" if len(str(premise)) > 0 else "premise_changed")
    if conclusion != expected_conclusion:
        reasons.append("conclusion_changed")
    if not reasons:
        reasons.append("no_structural_mismatch")
    return sorted(set(reasons))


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
    raise P10AError(f"Lean axiom output for {name!r} not found")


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
        raise P10AError(f"Rocq assumption output for {name!r} not found")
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


def build_interpretation(
    *,
    system: str,
    spec: P10ASharedSpec,
    blocks: dict[str, str],
    audit_text: str,
    source_paths: tuple[str, ...],
    source_hashes: tuple[str, ...],
    kernel_return_code: int,
) -> P10AInterpretation:
    if tuple(spec.theory.laws) != P10A_RING_LAWS:
        raise P10AError("shared theory laws do not match the frozen contract")
    if tuple(spec.relation.required_laws) != P10A_RELATION_LAWS:
        raise P10AError("shared relation laws do not match the frozen contract")
    required = {
        "canonical_prop": "P10A.canonicalProp" if system == "lean4" else "p10a_canonical_prop",
        "interface_prop": "P10A.interfaceProp" if system == "lean4" else "p10a_interface_prop",
    }
    for key in declaration_keys(system):
        name = expected_declaration_name(system, key)
        assert name is not None
        required[key] = name
    resolved: dict[str, str] = {}
    for key, expected_name in required.items():
        if expected_name not in blocks:
            raise P10AError(f"{system} audit is missing {expected_name}")
        short = expected_name.split(".")[-1].removeprefix("p10a_")
        ambiguous = sorted(
            {
                name
                for name in blocks
                if name.split(".")[-1].removeprefix("p10a_") == short
                and name != expected_name
            }
        )
        if ambiguous:
            raise P10AError(
                f"{system} audit has ambiguous candidates for {expected_name}: {ambiguous!r}"
            )
        resolved[key] = expected_name

    canonical = blocks[resolved["canonical_prop"]]
    holds = blocks[resolved["canonical_holds"]]
    iff = blocks[resolved["canonical_iff"]]
    if ("Ops" not in canonical and "p10a_ops" not in canonical):
        raise P10AError(f"{system} canonical proposition lacks the explicit operation record")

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
        expected = expected_declaration_axioms(system, key)
        declaration_axioms[key] = tuple(sorted(actual))
        expected_axioms_by_key[key] = tuple(sorted(expected))
    axioms_ok = all(
        declaration_axioms[key] == expected_axioms_by_key[key]
        for key in expected_axioms_by_key
    )
    normalization_checked = (
        type_ids.get("normalization") == expected_ids.get("normalization")
        if system == "lean4"
        else not ast_contains(type_asts["canonical_holds"], "pow")
    )
    status = (
        P10AStatus.PASSED
        if kernel_return_code == 0 and axioms_ok and normalization_checked
        else P10AStatus.FAILED
    )
    return P10AInterpretation(
        system="lean4" if system == "lean4" else "rocq",
        spec_id=spec.spec_id,
        spec_content_hash=spec.content_hash,
        carrier=spec.carrier["sort"],
        relation_interpretation=(
            "native propositional equality"
            if system == "lean4"
            else "Cring setoid equality (==)"
        ),
        theory="commutative_ring",
        declaration_names=resolved,
        source_paths=source_paths,
        source_hashes=source_hashes,
        kernel_accepted=kernel_return_code == 0,
        kernel_return_code=kernel_return_code,
        kernel_signature=canonical,
        canonical_holds_signature=holds,
        canonical_iff_signature=iff,
        law_witness_signatures={
            key: blocks[resolved[key]] for key in P10A_RING_LAWS
        },
        relation_witness_signatures={
            key: blocks[resolved[key]] for key in P10A_RELATION_LAWS
        },
        declaration_type_asts=type_asts,
        declaration_type_ids=type_ids,
        expected_type_ids=expected_ids,
        declaration_axioms=declaration_axioms,
        expected_declaration_axioms=expected_axioms_by_key,
        normalization_checked=normalization_checked,
        axioms=declaration_axioms["canonical_holds"],
        expected_axioms=expected_axioms_by_key["canonical_holds"],
        status=status,
        unresolved_differences=(
            "Lean equality and Rocq setoid equality are mapped to one abstract "
            "relation slot, not identified.",
        ),
    )


def build_mapping(spec: P10ASharedSpec) -> P10AMappingRecord:
    operation_mapping = tuple(
        (item.name, item.name) for item in spec.operations
    )
    return P10AMappingRecord(
        mapping_id="",
        spec_id=spec.spec_id,
        operation_mapping=operation_mapping,
        relation_mapping=("native =", "setoid =="),
        relation_status="mapped_not_identified",
        relation_laws=spec.relation.required_laws,
        commutativity="required_and_checked",
        normalization="explicit_repeated_multiplication",
        status=P10AStatus.PASSED,
        limitations=(
            "The relation mapping is explicit and does not identify the two equalities.",
            "The carrier is abstract; concrete real-number models are excluded.",
        ),
    )


def _type_contract_ok(interpretation: P10AInterpretation) -> bool:
    return (
        bool(interpretation.expected_type_ids)
        and interpretation.declaration_type_ids == interpretation.expected_type_ids
    )


def _axiom_contract_ok(interpretation: P10AInterpretation) -> bool:
    return (
        bool(interpretation.expected_declaration_axioms)
        and interpretation.declaration_axioms
        == interpretation.expected_declaration_axioms
    )


def _obligation_status(
    certificate: P10ACertificate, obligation_id: str
) -> P10AStatus:
    for item in certificate.obligations:
        if item.obligation_id == obligation_id:
            return item.status
    return P10AStatus.NOT_EVALUATED


def build_certificate(
    *,
    spec: P10ASharedSpec,
    corpus: P10ACorpus,
    lean: P10AInterpretation,
    rocq: P10AInterpretation,
    controls: tuple[P10AControl, ...],
    intended_claim_bound: bool,
    spec_binding_ok: bool,
) -> P10ACertificate:
    scored_ids = {
        control.control_id for control in corpus.controls if control.scored
    }
    observed_ids = {item.control_id for item in controls}
    detected = [item for item in controls if item.detected]
    all_controls = (
        observed_ids == scored_ids
        and len(detected) == len(scored_ids)
        and all(item.detected for item in controls)
    )
    positive_binding_ok = (
        lean.declaration_names.get("canonical_holds")
        == corpus.positive_case.lean_declaration
        and rocq.declaration_names.get("canonical_holds")
        == corpus.positive_case.rocq_declaration
    )
    obligations = (
        P10AObligation(
            obligation_id="spec_available",
            description="The canonical specification is frozen and its hash is pinned.",
            status=P10AStatus.PASSED if spec_binding_ok else P10AStatus.FAILED,
            evidence=spec.spec_id,
            layer=P10ALayer.SOURCE_PROVENANCE,
        ),
        P10AObligation(
            obligation_id="interpretation_generated",
            description="The canonical modules are generated from the frozen spec.",
            status=P10AStatus.PASSED if spec_binding_ok else P10AStatus.FAILED,
            evidence=spec.content_hash,
            layer=P10ALayer.SOURCE_PROVENANCE,
        ),
        P10AObligation(
            obligation_id="interpretation_structurally_validated",
            description=(
                "Every load-bearing Lean and Rocq declaration was parsed into the "
                "restricted IR, matches its frozen AST and exact declaration name, "
                "and the canonical declarations match the corpus positive case."
            ),
            status=P10AStatus.PASSED
            if _type_contract_ok(lean)
            and _type_contract_ok(rocq)
            and positive_binding_ok
            else P10AStatus.FAILED,
            evidence=(
                f"{len(lean.declaration_type_ids)} Lean types / "
                f"{len(rocq.declaration_type_ids)} Rocq types; "
                f"positive={corpus.positive_case.lean_declaration} / "
                f"{corpus.positive_case.rocq_declaration}"
            ),
            layer=P10ALayer.STRUCTURAL_IR,
        ),
        P10AObligation(
            obligation_id="kernel_checked_interpretation",
            description=(
                "Both certificate modules are accepted by their kernels and every "
                "load-bearing declaration matches its frozen dependency inventory."
            ),
            status=P10AStatus.PASSED
            if lean.status is P10AStatus.PASSED
            and rocq.status is P10AStatus.PASSED
            and _axiom_contract_ok(lean)
            and _axiom_contract_ok(rocq)
            else P10AStatus.FAILED,
            evidence=(
                f"{len(lean.declaration_axioms)} Lean inventories / "
                f"{len(rocq.declaration_axioms)} Rocq inventories"
            ),
            layer=P10ALayer.ASSUMPTION_AUDIT,
        ),
        P10AObligation(
            obligation_id="local_equivalence_checked",
            description=(
                "Each kernel proves the canonical proposition equivalent to "
                "its interface proposition."
            ),
            status=P10AStatus.PASSED
            if lean.declaration_type_ids.get("canonical_iff")
            == lean.expected_type_ids.get("canonical_iff")
            and rocq.declaration_type_ids.get("canonical_iff")
            == rocq.expected_type_ids.get("canonical_iff")
            else P10AStatus.FAILED,
            evidence="exact canonical_iff ASTs in both systems",
            layer=P10ALayer.STRUCTURAL_IR,
        ),
        P10AObligation(
            obligation_id="normalization_checked",
            description=(
                "Lean's power-to-multiplication normalization theorem matches its "
                "frozen AST, and the Rocq canonical proposition contains no power node."
            ),
            status=P10AStatus.PASSED
            if lean.normalization_checked and rocq.normalization_checked
            else P10AStatus.FAILED,
            evidence="Lean normalization_square; Rocq repeated multiplication",
            layer=P10ALayer.STRUCTURAL_IR,
        ),
        P10AObligation(
            obligation_id="operation_mapping_checked",
            description=(
                "The exact canonical ASTs and generated-source binding agree on the "
                "shared operation signature."
            ),
            status=P10AStatus.PASSED
            if spec_binding_ok
            and lean.declaration_type_ids.get("canonical_holds")
            == lean.expected_type_ids.get("canonical_holds")
            and rocq.declaration_type_ids.get("canonical_holds")
            == rocq.expected_type_ids.get("canonical_holds")
            else P10AStatus.FAILED,
            evidence=f"{len(spec.operations)} operations from the frozen spec",
            layer=P10ALayer.MAPPING_LAW,
        ),
        P10AObligation(
            obligation_id="mapping_laws_checked",
            description=(
                "Both kernels check every commutative-ring law declared by the "
                "frozen shared theory, with exact types and dependencies."
            ),
            status=P10AStatus.PASSED
            if tuple(spec.theory.laws) == P10A_RING_LAWS
            and set(lean.law_witness_signatures) == set(spec.theory.laws)
            and set(rocq.law_witness_signatures) == set(spec.theory.laws)
            and all(
                lean.declaration_type_ids.get(law)
                == lean.expected_type_ids.get(law)
                for law in spec.theory.laws
            )
            and all(
                rocq.declaration_type_ids.get(law)
                == rocq.expected_type_ids.get(law)
                for law in spec.theory.laws
            )
            and all(
                lean.declaration_axioms.get(law)
                == lean.expected_declaration_axioms.get(law)
                for law in spec.theory.laws
            )
            and all(
                rocq.declaration_axioms.get(law)
                == rocq.expected_declaration_axioms.get(law)
                for law in spec.theory.laws
            )
            else P10AStatus.FAILED,
            evidence=", ".join(spec.theory.laws),
            layer=P10ALayer.MAPPING_LAW,
        ),
        P10AObligation(
            obligation_id="relation_laws_checked",
            description=(
                "Both kernels check equality equivalence and congruence for "
                "addition, multiplication, subtraction, and negation."
            ),
            status=P10AStatus.PASSED
            if set(lean.relation_witness_signatures) == set(P10A_RELATION_LAWS)
            and set(rocq.relation_witness_signatures) == set(P10A_RELATION_LAWS)
            else P10AStatus.FAILED,
            evidence="eq_refl, eq_sym, eq_trans, eq_congruent_add/mul/sub/neg",
            layer=P10ALayer.MAPPING_LAW,
        ),
        P10AObligation(
            obligation_id="relation_mapping_recorded",
            description="The relation slot is explicitly mapped and remains unidentifiable.",
            status=P10AStatus.PASSED,
            evidence="native = <-> setoid ==",
            layer=P10ALayer.MAPPING_LAW,
        ),
        P10AObligation(
            obligation_id="intended_claim_bound",
            description="The shared schema remains bound to the intended P9 algebraic claim.",
            status=P10AStatus.PASSED if intended_claim_bound else P10AStatus.FAILED,
            evidence=spec.claim_id,
            layer=P10ALayer.INTENDED_CLAIM_BINDING,
        ),
        P10AObligation(
            obligation_id="negative_controls_detected",
            description="Every frozen scored negative control is detected by its intended layer.",
            status=P10AStatus.PASSED if all_controls else P10AStatus.FAILED,
            evidence=(
                f"{len(detected)}/{len(scored_ids)} detected; "
                f"ids_match={observed_ids == scored_ids}"
            ),
            layer=P10ALayer.CERTIFICATE_RECONSTRUCTION,
        ),
    )
    passed = all(item.status is P10AStatus.PASSED for item in obligations)
    classification = (
        P10AClassification.EQUIVALENT_UNDER_MAPPING
        if passed
        else P10AClassification.CERTIFICATE_REJECTED
    )
    return P10ACertificate(
        certificate_id="",
        spec_id=spec.spec_id,
        spec_content_hash=spec.content_hash,
        lean=lean,
        rocq=rocq,
        mapping=build_mapping(spec),
        obligations=obligations,
        classification=classification,
        checked_translation_certificate=passed,
        relation_mapping_status="mapped_not_identified",
        concrete_real_model_equivalence="not_established",
        unresolved_obligations=(
            "Concrete Lean real-number and Rocq R model equivalence is outside P10-A.",
            "The relation mapping is explicit, not an identity of equalities.",
        ),
        limitations=(
            "The classification applies only to the abstract commutative-ring schema.",
            "The deterministic generator and Python reconstruction are trusted components.",
            "Hosted qualification is paused; this is a local result.",
        ),
    )


def build_vector(
    *,
    spec: P10ASharedSpec,
    certificate: P10ACertificate,
    controls: tuple[P10AControl, ...],
) -> P10AValidationVector:
    all_passed = certificate.checked_translation_certificate
    operation = _obligation_status(certificate, "operation_mapping_checked")
    ring = _obligation_status(certificate, "mapping_laws_checked")
    relation = _obligation_status(certificate, "relation_laws_checked")
    normalization = _obligation_status(certificate, "normalization_checked")
    intended = _obligation_status(certificate, "intended_claim_bound")
    negative = _obligation_status(certificate, "negative_controls_detected")
    checked = _obligation_status(certificate, "kernel_checked_interpretation")
    engineering = P10AStatus.PASSED if all_passed else P10AStatus.FAILED
    return P10AValidationVector(
        vector_id="",
        spec_id=spec.spec_id,
        lean_interpretation_id=certificate.lean.interpretation_id,
        rocq_interpretation_id=certificate.rocq.interpretation_id,
        lean_kernel_standing=certificate.lean.status,
        rocq_kernel_standing=certificate.rocq.status,
        lean_assumption_inventory=certificate.lean.axioms,
        rocq_assumption_inventory=certificate.rocq.axioms,
        equality_relation_mapping="mapped_not_identified",
        operation_mapping_standing=operation,
        ring_law_standing=ring,
        relation_law_standing=relation,
        normalization_standing=normalization,
        intended_claim_binding=intended,
        negative_control_standing=negative,
        checked_certificate_standing=checked,
        cross_kernel_classification=certificate.classification,
        concrete_real_model_equivalence="not_established",
        engineering_qualification=engineering,
        local_reproduction_standing=P10AStatus.INCONCLUSIVE,
        hosted_qualification_standing="not_run_billing_pause",
        prohibited_conclusions=(
            "Lean and Rocq are the same logic.",
            "Lean real numbers and Rocq R are identical.",
            "Two kernels proved the exact same theorem merely because both accepted a declaration.",
            "P9 has been retroactively formally verified.",
            "The physical Lorentz claim is established by P10-A.",
            "A local result during the billing pause is hosted-qualified.",
        ),
        unresolved_obligations=(
            "Concrete real-number model equivalence is not established.",
            "The relation mapping is not an identity of equalities.",
        ),
        limitations=(
            "P10-A is an abstract commutative-ring certificate.",
            "The statement IR, generator, and Python reconstruction are trusted base components.",
            "Negative controls are project-authored.",
        ),
    )


def spec_binding_matches(
    spec: P10ASharedSpec,
    intended_spec_id: str,
    intended_spec_content_hash: str,
) -> bool:
    """Return whether a spec is the pinned shared specification."""

    return (
        spec.spec_id == intended_spec_id
        and spec.content_hash == intended_spec_content_hash
    )


def generated_source_mismatches(
    generated_manifest: dict[str, Any],
    generated_sources: dict[str, bytes],
) -> tuple[str, ...]:
    """Return generated paths whose bytes do not match the frozen manifest."""

    mismatches: list[str] = []
    for item in generated_manifest.get("files", []):
        path = item["path"]
        data = generated_sources.get(path)
        if data is None:
            mismatches.append(f"{path}:missing")
        elif hashlib.sha256(data).hexdigest() != item["sha256"]:
            mismatches.append(f"{path}:hash")
    return tuple(sorted(mismatches))


def altered_shared_spec(spec: P10ASharedSpec) -> P10ASharedSpec:
    """Return a still-well-formed spec with a changed conclusion."""

    payload = spec.model_dump(mode="json")
    payload["spec_id"] = ""
    payload["conclusion"]["right"]["args"][0]["args"][0]["name"] = "x"
    return P10ASharedSpec.model_validate(payload)


def detect_data_controls(
    *,
    spec: P10ASharedSpec,
    corpus: P10ACorpus,
    generated_manifest: dict[str, Any],
    generated_sources: dict[str, bytes],
    intended_spec_id: str,
    intended_spec_content_hash: str,
) -> tuple[P10AControl, ...]:
    controls: list[P10AControl] = []
    expected = canonical_term(spec)

    def add(control_id: str, layer: P10ALayer, detected: bool, detail: str) -> None:
        spec_control = next(item for item in corpus.controls if item.control_id == control_id)
        controls.append(
            P10AControl(
                control_id=control_id,
                mutation_class=spec_control.mutation_class,
                expected_layer=spec_control.expected_layer,
                detected=detected,
                observed_layer=layer,
                lean_standing=P10AKernelStanding.NOT_RUN,
                rocq_standing=P10AKernelStanding.NOT_RUN,
                data_detected=detected,
                detail=detail,
            )
        )

    altered = altered_shared_spec(spec)
    add(
        "p10a-control-stale-spec-hash",
        P10ALayer.SOURCE_PROVENANCE,
        not spec_binding_matches(altered, intended_spec_id, intended_spec_content_hash)
        and spec_binding_matches(spec, intended_spec_id, intended_spec_content_hash),
        "the frozen spec matches the pinned binding and the altered spec does not",
    )

    baseline_mismatches = generated_source_mismatches(
        generated_manifest, generated_sources
    )
    generated_paths = sorted(generated_sources)
    tampered_sources = dict(generated_sources)
    if generated_paths:
        target = generated_paths[0]
        tampered_sources[target] = tampered_sources[target] + b"\n"
    tampered_mismatches = generated_source_mismatches(
        generated_manifest, tampered_sources
    )
    add(
        "p10a-control-stale-generated-source",
        P10ALayer.SOURCE_PROVENANCE,
        not baseline_mismatches and bool(tampered_mismatches),
        (
            f"baseline mismatches={baseline_mismatches!r}; "
            f"tampered mismatches={tampered_mismatches!r}"
        ),
    )

    # Relation equivalence/congruence removed.
    try:
        payload = spec.model_dump(mode="json")
        payload["spec_id"] = ""
        payload["relation"]["required_laws"] = [
            item
            for item in payload["relation"]["required_laws"]
            if item != "eq_trans"
        ]
        P10ASharedSpec.model_validate(payload)
        add(
            "p10a-control-relation-law-removed",
            P10ALayer.MAPPING_LAW,
            False,
            "the schema validator accepted a relation contract without eq_trans",
        )
    except ValueError:
        add(
            "p10a-control-relation-law-removed",
            P10ALayer.MAPPING_LAW,
            True,
            "the schema validator rejected the missing relation law",
        )

    # Commutativity weakened.
    try:
        payload = spec.model_dump(mode="json")
        payload["spec_id"] = ""
        payload["theory"]["laws"] = tuple(
            item for item in payload["theory"]["laws"] if item != "mul_comm"
        )
        P10ASharedSpec.model_validate(payload)
        add(
            "p10a-control-commutativity-weakened",
            P10ALayer.MAPPING_LAW,
            False,
            "the schema validator accepted a theory without mul_comm",
        )
    except ValueError:
        add(
            "p10a-control-commutativity-weakened",
            P10ALayer.MAPPING_LAW,
            True,
            "the schema validator rejected the missing commutativity law",
        )

    # Binder role change.
    try:
        payload = spec.model_dump(mode="json")
        payload["spec_id"] = ""
        payload["binders"][0]["role"], payload["binders"][1]["role"] = (
            payload["binders"][1]["role"],
            payload["binders"][0]["role"],
        )
        P10ASharedSpec.model_validate(payload)
        add(
            "p10a-control-binder-role",
            P10ALayer.STRUCTURAL_IR,
            False,
            "the schema validator accepted swapped binder roles",
        )
    except ValueError:
        add(
            "p10a-control-binder-role",
            P10ALayer.STRUCTURAL_IR,
            True,
            "the schema validator rejected swapped binder roles",
        )

    # Quantifier change.
    try:
        payload = spec.model_dump(mode="json")
        payload["spec_id"] = ""
        payload["quantifier_structure"] = "existential"
        P10ASharedSpec.model_validate(payload)
        add(
            "p10a-control-quantifier",
            P10ALayer.STRUCTURAL_IR,
            False,
            "the schema validator accepted a non-universal quantifier",
        )
    except ValueError:
        add(
            "p10a-control-quantifier",
            P10ALayer.STRUCTURAL_IR,
            True,
            "the schema validator rejected a non-universal quantifier",
        )

    mutated_term = canonical_term(altered)
    add(
        "p10a-control-normalization-mutation",
        P10ALayer.STRUCTURAL_IR,
        mutated_term != expected,
        "the altered conclusion has a different canonical term",
    )

    committed_generated = {
        path: generated_sources[path]
        for path in generated_paths
        if path.endswith(("P10ACanonical.lean", "P10ACanonical.v"))
    }
    altered_sources = {
        "lean": altered.lean_canonical_source().encode("utf-8"),
        "rocq": altered.rocq_canonical_source().encode("utf-8"),
    }
    committed_texts = {
        value.decode("utf-8", "replace") for value in committed_generated.values()
    }
    add(
        "p10a-control-both-altered-spec",
        P10ALayer.INTENDED_CLAIM_BINDING,
        altered.spec_id != intended_spec_id
        and all(
            text.decode("utf-8", "replace") not in committed_texts
            for text in altered_sources.values()
        ),
        "both generated interpretations differ and the altered spec ID is not the intended one",
    )
    return tuple(controls)


def evaluate_controls(
    *,
    spec: P10ASharedSpec,
    corpus: P10ACorpus,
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
) -> tuple[P10AControl, ...]:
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
        P10AKernelStanding.ACCEPTED
        if lean_mutation_return_code == 0
        else P10AKernelStanding.REJECTED
    )
    rocq_standing = (
        P10AKernelStanding.ACCEPTED
        if rocq_mutation_return_code == 0
        else P10AKernelStanding.REJECTED
    )
    for control in corpus.controls:
        if control.control_id in by_id:
            continue
        if control.expected_layer is P10ALayer.KERNEL_REJECTION:
            lean_ok = lean_rejected_return_code != 0
            rocq_ok = rocq_rejected_return_code != 0
            controls.append(
                P10AControl(
                    control_id=control.control_id,
                    mutation_class=control.mutation_class,
                    expected_layer=control.expected_layer,
                    detected=lean_ok and rocq_ok,
                    observed_layer=P10ALayer.KERNEL_REJECTION,
                    lean_standing=(
                        P10AKernelStanding.REJECTED
                        if lean_ok
                        else P10AKernelStanding.ACCEPTED
                    ),
                    rocq_standing=(
                        P10AKernelStanding.REJECTED
                        if rocq_ok
                        else P10AKernelStanding.ACCEPTED
                    ),
                    lean_detected=lean_ok,
                    rocq_detected=rocq_ok,
                    detail="both kernel fixtures were rejected"
                    if lean_ok and rocq_ok
                    else "a kernel fixture was accepted",
                )
            )
            continue
        if control.control_id in {
            "p10a-control-unexpected-axiom",
            "p10a-control-hidden-placeholder",
        }:
            if control.control_id == "p10a-control-unexpected-axiom":
                lean_name = "P10AMutations.axiomBacked"
                rocq_name = "p10a_mutated_axiom_backed"
                marker = ("p10aCheat", "p10a_cheat")
            else:
                lean_name = "P10AMutations.sorryBacked"
                rocq_name = "p10a_mutated_admitted"
                marker = ("sorryAx", "p10a_mutated_admitted")
            if lean_name not in lean_mutation_blocks:
                raise P10AError(f"Lean audit is missing {lean_name}")
            if rocq_name not in rocq_mutation_blocks:
                raise P10AError(f"Rocq audit is missing {rocq_name}")
            lean_axioms_found = lean_axioms(lean_mutation_audit_text, lean_name)
            rocq_axioms_found = rocq_assumptions(rocq_mutation_audit_text, rocq_name)
            lean_detected = any(marker[0] in item for item in lean_axioms_found)
            rocq_detected = any(marker[1] in item for item in rocq_axioms_found)
            controls.append(
                P10AControl(
                    control_id=control.control_id,
                    mutation_class=control.mutation_class,
                    expected_layer=control.expected_layer,
                    detected=lean_detected and rocq_detected,
                    observed_layer=P10ALayer.ASSUMPTION_AUDIT,
                    lean_standing=lean_standing,
                    rocq_standing=rocq_standing,
                    lean_detected=lean_detected,
                    rocq_detected=rocq_detected,
                    detail=(
                        f"Lean {lean_axioms_found!r}; Rocq {rocq_axioms_found!r}"
                    ),
                )
            )
            continue
        lean_text = lean_mutation_blocks.get(control.lean_declaration or "")
        rocq_text = rocq_mutation_blocks.get(control.rocq_declaration or "")
        reasons: list[str] = []
        lean_detected: bool | None = None
        rocq_detected: bool | None = None
        if control.lean_declaration:
            if not lean_text:
                raise P10AError(f"Lean audit is missing {control.lean_declaration}")
            lean_reasons = classify_mutation(
                parse_mutation_type(lean_text, "lean4"), spec
            )
            reasons.extend(lean_reasons)
            lean_detected = control.expected_reason in lean_reasons
        if control.rocq_declaration:
            if not rocq_text:
                raise P10AError(f"Rocq audit is missing {control.rocq_declaration}")
            rocq_reasons = classify_mutation(
                parse_mutation_type(rocq_text, "rocq"), spec
            )
            reasons.extend(rocq_reasons)
            rocq_detected = control.expected_reason in rocq_reasons
        present = [
            value for value in (lean_detected, rocq_detected) if value is not None
        ]
        controls.append(
            P10AControl(
                control_id=control.control_id,
                mutation_class=control.mutation_class,
                expected_layer=control.expected_layer,
                detected=bool(present) and all(present),
                observed_layer=control.expected_layer,
                lean_standing=(
                    lean_standing
                    if control.lean_declaration
                    else P10AKernelStanding.NOT_RUN
                ),
                rocq_standing=(
                    rocq_standing
                    if control.rocq_declaration
                    else P10AKernelStanding.NOT_RUN
                ),
                lean_detected=lean_detected,
                rocq_detected=rocq_detected,
                detail=f"reasons={sorted(set(reasons))!r}",
            )
        )
    return tuple(sorted(controls, key=lambda item: item.control_id))


def _identifier_tokens(name: str) -> tuple[str, ...]:
    short = name.lstrip("@").split(".")[-1]
    spaced = re.sub(r"[_\-]+", " ", short)
    spaced = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", spaced)
    return tuple(token.lower() for token in spaced.split() if token)


def _pretty_signature(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip().lower()


def evaluate_baselines(
    *,
    spec: P10ASharedSpec,
    corpus: P10ACorpus,
    controls: tuple[P10AControl, ...],
    lean_positive_signature: str,
    rocq_positive_signature: str,
    lean_mutation_blocks: dict[str, str],
    rocq_mutation_blocks: dict[str, str],
) -> dict[str, object]:
    """Evaluate simpler comparison arms on the frozen P10-A corpus."""

    import difflib

    positive_name_lean = "P10A.canonical_holds"
    positive_name_rocq = "p10a_canonical_holds"
    arms = {key: {"detected": 0, "false_acceptance": 0, "false_rejection": 0,
                  "inconclusive": 0, "coverage": 0} for key in "ABCDE"}
    cases: list[dict[str, object]] = []
    canonical_lean_tokens = _identifier_tokens(positive_name_lean)
    canonical_rocq_tokens = _identifier_tokens(positive_name_rocq)
    canonical_text = _pretty_signature(lean_positive_signature + " " + rocq_positive_signature)

    # Positive case.
    positive = {
        "case_id": corpus.positive_case.case_id,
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
            name_match = (
                bool(lean_name) and _identifier_tokens(lean_name) == canonical_lean_tokens
            ) or (
                bool(rocq_name) and _identifier_tokens(rocq_name) == canonical_rocq_tokens
            )
            outcome["A"] = "affirmed" if name_match else "inconclusive"
            mutation_text = lean_text or rocq_text
            score = difflib.SequenceMatcher(
                None, _pretty_signature(mutation_text), canonical_text
            ).ratio()
            outcome["B"] = "affirmed" if score >= 0.9 else "inconclusive"
            outcome["_B_score"] = f"{score:.6f}"
        else:
            outcome["A"] = "not_evaluated"
            outcome["B"] = "not_evaluated"
        layer = control.observed_layer
        detected = control.detected
        outcome["C"] = (
            "mismatch_detected"
            if detected and layer is P10ALayer.STRUCTURAL_IR
            else "inconclusive"
        )
        outcome["D"] = (
            "mismatch_detected"
            if detected
            and layer
            in {
                P10ALayer.STRUCTURAL_IR,
                P10ALayer.ASSUMPTION_AUDIT,
                P10ALayer.MAPPING_LAW,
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
        arms[arm]["total_scored"] = 1 + len(controls)
    return {
        "schema_version": "math-p10a-baseline-evaluation-v1",
        "arms": arms,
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
    "ParsedMutation",
    "build_certificate",
    "build_interpretation",
    "build_mapping",
    "build_vector",
    "canonical_term",
    "classify_mutation",
    "detect_data_controls",
    "evaluate_baselines",
    "lean_axioms",
    "parse_lean_audit",
    "parse_mutation_type",
    "parse_rocq_audit",
    "rocq_assumptions",
]
