"""Facts: the only data a policy rule may read.

Three things live here, and they are the reason the fail-closed property is
*structural* rather than conventional:

1. `MISSING` — a singleton sentinel. A fact that was not produced is `MISSING`.
   It is **never** `None` and **never** a default value. `None` is a legitimate
   JSON value and a default is a silent lie; either would let absence of
   information look like information.
2. `Kleene` — the three-valued truth type. `MISSING` evaluates to `UNKNOWN`, and
   `UNKNOWN` propagates through comparison and arithmetic. Combined with the
   gate's asymmetric treatment (`§2`: only `TRUE` fires a permit; a deny whose
   assert is `UNKNOWN` blocks), missing data blocks in both directions without a
   single explicit null check appearing in any policy the treasurer writes.
3. `Fact` — a frozen mapping whose `__getitem__` **records every key read**.
   That recording is not instrumentation; it is load-bearing. Coverage layer 3
   (`coverage.py`) asserts after evaluation that a firing permit actually
   inspected every required dimension. Without the read log, a permit that
   short-circuited past a required dimension would grant `ALLOW` having never
   looked at it.

Trust boundary warning (design doc §8, risk 1)
---------------------------------------------
Pushing all computation out of the DSL means the **fact builder is now the trust
boundary**. `build_facts` holds the real semantics — what *is* forecast
exposure, what *is* post-trade coverage ratio — in ordinary Python, versioned
independently of the policy that reads it. A bug there silently corrupts every
rule while the gate reports a clean, coverage-proven `ALLOW`.

Two mitigations are mandatory, not optional:

* `fact_builder_version` is recorded in every `Decision` and every ledger
  record, so a decision can be attributed to the exact builder that produced its
  inputs.
* The fact builder gets **its own eval corpus of golden fact bundles** —
  fixtures asserting exact `Decimal` values out of `build_facts`, independent of
  any policy. Do not let this slide; it is the most likely source of a silent
  wrong answer in the whole system.
"""


from __future__ import annotations

import enum
from typing import Any, Protocol

from covenant.types import (
    MISSING,
    BoolT,
    DateT,
    DecimalT,
    EnumT,
    Fact,
    FactBundle,
    FactSchema,
    FactType,
    FactValue,
    ListT,
    Missing,
    StrT,
)

__all__ = [
    "MISSING",
    "BoolT",
    "DateT",
    "DecimalT",
    "EnumT",
    "Fact",
    "FactBundle",
    "FactBuilder",
    "FactSchema",
    "FactType",
    "FactValue",
    "Kleene",
    "ListT",
    "Missing",
    "StrT",
    "kleene_and",
    "kleene_not",
    "kleene_or",
]

# `MISSING`, the fact type system, `FactSchema`, `Fact` and `FactBundle` are
# authored in `covenant.types`, the foundation layer, because `instruments` and
# `policy` genuinely share them (§7: an instrument RETURNS a `FactSchema` and a
# `FactBundle`; the engine READS them). They are re-exported here unchanged —
# this remains their documented home, and every existing
# `from covenant.policy.facts import ...` keeps working.

# The bulk-read guards on `Fact` (`keys`/`values`/`items`/`__eq__`/`__ne__`
# raising `TypeError`) are defined in `Fact`'s class body in `covenant.types`,
# so they hold for every importer regardless of import order.


# --------------------------------------------------------------------------
# Kleene three-valued logic
# --------------------------------------------------------------------------


class Kleene(enum.Enum):
    """Strong Kleene three-valued logic (K3).

    Every operand in the DSL evaluates to one of these. `MISSING` yields
    `UNKNOWN`; `UNKNOWN` propagates through comparison and arithmetic.

    NOT
    ---
    ====== =======
    a      not a
    ====== =======
    TRUE   FALSE
    FALSE  TRUE
    UNKNOWN UNKNOWN
    ====== =======

    AND (commutative; FALSE absorbs)
    --------------------------------
    ========= ======= ======= =======
    a \\ b     TRUE    FALSE   UNKNOWN
    ========= ======= ======= =======
    TRUE      TRUE    FALSE   UNKNOWN
    FALSE     FALSE   FALSE   FALSE
    UNKNOWN   UNKNOWN FALSE   UNKNOWN
    ========= ======= ======= =======

    OR (commutative; TRUE absorbs)
    ------------------------------
    ========= ======= ======= =======
    a \\ b     TRUE    FALSE   UNKNOWN
    ========= ======= ======= =======
    TRUE      TRUE    TRUE    TRUE
    FALSE     TRUE    FALSE   UNKNOWN
    UNKNOWN   TRUE    UNKNOWN UNKNOWN
    ========= ======= ======= =======

    Note `UNKNOWN and FALSE = FALSE` and `UNKNOWN or TRUE = TRUE`: absence of a
    fact cannot rescue a conjunct that is already false, nor defeat a disjunct
    that is already true. Everything else involving `UNKNOWN` is `UNKNOWN`.

    Deliberately absent: any coercion to `bool`. The gate must ask
    `truth is Kleene.TRUE` explicitly, so "not false" can never be mistaken for
    "true".
    """

    TRUE = "TRUE"
    FALSE = "FALSE"
    UNKNOWN = "UNKNOWN"

    def __bool__(self) -> bool:
        raise TypeError(
            "Kleene has no truth value; compare explicitly, e.g. `t is Kleene.TRUE`"
        )


def kleene_not(a: Kleene) -> Kleene:
    """Strong Kleene negation. See the `Kleene` truth tables."""
    raise NotImplementedError


def kleene_and(a: Kleene, b: Kleene) -> Kleene:
    """Strong Kleene conjunction. Commutative, associative, `FALSE` absorbs.

    Short-circuiting is permitted *for performance only* and must not change the
    result. Note the interaction with coverage layer 3: short-circuiting stops
    facts being read, which is exactly how a permit can fire without inspecting
    a required dimension. That is detected, not prevented, here.
    """
    raise NotImplementedError


def kleene_or(a: Kleene, b: Kleene) -> Kleene:
    """Strong Kleene disjunction. Commutative, associative, `TRUE` absorbs."""
    raise NotImplementedError



class FactBuilder(Protocol):
    """Structural type for whatever produces facts. Implemented in `instruments`.

    `policy` references this protocol only; it never imports an implementation.
    All arguments are typed `Any` here on purpose — binding them to concrete
    domain classes would drag `instruments` into `policy`'s import graph and trip
    the import-linter contract.
    """

    version: str

    def build_facts(
        self,
        proposal: Any,
        portfolio: Any,
        exposures: Any,
        snapshot: Any,
    ) -> FactBundle:
        """Compute every fact the policy may read. Pure; no I/O; no clock."""
        ...
