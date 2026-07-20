"""FX forward — the v1 instrument.

Domain spec §2 in full. Signatures and docstrings only: **every pricing
function here raises `NotImplementedError`.** Forward pricing, day counts and
MTM are exactly what the M0 gate exists to stop from being written before the
domain study is done (`CLAUDE.md`). A wrong number here is worse than no number.

===========================================================================
1. MARKET FORWARD POINTS ARE THE PRIMARY INPUT — NOT CIP-DERIVED RATES
===========================================================================

Covered interest parity::

    F = S * (1 + r_quote * d_quote/B_quote) / (1 + r_base * d_base/B_base)
    points = (F - S) / pip_size

    (d = days from the SPOT value date to the forward value date;
     B = that currency's day-count basis)

**CIP does not hold in practice.** The cross-currency basis is persistently
non-zero post-2008 and spikes at quarter- and year-ends. Consequences, and this
is the architectural point of the module:

1. **The FX swap market prices forward points directly, so quoted points are
   the primary input.** Deriving a corporate forward from deposit rates and
   presenting it as *the price* will be off by the basis, and a Treasurer
   comparing it against their bank screen catches it instantly. Presenting a
   CIP-derived rate as tradable is §2.10 error #9.
2. CIP is used **inversely** — to back out implied rates for MTM attribution and
   to validate inputs.
3. The **implied basis is surfaced as a diagnostic**, not hidden.
4. Interpolating across a year-end without a turn adjustment is materially
   wrong. Use a turn-adjusted curve or flag the result indicative-only.

So :func:`outright_forward` reads points from the `MarketSnapshot`;
:func:`implied_forward_cip` exists only for attribution and validation and is
named to make misuse obvious.

Sanity direction: **the higher-interest-rate currency trades at a forward
discount.** USD rates >> JPY rates means USDJPY forwards sit **below** spot with
large negative points; a positive number there means the reciprocal has been
inverted (§2.7 check #1).

===========================================================================
2. TWO LEGS, TWO DAY-COUNT BASES
===========================================================================

A forward has **two accrual legs with two bases**. ``EURGBP`` is ACT/360 on the
EUR leg and ACT/365F on the GBP leg. **A single `d / 360` in the code is a
bug** (§2.3, §2.10 error #6). Both bases come from
:func:`covenant.market.conventions.day_count_for`, keyed on
``(currency, curve_type)`` — RFR conventions differ from legacy deposits.

Sensitivity, so the size is not a mystery: on a 1Y USDJPY at 0.25% JPY rates,
ACT/365 vs. ACT/360 on the JPY leg is a 5-point difference; at 5% the same error
is ~35 points.

===========================================================================
3. THE CORPORATE ALWAYS TRANSACTS ON THE WORSE SIDE
===========================================================================

Quotes are read from the **bank's** perspective. Given ``EURUSD 1.0849 /
1.0851``:

* Bid 1.0849 — the bank buys EUR. A corporate **selling** EUR receives 1.0849.
* Offer 1.0851 — the bank sells EUR. A corporate **buying** EUR pays 1.0851.

Never quote a mid to a corporate without labelling it **indicative** (§2.10
error #2). Quoting a mid as executable is a first-ninety-seconds error.

**Ascending/descending points rule:** points quoted low/high (``94.0 / 95.5``)
are **added**; quoted high/low (``95.5 / 94.0``) are **subtracted**.

::

    Spot         1.08490 / 1.08510
    6M points      94.00 /   95.50    (ascending -> add)
    6M outright  1.09430 / 1.09465

A corporate selling EUR forward gets **1.09430**. Not the mid.

Corporates also pay a **credit/funding charge** over interbank, because most
corporate FX is uncollateralized. It is a configurable `credit_spread_bp` the
Treasurer sets from their own experience — domain-spec §7 flags typical
corporate credit spreads as an uncertainty, so **never invent a benchmark
number**.

===========================================================================
4. MTM DISCOUNTS ON THE SETTLEMENT (QUOTE) CURRENCY'S CURVE
===========================================================================

::

    Payoff at maturity (quote ccy) = N * (F_T - K)        [long base]
    MTM (PV)                       = N * (F_T - K) * DF_quote(T)

``DF_quote`` is the **settlement (quote) currency's** curve. Discounting a
USD-settled payoff on the EUR curve is §2.10 error #7 and an instant
credibility loss.

Curve selection: CSA-collateralized in currency X discounts on the OIS curve of
X (the collateral currency determines the curve). Uncollateralized — which is
most corporates — discounts on OIS and then needs **CVA/DVA**, because ASC 820 /
IFRS 13 *require* non-performance risk. A risk-free MTM labelled "fair value"
is non-compliant. v1 may show risk-free **provided it is labelled and the gap is
flagged** (see :class:`ForwardMTM.fair_value_gap_note`).

Report MTM in the **entity's functional currency** *and* the settlement
currency, and split it into **spot** and **forward-points (carry)** components —
required when points are an excluded component under hedge accounting (§4.8).

===========================================================================
5. THE ONE-LINE CHECK
===========================================================================

:func:`assert_forward_spread_at_least_spot_spread` — the outright forward spread
must be **>= the spot spread**. A narrower forward spread means points were
added where they should have been subtracted. One line; it catches the most
common forward-points bug (§2.5, §2.10 error #8).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from enum import Enum
from typing import ClassVar

from covenant.market.conventions import CurrencyPair, CurveType, Currency, Tenor
from covenant.market.snapshot import MarketSnapshot

__all__ = [
    "Side",
    "PointsDirection",
    "TwoWayPrice",
    "ForwardTerms",
    "ForwardQuote",
    "ForwardMTM",
    "FxForward",
    "assert_forward_spread_at_least_spot_spread",
    "points_direction",
    "outright_forward",
    "implied_forward_cip",
    "implied_cross_currency_basis",
    "mark_to_market",
]


class Side(Enum):
    """Which side of the two-way price the **corporate** transacts on.

    Named from the corporate's point of view precisely because the quote itself
    is written from the bank's. The corporate always gets the worse side.
    """

    CORPORATE_SELLS_BASE = "CORPORATE_SELLS_BASE"
    """Corporate sells the base currency; it receives the bank's **bid**."""

    CORPORATE_BUYS_BASE = "CORPORATE_BUYS_BASE"
    """Corporate buys the base currency; it pays the bank's **offer**."""

    INDICATIVE_MID = "INDICATIVE_MID"
    """The mid. **Never executable.** Any output carrying this side must be
    labelled indicative wherever it is displayed (§2.5)."""


class PointsDirection(Enum):
    """Whether quoted forward points are added to or subtracted from spot."""

    ADD = "ADD"
    """Points quoted **ascending** (low/high, e.g. ``94.0 / 95.5``)."""

    SUBTRACT = "SUBTRACT"
    """Points quoted **descending** (high/low, e.g. ``95.5 / 94.0``)."""


@dataclass(frozen=True)
class TwoWayPrice:
    """A bid/offer pair. `Decimal` only.

    Attributes:
        bid: The bank buys base at this. The corporate **selling** base receives
            it.
        offer: The bank sells base at this. The corporate **buying** base pays
            it.

    Invariant: ``offer >= bid``. A crossed price is a data error and must raise,
    never be silently reordered.
    """

    bid: Decimal
    offer: Decimal

    @property
    def spread(self) -> Decimal:
        """``offer - bid``.

        Raises:
            NotImplementedError: not yet implemented.
        """
        raise NotImplementedError

    @property
    def mid(self) -> Decimal:
        """``(bid + offer) / 2``. **Indicative only** — never quote it to a
        corporate as executable (§2.5).

        Raises:
            NotImplementedError: not yet implemented.
        """
        raise NotImplementedError

    def side(self, side: Side) -> Decimal:
        """The rate the corporate actually transacts at for `side`.

        Raises:
            NotImplementedError: not yet implemented.
        """
        raise NotImplementedError


@dataclass(frozen=True)
class ForwardTerms:
    """The economic terms of one FX forward.

    Attributes:
        pair: Canonical ``BASE/QUOTE`` pair. ``USDJPY``, never ``JPYUSD``.
        notional_base: Notional in the **base** currency, `Decimal`.
        strike: The contracted rate ``K``, in QUOTE per BASE.
        trade_date: When it was dealt.
        spot_value_date: T+2 (T+1 for USDCAD and certain others — a flagged
            uncertainty, read from configuration, never hardcoded).
        value_date: Settlement date. **The tenor ran from `spot_value_date`, not
            `trade_date`** (§2.4, §2.10 error #5); subject to Modified
            Following and the end-to-end rule.
        tenor: Quoted tenor label, if the trade was struck on a standard tenor.
            `None` for a broken date.
        side: Which side the corporate transacted on.
        counterparty_id: Joins to the ISDA netting set for credit exposure.
        base_curve_type: Which curve family the base leg's rate is observed on —
            half of the base leg's day-count key.
        quote_curve_type: Same for the quote leg. **Two legs, two bases.**
        credit_spread_bp: The corporate's credit/funding charge over interbank,
            in basis points. **A Treasurer-supplied input, never an invented
            benchmark** (§7 flagged uncertainty #7).
        deliverable: Whether the pair settles deliverable. Non-deliverable
            currencies cannot offset deliverable exposure for cash management
            (§1.5(8)).
    """

    pair: CurrencyPair
    notional_base: Decimal
    strike: Decimal
    trade_date: date
    spot_value_date: date
    value_date: date
    side: Side
    counterparty_id: str
    base_curve_type: CurveType = CurveType.RFR_OIS
    quote_curve_type: CurveType = CurveType.RFR_OIS
    tenor: Tenor | None = None
    credit_spread_bp: Decimal | None = None
    deliverable: bool = True

    @property
    def settlement_currency(self) -> Currency:
        """The **quote** currency — the currency the payoff settles in, and
        therefore the currency whose curve discounts the MTM.

        Raises:
            NotImplementedError: not yet implemented.
        """
        raise NotImplementedError


@dataclass(frozen=True)
class ForwardQuote:
    """A priced outright forward, with its inputs kept visible.

    Attributes:
        pair: The pair quoted.
        value_date: Forward value date.
        spot: The two-way spot used.
        points: The two-way **market** forward points, in that pair's pip units.
        points_direction: ADD or SUBTRACT, per the ascending/descending rule.
        outright: The resulting two-way outright. Its spread must be
            ``>= spot.spread`` — see
            :func:`assert_forward_spread_at_least_spot_spread`.
        pip_size: The pair's pip size. ``0.01`` for JPY-quoted pairs.
        precision: Decimal places the pair prints at. USDJPY prints 2dp.
        derived_from_cip: **`False` for any quote presented as tradable.**
            `True` marks a diagnostic/attribution value that must never be shown
            as a price (§2.2, §2.10 error #9).
        implied_basis_bp: The cross-currency basis implied by comparing market
            points against CIP, surfaced as a diagnostic. `None` when not
            computed. **Never quote a basis magnitude from memory** (§7
            uncertainty #9).
        interpolation_method: For broken dates: the method used, plus the
            bracketing tenors and day gap in `interpolation_note`. Auditors ask.
        interpolation_note: Bracketing tenors, day gap, and any turn-of-year
            caveat. A quote interpolated across a year-end without a turn
            adjustment must be flagged **indicative-only**.
        snapshot_id: Content address of the `MarketSnapshot` the quote came
            from, so the price is replayable.
    """

    pair: CurrencyPair
    value_date: date
    spot: TwoWayPrice
    points: TwoWayPrice
    points_direction: PointsDirection
    outright: TwoWayPrice
    pip_size: Decimal
    precision: int
    snapshot_id: str
    derived_from_cip: bool = False
    implied_basis_bp: Decimal | None = None
    interpolation_method: str | None = None
    interpolation_note: str = ""


@dataclass(frozen=True)
class ForwardMTM:
    """Mark-to-market of a forward, decomposed.

    Attributes:
        as_of: Valuation date. Injected, never read from the clock.
        settlement_currency: The **quote** currency. Its curve did the
            discounting.
        discount_curve_currency: The currency whose curve was actually used.
            Recorded separately from `settlement_currency` so that a mismatch —
            §2.10 error #7 — is visible in the output rather than buried in the
            implementation. Under a CSA this is the **collateral** currency.
        payoff_undiscounted: ``N * (F_T - K)`` in the settlement currency.
        mtm_settlement_ccy: ``payoff * DF_quote(T)``.
        mtm_functional_ccy: The same value in the **entity's** functional
            currency. Reported alongside, because derivative P&L lands in the
            *trading* entity's functional currency (§3.6).
        functional_currency: Which functional currency `mtm_functional_ccy` is
            stated in.
        spot_component: The spot portion of the move.
        forward_points_component: The carry portion. **Split out because forward
            points are commonly an excluded component under hedge accounting**
            and are then either MTM'd through earnings or amortized
            systematically (§4.8).
        discount_factor: ``DF_quote(T)`` used.
        counterparty_id: Netting-set join key. Credit exposure is
            ``max(0, net MTM)`` **per ISDA netting set**, not gross per trade.
        netting_set_id: The ISDA netting set this trade belongs to.
        includes_cva: Whether CVA/DVA has been applied.
        fair_value_gap_note: **Required when `includes_cva` is `False`.** An
            uncollateralized risk-free MTM is not ASC 820 / IFRS 13 fair value;
            v1 may report it only labelled, with the gap stated.
        snapshot_id: Content address of the market snapshot used.
    """

    as_of: date
    settlement_currency: Currency
    discount_curve_currency: Currency
    payoff_undiscounted: Decimal
    mtm_settlement_ccy: Decimal
    discount_factor: Decimal
    counterparty_id: str
    snapshot_id: str
    mtm_functional_ccy: Decimal | None = None
    functional_currency: Currency | None = None
    spot_component: Decimal | None = None
    forward_points_component: Decimal | None = None
    netting_set_id: str | None = None
    includes_cva: bool = False
    fair_value_gap_note: str = ""


# ---------------------------------------------------------------------------
# The one-line check
# ---------------------------------------------------------------------------


def assert_forward_spread_at_least_spot_spread(
    spot: TwoWayPrice, outright: TwoWayPrice
) -> None:
    """Assert ``outright.spread >= spot.spread``.

    **The single highest-value check in this module.** A forward spread narrower
    than the spot spread means the points were **added where they should have
    been subtracted** (or the bid/offer legs were crossed). It is domain-spec
    §2.10 error #8 and the most common forward-points bug in the category — and
    it is one line.

    Called on every constructed :class:`ForwardQuote`, not only in tests.

    Raises:
        ValueError: if the forward spread is narrower than the spot spread.
        NotImplementedError: gated behind M0.
    """
    raise NotImplementedError("M0 gate: forward pricing not yet implemented")


def points_direction(points: TwoWayPrice) -> PointsDirection:
    """ADD when points are quoted ascending (low/high), SUBTRACT when descending.

    ``94.0 / 95.5`` -> ADD. ``95.5 / 94.0`` -> SUBTRACT (§2.5).

    Raises:
        NotImplementedError: gated behind M0.
    """
    raise NotImplementedError("M0 gate: forward pricing not yet implemented")


# ---------------------------------------------------------------------------
# Pricing
# ---------------------------------------------------------------------------


def outright_forward(
    pair: CurrencyPair,
    value_date: date,
    snapshot: MarketSnapshot,
    *,
    tenor: Tenor | None = None,
) -> ForwardQuote:
    """Build a tradable outright forward quote from **market** points.

    Reads spot and quoted forward points from `snapshot`, applies the
    ascending/descending rule, and asserts
    :func:`assert_forward_spread_at_least_spot_spread` on the result.

    **Does not derive the price from deposit rates.** Market points are the
    primary input; a CIP-derived number is not tradable and must not be returned
    from this function (see :func:`implied_forward_cip`).

    Broken dates return the interpolation method, bracketing tenors and day gap
    on the quote. Across a turn of year, either a turn-adjusted curve is used or
    the quote is flagged indicative-only.

    Raises:
        NotImplementedError: gated behind M0.
    """
    raise NotImplementedError("M0 gate: forward pricing not yet implemented")


def implied_forward_cip(
    pair: CurrencyPair,
    spot: Decimal,
    r_base: Decimal,
    r_quote: Decimal,
    d_base: int,
    d_quote: int,
    base_curve_type: CurveType,
    quote_curve_type: CurveType,
) -> Decimal:
    """CIP-implied forward. **Diagnostic and validation only — never a price.**

    ::

        F = S * (1 + r_quote * d_quote/B_quote) / (1 + r_base * d_base/B_base)

    ``d`` runs from the **spot value date** to the forward value date. The two
    bases come from
    :func:`covenant.market.conventions.day_count_for` keyed on
    ``(currency, curve_type)`` — **two legs, two bases; a single `d/360` is a
    bug.**

    The function name says `implied` because presenting this output as a
    tradable rate is §2.10 error #9. Its legitimate uses are backing out implied
    rates for MTM attribution and validating inputs against market points.

    Raises:
        NotImplementedError: gated behind M0. This is the CIP formula, and
            writing its body before the domain gate lifts would violate the
            project's own M0 gate.
    """
    raise NotImplementedError("M0 gate: CIP arithmetic not yet implemented")


def implied_cross_currency_basis(
    market_points: Decimal,
    cip_points: Decimal,
    tenor_days: int,
) -> Decimal:
    """The basis implied by market points vs. CIP, in basis points. A diagnostic.

    Surfaced rather than hidden — it is the honest measure of how far CIP is
    from holding, and it spikes at quarter- and year-ends.

    ⚠️ Never quote a basis magnitude from memory; pull live before any demo
    (§7 uncertainty #9).

    Raises:
        NotImplementedError: gated behind M0.
    """
    raise NotImplementedError("M0 gate: CIP arithmetic not yet implemented")


def mark_to_market(
    terms: ForwardTerms,
    snapshot: MarketSnapshot,
    as_of: date,
    *,
    functional_currency: Currency | None = None,
    collateral_currency: Currency | None = None,
) -> ForwardMTM:
    """Mark a forward to market.

    ::

        payoff = N * (F_T - K)                  # in the QUOTE currency
        MTM    = payoff * DF_quote(T)

    **Discounts on the settlement (quote) currency's curve** — or, if
    `collateral_currency` is given, on that currency's OIS curve, because under
    a CSA the collateral currency determines the discount curve. Discounting a
    USD-settled payoff on the EUR curve is §2.10 error #7.

    Returns MTM in the settlement currency **and** in the entity's functional
    currency, split into spot and forward-points (carry) components.

    Uncollateralized marks are risk-free and therefore **not** ASC 820 /
    IFRS 13 fair value; the result carries `includes_cva=False` and a populated
    `fair_value_gap_note`.

    Raises:
        NotImplementedError: gated behind M0.
    """
    raise NotImplementedError("M0 gate: MTM arithmetic not yet implemented")


# ---------------------------------------------------------------------------
# The instrument
# ---------------------------------------------------------------------------


class FxForward:
    """The v1 :class:`covenant.instruments.base.Instrument` implementation.

    Everything FX-specific lives behind this class. The engine sees only facts,
    dimensions, and a :class:`covenant.instruments.base.RiskVector`; it never
    branches on `class_id`.

    Note the registration property from the seam: registering this class grants
    nothing. Until a ratified policy adds permits claiming the dimensions
    returned by :meth:`policy_dimensions`, every proposal against it returns
    ``BLOCK / NO_PERMIT``.
    """

    class_id: ClassVar[str] = "fx_forward"
    schema_version: ClassVar[int] = 1

    def fact_schema(self) -> object:
        """Typed schema of the facts an FX forward proposal produces.

        Includes `post_trade.coverage_ratio` — computed **here**, by the
        instrument, so that portfolio rules never do notional arithmetic in the
        DSL.

        Raises:
            NotImplementedError: not yet implemented.
        """
        raise NotImplementedError

    def policy_dimensions(self) -> tuple[object, ...]:
        """Dimensions policy must cover for an FX forward.

        Feeds the coverage proof — generated, never hand-enumerated.

        Raises:
            NotImplementedError: not yet implemented.
        """
        raise NotImplementedError

    def build_facts(
        self,
        proposal: object,
        portfolio: object,
        exposures: object,
        snapshot: object,
    ) -> object:
        """Compute the facts a policy evaluates against.

        Reads market data **only** from the immutable content-addressed
        `snapshot`, and the valuation date only from the injected `as_of`.

        Raises:
            NotImplementedError: not yet implemented — this computes rates.
        """
        raise NotImplementedError

    def normalize(self, proposal: object, snapshot: object) -> object:
        """Project onto :class:`covenant.instruments.base.RiskVector`.

        A forward populates `delta_equivalent_usd`, leaves `dv01_usd` empty, and
        leaves `vega_usd` at zero. Its `notional_usd` and `delta_equivalent_usd`
        do **not** diverge — that divergence is the options case, and is why
        coverage rules read a computed fact rather than notional.

        Raises:
            NotImplementedError: not yet implemented.
        """
        raise NotImplementedError

    def canonical_form(self, proposal: object) -> object:
        """Deterministic canonical serialization for content addressing.

        Sorted keys, `Decimal` rendered exactly as its string form, no `float`,
        no set iteration.

        Raises:
            NotImplementedError: not yet implemented.
        """
        raise NotImplementedError
