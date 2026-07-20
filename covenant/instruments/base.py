"""The instrument seam: `Instrument` protocol, `RiskVector`, and the registry.

Policy-engine design §7.

**The engine must not know FX forwards exist.** It knows facts, dimensions, and
normalized risk. Every instrument-specific computation — coverage ratio,
delta, settlement risk — happens inside the instrument and arrives at the policy
layer as a `Fact` or a `RiskVector` field.

---

## The safety property that makes the seam trustworthy

A newly registered instrument has **no permits claiming its dimensions**, so
every proposal against it fails the coverage proof and hits
``NO_PERMIT -> BLOCK``.

    **New instruments are off by default.** They must be explicitly enabled by
    a ratified policy change that adds permits covering their dimensions.

Registration cannot accidentally open a hole. This is the whole reason the
default-deny gate can be safe about extension: adding a module is not adding a
capability. It is tested with a `NullInstrument` fixture — register it, propose
against it, assert `BLOCK / NO_PERMIT`.

## What the seam buys

Portfolio rules (concentration, aggregate limits) are written **once** against
`RiskVector`. Forwards populate `delta_equivalent_usd`; IR swaps populate
`dv01_usd`; options populate `vega_usd` and a delta that is **not** notional.

Note the consequence: an option's `notional_usd` and `delta_equivalent_usd`
diverge, so a coverage rule written against notional would be wrong for options.
That is exactly why the coverage rule reads `post_trade.coverage_ratio` — a fact
the **instrument** computes — rather than doing arithmetic on notional in the
DSL.

Adding FX swaps costs a new module, an entry-point line, and new permit rules.
**Zero changes** to `gate.py`, `dsl/*`, `coverage.py`, or `ledger/*`; an
architecture test enforces that.

## Registry discipline

Registration is via entry points. The registry **freezes at startup** and
records ``{class_id: (module, version, code_hash)}`` into every
`Decision.code_provenance`, so a replay can prove which instrument code produced
the facts.

## Import discipline

This module is in `instruments.*`, which the CI import-linter contract forbids
from reaching `anthropic`, `openai`, or `compiler.*`. It also sits BELOW
`covenant.policy` in the layers contract, so it may not import `policy` at all —
not even under `TYPE_CHECKING`, which import-linter still sees.

The types this seam genuinely shares with the engine (`FactSchema`,
`FactBundle`) therefore live in `covenant.types`, the foundation layer that
depends on nothing else in `covenant`. `covenant.policy.facts` re-exports them
unchanged and remains their documented home for policy-side readers. They are
still imported under `TYPE_CHECKING` only, to keep the runtime dependency
direction clean and because `covenant.policy` is authored independently.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from typing import TYPE_CHECKING, Any, ClassVar, Mapping, Protocol, runtime_checkable

from covenant.market.conventions import Currency

if TYPE_CHECKING:  # pragma: no cover - typing only, keeps the runtime edge clean
    from covenant.types import FactBundle, FactSchema

    JsonValue = Any
    Dimension = Any
else:  # runtime aliases so annotations remain resolvable without policy present
    JsonValue = Any
    Dimension = Any

__all__ = [
    "RiskVector",
    "Instrument",
    "InstrumentRegistration",
    "InstrumentRegistry",
    "UnknownInstrument",
]


@dataclass(frozen=True)
class RiskVector:
    """Instrument-agnostic normalized risk, exactly per policy-engine-design §7.

    The single representation portfolio-level policy rules are written against.
    All money quantities are `Decimal`; never `float`.

    Attributes:
        notional_usd: Trade notional in USD. **For an option this diverges from
            `delta_equivalent_usd`** — which is why coverage rules must not do
            arithmetic on notional.
        delta_equivalent_usd: Per-currency USD-equivalent delta. **Forwards
            populate this.**
        tenor_days: Days to maturity. Integer, not `Decimal` — it is a count.
        dv01_usd: Per-currency USD value of one basis point. **IR swaps populate
            this**; forwards leave it empty.
        vega_usd: USD vega. **Options populate this**; it is zero for linear
            instruments, and v1 has no options (restricted-instrument list,
            §3.3).
        counterparty_id: The counterparty. Credit exposure is measured **net per
            ISDA netting set** (close-out netting), so this is the join key to
            the netting set, not a display field.
        settlement_risk_usd: Herstatt/settlement risk on the value date —
            distinct from mark-to-market credit exposure, and separately
            limited.
    """

    notional_usd: Decimal
    delta_equivalent_usd: Mapping[Currency, Decimal]
    tenor_days: int
    counterparty_id: str
    settlement_risk_usd: Decimal
    dv01_usd: Mapping[Currency, Decimal] = field(default_factory=dict)
    vega_usd: Decimal = Decimal(0)


@runtime_checkable
class Instrument(Protocol):
    """The seam every tradable instrument implements.

    Five methods. The engine calls only these; it never branches on
    `class_id`.
    """

    class_id: ClassVar[str]
    """Stable identifier, e.g. ``"fx_forward"``. Recorded in provenance."""

    schema_version: ClassVar[int]
    """Version of this instrument's `fact_schema`. A schema change is a version
    bump, because a replayed decision must be reconstructed against the schema
    that produced its facts."""

    def fact_schema(self) -> "FactSchema":
        """The typed schema of facts this instrument produces.

        The policy DSL type-checks rules against this at compile time, so a
        rule that reads a field this instrument does not produce is rejected
        before it can ever evaluate.
        """
        ...

    def policy_dimensions(self) -> tuple["Dimension", ...]:
        """The dimensions policy must cover for this instrument.

        **This is the input to the coverage proof, and coverage is proven, never
        hand-enumerated.** The obligation set is generated from this tuple at
        compile time and backstopped at runtime by read-tracking on `Fact`: a
        permit that fires without inspecting a required dimension downgrades to
        ``BLOCK / PERMIT_DID_NOT_INSPECT``.

        A newly registered instrument declares dimensions no existing permit
        claims, so the coverage proof fails and every proposal blocks. That is
        the intended behaviour, not a bug to work around.
        """
        ...

    def build_facts(
        self,
        proposal: "JsonValue",
        portfolio: "JsonValue",
        exposures: "JsonValue",
        snapshot: "JsonValue",
    ) -> "FactBundle":
        """Compute the facts a policy evaluates against.

        Everything instrument-specific — coverage ratio, tenor, post-trade
        concentration — is computed **here**, not in the DSL. The DSL compares
        facts; it does not do domain arithmetic.

        `snapshot` is an immutable content-addressed
        :class:`covenant.market.snapshot.MarketSnapshot`. The instrument never
        reads live market data or the wall clock.
        """
        ...

    def normalize(self, proposal: "JsonValue", snapshot: "JsonValue") -> RiskVector:
        """Project the proposal onto the instrument-agnostic :class:`RiskVector`."""
        ...

    def canonical_form(self, proposal: "JsonValue") -> "JsonValue":
        """Deterministic canonical serialization of the proposal.

        Feeds the content address that lands in the ledger. Must be stable
        across processes and versions: sorted keys, `Decimal` rendered as its
        exact string form, no `float` anywhere, no set iteration.
        """
        ...


@dataclass(frozen=True)
class InstrumentRegistration:
    """One frozen registry entry.

    Attributes:
        class_id: The instrument's identifier.
        module: Importable module path it was loaded from.
        version: `schema_version` at registration time.
        code_hash: Hash of the instrument module's source, so a replay can prove
            the same code produced the facts.
        instrument: The instance itself.
    """

    class_id: str
    module: str
    version: int
    code_hash: str
    instrument: Instrument


class UnknownInstrument(LookupError):
    """Raised when a proposal names a `class_id` the frozen registry has no entry
    for.

    Fails closed. There is no fallback instrument, and an unknown `class_id`
    never degrades into a permissive default — under invariant 1 nothing may be
    concluded from the absence of information.
    """


@dataclass
class InstrumentRegistry:
    """Instrument registry. Populated at startup from entry points, then frozen.

    Attributes:
        registrations: `class_id` → :class:`InstrumentRegistration`.
        frozen: Once `True`, :meth:`register` refuses. Freezing before the first
            decision is what makes `code_provenance` meaningful: the set of
            instruments cannot change under a running engine.
    """

    registrations: dict[str, InstrumentRegistration] = field(default_factory=dict)
    frozen: bool = False

    def register(self, instrument: Instrument) -> None:
        """Add an instrument before freeze.

        **Registration grants nothing.** The new instrument's
        `policy_dimensions()` are unclaimed by any permit, so every proposal
        against it fails the coverage proof and returns ``BLOCK / NO_PERMIT``
        until a ratified policy change adds covering permits.

        Raises:
            RuntimeError: if the registry is already frozen.
            NotImplementedError: not yet implemented.
        """
        raise NotImplementedError

    def freeze(self) -> None:
        """Freeze the registry and snapshot `{class_id: (module, version,
        code_hash)}` for `Decision.code_provenance`.

        Raises:
            NotImplementedError: not yet implemented.
        """
        raise NotImplementedError

    def get(self, class_id: str) -> Instrument:
        """Look up a registered instrument.

        Raises:
            UnknownInstrument: on an unknown `class_id`. Never returns a
                default.
            NotImplementedError: not yet implemented.
        """
        raise NotImplementedError

    def provenance(self) -> Mapping[str, tuple[str, int, str]]:
        """`{class_id: (module, version, code_hash)}` for the frozen registry.

        Raises:
            NotImplementedError: not yet implemented.
        """
        raise NotImplementedError
