"""Covenant's shared value vocabulary — the foundation layer.

This module sits at the **bottom** of the architecture and imports nothing else
from `covenant`. It exists because two layers genuinely share one vocabulary:

* `covenant.policy` evaluates rules against facts, and
* `covenant.instruments` **produces** them — `Instrument.fact_schema()` returns a
  `FactSchema` and `Instrument.build_facts()` returns a `FactBundle`.

The instrument seam (policy-engine design §7) requires `instruments.base` to sit
*below* `policy` so that `policy.facts` / `policy.coverage` may consume the
`Instrument` protocol, while the type of the value that protocol returns is
authored in `policy`. That is a genuine bidirectional *type* dependency, and the
only honest resolution is to lift the shared types out from under both rather
than to loosen a contract. Nothing here knows what an FX forward is; it is
facts, fact types, and schemas — exactly the vocabulary §7 says the engine is
allowed to know.

The names are re-exported from `covenant.policy.facts`, which remains their
documented home for policy-side readers; importing from either place is
correct.

Contents
--------
* `MISSING` / `Missing` — the absence sentinel. Never `None`, never a default.
* The fact type system — `DecimalT`, `StrT`, `BoolT`, `DateT`, `EnumT`, `ListT`,
  the sealed `FactType` union, and `FactValue`.
* `FactSchema` — the closed set of identifiers a policy may name, supplied by
  the instrument.
* `Fact` — the read-recording frozen mapping that backstops coverage layer 3.
* `FactBundle` — a `Fact` plus the provenance needed to reproduce it.

Three-valued logic (`Kleene`) deliberately stays in `covenant.policy.facts`: it
is *evaluation* semantics, which instruments never touch.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Final, NoReturn, TypeAlias, final

__all__ = [
    "MISSING",
    "BoolT",
    "DateT",
    "DecimalT",
    "EnumT",
    "Fact",
    "FactBundle",
    "FactSchema",
    "FactType",
    "FactValue",
    "ListT",
    "Missing",
    "StrT",
]


# --------------------------------------------------------------------------
# The Missing sentinel
# --------------------------------------------------------------------------


@final
class Missing:
    """Singleton sentinel for "this fact was not produced".

    Never `None`; never a default. `None` is a valid JSON value that a fact
    builder might legitimately emit, and a default (`0`, `""`, `Decimal(0)`)
    silently manufactures information the system does not have — which is
    exactly the class of bug the whole gate exists to prevent.

    Any expression touching `MISSING` evaluates to `Kleene.UNKNOWN`. Do not add
    `__eq__`, `__lt__`, or arithmetic dunders: identity comparison against the
    module-level `MISSING` is the only supported test, so an accidental
    `missing == 0` cannot quietly succeed.

    The class is a singleton — `Missing()` always returns `MISSING`.
    """

    __slots__ = ()
    _instance: "Missing | None" = None

    def __new__(cls) -> Self:
        if cls._instance is None:
            cls._instance = super().__new__(cls)
        return cls._instance  # type: ignore[return-value]

    def __repr__(self) -> str:
        return "MISSING"

    def __bool__(self) -> bool:
        """Always raise. Truthiness of absent data is precisely the trap.

        A `if facts["x"]:` must not silently mean "x is absent, so False".
        """
        raise TypeError(
            "MISSING has no truth value; it evaluates to Kleene.UNKNOWN in the DSL"
        )


MISSING: Final[Missing] = Missing()

# --------------------------------------------------------------------------
# The fact type system
# --------------------------------------------------------------------------

FactValue: TypeAlias = Decimal | str | bool | date | tuple["FactValue", ...] | Missing
"""Every value a fact may hold.

`Decimal` never `float` — all money and all ratios. A float in a fact bundle is
a determinism bug: it breaks byte-identical replay across platforms and library
versions long before the market data does.
"""


@dataclass(frozen=True, slots=True)
class DecimalT:
    """Arbitrary-precision decimal. The only numeric type in the language."""


@dataclass(frozen=True, slots=True)
class StrT:
    """Unicode string. Compared only for (in)equality and list membership."""


@dataclass(frozen=True, slots=True)
class BoolT:
    """Two-valued at the schema level; three-valued once `MISSING` is possible."""


@dataclass(frozen=True, slots=True)
class DateT:
    """Calendar date. Never a datetime — the engine reads no wall clock."""


@dataclass(frozen=True, slots=True)
class EnumT:
    """Closed set of string members.

    Enum-domain facts are what make coverage layer 2 (cell exhaustiveness)
    possible at all, and what let the typechecker reject a comparison against a
    member that does not exist.
    """

    members: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class ListT:
    """Homogeneous list. Only ever the right operand of `in` / `not in`.

    There are no comprehensions, no indexing, and no iteration in the language,
    so a list has exactly one use: membership.
    """

    element: "FactType"


FactType: TypeAlias = DecimalT | StrT | BoolT | DateT | EnumT | ListT
"""Sealed union of DSL types. Exhaustively matched in `dsl/typecheck.py`."""


@dataclass(frozen=True, slots=True)
class FactSchema:
    """The complete, closed set of identifiers a policy may name.

    Keys are dotted paths as written in policy source: `proposed.tenor_days`,
    `post_trade.coverage_ratio`, `counterparty.status`. The schema is supplied
    by the instrument (`Instrument.fact_schema()`), so it is the instrument —
    not the policy author and certainly not the LLM — that decides what is
    nameable.

    Typechecking against this schema at bundle-compile time is what turns an LLM
    hallucinating `proposed.notional_eur` into a compile error at ratification
    rather than a silent `UNKNOWN` at 2am.
    """

    fields: Mapping[str, FactType]
    schema_version: int

    def type_of(self, path: str) -> FactType:
        """Return the declared type of `path`, or raise `KeyError`.

        Raises:
            KeyError: if `path` is not a declared fact. The caller
                (`typecheck.py`) converts this into a `PolicyCompileError`
                naming the unknown identifier and the nearest declared matches.
        """
        raise NotImplementedError

    def keys(self) -> frozenset[str]:
        """Every declared fact path."""
        raise NotImplementedError

    def merged_with(self, other: "FactSchema") -> "FactSchema":
        """Union two schemas; raise on any key declared with conflicting types.

        Used to combine the instrument-specific schema with the portfolio-level
        schema that portfolio rules (concentration, aggregate limits) read.
        """
        raise NotImplementedError


# --------------------------------------------------------------------------
# Fact: the read-recording frozen mapping
# --------------------------------------------------------------------------


def _forbid_bulk_read(method_name: str) -> Callable[..., NoReturn]:
    """Build a replacement for one `Mapping` mixin reader that always raises.

    The message names the mechanism rather than the symptom, because the caller
    is usually doing something reasonable-looking (serializing, logging,
    asserting) and needs to know *why* it is refused.
    """

    def _raise(self: "Fact", *_args: object, **_kwargs: object) -> NoReturn:
        raise TypeError(
            f"Fact.{method_name}() is not available: bulk access would record a "
            f"read of every fact and make coverage layer 3 pass vacuously. Read "
            f"one key at a time through fact[key]. To serialize or debug "
            f"without polluting the read log, iterate keys (iter(fact) does not "
            f"record) and pull values from the bundle, not from the Fact."
        )

    _raise.__name__ = method_name
    _raise.__qualname__ = f"Fact.{method_name}"
    return _raise


class Fact(Mapping[str, FactValue]):
    """Immutable fact mapping that records every key read.

    Bulk readers are forbidden, permanently
    ---------------------------------------
    `keys()`, `values()`, `items()`, `__eq__` and `__ne__` are overridden in
    this class body to raise `TypeError`. They are not missing features and
    must never be "restored" as a convenience. The `Mapping` mixin implements
    every one of them by iterating the keys and calling `self[key]` on each,
    and `__getitem__` **records a read**. So a single `dict(fact)`, ledger
    write, debug log, `repr`, or innocent-looking `assert facts == {...}` would
    mark every fact as read, and coverage layer 3 — the one default-deny
    guarantee that holds at runtime — would pass vacuously, forever, silently,
    with no failing test anywhere. The guard is therefore a *mechanism*, not a
    comment: bulk access raises.

    These overrides live in the class body on purpose. Installing them from
    another module (e.g. by augmenting `Fact` at import of
    `covenant.policy.facts`) would make the guarantee depend on import order —
    any module importing `covenant.types` directly would observe an unguarded
    class. Do not move them out.

    `dict(fact)` is covered transitively: CPython's dict construction calls
    `keys()` first, which raises before any value is touched. `__eq__`/`__ne__`
    are covered directly because `Mapping.__eq__` is `dict(self) == dict(other)`.
    `Mapping` already sets `__hash__ = None`, so overriding `__eq__` does not
    change hashability. `in` and `.get()` are deliberately left alone — the
    mixin implements both in terms of a single `self[key]`, which records
    exactly the one key touched, which is correct.

    Two behaviours are load-bearing and must not be "optimized":

    * **Missing → MISSING, never KeyError, never a default.** `__getitem__` of
      an undeclared or unproduced key returns `MISSING`, which the interpreter
      turns into `Kleene.UNKNOWN`. Raising would push null handling into the
      interpreter's exception path; defaulting would fabricate information.
    * **Every read is recorded**, including reads that returned `MISSING`.
      `read_keys()` is the sole input to coverage layer 3, the backstop that
      actually holds at runtime. A read log that is lossy — deduplicated
      wrongly, cleared between rules, or populated only on success — silently
      disables the strongest guarantee in the system.

    The read log is per-`Fact`-instance and per-evaluation. The gate obtains a
    fresh reading view per rule via `fork()` so that `RuleOutcome.bindings` can
    attribute reads to the rule that made them.

    Thread-safety: a `Fact` instance is not safe to share across threads while
    reads are being recorded. The gate evaluates a single decision on a single
    thread; if that ever changes, give each thread its own `fork()`.
    """

    __slots__ = ("_values", "_reads", "_bundle_hash")

    # Every `Mapping` mixin member that reaches more than one key. See the
    # class docstring for why these are refused rather than documented against.
    keys = _forbid_bulk_read("keys")
    values = _forbid_bulk_read("values")
    items = _forbid_bulk_read("items")
    __eq__ = _forbid_bulk_read("__eq__")
    __ne__ = _forbid_bulk_read("__ne__")

    def __init__(
        self,
        values: Mapping[str, FactValue],
        *,
        bundle_hash: str,
    ) -> None:
        """Wrap an already-built, already-hashed fact mapping.

        Args:
            values: the built facts. Copied defensively into an immutable form.
            bundle_hash: sha256 over the JCS canonicalization of `values`, as
                computed by the fact builder. Recorded on the `Decision` so a
                replay can prove it evaluated the same inputs.
        """
        raise NotImplementedError

    def __getitem__(self, key: str) -> FactValue:
        """Return the fact at `key`, recording the read. Absent → `MISSING`."""
        raise NotImplementedError

    def __iter__(self) -> Iterator[str]:
        """Iterate declared keys **without** recording reads.

        Iteration is for serialization and debugging only. If iteration
        recorded reads, coverage layer 3 would pass vacuously.
        """
        raise NotImplementedError

    def __len__(self) -> int:
        raise NotImplementedError

    def read_keys(self) -> frozenset[str]:
        """Every key `__getitem__` was called with, in any rule, so far.

        This is the input to coverage layer 3.
        """
        raise NotImplementedError

    def bindings(self) -> Mapping[str, FactValue]:
        """`{key: value}` for every key read — the audit trail of one rule.

        Placed on `RuleOutcome.bindings` so the ledger records not just which
        rule fired but the exact numbers it saw.
        """
        raise NotImplementedError

    def fork(self) -> "Fact":
        """A view over the same values with a fresh, empty read log.

        The gate forks per rule, then unions the per-rule read sets for the
        layer-3 check.
        """
        raise NotImplementedError

    @property
    def bundle_hash(self) -> str:
        """sha256 of the JCS canonicalization of the underlying values."""
        raise NotImplementedError


@dataclass(frozen=True, slots=True)
class FactBundle:
    """A `Fact` plus the provenance needed to reproduce it.

    `fact_builder_version` is not decorative. It is the mitigation for design-doc
    risk 1: the builder is the trust boundary, so every decision must name the
    exact builder that produced its inputs, and a builder change must be
    detectable in the ledger without diffing values.
    """

    facts: Fact
    fact_builder_version: str
    schema_version: int
    instrument_class_id: str
