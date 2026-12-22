"""Exact restricted-IR parsing for P10-A load-bearing declarations.

The kernel audit drivers print the elaborated types of every load-bearing
theorem. This module parses those types into a small, explicit declaration IR
and compares them with frozen expected ASTs. The comparison covers the complete
binder prefix, binder names and domains, theory context, relation symbol,
operation structure, theorem direction, and the complete proposition body.
Substring or name presence is not enough.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any

from math_engine.canonical import derived_id
from math_engine.p10a import P10A_RELATION_LAWS, P10A_RING_LAWS


class P10ATypeError(ValueError):
    """Raised when a kernel-extracted declaration type is not the frozen type."""


@dataclass(frozen=True)
class P10ADeclarationType:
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
    r"\s*(?:(?P<iff><->|\u2194)|(?P<arrow>->|\u2192)|(?P<eqeq>==)|"
    r"(?P<eq>=)|(?P<plus>\+)|(?P<minus>-)|(?P<mul>\*)|(?P<pow>\^)|"
    r"(?P<at>@)|(?P<lparen>\()|(?P<rparen>\))|"
    r"(?P<ident>[A-Za-z_][A-Za-z0-9_'.]*)|(?P<num>\d+)|(?P<other>\S))"
)

_DECL_PREFIX_RE = re.compile(r"^@?[A-Za-z_][A-Za-z0-9_'.]*\s*:\s*")

_ADD = "add"
_MUL = "mul"
_SUB = "sub"
_NEG = "neg"
_ZERO = "zero"
_ONE = "one"
_POW = "pow"

_ROCQ_OP_ARGS = (
    "A",
    "ring0",
    "ring1",
    "add",
    "mul",
    "sub",
    "opp",
    "ring_eq",
    "Ro",
)
_ROCQ_INTERFACE_ARGS = (
    "A",
    "ring0",
    "ring1",
    "add",
    "mul",
    "sub",
    "opp",
    "ring_eq",
    "Ro",
    "t",
    "x",
    "v",
    "gamma",
)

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
}

_RELATION_BINDERS = {
    "eq_refl": ("x",),
    "eq_sym": ("x", "y"),
    "eq_trans": ("x", "y", "z"),
    "eq_congruent_add": ("x1", "x2", "y1", "y2"),
    "eq_congruent_mul": ("x1", "x2", "y1", "y2"),
    "eq_congruent_sub": ("x1", "x2", "y1", "y2"),
    "eq_congruent_neg": ("x", "y"),
}

_RING_BODIES = {
    "add_assoc": (
        "eq",
        ("add", ("add", "x", "y"), "z"),
        ("add", "x", ("add", "y", "z")),
    ),
    "add_comm": ("eq", ("add", "x", "y"), ("add", "y", "x")),
    "add_zero": ("eq", ("add", "x", _ZERO), "x"),
    "add_neg": ("eq", ("add", "x", (_NEG, "x")), _ZERO),
    "mul_assoc": (
        "eq",
        ("mul", ("mul", "x", "y"), "z"),
        ("mul", "x", ("mul", "y", "z")),
    ),
    "mul_comm": ("eq", ("mul", "x", "y"), ("mul", "y", "x")),
    "mul_one": ("eq", ("mul", "x", _ONE), "x"),
    "mul_zero": ("eq", ("mul", "x", _ZERO), _ZERO),
    "distrib": (
        "eq",
        ("mul", "x", ("add", "y", "z")),
        ("add", ("mul", "x", "y"), ("mul", "x", "z")),
    ),
    "sub_def": ("eq", ("sub", "x", "y"), ("add", "x", (_NEG, "y"))),
}

_RELATION_BODIES = {
    "eq_refl": ("eq", "x", "x"),
    "eq_sym": ("implies", ("eq", "x", "y"), ("eq", "y", "x")),
    "eq_trans": (
        "implies",
        ("eq", "x", "y"),
        ("implies", ("eq", "y", "z"), ("eq", "x", "z")),
    ),
    "eq_congruent_add": (
        "implies",
        ("eq", "x1", "x2"),
        (
            "implies",
            ("eq", "y1", "y2"),
            ("eq", ("add", "x1", "y1"), ("add", "x2", "y2")),
        ),
    ),
    "eq_congruent_mul": (
        "implies",
        ("eq", "x1", "x2"),
        (
            "implies",
            ("eq", "y1", "y2"),
            ("eq", ("mul", "x1", "y1"), ("mul", "x2", "y2")),
        ),
    ),
    "eq_congruent_sub": (
        "implies",
        ("eq", "x1", "x2"),
        (
            "implies",
            ("eq", "y1", "y2"),
            ("eq", ("sub", "x1", "y1"), ("sub", "x2", "y2")),
        ),
    ),
    "eq_congruent_neg": (
        "implies",
        ("eq", "x", "y"),
        ("eq", (_NEG, "x"), (_NEG, "y")),
    ),
}


_LEAN_SYMBOLS = {
    "P10A.canonicalProp": "canonical",
    "P10A.interfaceProp": "interface",
    "P10A.opsOfCommRing": "ring_ops",
}

_ROCQ_SYMBOLS = {
    "p10a_canonical_prop": "canonical",
    "p10a_interface_prop": "interface",
    "p10a_ops_of_ring": "ring_ops",
}


def _normalise_name(name: str, system: str) -> str:
    """Map only the exact expected qualified symbol; anything else stays as-is."""
    stripped = name.lstrip("@")
    if system == "lean4":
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
) -> P10ADeclarationType:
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
    ast_id = derived_id("p10a-declaration-type", _ast_payload(system, key, payload))
    return P10ADeclarationType(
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


def _lean_ring_ops() -> tuple[str, ...]:
    return ("ring_ops", "F")


def _rocq_ring_ops() -> tuple[str, ...]:
    return ("ring_ops", *_ROCQ_OP_ARGS)


def _canonical_body(system: str) -> Any:
    if system == "lean4":
        return ("canonical", _lean_ring_ops(), "t", "x", "v", "gamma")
    return ("canonical", "A", _rocq_ring_ops(), "t", "x", "v", "gamma")


def _interface_body(system: str) -> Any:
    if system == "lean4":
        return ("interface", "t", "x", "v", "gamma")
    return ("interface", *_ROCQ_INTERFACE_ARGS)


def declaration_keys(system: str) -> tuple[str, ...]:
    """Return the frozen load-bearing declaration keys for one system."""

    keys = ["canonical_holds", "canonical_iff"]
    if system == "lean4":
        keys.append("normalization")
    keys.extend(P10A_RING_LAWS)
    keys.extend(P10A_RELATION_LAWS)
    return tuple(keys)


def expected_declaration_axioms(system: str, key: str) -> tuple[str, ...]:
    """Return the frozen dependency inventory for one declaration."""

    if system == "rocq":
        return ()
    if key == "canonical_holds":
        return ("Quot.sound", "propext")
    if key == "eq_congruent_neg":
        return ("propext",)
    if key in P10A_RELATION_LAWS:
        return ()
    return ("propext",)


def expected_declaration_name(system: str, key: str) -> str | None:
    """Return the frozen fully qualified declaration name."""
    if system == "lean4":
        if key == "canonical_holds":
            return "P10A.canonical_holds"
        if key == "canonical_iff":
            return "P10A.canonical_iff_interface"
        if key == "normalization":
            return "P10A.normalization_square"
        if key in P10A_RING_LAWS or key in P10A_RELATION_LAWS:
            return f"P10A.{key}_witness"
        raise P10ATypeError(f"unknown declaration key {key!r}")
    if system == "rocq":
        if key == "canonical_holds":
            return "p10a_canonical_holds"
        if key == "canonical_iff":
            return "p10a_canonical_iff_interface"
        if key == "normalization":
            return None
        if key in P10A_RING_LAWS or key in P10A_RELATION_LAWS:
            return f"p10a_{key}_witness"
        raise P10ATypeError(f"unknown declaration key {key!r}")
    raise P10ATypeError(f"unsupported system {system!r}")


def expected_declaration_type(system: str, key: str) -> P10ADeclarationType | None:
    """Return the frozen expected type, or None when the system has no such declaration."""

    if system == "lean4":
        context = ("CommRing",)
        binder_type = "F"
    elif system == "rocq":
        binder_type = "A"
        context = ("Ring",) if key in P10A_RELATION_LAWS else ("Ring", "Cring")
    else:
        raise P10ATypeError(f"unsupported system {system!r}")

    if key == "canonical_holds":
        names = ("t", "x", "v", "gamma")
        body: Any = _canonical_body(system)
    elif key == "canonical_iff":
        names = ("t", "x", "v", "gamma")
        body = (
            "iff",
            _canonical_body(system),
            _interface_body(system),
        )
    elif key == "normalization":
        if system == "rocq":
            return None
        names = ("a",)
        body = ("eq", (_POW, "a", 2), ("mul", "a", "a"))
    elif key in _RING_BODIES:
        names = _RING_BINDERS[key]
        body = _RING_BODIES[key]
    elif key in _RELATION_BODIES:
        names = _RELATION_BINDERS[key]
        body = _RELATION_BODIES[key]
    else:
        raise P10ATypeError(f"unknown declaration key {key!r}")

    name = expected_declaration_name(system, key)
    assert name is not None
    return _make_type(
        system=system,
        key=key,
        declaration_name=name,
        binder_names=names,
        binder_type=binder_type,
        context=context,
        body=body,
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
            raise P10ATypeError("unexpected end of declaration body")
        self.position += 1
        return token

    def parse(self) -> Any:
        node = self._iff()
        if self._peek() is not None:
            raise P10ATypeError(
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
                raise P10ATypeError("multiple top-level biconditionals")
        return node

    def _arrow(self) -> Any:
        node = self._equality()
        if self._peek() == "arrow":
            self._consume()
            right = self._arrow()
            return ("implies", node, right)
        return node

    def _equality(self) -> Any:
        node = self._additive()
        if self._peek() in {"eq", "eqeq"}:
            marker = self._consume().kind
            if marker == "eqeq" and self.system != "rocq":
                raise P10ATypeError("native equality marker used in Lean body")
            if marker == "eq" and self.system == "rocq":
                # Rocq native equality is not the mapped relation.
                raise P10ATypeError("native equality used in Rocq relation body")
            right = self._additive()
            if self._peek() in {"eq", "eqeq"}:
                raise P10ATypeError("multiple top-level equalities")
            return ("eq", node, right)
        return node

    def _additive(self) -> Any:
        node = self._multiplicative()
        while self._peek() in {"plus", "minus"}:
            marker = self._consume().kind
            right = self._multiplicative()
            node = (_ADD if marker == "plus" else _SUB, node, right)
        return node

    def _multiplicative(self) -> Any:
        node = self._power()
        while self._peek() == "mul":
            self._consume()
            right = self._power()
            node = (_MUL, node, right)
        return node

    def _power(self) -> Any:
        node = self._unary()
        if self._peek() == "pow":
            self._consume()
            if self._peek() != "num":
                raise P10ATypeError("power exponent must be a numeral")
            exponent = int(self._consume().value)
            node = (_POW, node, exponent)
        return node

    def _unary(self) -> Any:
        if self._peek() == "minus":
            self._consume()
            return (_NEG, self._unary())
        return self._application()

    def _application(self) -> Any:
        atoms: list[Any] = []
        while self._peek() in {"ident", "num", "lparen", "at"}:
            atoms.append(self._atom())
        if not atoms:
            raise P10ATypeError("expected an expression atom")
        if len(atoms) == 1:
            return atoms[0]
        return self._apply(atoms[0], atoms[1:])

    def _atom(self) -> Any:
        token = self._peek()
        if token == "at":
            self._consume()
            return self._atom()
        if token == "lparen":
            self._consume()
            node = self._iff()
            if self._peek() != "rparen":
                raise P10ATypeError("unclosed parenthesis in declaration body")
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
        raise P10ATypeError(f"unsupported declaration-body token {token!r}")

    def _apply(self, head: Any, args: list[Any]) -> Any:
        if not isinstance(head, str):
            return ("call", head, *args)
        if head == "ring_ops":
            if self.system == "lean4":
                if args != ["F"]:
                    raise P10ATypeError(
                        f"Lean operation record must be exactly (ring_ops F), got {args!r}"
                    )
                return ("ring_ops", "F")
            if list(args) != list(_ROCQ_OP_ARGS):
                raise P10ATypeError(
                    "Rocq operation record must be exactly "
                    f"{_ROCQ_OP_ARGS!r}, got {args!r}"
                )
            return ("ring_ops", *_ROCQ_OP_ARGS)
        if head == "canonical":
            if self.system == "lean4":
                if len(args) != 5:
                    raise P10ATypeError(
                        f"Lean canonical application must have 5 arguments, got {args!r}"
                    )
                ops, t, x, v, gamma = args
                if ops != ("ring_ops", "F"):
                    raise P10ATypeError(
                        f"Lean canonical application uses the wrong operation record: {ops!r}"
                    )
                if (t, x, v, gamma) != ("t", "x", "v", "gamma"):
                    raise P10ATypeError(
                        "Lean canonical application must use (t x v gamma) in order"
                    )
                return ("canonical", ops, t, x, v, gamma)
            if len(args) != 6:
                raise P10ATypeError(
                    f"Rocq canonical application must have 6 arguments, got {args!r}"
                )
            carrier, ops, t, x, v, gamma = args
            if carrier != "A":
                raise P10ATypeError(
                    f"Rocq canonical application uses the wrong carrier: {carrier!r}"
                )
            if ops != ("ring_ops", *_ROCQ_OP_ARGS):
                raise P10ATypeError(
                    f"Rocq canonical application uses the wrong operation record: {ops!r}"
                )
            if (t, x, v, gamma) != ("t", "x", "v", "gamma"):
                raise P10ATypeError(
                    "Rocq canonical application must use (t x v gamma) in order"
                )
            return ("canonical", carrier, ops, t, x, v, gamma)
        if head == "interface":
            if self.system == "lean4":
                if list(args) != ["t", "x", "v", "gamma"]:
                    raise P10ATypeError(
                        "Lean interface application must be exactly (t x v gamma)"
                    )
                return ("interface", "t", "x", "v", "gamma")
            if list(args) != list(_ROCQ_INTERFACE_ARGS):
                raise P10ATypeError(
                    "Rocq interface application must be exactly "
                    f"{_ROCQ_INTERFACE_ARGS!r}, got {args!r}"
                )
            return ("interface", *_ROCQ_INTERFACE_ARGS)
        if head in {_ADD, _MUL, _SUB}:
            if len(args) != 2:
                raise P10ATypeError(f"{head} expects two arguments")
            return (head, args[0], args[1])
        if head == _NEG:
            if len(args) != 1:
                raise P10ATypeError("neg expects one argument")
            return (_NEG, args[0])
        if head in {_ZERO, _ONE}:
            if args:
                raise P10ATypeError(f"{head} expects no arguments")
            return head
        return ("call", head, *args)


def _tokens(text: str) -> list[_Token]:
    tokens: list[_Token] = []
    position = 0
    while position < len(text):
        match = _TOKEN_RE.match(text, position)
        if match is None:
            raise P10ATypeError(f"unsupported character at {position}: {text[position]!r}")
        position = match.end()
        value = match.group(0).strip()
        if not value:
            continue
        kind = match.lastgroup
        assert kind is not None
        if kind == "other":
            raise P10ATypeError(f"unsupported declaration-body token {value!r}")
        tokens.append(_Token(kind=kind, value=value))
    return tokens


def _body_ast(text: str, system: str) -> Any:
    return _BodyParser(_tokens(text), system).parse()


def _binder_names(raw: str) -> tuple[str, ...]:
    names = tuple(raw.split())
    if not names or any(not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_']*", item) for item in names):
        raise P10ATypeError(f"malformed binder names: {raw!r}")
    if len(names) != len(set(names)):
        raise P10ATypeError(f"duplicate binder names: {raw!r}")
    return names


def _normalise_space(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def _parse_lean_prefix(body_text: str, key: str, names: tuple[str, ...]) -> str:
    """Validate the complete Lean binder prefix and return the body text."""

    normalised = _normalise_space(body_text)
    namelist = " ".join(names)
    if key in {"eq_refl", "eq_sym", "eq_trans"}:
        expected = f"∀ {{F : Type u_1}} [CommRing F] ({namelist} : F),"
    else:
        expected = f"∀ {{F : Type u_1}} [inst : CommRing F] ({namelist} : F),"
    expected_norm = _normalise_space(expected)
    if not normalised.startswith(expected_norm):
        raise P10ATypeError(
            f"Lean {key} prefix is not the frozen prefix: "
            f"got {normalised[:160]!r} expected {expected_norm!r}"
        )
    suffix = normalised[len(expected_norm) :].strip()
    if not suffix:
        raise P10ATypeError(f"Lean {key} declaration has an empty body")
    return suffix


def _parse_rocq_prefix(body_text: str, key: str, names: tuple[str, ...]) -> str:
    """Validate the complete Rocq binder prefix and return the body text."""

    normalised = _normalise_space(body_text)
    namelist = " ".join(names)
    base = (
        "forall {A : Type} {ring0 ring1 : A} "
        "{add mul sub : A -> A -> A} {opp : A -> A} "
        "{ring_eq : A -> A -> Prop} "
        "{Ro : @Ring_ops A ring0 ring1 add mul sub opp ring_eq}"
    )
    if key in P10A_RELATION_LAWS:
        expected = (
            f"{base}, @Ring A ring0 ring1 add mul sub opp ring_eq Ro -> "
            f"forall {namelist} : A,"
        )
    else:
        expected = (
            f"{base} {{Rr : @Ring A ring0 ring1 add mul sub opp ring_eq Ro}}, "
            f"@Cring A ring0 ring1 add mul sub opp ring_eq Ro Rr -> "
            f"forall {namelist} : A,"
        )
    expected_norm = _normalise_space(expected)
    if not normalised.startswith(expected_norm):
        raise P10ATypeError(
            f"Rocq {key} prefix is not the frozen prefix: "
            f"got {normalised[:220]!r} expected {expected_norm!r}"
        )
    suffix = normalised[len(expected_norm) :].strip()
    if not suffix:
        raise P10ATypeError(f"Rocq {key} declaration has an empty body")
    return suffix


def parse_declaration_type(text: str, system: str, key: str) -> P10ADeclarationType:
    """Parse one kernel-extracted declaration type and return its restricted IR."""

    expected = expected_declaration_type(system, key)
    if expected is None:
        raise P10ATypeError(f"{system} has no frozen declaration for {key!r}")
    original = text.replace("\r\n", "\n").replace("\r", "\n").strip()
    match_prefix = _DECL_PREFIX_RE.match(original)
    if match_prefix is None:
        raise P10ATypeError("declaration type lacks a name prefix")
    observed_name = match_prefix.group(0).strip().rstrip(":").strip().lstrip("@")
    if observed_name != expected.declaration_name:
        raise P10ATypeError(
            f"{system} {key} declaration name is not frozen: "
            f"got {observed_name!r} expected {expected.declaration_name!r}"
        )
    body_text = original[match_prefix.end() :].strip()

    if system == "lean4":
        suffix = _parse_lean_prefix(body_text, key, expected.binder_names)
        context: tuple[str, ...] = ("CommRing",)
    elif system == "rocq":
        suffix = _parse_rocq_prefix(body_text, key, expected.binder_names)
        context = ("Ring",) if key in P10A_RELATION_LAWS else ("Ring", "Cring")
    else:
        raise P10ATypeError(f"unsupported system {system!r}")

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
        raise P10ATypeError(
            f"{system} {key} type does not match the frozen AST: "
            f"parsed={parsed.ast_text} expected={expected.ast_text}"
        )
    return parsed


def ast_contains(ast_text: str, marker: str) -> bool:
    """Return whether a serialised AST contains a node or atom marker."""

    return f'"{marker}"' in ast_text


__all__ = [
    "P10ADeclarationType",
    "P10ATypeError",
    "ast_contains",
    "declaration_keys",
    "expected_declaration_axioms",
    "expected_declaration_name",
    "expected_declaration_type",
    "parse_declaration_type",
]
