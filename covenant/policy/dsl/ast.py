"""Typed AST nodes — a sealed union covering the whole grammar.

Grammar (complete; design doc §1)::

    expr    := or
    or      := and ("or" and)*
    and     := not ("and" not)*
    not     := "not" not | cmp
    cmp     := add (("=="|"!="|"<"|"<="|">"|">="|"in"|"not in") add)?
    add     := mul (("+"|"-") mul)*
    mul     := unary (("*"|"/") unary)*
    unary   := "-" unary | primary
    primary := NUMBER | STRING | BOOL | IDENT("." IDENT)* | "(" expr ")" | list
    list    := "[" (expr ("," expr)*)? "]"

**No function calls. No lambdas. No comprehensions. No indexing. No loops.**
There is no node here that could represent any of them, which is the point: the
absence of a side-effecting or non-terminating construct is enforced by the AST
being a closed union, not by a validator that could miss a case.

Every node is a frozen slotted dataclass and structurally hashable. Two rules
that mean the same thing produce identical ASTs regardless of whitespace,
comments, or parenthesization that the parser folded away — which is what makes
`policy_bundle_hash` a semantic identity rather than a source checksum.

Two phases of node:

* **Untyped** — what `grammar.parse` emits. Identifiers are `Name`, because the
  parser cannot know whether `counterparty.status` is a fact or `G10_PAIRS` is a
  constant without a schema.
* **Typed** — what `typecheck.check` emits. Every `Name` has been resolved into
  `FactRef` or `ConstRef`, and every node is wrapped in `TypedExpr` carrying its
  `FactType`. Only typed ASTs are hashable into a bundle and only typed ASTs are
  evaluable.
"""

from __future__ import annotations

import enum
from dataclasses import dataclass
from decimal import Decimal
from typing import Mapping, TypeAlias

from covenant.policy.facts import FactType, FactValue

__all__ = [
    "AndOp",
    "Arith",
    "ArithOp",
    "BoolLit",
    "CompareOp",
    "Comparison",
    "ConstRef",
    "DateLit",
    "Expr",
    "FactRef",
    "ListLit",
    "Name",
    "Negate",
    "NotOp",
    "NumberLit",
    "OrOp",
    "PolicyDocumentNode",
    "RuleNode",
    "SourceSpan",
    "StringLit",
    "TypedExpr",
]


@dataclass(frozen=True, slots=True)
class SourceSpan:
    """Byte offsets into the rule's source text.

    Carried for diagnostics only. **Excluded from the canonical form and
    therefore from every hash** — reformatting a policy must not change its
    identity, while changing its meaning always must.
    """

    start: int
    end: int
    line: int
    column: int


# --------------------------------------------------------------------------
# Operators
# --------------------------------------------------------------------------


class CompareOp(enum.Enum):
    """Comparison operators. `cmp` is non-associative: `a < b < c` is a parse
    error, not a chained comparison, because the chained reading is a frequent
    source of misread policy."""

    EQ = "=="
    NE = "!="
    LT = "<"
    LE = "<="
    GT = ">"
    GE = ">="
    IN = "in"
    NOT_IN = "not in"


class ArithOp(enum.Enum):
    """Arithmetic operators.

    Present for readability of thresholds, not for computation — see the module
    docstring of `covenant.policy.dsl`. `DIV` is guarded: `x / 0 → UNKNOWN`,
    never `ZeroDivisionError`, never `inf`.
    """

    ADD = "+"
    SUB = "-"
    MUL = "*"
    DIV = "/"


# --------------------------------------------------------------------------
# Untyped nodes (parser output)
# --------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class NumberLit:
    """A numeric literal. Always `Decimal`, parsed from the exact source text.

    Never `float`. `0.1` in a policy must be the decimal one-tenth, not the
    binary approximation, or a threshold comparison at the boundary is
    platform-dependent and replay drifts.
    """

    value: Decimal
    span: SourceSpan | None = None


@dataclass(frozen=True, slots=True)
class StringLit:
    value: str
    span: SourceSpan | None = None


@dataclass(frozen=True, slots=True)
class BoolLit:
    value: bool
    span: SourceSpan | None = None


@dataclass(frozen=True, slots=True)
class DateLit:
    """ISO-8601 date literal, e.g. `2026-07-20`.

    Compared against `DateT` facts and against the injected `as_of`. There is no
    date arithmetic in the language; a tenor in days is a precomputed fact.
    """

    value: str
    span: SourceSpan | None = None


@dataclass(frozen=True, slots=True)
class ListLit:
    """A list literal. Only ever the right operand of `in` / `not in`."""

    elements: tuple["Expr", ...]
    span: SourceSpan | None = None


@dataclass(frozen=True, slots=True)
class Name:
    """A dotted identifier as written: `proposed.tenor_days`, `G10_PAIRS`.

    Untyped only. `typecheck` resolves each `Name` to exactly one of `FactRef`
    (declared in the `FactSchema`) or `ConstRef` (declared in the bundle's
    `constants`), and an identifier resolving to neither is a **compile error**
    naming the unknown path. That is the check that turns an LLM hallucinating
    `proposed.notional_eur` into a ratification-time failure instead of a silent
    `UNKNOWN` at 2am.
    """

    parts: tuple[str, ...]
    span: SourceSpan | None = None

    @property
    def dotted(self) -> str:
        """`".".join(parts)` — the form used as a `FactSchema` key."""
        raise NotImplementedError


@dataclass(frozen=True, slots=True)
class Negate:
    """Unary minus. Unary `+` does not exist."""

    operand: "Expr"
    span: SourceSpan | None = None


@dataclass(frozen=True, slots=True)
class NotOp:
    """Kleene negation: `not UNKNOWN` is `UNKNOWN`, not `TRUE`."""

    operand: "Expr"
    span: SourceSpan | None = None


@dataclass(frozen=True, slots=True)
class AndOp:
    """N-ary conjunction. The parser flattens `a and b and c` into one node.

    Flattening is deliberate: it makes the AST — and therefore the hash —
    independent of the associativity the author happened to write, and it gives
    the mutation tester ("delete a conjunct") a clean handle.
    """

    operands: tuple["Expr", ...]
    span: SourceSpan | None = None


@dataclass(frozen=True, slots=True)
class OrOp:
    """N-ary disjunction. Flattened, as `AndOp`."""

    operands: tuple["Expr", ...]
    span: SourceSpan | None = None


@dataclass(frozen=True, slots=True)
class Comparison:
    """A single, non-chained comparison."""

    op: CompareOp
    left: "Expr"
    right: "Expr"
    span: SourceSpan | None = None


@dataclass(frozen=True, slots=True)
class Arith:
    """Binary arithmetic. Left-associative; the parser does not reorder.

    Reordering would be unsound over `Decimal` with a pinned rounding context —
    and rounding drift is the most likely cause of a failed one-year replay.
    """

    op: ArithOp
    left: "Expr"
    right: "Expr"
    span: SourceSpan | None = None


# --------------------------------------------------------------------------
# Typed-only nodes (typechecker output)
# --------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class FactRef:
    """A resolved reference to a declared fact. Reading it records the read.

    Every `FactRef` evaluation goes through `Fact.__getitem__`, which is what
    populates the read log that coverage layer 3 depends on. An interpreter
    optimization that caches or constant-folds a `FactRef` would silently
    disable the backstop; do not add one.
    """

    path: str
    declared_type: FactType
    span: SourceSpan | None = None


@dataclass(frozen=True, slots=True)
class ConstRef:
    """A resolved reference to a bundle constant.

    Constants are inlined into the canonical form before hashing, so changing a
    constant's value changes `policy_bundle_hash` — a threshold edit is a policy
    change requiring ratification, never a config tweak.
    """

    name: str
    value: FactValue
    declared_type: FactType
    span: SourceSpan | None = None


Expr: TypeAlias = (
    NumberLit
    | StringLit
    | BoolLit
    | DateLit
    | ListLit
    | Name
    | FactRef
    | ConstRef
    | Negate
    | NotOp
    | AndOp
    | OrOp
    | Comparison
    | Arith
)
"""Sealed union of every expression node.

Exhaustively matched in `typecheck.py` and `eval.py`; both must have a
`case _:` arm that raises rather than falling through, so adding a node without
handling it fails loudly instead of evaluating to `UNKNOWN`.
"""


@dataclass(frozen=True, slots=True)
class TypedExpr:
    """An expression annotated with the type the checker proved for it.

    Only `TypedExpr` trees are hashable into a bundle and evaluable by
    `eval.py`. Every `Name` beneath a `TypedExpr` has already been rewritten to
    `FactRef` or `ConstRef`; encountering a bare `Name` at evaluation time is an
    engine bug, not a policy error.
    """

    node: Expr
    type: FactType


# --------------------------------------------------------------------------
# Rule and document nodes
# --------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class RuleNode:
    """One rule from the YAML envelope, with its expressions compiled.

    Field meanings follow §1's envelope:

    * `kind="permit"` — grants. Fires only when `when` is `TRUE`; `UNKNOWN` does
      not fire. Permits are the only thing that lets anything through.
    * `kind="deny"` — forbids. When `when` holds, `assert_` must be `TRUE`;
      `FALSE` **or** `UNKNOWN` blocks. A deny cannot be defeated by withholding
      a fact.
    * `kind="approval"` — routes. When `when` holds, contributes an
      `ApprovalRequirement`; `escalate_when` adds a higher tier of the same
      requirement rather than replacing it.
    """

    id: str
    kind: str
    covers: tuple[str, ...]
    """The policy dimensions this rule claims to reason about — the mechanism
    that makes coverage provable (`coverage.py`).

    ⚠️ Design-doc risk 5: `covers` is an **LLM-authored declaration**. Layer 3
    catches over-claiming for facts that exist, but a tautological conjunct
    (`and proposed.settlement_type != "__never__"`) technically "reads" the
    dimension and defeats it. Compile-time mitigations to build: require each
    claimed dimension to appear in a comparison against a policy constant or
    literal, and flag conjuncts that are trivially true for every value of their
    operand type."""
    applies_to: Mapping[str, str]
    """e.g. `{"instrument_class": "fx_forward"}`; `"*"` matches any."""
    when: TypedExpr
    assert_: TypedExpr | None
    """Deny rules only."""
    route_roles: tuple[str, ...]
    """Approval rules only."""
    route_quorum: int | None
    escalate_when: TypedExpr | None
    """Approval rules only."""
    reason: str
    """Treasurer-readable sentence. Surfaces verbatim in `Decision.human_reason`."""
    source_clause: str | None
    """Pointer back into the English policy document, e.g. `policy.md#L44-L47`.
    Makes a ratifier able to check the translation against the source sentence."""

    def rule_hash(self) -> str:
        """SHA-256 over the JCS canonicalization of this rule's typed AST.

        Excludes `SourceSpan`s and `source_clause`. Recorded on every
        `RuleOutcome`.
        """
        raise NotImplementedError


@dataclass(frozen=True, slots=True)
class PolicyDocumentNode:
    """The whole compiled rule envelope, before signing.

    `bundle.PolicyBundle` wraps this with the hash and the Ed25519 signature.
    """

    policy_id: str
    policy_version: str
    schema_version: int
    constants: Mapping[str, FactValue]
    rules: tuple[RuleNode, ...]
