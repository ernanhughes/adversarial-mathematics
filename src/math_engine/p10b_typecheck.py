"""Exact restricted-IR parsing for P10-B concrete real-number declarations.

The kernel audit drivers print the elaborated types of every load-bearing
P10-B theorem. This module parses those types into a small, explicit
declaration IR and compares them with frozen expected ASTs. The comparison
covers the complete binder prefix, binder names and domains, the exact
qualified symbol identities, the relation symbol, operation structure, theorem
direction, and the complete proposition body.

Lean `Real.sqrt`/`|.|`/native `=` and Rocq `sqrt`/`Rabs`/Leibniz `=` are
mapped to shared abstract nodes. The two systems use different concrete
carriers, so carrier atoms are normalized per system in cross-kernel
comparison.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any

from math_engine.canonical import derived_id
from math_engine.p10b import P10B_CONTRACT_LAWS


class P10BTypeError(ValueError):
    """Raised when a kernel-extracted declaration type is not the frozen type."""


@dataclass(frozen=True)
class P10BDeclarationType:
    system: str
    key: str
    declaration_name: str
    binder_names: tuple[str, ...]
    binder_type: str
    context: tuple[str, ...]
    body: Any
    ast_text: str
    ast_id: str


_TOKEN_RE = re.compile(
    r"\s*(?:(?P<iff><->|\u2194)|(?P<arrow>->|\u2192)|(?P<and>/\\)|(?P<or>\\/)|"
    r"(?P<neq><>)|(?P<eqeq>==)|(?P<eq>=)|(?P<le><=|\u2264)|(?P<lt><)|"
    r"(?P<plus>\+)|(?P<minus>-)|(?P<mul>\*)|(?P<div>/)|(?P<pow>\^)|"
    r"(?P<at>@)|(?P<lparen>\()|(?P<rparen>\))|(?P<bar>\|)|(?P<sqrtm>sqrtm)|"
    r"(?P<ident>[A-Za-z_][A-Za-z0-9_'.]*)|(?P<num>\d+)|(?P<other>\S))"
)

_DECL_PREFIX_RE = re.compile(r"^@?[A-Za-z_][A-Za-z0-9_'.]*\s*:\s*")

_ADD = "add"
_MUL = "mul"
_SUB = "sub"
_NEG = "neg"
_DIV = "div"
_ZERO = "zero"
_ONE = "one"
_POW = "pow"
_ABS = "abs"
_SQRT = "sqrt"

_LEAN_SYMBOLS = {
    "P10B.real_gamma_bridge_holds": "gamma_bridge",
    "P10B.real_physical_holds": "physical",
}

_ROCQ_SYMBOLS = {
    "p10b_real_gamma_bridge_holds": "gamma_bridge",
    "p10b_real_physical_holds": "physical",
}

_RING_BINDERS = {
    "add_assoc": ("x", "y", "z"),
    "add_comm": ("x", "y"),
    "add_zero": ("x",),
    "add_neg": ("x",),
    "mul_assoc": ("x", "y", "z"),
    "mul_comm": ("x", "y"),
    "mul_one": ("x",),
    "mul_zero": ("x",),
    "distrib": ("x", "y", "z"),
    "sub_def": ("x", "y"),
    "abs_lt_equiv": ("v",),
    "abs_nonneg": ("x",),
    "one_sub_sq_pos": ("v",),
    "sqrt_nonneg": ("x",),
    "sqrt_sq": ("x",),
    "sqrt_ne_zero": ("x",),
    "div_mul_mul": ("a", "b", "c", "d"),
    "div_mul_cancel": ("a", "c"),
    "pow_two": ("a",),
    "gamma_bridge_holds": ("v", "gamma"),
    "physical_holds": ("t", "x", "v", "gamma"),
}

# Frozen Lean binder sequences are exactly the mathematical binders: hypotheses
# appear as `→` arrows in the body (as the kernel prints them), not as named
# binders, in both systems.


def _lean_law_body(key: str) -> Any:
    x, y, z = "x", "y", "z"
    # Numerals use the parser's atom spelling: "zero" and "one" for 0 and 1,
    # ("neg", "one") for -1, and plain ints for larger exponents.
    neg_one: Any = (_NEG, _ONE)
    if key == "add_assoc":
        return ("eq", (_ADD, (_ADD, x, y), z), (_ADD, x, (_ADD, y, z)))
    if key == "add_comm":
        return ("eq", (_ADD, x, y), (_ADD, y, x))
    if key == "add_zero":
        return ("eq", (_ADD, x, _ZERO), x)
    if key == "add_neg":
        return ("eq", (_ADD, x, (_NEG, x)), _ZERO)
    if key == "mul_assoc":
        return ("eq", (_MUL, (_MUL, x, y), z), (_MUL, x, (_MUL, y, z)))
    if key == "mul_comm":
        return ("eq", (_MUL, x, y), (_MUL, y, x))
    if key == "mul_one":
        return ("eq", (_MUL, x, _ONE), x)
    if key == "mul_zero":
        return ("eq", (_MUL, x, _ZERO), _ZERO)
    if key == "distrib":
        return ("eq", (_MUL, x, (_ADD, y, z)), (_ADD, (_MUL, x, y), (_MUL, x, z)))
    if key == "sub_def":
        return ("eq", (_SUB, x, y), (_ADD, x, (_NEG, y)))
    if key == "abs_lt_equiv":
        return (
            "iff",
            ("lt", (_ABS, "v"), _ONE),
            ("and", ("lt", neg_one, "v"), ("lt", "v", _ONE)),
        )
    if key == "abs_nonneg":
        return ("le", _ZERO, (_ABS, x))
    if key == "one_sub_sq_pos":
        return (
            "implies",
            ("lt", neg_one, "v"),
            (
                "implies",
                ("lt", "v", _ONE),
                ("lt", _ZERO, (_SUB, _ONE, (_MUL, "v", "v"))),
            ),
        )
    if key == "sqrt_nonneg":
        return ("le", _ZERO, (_SQRT, x))
    if key == "sqrt_sq":
        return (
            "implies",
            ("le", _ZERO, x),
            ("eq", (_MUL, (_SQRT, x), (_SQRT, x)), x),
        )
    if key == "sqrt_ne_zero":
        return (
            "implies",
            ("lt", _ZERO, x),
            ("neq", (_SQRT, x), _ZERO),
        )
    if key == "div_mul_mul":
        a, b, c, d = "a", "b", "c", "d"
        return (
            "eq",
            (_MUL, (_DIV, a, c), (_DIV, b, d)),
            (_DIV, (_MUL, a, b), (_MUL, c, d)),
        )
    if key == "div_mul_cancel":
        return (
            "implies",
            ("neq", "c", _ZERO),
            ("eq", (_MUL, (_DIV, "a", "c"), "c"), "a"),
        )
    if key == "pow_two":
        return ("eq", (_POW, "a", 2), (_MUL, "a", "a"))
    if key == "gamma_bridge_holds":
        return (
            "implies",
            ("lt", (_ABS, "v"), _ONE),
            (
                "implies",
                (
                    "eq",
                    "gamma",
                    (_DIV, _ONE, (_SQRT, (_SUB, _ONE, (_POW, "v", 2)))),
                ),
                (
                    "eq",
                    (_MUL, (_POW, "gamma", 2), (_SUB, _ONE, (_POW, "v", 2))),
                    _ONE,
                ),
            ),
        )
    if key == "physical_holds":
        return (
            "implies",
            ("lt", (_ABS, "v"), _ONE),
            (
                "implies",
                (
                    "eq",
                    "gamma",
                    (_DIV, _ONE, (_SQRT, (_SUB, _ONE, (_POW, "v", 2)))),
                ),
                (
                    "eq",
                    (
                        _SUB,
                        (_POW, (_MUL, "gamma", (_SUB, "t", (_MUL, "v", "x"))), 2),
                        (_POW, (_MUL, "gamma", (_SUB, "x", (_MUL, "v", "t"))), 2),
                    ),
                    (_SUB, (_POW, "t", 2), (_POW, "x", 2)),
                ),
            ),
        )
    raise P10BTypeError(f"unknown contract law {key!r}")


def _normalise_name(name: str, system: str) -> str:
    """Map only the exact expected qualified symbol; anything else stays."""
    stripped = name.lstrip('@')
    if system == 'lean4':
        return _LEAN_SYMBOLS.get(stripped, stripped)
    return _ROCQ_SYMBOLS.get(stripped, stripped)


def _ast_payload(system: str, key: str, parsed: dict[str, Any]) -> dict[str, Any]:
    return {"system": system, "key": key, **parsed}


def _make_type(
    *,
    system: str,
    key: str,
    declaration_name: str,
    binder_names: tuple[str, ...],
    binder_type: str,
    context: tuple[str, ...],
    body: Any,
) -> P10BDeclarationType:
    payload = {
        "declaration_name": declaration_name,
        "binder_names": list(binder_names),
        "binder_type": binder_type,
        "context": list(context),
        "body": body,
    }
    ast_text = json.dumps(
        _ast_payload(system, key, payload),
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )
    ast_id = derived_id("p10b-declaration-type", _ast_payload(system, key, payload))
    return P10BDeclarationType(
        system=system,
        key=key,
        declaration_name=declaration_name,
        binder_names=binder_names,
        binder_type=binder_type,
        context=context,
        body=body,
        ast_text=ast_text,
        ast_id=ast_id,
    )


def declaration_keys(system: str) -> tuple[str, ...]:
    """Return the frozen load-bearing declaration keys for one system."""
    return P10B_CONTRACT_LAWS


def expected_declaration_name(system: str, key: str) -> str | None:
    """Return the frozen fully qualified declaration name."""
    if key not in P10B_CONTRACT_LAWS:
        raise P10BTypeError(f"unknown declaration key {key!r}")
    if system == "lean4":
        return f"P10B.real_{key}"
    if system == "rocq":
        return f"p10b_real_{key}"
    raise P10BTypeError(f"unsupported system {system!r}")


def expected_declaration_axioms(system: str, key: str) -> tuple[str, ...]:
    """Return the frozen dependency inventory for one declaration."""
    if system == "lean4":
        return ("Classical.choice", "Quot.sound", "propext")
    roc_qed = (
        "ClassicalDedekindReals.sig_forall_dec",
        "FunctionalExtensionality.functional_extensionality_dep",
    )
    roc_sqrt = (*roc_qed, "ClassicalDedekindReals.sig_not_dec")
    if key in {"sqrt_nonneg", "sqrt_sq", "sqrt_ne_zero", "gamma_bridge_holds", "physical_holds"}:
        return tuple(sorted(roc_sqrt))
    return tuple(sorted(roc_qed))


def expected_declaration_type(system: str, key: str) -> P10BDeclarationType | None:
    """Return the frozen expected type, or None when the system has no such declaration."""
    if key not in P10B_CONTRACT_LAWS:
        raise P10BTypeError(f"unknown declaration key {key!r}")
    if system == "lean4":
        context: tuple[str, ...] = ("Real",)
        binder_type = "R"
    elif system == "rocq":
        context = ("R",)
        binder_type = "R"
    else:
        raise P10BTypeError(f"unsupported system {system!r}")
    name = expected_declaration_name(system, key)
    assert name is not None
    return _make_type(
        system=system,
        key=key,
        declaration_name=name,
        binder_names=_RING_BINDERS[key],
        binder_type=binder_type,
        context=context,
        body=_lean_law_body(key),
    )


@dataclass(frozen=True)
class _Token:
    kind: str
    value: str


class _BodyParser:
    def __init__(self, tokens: list[_Token], system: str) -> None:
        self.tokens = tokens
        self.system = system
        self.position = 0

    def _peek(self) -> str | None:
        return self.tokens[self.position].kind if self.position < len(self.tokens) else None

    def _consume(self) -> _Token:
        token = self.tokens[self.position] if self.position < len(self.tokens) else None
        if token is None:
            raise P10BTypeError("unexpected end of declaration body")
        self.position += 1
        return token

    def parse(self) -> Any:
        node = self._iff()
        if self._peek() is not None:
            raise P10BTypeError(
                f"unexpected trailing structure after expression: {self.tokens[self.position:]!r}"
            )
        return node

    def _iff(self) -> Any:
        node = self._arrow()
        if self._peek() == "iff":
            self._consume()
            right = self._arrow()
            node = ("iff", node, right)
            if self._peek() == "iff":
                raise P10BTypeError("multiple top-level biconditionals")
        return node

    def _arrow(self) -> Any:
        node = self._conjunction()
        if self._peek() == "arrow":
            self._consume()
            right = self._arrow()
            return ("implies", node, right)
        return node

    def _conjunction(self) -> Any:
        node = self._equality()
        while self._peek() == "and":
            self._consume()
            right = self._equality()
            node = ("and", node, right)
        return node

    def _equality(self) -> Any:
        node = self._order()
        if self._peek() in {"eq", "neq"}:
            marker = self._consume().kind
            right = self._order()
            if self._peek() in {"eq", "eqeq", "neq"}:
                raise P10BTypeError("multiple top-level equalities")
            return ("eq" if marker == "eq" else "neq", node, right)
        if self._peek() == "eqeq":
            raise P10BTypeError(
                "setoid equality is not the mapped P10-B concrete relation"
            )
        return node

    def _order(self) -> Any:
        node = self._additive()
        if self._peek() not in {"lt", "le"}:
            return node
        # Rocq prints short conjunctions of strict/non-strict comparisons as
        # chained comparisons (`-1 < v < 1`). Desugar a chain of length >= 2
        # into explicit pairwise conjunctions; a single comparison stands.
        chain: list[Any] = [node]
        relations: list[str] = []
        while self._peek() in {"lt", "le"}:
            relations.append("lt" if self._consume().kind == "lt" else "le")
            chain.append(self._additive())
        if len(relations) == 1:
            return (relations[0], chain[0], chain[1])
        if len(chain) != len(relations) + 1:
            raise P10BTypeError("malformed chained comparison")
        result: Any = (relations[0], chain[0], chain[1])
        for index, relation in enumerate(relations[1:], start=1):
            result = ("and", result, (relation, chain[index], chain[index + 1]))
        return result

    def _additive(self) -> Any:
        node = self._multiplicative()
        while self._peek() in {"plus", "minus"}:
            marker = self._consume().kind
            right = self._multiplicative()
            node = (_ADD if marker == "plus" else _SUB, node, right)
        return node

    def _multiplicative(self) -> Any:
        node = self._power()
        while self._peek() in {"mul", "div"}:
            marker = self._consume().kind
            right = self._power()
            node = (_MUL if marker == "mul" else _DIV, node, right)
        return node

    def _power(self) -> Any:
        node = self._unary()
        if self._peek() == "pow":
            self._consume()
            if self._peek() != "num":
                raise P10BTypeError("power exponent must be a numeral")
            exponent = int(self._consume().value)
            node = (_POW, node, exponent)
        return node

    def _unary(self) -> Any:
        if self._peek() == "bar":
            return self._atom()
        if self._peek() == "minus":
            self._consume()
            return (_NEG, self._unary())
        return self._application()

    def _application(self) -> Any:
        atoms: list[Any] = []
        while self._peek() in {"ident", "num", "lparen", "at", "sqrtm"}:
            atoms.append(self._atom())
        if not atoms:
            raise P10BTypeError("expected an expression atom")
        if len(atoms) == 1:
            return atoms[0]
        return self._apply(atoms[0], atoms[1:])

    def _atom(self) -> Any:
        token = self._peek()
        if token == "at":
            self._consume()
            return self._atom()
        if token == "sqrtm":
            self._consume()
            return (_SQRT, self._unary())
        if token == "bar":
            self._consume()
            node = self._iff()
            if self._peek() != "bar":
                raise P10BTypeError("unclosed absolute value")
            self._consume()
            return (_ABS, node)
        if token == "lparen":
            self._consume()
            node = self._iff()
            if self._peek() != "rparen":
                raise P10BTypeError("unclosed parenthesis in declaration body")
            self._consume()
            return node
        if token == "num":
            value = int(self._consume().value)
            if value == 0:
                return _ZERO
            if value == 1:
                return _ONE
            return value
        if token == "ident":
            return _normalise_name(self._consume().value, self.system)
        raise P10BTypeError(f"unsupported declaration-body token {token!r}")

    def _apply(self, head: Any, args: list[Any]) -> Any:
        if not isinstance(head, str):
            return ("call", head, *args)
        if head in {"Rabs", "abs"}:
            if len(args) != 1:
                raise P10BTypeError("absolute value expects one argument")
            return (_ABS, args[0])
        if head in {"Real.sqrt", "sqrt"}:
            if len(args) != 1:
                raise P10BTypeError("square root expects one argument")
            return (_SQRT, args[0])
        if head in {_ADD, _MUL, _SUB, _DIV}:
            if len(args) != 2:
                raise P10BTypeError(f"{head} expects two arguments")
            return (head, args[0], args[1])
        if head == _NEG:
            if len(args) != 1:
                raise P10BTypeError("neg expects one argument")
            return (_NEG, args[0])
        if head in {_ZERO, _ONE}:
            if args:
                raise P10BTypeError(f"{head} expects no arguments")
            return head
        return ("call", head, *args)


def _normalise_text(text: str) -> str:
    text = text.replace("\u211d", " RealT ").replace("R_scope", " ")
    text = text.replace("\u221a", " sqrtm ").replace("\u2227", " /\\ ")
    text = text.replace("\u2228", " \\/ ").replace("\u2260", " <> ")
    text = text.replace("\u2264", " <= ").replace("\u2265", " >= ")
    text = text.replace("\u2194", " <-> ").replace("\u2192", " -> ")
    text = text.replace("\u2115", " NatT ").replace("\u2200", " forall ")
    return text


def _normalise_space(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def _tokens(text: str) -> list[_Token]:
    tokens: list[_Token] = []
    position = 0
    while position < len(text):
        match = _TOKEN_RE.match(text, position)
        if match is None:
            raise P10BTypeError(f"unsupported character at {position}: {text[position]!r}")
        position = match.end()
        value = match.group(0).strip()
        if not value:
            continue
        kind = match.lastgroup
        assert kind is not None
        if kind == "other":
            raise P10BTypeError(f"unsupported declaration-body token {value!r}")
        tokens.append(_Token(kind=kind, value=value))
    return tokens


def _body_ast(text: str, system: str) -> Any:
    return _BodyParser(_tokens(_normalise_text(text)), system).parse()


def _parse_lean_prefix(body_text: str, key: str, names: tuple[str, ...]) -> str:
    """Validate the complete Lean binder prefix and return the body text."""

    normalised = _normalise_space(_normalise_text(body_text))
    namelist = " ".join(names)
    expected_norm = _normalise_space(_normalise_text(f"\u2200 ({namelist} : \u211d),"))
    if not normalised.startswith(expected_norm):
        if "NatT" in normalised[: len(expected_norm) + 16]:
            raise P10BTypeError(
                f"Lean {key} carrier binder must be over the reals, not the naturals"
            )
        raise P10BTypeError(
            f"Lean {key} prefix is not the frozen prefix: "
            f"got {normalised[:160]!r} expected {expected_norm!r}"
        )
    suffix = normalised[len(expected_norm) :].strip()
    if not suffix:
        raise P10BTypeError(f"Lean {key} declaration has an empty body")
    return suffix


def _parse_rocq_prefix(body_text: str, key: str, names: tuple[str, ...]) -> str:
    """Validate the complete Rocq binder prefix and return the body text."""

    normalised = _normalise_space(_normalise_text(body_text))
    namelist = " ".join(names)
    expected = f"forall {namelist} : R,"
    expected_norm = _normalise_space(expected)
    if not normalised.startswith(expected_norm):
        raise P10BTypeError(
            f"Rocq {key} prefix is not the frozen prefix: "
            f"got {normalised[:160]!r} expected {expected_norm!r}"
        )
    suffix = normalised[len(expected_norm) :].strip()
    if suffix.startswith("forall"):
        raise P10BTypeError(f"Rocq {key} has an unexpected extra binder")
    if suffix.startswith("{"):
        raise P10BTypeError(
            f"Rocq {key} must not carry implicit type parameters"
        )
    if not suffix:
        raise P10BTypeError(f"Rocq {key} declaration has an empty body")
    return suffix


def parse_declaration_type(text: str, system: str, key: str) -> P10BDeclarationType:
    """Parse one kernel-extracted declaration type and return its restricted IR."""

    expected = expected_declaration_type(system, key)
    if expected is None:
        raise P10BTypeError(f"{system} has no frozen declaration for {key!r}")
    original = text.replace("\r\n", "\n").replace("\r", "\n").strip()
    match_prefix = _DECL_PREFIX_RE.match(original)
    if match_prefix is None:
        raise P10BTypeError("declaration type lacks a name prefix")
    observed_name = match_prefix.group(0).strip().rstrip(":").strip().lstrip("@")
    if observed_name != expected.declaration_name:
        raise P10BTypeError(
            f"{system} {key} declaration name is not frozen: "
            f"got {observed_name!r} expected {expected.declaration_name!r}"
        )
    body_text = original[match_prefix.end() :].strip()

    if system == "lean4":
        suffix = _parse_lean_prefix(body_text, key, expected.binder_names)
        context: tuple[str, ...] = ("Real",)
    elif system == "rocq":
        suffix = _parse_rocq_prefix(body_text, key, expected.binder_names)
        context = ("R",)
    else:
        raise P10BTypeError(f"unsupported system {system!r}")

    body = _body_ast(suffix, system)
    parsed = _make_type(
        system=system,
        key=key,
        declaration_name=observed_name,
        binder_names=expected.binder_names,
        binder_type=expected.binder_type,
        context=context,
        body=body,
    )
    if (
        parsed.declaration_name != expected.declaration_name
        or parsed.binder_names != expected.binder_names
        or parsed.binder_type != expected.binder_type
        or parsed.context != expected.context
        or parsed.body != expected.body
    ):
        raise P10BTypeError(
            f"{system} {key} type does not match the frozen AST: "
            f"parsed={parsed.ast_text} expected={expected.ast_text}"
        )
    return parsed


def parse_body_only(text: str, system: str, key: str) -> Any:
    """Parse the proposition body without comparing it to the frozen AST.

    Used to classify negative-control mutations: the frozen binder prefix is
    still enforced, but the body is returned as-is for structural diffing.
    """

    expected = expected_declaration_type(system, key)
    if expected is None:
        raise P10BTypeError(f"{system} has no frozen declaration for {key!r}")
    original = text.replace("\r\n", "\n").replace("\r", "\n").strip()
    match_prefix = _DECL_PREFIX_RE.match(original)
    if match_prefix is None:
        raise P10BTypeError("declaration type lacks a name prefix")
    body_text = original[match_prefix.end() :].strip()
    if system == "lean4":
        suffix = _parse_lean_prefix(body_text, key, expected.binder_names)
    elif system == "rocq":
        suffix = _parse_rocq_prefix(body_text, key, expected.binder_names)
    else:
        raise P10BTypeError(f"unsupported system {system!r}")
    return _body_ast(suffix, system)


def parse_canonical_formulation(text: str, key: str) -> Any:
    """Parse an accepted-claim canonical formulation into the restricted IR.

    The accepted records (``experiments/relativity/special/``) state the
    formulation in neutral notation (``forall <binders> : R, <body>``). The
    frozen binder prefix is validated exactly and the body is parsed with the
    same restricted grammar as kernel output, so the result is directly
    comparable with parsed kernel types. This is the explicit bridge from the
    accepted claim records to the P10-B restricted IR.
    """

    expected = expected_declaration_type("rocq", key)
    if expected is None:
        raise P10BTypeError(f"no frozen declaration for {key!r}")
    suffix = _parse_rocq_prefix(text.strip(), key, expected.binder_names)
    return _body_ast(suffix, "rocq")


def mapped_body_equal(lean_ast: str, rocq_ast: str) -> bool:
    """Compare Lean and Rocq body ASTs modulo the concrete carrier spelling."""
    try:
        lean_payload = json.loads(lean_ast)
        rocq_payload = json.loads(rocq_ast)
    except (json.JSONDecodeError, TypeError):
        return False
    lean_body = json.dumps(lean_payload.get("body"), sort_keys=True)
    rocq_body = json.dumps(rocq_payload.get("body"), sort_keys=True)
    # Carriers print differently (RealT vs R) but occupy identical positions;
    # both are abstracted to the shared carrier marker before comparison.
    lean_body = lean_body.replace('"RealT"', '"R"')
    return lean_body == rocq_body


__all__ = [
    "P10BDeclarationType",
    "P10BTypeError",
    "ast_contains",
    "declaration_keys",
    "expected_declaration_axioms",
    "expected_declaration_name",
    "expected_declaration_type",
    "mapped_body_equal",
    "parse_body_only",
    "parse_canonical_formulation",
    "parse_declaration_type",
]


def ast_contains(ast_text: str, marker: str) -> bool:
    """Return whether a serialised AST contains a node or atom marker."""

    return f'"{marker}"' in ast_text
