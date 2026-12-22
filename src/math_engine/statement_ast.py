"""Restricted executable statement representation for MATH01-R3.

The parser is intentionally small and fail-closed. It supports exactly the
grammar used by the current MATH01 Lean/Rocq theorem signatures and claim
formulations: universal binders, implication chains, equality and order
relations, arithmetic, powers, numerals, absolute value, and square root.
Unsupported syntax raises ``StatementParseError`` instead of being guessed.

The audit does not treat a handwritten shared string as evidence. It parses
the kernel-elaborated type, the formal source header, and the claim
formulation, applies the documented translation, and compares the resulting
structures.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import TypeAlias


class StatementParseError(ValueError):
    """Raised when a statement is outside the restricted grammar."""


@dataclass(frozen=True)
class Var:
    name: str


@dataclass(frozen=True)
class Num:
    value: int


@dataclass(frozen=True)
class BinOp:
    op: str
    left: Expr
    right: Expr


@dataclass(frozen=True)
class Neg:
    arg: Expr


@dataclass(frozen=True)
class Pow:
    base: Expr
    exponent: int


@dataclass(frozen=True)
class Func:
    name: str
    arg: Expr


@dataclass(frozen=True)
class Rel:
    op: str
    left: Expr
    right: Expr


@dataclass(frozen=True)
class Implies:
    left: Expr
    right: Expr


Expr: TypeAlias = Var | Num | BinOp | Neg | Pow | Func | Rel | Implies


@dataclass(frozen=True)
class Binder:
    name: str
    domain: str


@dataclass(frozen=True)
class Theorem:
    binders: tuple[Binder, ...]
    hypotheses: tuple[Expr, ...]
    conclusion: Expr


@dataclass(frozen=True)
class ParsedStatement:
    theorem: Theorem
    domains: frozenset[str]
    functions: frozenset[str]
    abs_delimiters: bool
    operators: frozenset[str]
    numerals: frozenset[int]


@dataclass(frozen=True)
class Token:
    kind: str
    value: str | int


_FORALL = "\u2200"
_TO = "\u2192"
_SQRT = "\u221a"
_REAL = "\u211d"
_RATIONAL = "\u211a"

_TOKEN_RE = re.compile(
    rf"\s*(?:(?P<arrow>->)|(?P<forall>{_FORALL})|(?P<to>{_TO})|"
    rf"(?P<sqrt>{_SQRT})|(?P<real>{_REAL})|(?P<rational>{_RATIONAL})|"
    rf"(?P<le><=|\u2264)|(?P<ge>>=|\u2265)|"
    r"(?P<ident>[A-Za-z_][A-Za-z0-9_'.]*)|(?P<num>\d+)|"
    r"(?P<sym>[()+\-*/^=<>|,:]))"
)

_DOMAIN_TRANSLATIONS = {
    _REAL: "Real",
    "R": "Real",
    "Real": "Real",
    _RATIONAL: "Rational",
    "Q": "Rational",
    "Rational": "Rational",
}
_FUNCTION_TRANSLATIONS = {
    _SQRT: "sqrt",
    "Real.sqrt": "sqrt",
    "sqrt": "sqrt",
    "Rabs": "abs",
    "abs": "abs",
    "|": "abs",
}


def _tokenize(text: str) -> list[Token]:
    tokens: list[Token] = []
    position = 0
    while position < len(text):
        match = _TOKEN_RE.match(text, position)
        if match is None:
            if text[position:].strip() == "":
                break
            raise StatementParseError(
                f"unsupported character at offset {position}: {text[position]!r}"
            )
        position = match.end()
        group = match.lastgroup
        assert group is not None
        value = match.group(group)
        if group in {"arrow", "to"}:
            tokens.append(Token("sym", "->"))
        elif group == "forall":
            tokens.append(Token("ident", "forall"))
        elif group == "sqrt":
            tokens.append(Token("ident", _SQRT))
        elif group == "real":
            tokens.append(Token("ident", _REAL))
        elif group == "rational":
            tokens.append(Token("ident", _RATIONAL))
        elif group == "le":
            tokens.append(Token("sym", "<="))
        elif group == "ge":
            tokens.append(Token("sym", ">="))
        elif group == "num":
            tokens.append(Token("num", int(value)))
        else:
            tokens.append(Token(group, value))
    return tokens


class _Parser:
    def __init__(self, tokens: list[Token]) -> None:
        self.tokens = tokens
        self.position = 0
        self.domains: set[str] = set()
        self.functions: set[str] = set()
        self.operators: set[str] = set()
        self.numerals: set[int] = set()
        self.abs_delimiters = False

    def _peek(self) -> Token | None:
        if self.position >= len(self.tokens):
            return None
        return self.tokens[self.position]

    def _peek_value(self) -> str | int | None:
        token = self._peek()
        return None if token is None else token.value

    def _consume(self) -> Token:
        token = self._peek()
        if token is None:
            raise StatementParseError("unexpected end of statement")
        self.position += 1
        return token

    def _expect(self, value: str | int) -> Token:
        token = self._consume()
        if token.value != value:
            raise StatementParseError(
                f"expected {value!r}, found {token.value!r}"
            )
        return token

    def _at_end(self) -> bool:
        return self.position >= len(self.tokens)

    def parse_signature(self) -> ParsedStatement:
        token = self._consume()
        if token.value != "forall":
            raise StatementParseError("statement must start with forall")
        binders = self._parse_binder_group()
        self._expect(",")
        if self._peek_value() == "forall":
            raise StatementParseError("multiple binder groups are not supported")
        body = self._parse_implies()
        if not self._at_end():
            raise StatementParseError(
                f"unexpected trailing token {self._peek_value()!r}"
            )
        hypotheses, conclusion = _flatten_implies(body)
        if not isinstance(conclusion, Rel):
            raise StatementParseError("conclusion must be a relation")
        if not all(isinstance(hypothesis, Rel) for hypothesis in hypotheses):
            raise StatementParseError("each hypothesis must be a relation")
        return self._result(Theorem(tuple(binders), tuple(hypotheses), conclusion))

    def parse_lean_source(self) -> ParsedStatement:
        self._expect("(")
        binders = self._parse_binder_names_and_domain(expect_closing=True)
        hypotheses: list[Expr] = []
        while self._peek_value() == "(":
            self._expect("(")
            name = self._consume()
            if name.kind != "ident":
                raise StatementParseError("expected a hypothesis name")
            self._expect(":")
            hypothesis = self._parse_relation()
            if not isinstance(hypothesis, Rel):
                raise StatementParseError("hypothesis must be a relation")
            hypotheses.append(hypothesis)
            self._expect(")")
        self._expect(":")
        conclusion = self._parse_relation()
        if not isinstance(conclusion, Rel):
            raise StatementParseError("conclusion must be a relation")
        if not self._at_end():
            raise StatementParseError(
                f"unexpected trailing token {self._peek_value()!r}"
            )
        return self._result(Theorem(tuple(binders), tuple(hypotheses), conclusion))

    def _parse_binder_group(self) -> list[Binder]:
        if self._peek_value() == "(":
            self._expect("(")
            return self._parse_binder_names_and_domain(expect_closing=True)
        return self._parse_binder_names_and_domain(expect_closing=False)

    def _parse_binder_names_and_domain(self, *, expect_closing: bool) -> list[Binder]:
        names: list[str] = []
        while True:
            token = self._peek()
            if token is None or token.kind != "ident" or token.value in {
                "in",
                "forall",
            }:
                break
            names.append(str(self._consume().value))
            if self._peek_value() == ",":
                self._consume()
        if not names:
            raise StatementParseError("binder group has no names")
        if self._peek_value() in {":", "in"}:
            self._consume()
        else:
            raise StatementParseError("binder group has no domain")
        domain_token = self._consume()
        if domain_token.kind not in {"ident", "sym"}:
            raise StatementParseError("invalid binder domain")
        raw_domain = str(domain_token.value)
        self.domains.add(raw_domain)
        translated = _DOMAIN_TRANSLATIONS.get(raw_domain)
        if translated is None:
            raise StatementParseError(f"unsupported domain {raw_domain!r}")
        if expect_closing:
            self._expect(")")
        return [Binder(name, translated) for name in names]

    def _parse_implies(self) -> Expr:
        left = self._parse_relation()
        if self._peek_value() == "->":
            self._consume()
            self.operators.add("->")
            return Implies(left, self._parse_implies())
        return left

    def _parse_relation(self) -> Expr:
        left = self._parse_add()
        operator = self._peek_value()
        if operator in {"=", "<", ">", "<=", ">="}:
            self._consume()
            self.operators.add(str(operator))
            return Rel(str(operator), left, self._parse_add())
        return left

    def _parse_add(self) -> Expr:
        left = self._parse_mul()
        while self._peek_value() in {"+", "-"}:
            operator = str(self._consume().value)
            self.operators.add(operator)
            left = BinOp(operator, left, self._parse_mul())
        return left

    def _parse_mul(self) -> Expr:
        left = self._parse_pow()
        while self._peek_value() in {"*", "/"}:
            operator = str(self._consume().value)
            self.operators.add(operator)
            left = BinOp(operator, left, self._parse_pow())
        return left

    def _parse_pow(self) -> Expr:
        base = self._parse_unary()
        while self._peek_value() == "^":
            self._consume()
            self.operators.add("^")
            exponent = self._consume()
            if exponent.kind != "num":
                raise StatementParseError("power exponent must be a numeral")
            self.numerals.add(int(exponent.value))
            base = Pow(base, int(exponent.value))
        return base

    def _parse_unary(self) -> Expr:
        if self._peek_value() == "-":
            self._consume()
            self.operators.add("-")
            return Neg(self._parse_unary())
        return self._parse_atom()

    def _parse_atom(self) -> Expr:
        token = self._consume()
        if token.kind == "num":
            value = int(token.value)
            self.numerals.add(value)
            return Num(value)
        if token.value == "(":
            expression = self._parse_add()
            self._expect(")")
            return expression
        if token.value == "|":
            self.abs_delimiters = True
            self.functions.add("|")
            expression = self._parse_add()
            self._expect("|")
            return Func("|", expression)
        if token.value in {_SQRT, "Real.sqrt", "sqrt", "Rabs", "abs"}:
            name = str(token.value)
            self.functions.add(name)
            if self._peek_value() == "(":
                self._consume()
                argument = self._parse_add()
                self._expect(")")
            else:
                argument = self._parse_atom()
            return Func(name, argument)
        if token.kind == "ident":
            return Var(str(token.value))
        raise StatementParseError(f"unsupported token {token.value!r}")

    def _result(self, theorem: Theorem) -> ParsedStatement:
        return ParsedStatement(
            theorem=theorem,
            domains=frozenset(self.domains),
            functions=frozenset(self.functions),
            abs_delimiters=self.abs_delimiters,
            operators=frozenset(self.operators),
            numerals=frozenset(self.numerals),
        )


def _flatten_implies(expression: Expr) -> tuple[list[Expr], Expr]:
    hypotheses: list[Expr] = []
    current = expression
    while isinstance(current, Implies):
        hypotheses.append(current.left)
        current = current.right
    return hypotheses, current


def normalize_domain(raw: str) -> str:
    """Translate a raw domain name to the canonical real-number domain."""

    translated = _DOMAIN_TRANSLATIONS.get(raw)
    if translated is None:
        raise StatementParseError(f"unsupported domain {raw!r}")
    return translated


def parse_signature(text: str) -> ParsedStatement:
    """Parse a kernel-elaborated or claim-level signature."""

    return _Parser(_tokenize(text)).parse_signature()


def parse_kernel_signature(text: str) -> ParsedStatement:
    """Parse a ``#check``/``Check`` block containing ``name : type``."""

    _, separator, signature = text.partition(":")
    if not separator:
        raise StatementParseError("kernel statement has no ':' separator")
    return parse_signature(signature)


def parse_lean_source(source: str, theorem: str) -> ParsedStatement:
    """Parse the statement header of a Lean theorem declaration."""

    match = re.search(rf"\btheorem\s+{re.escape(theorem)}\b", source)
    if match is None:
        raise StatementParseError(f"Lean theorem {theorem!r} not found")
    body_start = match.end()
    end_match = re.search(r":=\s*by\b", source[body_start:])
    if end_match is None:
        raise StatementParseError(f"Lean theorem {theorem!r} has no ':=' body")
    header = source[body_start : body_start + end_match.start()]
    return _Parser(_tokenize(header)).parse_lean_source()


def parse_rocq_source(source: str, theorem: str) -> ParsedStatement:
    """Parse the statement of a Rocq theorem declaration."""

    match = re.search(rf"\bTheorem\s+{re.escape(theorem)}\b", source)
    if match is None:
        raise StatementParseError(f"Rocq theorem {theorem!r} not found")
    body_start = match.end()
    colon = source.find(":", body_start)
    if colon < 0:
        raise StatementParseError(f"Rocq theorem {theorem!r} has no ':'")
    proof = source.find("Proof.", colon)
    if proof < 0:
        raise StatementParseError(f"Rocq theorem {theorem!r} has no 'Proof.'")
    statement = source[colon + 1 : proof].strip()
    if statement.endswith("."):
        statement = statement[:-1].rstrip()
    return parse_signature(statement)


def translate(theorem: Theorem) -> Theorem:
    """Apply the documented Lean-to-Rocq translation to a parsed theorem."""

    def translate_expr(expression: Expr) -> Expr:
        if isinstance(expression, Var | Num):
            return expression
        if isinstance(expression, Neg):
            return Neg(translate_expr(expression.arg))
        if isinstance(expression, Pow):
            return Pow(translate_expr(expression.base), expression.exponent)
        if isinstance(expression, BinOp):
            return BinOp(
                expression.op,
                translate_expr(expression.left),
                translate_expr(expression.right),
            )
        if isinstance(expression, Rel):
            return Rel(
                expression.op,
                translate_expr(expression.left),
                translate_expr(expression.right),
            )
        if isinstance(expression, Func):
            translated = _FUNCTION_TRANSLATIONS.get(expression.name)
            if translated is None:
                raise StatementParseError(
                    f"unsupported function {expression.name!r}"
                )
            return Func(translated, translate_expr(expression.arg))
        raise StatementParseError(f"unsupported expression {expression!r}")

    return Theorem(
        binders=tuple(
            Binder(binder.name, _DOMAIN_TRANSLATIONS[binder.domain])
            for binder in theorem.binders
        ),
        hypotheses=tuple(translate_expr(item) for item in theorem.hypotheses),
        conclusion=translate_expr(theorem.conclusion),
    )


def canonical_dict(theorem: Theorem) -> dict[str, object]:
    """Return a JSON-compatible canonical representation for reporting."""

    def expression_dict(expression: Expr) -> dict[str, object]:
        if isinstance(expression, Var):
            return {"kind": "var", "name": expression.name}
        if isinstance(expression, Num):
            return {"kind": "num", "value": expression.value}
        if isinstance(expression, Neg):
            return {"kind": "neg", "arg": expression_dict(expression.arg)}
        if isinstance(expression, Pow):
            return {
                "kind": "pow",
                "base": expression_dict(expression.base),
                "exponent": expression.exponent,
            }
        if isinstance(expression, BinOp):
            return {
                "kind": "binop",
                "op": expression.op,
                "left": expression_dict(expression.left),
                "right": expression_dict(expression.right),
            }
        if isinstance(expression, Rel):
            return {
                "kind": "rel",
                "op": expression.op,
                "left": expression_dict(expression.left),
                "right": expression_dict(expression.right),
            }
        if isinstance(expression, Func):
            return {
                "kind": "func",
                "name": expression.name,
                "arg": expression_dict(expression.arg),
            }
        raise StatementParseError(f"unsupported expression {expression!r}")

    return {
        "binders": [
            {"name": binder.name, "domain": binder.domain}
            for binder in theorem.binders
        ],
        "hypotheses": [
            expression_dict(hypothesis) for hypothesis in theorem.hypotheses
        ],
        "conclusion": expression_dict(theorem.conclusion),
    }
