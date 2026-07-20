"""Business-day calendars, spot value dates, and date rolling.

Domain spec §2.4 (value dates), §1.8 (bucketing rolls), §2.10 (errors #5 and
#10), §7 flagged uncertainties #1 and #2.

Signatures and declarations only — every function here raises
`NotImplementedError` until the M0 gate lifts. Date rolling is arithmetic on
market conventions and is explicitly inside the gate.

---

## Spot value date

Spot is **T+2 business days** for most pairs. It is **T+1** for USD/CAD *and
certain others*.

⚠️ **The full T+1 list is a flagged uncertainty (domain-spec §7.1) and is
deliberately NOT hardcoded from memory here.** `SpotRule` is a per-pair
configuration object that must be populated from a verified source. A function
that hands back T+2 for an unconfigured pair is guessing; the correct behaviour
is to raise so the caller learns the pair is unconfigured.

Both currencies' **principal financial centres must be open**. Convention has
generally also required USD to be a good business day for non-USD crosses —
this is real but pair- and bank-specific (§7.2), so holiday centres are per-pair
configuration rather than a global rule.

## Tenors run from the spot value date, not the trade date

1M traded 15 Jan (spot 17 Jan) settles **17 Feb**, not 15 Feb. Running a tenor
from the trade date is §2.10 error #5.

## Modified Following

Roll forward to the next business day; if that crosses into the next calendar
month, roll **backward** to the previous business day instead.

## The end-to-end rule

If the **spot** date is the last business day of its month, then *all* forward
dates are the last business day of theirs. Spot 28 Feb (last bd) → 1M is
**31 Mar**, not 28 Mar. The rule keys off the spot date's month-end status, not
the forward date's — this is the part usually implemented backwards. A missing
end-to-end rule is §2.10 error #10.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from enum import Enum
from typing import Mapping

from covenant.market.conventions import Currency, CurrencyPair, Tenor

__all__ = [
    "BusinessDayConvention",
    "HolidayCalendar",
    "SpotRule",
    "CalendarSet",
    "is_business_day",
    "roll",
    "add_business_days",
    "spot_value_date",
    "forward_value_date",
    "is_last_business_day_of_month",
    "applies_end_to_end",
]


class BusinessDayConvention(Enum):
    """How a non-business date is adjusted onto a business date."""

    FOLLOWING = "FOLLOWING"
    PRECEDING = "PRECEDING"
    MODIFIED_FOLLOWING = "MODIFIED_FOLLOWING"
    """The FX default. Roll forward; if that crosses month-end, roll backward."""

    NONE = "NONE"
    """No adjustment. Only legitimate for already-adjusted dates."""


@dataclass(frozen=True)
class HolidayCalendar:
    """Non-business days for one financial centre.

    Attributes:
        centre: Financial-centre code (e.g. ``"USNY"``, ``"GBLO"``, ``"JPTO"``,
            ``"EUTA"`` for TARGET).
        holidays: Explicit closure dates. Not generated from rules — holiday
            rule engines drift and a replayed decision must see the same
            calendar it was made against.
        weekend_days: ISO weekday numbers (Mon=1 … Sun=7) that are non-business.
            Defaults to Sat/Sun; Middle-East centres differ (Fri/Sat), which is
            precisely why this is per-calendar and not global.
        source: Provenance of the holiday list, recorded so a replay can prove
            which calendar was in force.
    """

    centre: str
    holidays: frozenset[date]
    weekend_days: frozenset[int] = frozenset({6, 7})
    source: str = ""


@dataclass(frozen=True)
class SpotRule:
    """Per-pair spot convention.

    ⚠️ **Populate from a verified source, never from memory.** The full T+1 list
    beyond USD/CAD is domain-spec §7 flagged uncertainty #1.

    Attributes:
        pair: The canonical pair this rule governs.
        settlement_lag_days: Business days from trade date to spot. 2 for most
            pairs, 1 for USDCAD and certain others.
        centres: Financial centres that must all be open for a candidate spot
            date to be good.
        requires_usd_good_business_day: Whether USD must additionally be a good
            business day for this non-USD cross. Real but pair- and
            bank-specific (§7.2) — hence a per-pair flag, never a global rule.
        verified_against: Free-text provenance for the above. Empty means
            unverified; pricing should refuse an unverified rule.
    """

    pair: CurrencyPair
    settlement_lag_days: int
    centres: tuple[str, ...]
    requires_usd_good_business_day: bool = False
    verified_against: str = ""


@dataclass(frozen=True)
class CalendarSet:
    """The full calendar configuration a pricing run evaluates against.

    Immutable and hashable so it can be content-addressed into provenance
    alongside the `MarketSnapshot`. A decision replayed a year later must roll
    dates against the calendars that were in force when it was made, not the
    ones in force at replay time.
    """

    calendars: Mapping[str, HolidayCalendar] = field(default_factory=dict)
    spot_rules: Mapping[CurrencyPair, SpotRule] = field(default_factory=dict)
    source: str = ""


# ---------------------------------------------------------------------------
# Predicates
# ---------------------------------------------------------------------------


def is_business_day(d: date, centres: tuple[str, ...], calendars: CalendarSet) -> bool:
    """True when `d` is a good business day in **every** listed centre.

    Raises:
        KeyError: if a centre has no configured calendar. Missing calendar data
            must fail loudly, never default to "open".
        NotImplementedError: gated behind M0.
    """
    raise NotImplementedError("M0 gate: calendar logic not yet implemented")


def is_last_business_day_of_month(
    d: date, centres: tuple[str, ...], calendars: CalendarSet
) -> bool:
    """True when `d` is the final business day of its calendar month.

    The trigger for the end-to-end rule — see :func:`applies_end_to_end`.

    Raises:
        NotImplementedError: gated behind M0.
    """
    raise NotImplementedError("M0 gate: calendar logic not yet implemented")


def applies_end_to_end(spot: date, centres: tuple[str, ...], calendars: CalendarSet) -> bool:
    """Whether the **end-to-end rule** governs forwards off this spot date.

    The rule keys off the *spot* date: if spot is the last business day of its
    month, every forward value date snaps to the last business day of its own
    month. Spot 28 Feb (last bd) → 1M = **31 Mar**.

    Evaluating month-end status on the forward date rather than the spot date is
    the usual way this is implemented backwards.

    Raises:
        NotImplementedError: gated behind M0.
    """
    raise NotImplementedError("M0 gate: calendar logic not yet implemented")


# ---------------------------------------------------------------------------
# Rolling
# ---------------------------------------------------------------------------


def roll(
    d: date,
    convention: BusinessDayConvention,
    centres: tuple[str, ...],
    calendars: CalendarSet,
) -> date:
    """Adjust `d` onto a good business day under `convention`.

    Under `MODIFIED_FOLLOWING`: roll forward to the next good business day; if
    that lands in a different calendar month, roll backward from the original
    date instead.

    Raises:
        NotImplementedError: gated behind M0.
    """
    raise NotImplementedError("M0 gate: date rolling not yet implemented")


def add_business_days(
    d: date, n: int, centres: tuple[str, ...], calendars: CalendarSet
) -> date:
    """Advance `d` by `n` good business days across all `centres`.

    Raises:
        NotImplementedError: gated behind M0.
    """
    raise NotImplementedError("M0 gate: date rolling not yet implemented")


# ---------------------------------------------------------------------------
# Value dates
# ---------------------------------------------------------------------------


def spot_value_date(trade_date: date, pair: CurrencyPair, calendars: CalendarSet) -> date:
    """Spot value date for `pair` traded on `trade_date`.

    T+2 business days for most pairs, **T+1 for USDCAD and certain others** —
    read from the pair's :class:`SpotRule`, never assumed.

    Both currencies' principal centres must be open, plus USD if the pair's rule
    sets `requires_usd_good_business_day`.

    Raises:
        KeyError: if `pair` has no configured `SpotRule`. **Do not default to
            T+2.** An unconfigured pair is unverified data (§7.1) and must
            surface as an error rather than a plausible-looking date.
        NotImplementedError: gated behind M0.
    """
    raise NotImplementedError("M0 gate: value-date logic not yet implemented")


def forward_value_date(
    trade_date: date,
    pair: CurrencyPair,
    tenor: Tenor,
    calendars: CalendarSet,
) -> date:
    """Value date for a `tenor` forward on `pair` traded on `trade_date`.

    Algorithm (§2.4), in this order:

    1. Compute the spot value date via :func:`spot_value_date`.
    2. **Add the tenor to the spot date, not the trade date.** 1M traded 15 Jan
       (spot 17 Jan) settles 17 Feb.
    3. If :func:`applies_end_to_end` holds for the spot date, snap the result to
       the last business day of its month and return.
    4. Otherwise adjust under **Modified Following**.

    Broken (non-standard) tenors and pre-spot tenors (``O/N``, ``T/N``, ``S/N``)
    need separate handling — pre-spot dates require reverse sign logic and, if
    v1 does not support them, the correct behaviour is to raise rather than
    return a number (§2.8).

    Raises:
        NotImplementedError: gated behind M0.
    """
    raise NotImplementedError("M0 gate: value-date logic not yet implemented")


def principal_centres(currency: Currency) -> tuple[str, ...]:
    """Principal financial centre(s) whose calendar governs `currency`.

    Configuration-driven, not hardcoded — EUR settles against TARGET rather than
    any single national centre, and multi-centre currencies exist.

    Raises:
        NotImplementedError: gated behind M0.
    """
    raise NotImplementedError("M0 gate: calendar configuration not yet implemented")
