"""Multilateral netting, netting efficiency, and residual cross-exposures.

Domain spec §1.4 (what nets), §1.5 (what does NOT net), §1.6 (output contract).

===========================================================================
WHAT NETS (§1.4)
===========================================================================

Positions net only when **all four** of these match:

1. same **transaction currency**, and
2. same **functional currency** (i.e. the holding entities agree), and
3. same **exposure class**, and
4. same **tenor bucket**.

Examples that do net: FC cash against an FC payable inside one entity;
intercompany trade balances between two entities that share a functional
currency.

===========================================================================
WHAT DOES **NOT** NET — THE EIGHT (§1.5). EACH IS A DEMO-KILLER.
===========================================================================

**(1) Same currency, different functional currencies.**
    An EUR-functional entity long USD 10m plus a GBP-functional entity short
    USD 10m nets to **zero USD notional** while leaving a live **EUR/GBP cross
    exposure**. Engines that aggregate by transaction currency alone produce
    this bug silently and report a flat book. This is the reason
    :class:`NettingResult` carries `residual_cross_exposures` at all — the
    residual is not a footnote, it is the answer.

**(2) Transaction vs. forecast.**
    Different certainty, different accounting path, different timing — and you
    cannot designate the netted amount. Balance-sheet exposures are typically
    undesignated (ASC 830 gives a natural offset); forecast exposures are
    designated cash flow hedges. Netting them merges two programs that have
    different coverage bands and different hedge accounting.

**(3) Transaction vs. net investment.**
    Puts the hedge result in the **wrong financial statement** — CTA/OCI versus
    earnings.

**(4) Intercompany loans do not self-eliminate for FX.**
    An EUR-functional parent lends USD 50m to a USD-functional subsidiary. The
    sub has **zero** exposure (USD is its functional currency). The parent has
    the **full USD 50m**. The balance eliminates in consolidation; it does
    **not** eliminate for FX. Rule: an intercompany position nets only when both
    entities share a functional currency. An engine that cancels the two legs
    because they are the same intercompany balance reports zero exposure where
    USD 50m exists.

**(5) Intercompany loans of long-term-investment nature.**
    ASC 830-20-35-3 / IAS 21.15: where settlement is neither planned nor likely
    in the foreseeable future, FX movement goes to **CTA, not P&L**. Same
    notional, different classification — so it cannot be pooled with ordinary
    intercompany balances. The flag is a **judgment** and requires an explicit
    documented rationale assertion.

**(6) Across tenor buckets without residual disclosure.**
    A 1M receivable against a 12M payable is a **funding and roll exposure**,
    not a flat position. If cross-bucket offset is applied as policy, the roll
    residual must be disclosed (see `buckets.roll_risk`).

**(7) Pegged proxies.**
    HKD/USD (7.75–7.85 band), DKK/EUR (ERM II). Treating a peg as equivalence is
    a defensible **policy**, but only as a flagged parameter with a peg-break
    scenario attached. **Never silent equivalence.**

**(8) Deliverable vs. non-deliverable.**
    NDF-only currencies cannot offset deliverable exposure for cash-management
    purposes even when the FX risk offsets economically. Per-currency
    deliverability changes over time and must be verified, not recited.

===========================================================================
OUTPUT CONTRACT (§1.6)
===========================================================================

Per ``(entity-group, currency, bucket, class)``::

    gross_long, gross_short, net
    netting_efficiency = 1 - |net| / (gross_long + gross_short)
    residual_cross_exposures[]     # the EUR/GBP-type leftovers from (1)
    excluded_from_netting[]        # each with a reason code

Emitting `netting_efficiency` and `residual_cross_exposures` **unprompted**
is the signal that the engine knows netting is lossy.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from enum import Enum
from typing import Sequence

from covenant.exposure.entities import EntityRegistry
from covenant.exposure.model import Exposure, ExposureClass
from covenant.market.conventions import Currency, CurrencyPair

__all__ = [
    "NoNetReason",
    "NettingKey",
    "ExcludedFromNetting",
    "ResidualCrossExposure",
    "NettingResult",
    "PegPolicy",
    "netting_key",
    "may_net",
    "net_exposures",
    "residual_cross_exposures",
    "netting_efficiency",
]


class NoNetReason(Enum):
    """Reason codes for :class:`ExcludedFromNetting`.

    One member per rule in §1.5, so an exclusion is always attributable to a
    named rule in the spec rather than to unexplained engine behaviour.
    """

    DIFFERENT_FUNCTIONAL_CURRENCY = "DIFFERENT_FUNCTIONAL_CURRENCY"
    """§1.5(1). Same transaction currency, different functional currencies.
    Produces a residual cross exposure — see
    :class:`ResidualCrossExposure`."""

    DIFFERENT_EXPOSURE_CLASS = "DIFFERENT_EXPOSURE_CLASS"
    """§1.5(2) and §1.5(3). Transaction vs. forecast, or transaction vs. net
    investment. Different certainty, accounting path and statement."""

    INTERCOMPANY_NOT_SELF_ELIMINATING = "INTERCOMPANY_NOT_SELF_ELIMINATING"
    """§1.5(4). The two legs of an intercompany balance do not cancel for FX
    unless both entities share a functional currency."""

    IC_LONG_TERM_INVESTMENT_NATURE = "IC_LONG_TERM_INVESTMENT_NATURE"
    """§1.5(5). FX goes to CTA rather than P&L, so the position cannot be pooled
    with ordinary intercompany balances."""

    DIFFERENT_TENOR_BUCKET = "DIFFERENT_TENOR_BUCKET"
    """§1.5(6). Cross-bucket offset is a funding/roll exposure and requires
    residual disclosure."""

    PEGGED_PROXY_NOT_APPLIED = "PEGGED_PROXY_NOT_APPLIED"
    """§1.5(7). Peg equivalence is policy, off by default, and never silent."""

    NON_DELIVERABLE_MISMATCH = "NON_DELIVERABLE_MISMATCH"
    """§1.5(8). NDF-only currency cannot offset deliverable exposure for cash
    management."""

    NON_MONETARY = "NON_MONETARY"
    """The item is not remeasured and is not exposure at all (§1.7)."""

    UNRESOLVED_JUDGMENT = "UNRESOLVED_JUDGMENT"
    """A judgment field on the row has no human assertion backing it yet.
    Default-deny: an unresolved judgment excludes the row rather than
    guessing."""


@dataclass(frozen=True)
class NettingKey:
    """The identity a set of exposures must share to be netted.

    **All five fields, including `functional_currency`.** Dropping
    `functional_currency` from the key is precisely the §1.5(1) bug: it produces
    a flat-looking book with a live cross exposure hidden inside it.

    Attributes:
        group_id: The entity-group the aggregation is reported at.
        functional_currency: The functional currency of the holding entities, as
            of the valuation date. Temporal — resolved through
            :func:`covenant.exposure.entities.functional_ccy`.
        currency: The transaction currency.
        exposure_class: Never blended across classes.
        bucket_label: Tenor bucket label.
    """

    group_id: str
    functional_currency: Currency
    currency: Currency
    exposure_class: ExposureClass
    bucket_label: str


@dataclass(frozen=True)
class ExcludedFromNetting:
    """One exposure held out of a netting set, with its reason.

    Attributes:
        exposure_id: The excluded row.
        reason: A :class:`NoNetReason` member — always a named §1.5 rule.
        detail: Human-readable specifics (which counterparty entity, which
            functional currencies, which buckets).
        attempted_key: The netting key the row would have joined had it been
            eligible, for traceability.
    """

    exposure_id: str
    reason: NoNetReason
    detail: str = ""
    attempted_key: NettingKey | None = None


@dataclass(frozen=True)
class ResidualCrossExposure:
    """A live cross-currency exposure left behind by netting (§1.5(1)).

    The EUR/GBP-type leftover. An EUR-functional entity long USD 10m and a
    GBP-functional entity short USD 10m net to zero USD notional; what remains
    is EUR/GBP risk of that size. Reporting the zero and not the residual is the
    silent-bug case this class exists to make impossible.

    Attributes:
        pair: The canonical residual pair (e.g. ``EURGBP``).
        amount: Residual magnitude in the pair's base currency, as `Decimal`.
        via_currency: The transaction currency whose offset produced the
            residual (``USD`` in the example).
        long_leg_entity_id: Entity holding the long leg.
        short_leg_entity_id: Entity holding the short leg.
        bucket_label: Tenor bucket the residual sits in.
        exposure_class: The class it arose in.
        contributing_exposure_ids: The rows that produced it.
    """

    pair: CurrencyPair
    amount: Decimal
    via_currency: Currency
    long_leg_entity_id: str
    short_leg_entity_id: str
    bucket_label: str
    exposure_class: ExposureClass
    contributing_exposure_ids: tuple[str, ...] = ()


@dataclass(frozen=True)
class PegPolicy:
    """Explicit, flagged policy for treating a pegged pair as equivalent (§1.5(7)).

    Off unless configured. Silent peg equivalence is the failure mode; an
    explicit policy with a stated band and a peg-break scenario is defensible.

    Attributes:
        pair: The pegged pair (``USDHKD``, ``EURDKK``).
        band_low: Lower edge of the band, `Decimal`.
        band_high: Upper edge of the band, `Decimal`.
        treat_as_equivalent: Whether netting may treat the two currencies as one.
            Defaults to `False`.
        peg_break_scenario_ref: Pointer to the required peg-break scenario. A
            policy with `treat_as_equivalent=True` and no scenario reference is
            invalid.
    """

    pair: CurrencyPair
    band_low: Decimal
    band_high: Decimal
    treat_as_equivalent: bool = False
    peg_break_scenario_ref: str | None = None


@dataclass(frozen=True)
class NettingResult:
    """The §1.6 netting output contract for one netting set.

    Attributes:
        key: The :class:`NettingKey` this result covers.
        gross_long: Sum of LONG magnitudes, `Decimal`.
        gross_short: Sum of SHORT magnitudes, `Decimal`, reported as a positive
            magnitude.
        net: ``gross_long - gross_short``. Signed.
        netting_efficiency: ``1 - |net| / (gross_long + gross_short)``, as
            `Decimal`. Ranges 0 (no offset) to 1 (perfect offset). Defined as
            `None` when the denominator is zero rather than defaulting to a
            number.
        residual_cross_exposures: The §1.5(1) leftovers. **Emitted unprompted.**
            A non-empty list alongside a `net` of zero is the honest answer, not
            a contradiction.
        excluded_from_netting: Every row held out, each with a reason code.
        contributing_exposure_ids: Rows that did net into this result.
        as_of: Valuation date the functional currencies were resolved at.
    """

    key: NettingKey
    gross_long: Decimal
    gross_short: Decimal
    net: Decimal
    netting_efficiency: Decimal | None
    residual_cross_exposures: tuple[ResidualCrossExposure, ...] = ()
    excluded_from_netting: tuple[ExcludedFromNetting, ...] = ()
    contributing_exposure_ids: tuple[str, ...] = ()
    as_of: date | None = None


def netting_key(
    exposure: Exposure,
    registry: EntityRegistry,
    bucket_label: str,
    as_of: date,
) -> NettingKey:
    """Build the five-part netting key for an exposure.

    Resolves the holding entity's functional currency **as of `as_of`** —
    functional currency is temporal.

    Raises:
        NotImplementedError: not yet implemented.
    """
    raise NotImplementedError


def may_net(
    a: Exposure,
    b: Exposure,
    registry: EntityRegistry,
    as_of: date,
    peg_policies: Sequence[PegPolicy] = (),
) -> NoNetReason | None:
    """Whether two exposures may be netted; `None` means they may.

    Returns the **first** applicable :class:`NoNetReason` otherwise. Written as
    a default-deny check: it enumerates the §1.5 prohibitions and only returns
    `None` when every one of them has been positively cleared, never as a
    fall-through.

    Raises:
        NotImplementedError: not yet implemented.
    """
    raise NotImplementedError


def net_exposures(
    exposures: Sequence[Exposure],
    registry: EntityRegistry,
    as_of: date,
    *,
    peg_policies: Sequence[PegPolicy] = (),
) -> tuple[NettingResult, ...]:
    """Multilateral netting over a set of exposures.

    Groups by :func:`netting_key`, computes the §1.6 contract per set, and
    attaches residual cross-exposures and exclusion records.

    **Never nets by transaction currency alone.** The functional currency is
    part of the grouping key; where the same transaction currency offsets across
    different functional currencies the offset is recorded as a
    :class:`ResidualCrossExposure`, not as a reduction in exposure.

    Raises:
        NotImplementedError: not yet implemented.
    """
    raise NotImplementedError


def residual_cross_exposures(
    exposures: Sequence[Exposure],
    registry: EntityRegistry,
    as_of: date,
) -> tuple[ResidualCrossExposure, ...]:
    """Compute the §1.5(1) residuals across differing functional currencies.

    For each transaction currency where a long position in one functional
    currency offsets a short position in another, emit the cross-pair residual.

    Raises:
        NotImplementedError: not yet implemented.
    """
    raise NotImplementedError


def netting_efficiency(gross_long: Decimal, gross_short: Decimal, net: Decimal) -> Decimal | None:
    """``1 - |net| / (gross_long + gross_short)``.

    Returns `None` when ``gross_long + gross_short == 0`` — an undefined ratio
    is reported as undefined, not as `1`, `0`, or `NaN`.

    Raises:
        NotImplementedError: not yet implemented.
    """
    raise NotImplementedError
