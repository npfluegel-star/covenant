"""The interpreter: total, three-valued, fuel-bounded, side-effect-free.

Guarantees this module must uphold — each is a property test, not a comment:

* **Total.** Every well-typed expression terminates and produces a value. There
  are **no function calls, no loops, no recursion, and no I/O in the language**,
  so the only unbounded quantity is AST depth, which the parser already caps and
  the fuel counter caps again.
* **Fuel-bounded.** Every node visit decrements `Fuel`. Exhaustion raises
  `FuelExhausted`, which the gate converts to `BLOCK / FUEL_EXHAUSTED`. Because
  the language is total this should be unreachable; reaching it is an engine bug
  worth alerting on, not a routine outcome.
* **Three-valued.** `MISSING` → `UNKNOWN`, propagating through comparison and
  arithmetic per the tables in `facts.Kleene`.
* **`x / 0 → UNKNOWN`.** Never `ZeroDivisionError`, never `inf`, never `0`.
  Same for `0 / 0`. Division exists purely for the readability of a threshold;
  a genuine ratio is a precomputed fact.
* **No wall clock.** `datetime.now` and `time` are banned inside
  `covenant.policy.*` by import-linter. Business time enters as the injected
  `as_of` fact.
* **`Decimal` under an explicitly pinned context.** The `decimal.Context`
  (precision, rounding mode, traps) is supplied by the caller and recorded in
  `code_provenance`. Rounding drift across Python or library versions is the
  most likely cause of a failed one-year replay — more likely than the market
  data. Never touch the ambient thread-local context.
* **No caching or constant folding of `FactRef`.** Every `FactRef` visit must go
  through `Fact.__getitem__` so the read is logged; the log is what coverage
  layer 3 checks. An optimization here silently disables the strongest guarantee
  in the system.

Short-circuiting is permitted for speed and must not change results (see the
Kleene tables). Note the deliberate consequence: short-circuiting is precisely
how a permit can fire without reading a dimension it claimed to cover, and that
is *detected* by layer 3 rather than prevented here.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from decimal import Context as DecimalContext
from decimal import Decimal
from typing import Final, TypeAlias

from covenant.policy.dsl.ast import TypedExpr
from covenant.policy.facts import Fact, Kleene, Missing

__all__ = [
    "DEFAULT_FUEL",
    "EvalContext",
    "EvalError",
    "Fuel",
    "FuelExhausted",
    "Value",
    "evaluate_expr",
    "truth_of",
]

DEFAULT_FUEL: Final[int] = 10_000
"""Node visits allowed per rule. Real rules use tens; the margin is enormous on
purpose so that hitting the limit is unambiguously a bug signal."""

Value: TypeAlias = Decimal | str | bool | tuple["Value", ...] | Kleene | Missing
"""A runtime value. Booleans surface as `Kleene`, never as `bool`, so that
"not false" can never be silently read as "true"."""


class EvalError(Exception):
    """Interpreter invariant violated — e.g. an unresolved `Name` reached
    evaluation, or a node type with no `case` arm.

    Always an engine bug, never a policy error: policy errors are caught by
    `typecheck`. The gate maps it to `BLOCK / RULE_ERROR`.
    """


class FuelExhausted(EvalError):
    """Evaluation budget exhausted. Gate maps it to `BLOCK / FUEL_EXHAUSTED`."""


@dataclass(slots=True)
class Fuel:
    """Mutable evaluation budget. Not frozen — it is the one mutable thing here."""

    remaining: int

    def burn(self, n: int = 1) -> None:
        """Decrement, raising `FuelExhausted` at zero."""
        raise NotImplementedError


@dataclass(frozen=True, slots=True)
class EvalContext:
    """Everything an evaluation may read. There is nothing else — no globals, no
    module state, no ambient decimal context, no clock."""

    facts: Fact
    """Per-rule fork, so `bindings()` attributes reads to one rule."""
    as_of: datetime
    """Injected business time. The engine never reads a wall clock."""
    decimal_context: DecimalContext
    """Pinned precision/rounding, recorded into `code_provenance`."""
    fuel: Fuel


def evaluate_expr(expr: TypedExpr, ctx: EvalContext) -> Value:
    """Evaluate a typed expression to a `Value`.

    Exhaustively matches the sealed `ast.Expr` union. The `case _:` arm must
    raise `EvalError` rather than returning `UNKNOWN`: an unhandled node type is
    an engine defect, and silently returning `UNKNOWN` would let a new AST node
    quietly disable every rule that used it.

    Raises:
        FuelExhausted, EvalError
    """
    raise NotImplementedError


def truth_of(expr: TypedExpr, ctx: EvalContext) -> Kleene:
    """Evaluate a `Bool`-typed expression and return its Kleene truth.

    A `MISSING` result is `UNKNOWN`. The typechecker has already guaranteed the
    expression is `Bool`-typed, so a non-Kleene, non-`MISSING` result here is an
    `EvalError`, not a coercion.
    """
    raise NotImplementedError
