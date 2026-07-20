"""Market conventions: currencies, pairs, tenors, day-count bases.

This module is the single home for the FX scalar vocabulary used across
`covenant.exposure`, `covenant.market` and `covenant.instruments`. It holds
*declarations and lookup signatures only* — no accrual arithmetic. Computing a
year fraction is FX math and is gated behind M0 (see `CLAUDE.md`).

Domain spec references: §2.1 (quote conventions), §2.3 (day count), §7.3
(flagged uncertainty).

---

## The day-count table is keyed on `(currency, curve_type)` — NOT currency alone

This is the single most important structural point in this module. The legacy
deposit convention for a currency and its risk-free-rate (RFR) convention are
**not the same**:

    TONA  (JPY RFR)   ACT/365F        vs. JPY legacy deposits  ACT/360
    CORRA (CAD RFR)   ACT/365F
    AONIA (AUD RFR)   ACT/365F
    SOFR  (USD RFR)   ACT/360
    €STR  (EUR RFR)   ACT/360
    SONIA (GBP RFR)   ACT/365F

A table keyed on currency alone silently produces the wrong basis the moment a
forward is priced off an RFR curve rather than a deposit curve. Domain spec
§2.7 shows the magnitude: on a 1Y USDJPY, ACT/365 vs. ACT/360 on the JPY leg is
a 5-point difference at 0.25% rates and ~35 points at 5%.

Also note **a forward has two accrual legs with two bases** (§2.3). `EURGBP` is
ACT/360 on the EUR leg and ACT/365F on the GBP leg. A single `d / 360` anywhere
in this codebase is a bug.

---

## ⚠️ UNVERIFIED — must be checked against a current conventions source

`DEFAULT_DAY_COUNT_TABLE` below is populated from domain-spec §2.3, which the
spec itself marks as *directionally right, verify every entry* (§7.3, flagged
uncertainty #3). It is deliberately declared as data with an
`UNVERIFIED` marker rather than trusted. **Do not price against this table
until it has been reconciled against a current conventions source during
M0/M3.** The table object carries the marker at runtime so a caller can refuse
to use it.
"""

from __future__ import annotations

from enum import Enum
from typing import Final, Mapping, NewType

__all__ = [
    "Currency",
    "CurrencyPair",
    "Tenor",
    "DayCountBasis",
    "CurveType",
    "DayCountKey",
    "DEFAULT_DAY_COUNT_TABLE",
    "DAY_COUNT_TABLE_VERIFIED",
    "BASE_CURRENCY_PRECEDENCE",
    "day_count_for",
    "year_fraction",
    "canonical_pair",
    "pip_size",
    "price_precision",
]


# ---------------------------------------------------------------------------
# Scalar vocabulary
# ---------------------------------------------------------------------------

Currency = NewType("Currency", str)
"""ISO 4217 alpha-3 code, upper case. e.g. ``Currency("EUR")``."""

CurrencyPair = NewType("CurrencyPair", str)
"""Canonical ``BASE/QUOTE`` pair, stored as the 6-character concatenation.

The rate is **units of QUOTE per one unit of BASE** — ``EURUSD = 1.0850`` means
1 EUR = 1.0850 USD. Which currency is base is *not* free choice: it follows the
market precedence order in :data:`BASE_CURRENCY_PRECEDENCE`. So ``EURGBP``
never ``GBPEUR``; ``AUDUSD`` never ``USDAUD``; ``USDCHF`` never ``CHFUSD``;
``USDJPY`` never ``JPYUSD``. An inverted pair is domain-spec §2.10 error #3 and
is caught in the first ninety seconds of a demo.
"""

Tenor = NewType("Tenor", str)
"""A market quoting tenor label.

Standard set (§1.8): ``O/N T/N S/N 1W 2W 3W 1M 2M 3M 6M 9M 12M 18M 2Y 3Y 5Y``.
Pre-spot tenors (``O/N``, ``T/N``, ``S/N``) need reverse sign logic; if v1 does
not support them the correct behaviour is to *say so*, not to return a number
(§2.8).
"""


class DayCountBasis(Enum):
    """Accrual basis for one leg of one curve."""

    ACT_360 = "ACT/360"
    ACT_365F = "ACT/365F"


class CurveType(Enum):
    """Which curve family a rate was observed on.

    Half of the day-count key. The RFR/legacy split is the reason the key is a
    pair — see the module docstring.
    """

    RFR_OIS = "RFR_OIS"
    """Overnight risk-free rate compounding curve (SOFR, €STR, SONIA, TONA,
    CORRA, AONIA). The post-2010 standard discounting curve for collateralized
    trades (§2.9)."""

    LEGACY_DEPOSIT = "LEGACY_DEPOSIT"
    """Pre-RFR interbank deposit / IBOR-style curve. Retained because forward
    points on some pairs are still quoted and validated against it."""


DayCountKey = tuple[Currency, CurveType]
"""The day-count table key. **Never key on `Currency` alone.**"""


# ---------------------------------------------------------------------------
# Quote conventions
# ---------------------------------------------------------------------------

BASE_CURRENCY_PRECEDENCE: Final[tuple[str, ...]] = (
    "EUR",
    "GBP",
    "AUD",
    "NZD",
    "USD",
    "CAD",
    "CHF",
    "JPY",
)
"""Base-currency precedence (§2.1). Earlier wins the base slot.

Currencies not listed here conventionally quote against USD as the base
(``USDMXN``, ``USDZAR``, ...). That fallback is itself a convention to verify
per pair before asserting it in a demo.
"""


def canonical_pair(a: Currency, b: Currency) -> CurrencyPair:
    """Order two currencies into the market-canonical ``BASE/QUOTE`` pair.

    Applies :data:`BASE_CURRENCY_PRECEDENCE`, falling back to USD-as-base for
    currencies outside the precedence list.

    Returning a non-canonical pair is domain-spec §2.10 error #3.

    Raises:
        NotImplementedError: gated behind M0.
    """
    raise NotImplementedError("M0 gate: FX conventions not yet implemented")


def pip_size(pair: CurrencyPair) -> "object":
    """Pip size for a pair, as a :class:`decimal.Decimal`.

    ``0.0001`` for most pairs; **``0.01`` for JPY-quoted pairs** (§2.1). A 1Y
    USDJPY move of ``-6.875`` big figures is ``-687.5`` points, not ``-6.88``
    and not ``-68,754`` (§2.7 check #2).

    The return annotation is deliberately widened rather than `float` — the
    concrete type is `Decimal` and this codebase never uses `float` for a rate.

    Raises:
        NotImplementedError: gated behind M0.
    """
    raise NotImplementedError("M0 gate: FX conventions not yet implemented")


def price_precision(pair: CurrencyPair) -> int:
    """Number of decimal places a pair conventionally prints at.

    USDJPY prints 2dp (3 with a fractional pip); most majors print 4dp (5 with a
    fractional pip). Printing ``143.12460`` for a USDJPY forward reveals the
    absence of a per-pair precision model (§2.7 check #3).

    Raises:
        NotImplementedError: gated behind M0.
    """
    raise NotImplementedError("M0 gate: FX conventions not yet implemented")


# ---------------------------------------------------------------------------
# Day count
# ---------------------------------------------------------------------------

DAY_COUNT_TABLE_VERIFIED: Final[bool] = False
"""⚠️ **UNVERIFIED.** Flipped to ``True`` only after every entry in
:data:`DEFAULT_DAY_COUNT_TABLE` has been reconciled against a current market
conventions source during M0/M3 (domain-spec §7, flagged uncertainty #3).
Pricing code must refuse to run against an unverified table.
"""

DEFAULT_DAY_COUNT_TABLE: Final[Mapping[DayCountKey, DayCountBasis]] = {
    # -- legacy deposit conventions (domain-spec §2.3) ----------------------
    (Currency("USD"), CurveType.LEGACY_DEPOSIT): DayCountBasis.ACT_360,
    (Currency("EUR"), CurveType.LEGACY_DEPOSIT): DayCountBasis.ACT_360,
    (Currency("CHF"), CurveType.LEGACY_DEPOSIT): DayCountBasis.ACT_360,
    (Currency("SEK"), CurveType.LEGACY_DEPOSIT): DayCountBasis.ACT_360,
    (Currency("NOK"), CurveType.LEGACY_DEPOSIT): DayCountBasis.ACT_360,
    (Currency("DKK"), CurveType.LEGACY_DEPOSIT): DayCountBasis.ACT_360,
    (Currency("JPY"), CurveType.LEGACY_DEPOSIT): DayCountBasis.ACT_360,
    (Currency("GBP"), CurveType.LEGACY_DEPOSIT): DayCountBasis.ACT_365F,
    (Currency("AUD"), CurveType.LEGACY_DEPOSIT): DayCountBasis.ACT_365F,
    (Currency("NZD"), CurveType.LEGACY_DEPOSIT): DayCountBasis.ACT_365F,
    (Currency("CAD"), CurveType.LEGACY_DEPOSIT): DayCountBasis.ACT_365F,
    (Currency("HKD"), CurveType.LEGACY_DEPOSIT): DayCountBasis.ACT_365F,
    (Currency("SGD"), CurveType.LEGACY_DEPOSIT): DayCountBasis.ACT_365F,
    (Currency("ZAR"), CurveType.LEGACY_DEPOSIT): DayCountBasis.ACT_365F,
    (Currency("THB"), CurveType.LEGACY_DEPOSIT): DayCountBasis.ACT_365F,
    (Currency("ILS"), CurveType.LEGACY_DEPOSIT): DayCountBasis.ACT_365F,
    (Currency("PLN"), CurveType.LEGACY_DEPOSIT): DayCountBasis.ACT_365F,
    (Currency("TWD"), CurveType.LEGACY_DEPOSIT): DayCountBasis.ACT_365F,
    # -- RFR/OIS conventions — these DIFFER from the legacy row above ------
    (Currency("USD"), CurveType.RFR_OIS): DayCountBasis.ACT_360,   # SOFR
    (Currency("EUR"), CurveType.RFR_OIS): DayCountBasis.ACT_360,   # €STR
    (Currency("GBP"), CurveType.RFR_OIS): DayCountBasis.ACT_365F,  # SONIA
    (Currency("JPY"), CurveType.RFR_OIS): DayCountBasis.ACT_365F,  # TONA  ← ≠ legacy
    (Currency("CAD"), CurveType.RFR_OIS): DayCountBasis.ACT_365F,  # CORRA
    (Currency("AUD"), CurveType.RFR_OIS): DayCountBasis.ACT_365F,  # AONIA
    (Currency("CHF"), CurveType.RFR_OIS): DayCountBasis.ACT_360,   # SARON
}
"""⚠️ **UNVERIFIED — see :data:`DAY_COUNT_TABLE_VERIFIED`.**

Sourced from domain-spec §2.3, which the spec itself flags for verification.
Note the JPY rows: legacy deposits ACT/360, TONA ACT/365F. That single
divergence is why the key is `(currency, curve_type)`.
"""


def day_count_for(
    currency: Currency,
    curve_type: CurveType,
    *,
    table: Mapping[DayCountKey, DayCountBasis] | None = None,
) -> DayCountBasis:
    """Look up the accrual basis for one leg on one curve.

    There is **no currency-only overload of this function, by design.** Callers
    must state which curve they are on.

    Raises:
        KeyError: if the `(currency, curve_type)` pair is absent. Absence must
            fail loudly — silently defaulting to ACT/360 is domain-spec §2.10
            error #6.
        NotImplementedError: gated behind M0.
    """
    raise NotImplementedError("M0 gate: FX conventions not yet implemented")


def year_fraction(
    start: "object",
    end: "object",
    basis: DayCountBasis,
) -> "object":
    """Accrual fraction between two dates on a given basis, as a `Decimal`.

    `start` and `end` are `datetime.date`; the return is `Decimal`. Both are
    widened here only to avoid importing computation-adjacent helpers before
    the M0 gate lifts.

    ``d`` runs from the **spot value date** to the forward value date — never
    from the trade date (§2.2, §2.10 error #5).

    Raises:
        NotImplementedError: gated behind M0 — this is day-count arithmetic.
    """
    raise NotImplementedError("M0 gate: day-count arithmetic not yet implemented")
