"""Tokenizer + Pratt parser for the policy expression language.

Produces an **untyped** AST (`ast.Expr`). Resolution of identifiers and all type
reasoning happen in `typecheck.py`; this module knows only shape.

Design notes worth preserving:

* **Hand-written, no parser generator.** The grammar is fifteen lines and never
  grows — every extension to it is a new way for an LLM-authored policy to do
  something unreviewable. A dependency-free parser makes "the language cannot
  express a side effect" auditable by reading one file.
* **Numbers tokenize to `Decimal` from the exact source text**, never through
  `float`.
* **`cmp` is non-associative.** `a < b < c` is a parse error. Python's chained
  reading and the mathematical reading differ, and a treasurer reading a ratified
  rule must not have to know which one applies.
* **No function-call syntax exists at the token level.** `(` after an identifier
  is a parse error, not an application — so the "no calls" guarantee holds even
  if a future node type is added carelessly.
* **Total and non-recursive-descent-blowing.** Nesting depth is capped
  (`MAX_DEPTH`) so an LLM emitting a 10,000-deep parenthesized expression fails
  to parse rather than exhausting the C stack inside the gate.
"""

from __future__ import annotations

import enum
from dataclasses import dataclass
from typing import Final

from covenant.policy.dsl.ast import Expr, SourceSpan

__all__ = [
    "MAX_DEPTH",
    "Parser",
    "PolicyParseError",
    "Token",
    "TokenKind",
    "parse_expression",
    "tokenize",
]

MAX_DEPTH: Final[int] = 64
"""Maximum expression nesting depth. Exceeding it is a parse error.

Prevents stack exhaustion from adversarial or merely careless generated policy.
Real rules nest three or four deep.
"""


class PolicyParseError(Exception):
    """Malformed policy source. Carries a span so ratification can point at it.

    Raised at compile time only. Nothing in this module may raise during
    evaluation — a bundle that parsed once is parsed forever, since the ledger
    stores the typed AST rather than the source.
    """

    def __init__(self, message: str, span: SourceSpan | None = None) -> None:
        super().__init__(message)
        self.span = span


class TokenKind(enum.Enum):
    NUMBER = "NUMBER"
    STRING = "STRING"
    BOOL = "BOOL"
    DATE = "DATE"
    IDENT = "IDENT"
    OP = "OP"
    """`== != < <= > >= + - * / . , ( ) [ ]`"""
    KEYWORD = "KEYWORD"
    """`and or not in`"""
    EOF = "EOF"


@dataclass(frozen=True, slots=True)
class Token:
    kind: TokenKind
    text: str
    span: SourceSpan


def tokenize(source: str) -> tuple[Token, ...]:
    """Lex policy source into tokens.

    Handles: decimal numbers (no exponent form — a policy threshold written
    `1e7` is a readability failure and is rejected), single- or double-quoted
    strings with no escapes beyond `\\"` / `\\'`, ISO dates, dotted identifiers
    (emitted as `IDENT` `.` `IDENT`, joined by the parser), and the fixed
    operator set. `#` begins a comment to end of line; comments never reach the
    AST and therefore never affect the hash.

    Raises:
        PolicyParseError: on any character not in the language. The character
            set is an allowlist, not a denylist.
    """
    raise NotImplementedError


class Parser:
    """Pratt (precedence-climbing) parser over a token stream.

    Binding powers, loosest to tightest, matching the grammar:

    ==== ================================ =============
    prec construct                        associativity
    ==== ================================ =============
    1    `or`                             flattened n-ary
    2    `and`                            flattened n-ary
    3    `not`                            prefix
    4    `== != < <= > >= in "not in"`    **non**-associative
    5    `+ -`                            left
    6    `* /`                            left
    7    unary `-`                        prefix
    8    primary / grouping / list        --
    ==== ================================ =============
    """

    def __init__(self, tokens: tuple[Token, ...]) -> None:
        raise NotImplementedError

    def parse(self) -> Expr:
        """Parse the whole token stream as one expression.

        Raises:
            PolicyParseError: on a syntax error or on trailing tokens after a
                complete expression (a silent trailing-token drop would let
                `a > 1 b > 2` mean `a > 1`).
        """
        raise NotImplementedError

    def _parse_expr(self, min_bp: int, depth: int) -> Expr:
        """Precedence-climbing core. `depth` guards `MAX_DEPTH`."""
        raise NotImplementedError

    def _parse_primary(self, depth: int) -> Expr:
        """NUMBER | STRING | BOOL | DATE | dotted IDENT | `(` expr `)` | list.

        An `(` immediately following an identifier raises: there are no calls.
        """
        raise NotImplementedError

    def _parse_list(self, depth: int) -> Expr:
        """`[` (expr (`,` expr)*)? `]`. Trailing comma permitted."""
        raise NotImplementedError


def parse_expression(source: str) -> Expr:
    """`tokenize` then `Parser.parse`. The module's entry point.

    Raises:
        PolicyParseError
    """
    raise NotImplementedError
