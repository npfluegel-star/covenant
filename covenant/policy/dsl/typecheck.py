"""AST → TypedAST, checked against a `FactSchema`. Rejects at compile time.

This is the stage that stops LLM output before ratification rather than at 2am.
Three classes of error are caught here and all three are **hard failures**, never
warnings and never a fallback to `UNKNOWN`:

1. **Unknown identifier.** `proposed.notional_eur` when the schema declares
   `proposed.notional_usd`. A hallucinated fact must not evaluate to `UNKNOWN` —
   under Kleene semantics that would make a permit silently never fire (looks
   safe, is actually a broken policy) or, worse, make a deny's assert always
   block (looks safe, is a policy nobody can satisfy and will be waived).
2. **Type mismatch.** `proposed.tenor_days > "6 months"`, or `x in y` where `y`
   is not a list, or arithmetic on a `Str`.
3. **Non-boolean rule body.** A `when` or `assert` whose type is not `Bool` is
   rejected. `when: proposed.notional_usd` must not mean "when notional is
   nonzero"; truthiness coercion does not exist in this language.

Enum members are checked too: comparing an `EnumT` fact against a string literal
that is not one of its members is an error, which catches the "`deliverable`" vs
"`Deliverable`" class of translation bug at compile time.

**Non-goal:** this module does not evaluate anything and must not constant-fold
`FactRef`s. Folding would remove the runtime read that coverage layer 3 depends
on. Folding of pure literal arithmetic (`0.35 * 2`) is permitted and, because the
canonical form is the typed AST, changes the bundle hash — so if it is ever
added it must be added before the corpus is hashed, not after.
"""

from __future__ import annotations

from collections.abc import Mapping

from covenant.policy.dsl.ast import (
    Expr,
    PolicyDocumentNode,
    RuleNode,
    SourceSpan,
    TypedExpr,
)
from covenant.policy.facts import FactSchema, FactType, FactValue

__all__ = [
    "PolicyCompileError",
    "TypeEnv",
    "check_document",
    "check_expression",
    "check_rule",
]


class PolicyCompileError(Exception):
    """A policy that parsed but does not typecheck, or violates a compile rule.

    Also raised by `coverage.compile_coverage` for layer-1 totality failures, so
    that the ratification flow has one error type meaning "this candidate bundle
    is rejected before any evaluation happens".
    """

    def __init__(
        self,
        message: str,
        *,
        rule_id: str | None = None,
        span: SourceSpan | None = None,
    ) -> None:
        super().__init__(message)
        self.rule_id = rule_id
        self.span = span


class TypeEnv:
    """Resolution environment: the fact schema plus the bundle's constants.

    Name resolution order is **facts first, then constants**, and a name
    declared in both is a `PolicyCompileError` rather than a shadowing rule. A
    constant silently shadowing a fact is exactly the kind of subtle
    misdirection a ratifier cannot see by reading.
    """

    def __init__(
        self,
        schema: FactSchema,
        constants: Mapping[str, FactValue],
    ) -> None:
        raise NotImplementedError

    def resolve(self, dotted: str) -> tuple[str, FactType]:
        """Resolve a dotted name.

        Returns:
            `("fact", type)` or `("const", type)`.

        Raises:
            PolicyCompileError: unknown identifier. The message must include the
                nearest declared names by edit distance — the single highest-
                leverage affordance for an LLM repair loop, and for the human
                reading the failure at ratification.
        """
        raise NotImplementedError

    def constant_value(self, name: str) -> FactValue:
        """The value of a declared constant, for inlining into `ConstRef`."""
        raise NotImplementedError


def check_expression(
    expr: Expr,
    env: TypeEnv,
    *,
    expected: FactType | None = None,
) -> TypedExpr:
    """Typecheck one expression, rewriting `Name` into `FactRef` / `ConstRef`.

    Args:
        expr: untyped AST from `grammar.parse_expression`.
        env: fact schema + constants.
        expected: if given, the resulting type must match, else
            `PolicyCompileError`.

    Returns:
        A fully-typed, fully-resolved tree. Every `Name` is gone.

    Raises:
        PolicyCompileError: unknown identifier, type mismatch, non-member enum
            comparison, `in` against a non-list, or arithmetic on a non-Decimal.
    """
    raise NotImplementedError


def check_rule(
    rule: Mapping[str, object],
    env: TypeEnv,
) -> RuleNode:
    """Compile one YAML rule mapping into a typed `RuleNode`.

    Enforced here, beyond expression typing:

    * `when` is `Bool`; `assert` is `Bool` when present.
    * `kind == "deny"` requires `assert`; `permit` and `approval` forbid it.
    * `kind == "approval"` requires `route`; `permit` and `deny` forbid it.
    * `escalate_when` is `Bool` and only valid on `approval`.
    * `covers` is non-empty and every entry is a known dimension name.
    * `id` is unique within the bundle and stable — rule ids appear in ledger
      records forever, so reusing an id for different logic corrupts history.

    Raises:
        PolicyCompileError
    """
    raise NotImplementedError


def check_document(
    doc: Mapping[str, object],
    schema: FactSchema,
) -> PolicyDocumentNode:
    """Compile a whole parsed YAML envelope into a typed document.

    Also checks `schema_version` in the envelope against `schema.schema_version`
    and rejects a mismatch. A policy written against an older fact schema must
    be recompiled and re-ratified, not silently reinterpreted.

    Raises:
        PolicyCompileError
    """
    raise NotImplementedError
