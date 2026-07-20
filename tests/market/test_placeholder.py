"""M3 · Market data + forward pricing — snapshot, calendar, day counts, bid/ask, MTM.

M3 exit gate: the worked EUR/USD and USD/JPY examples match M0's hand-computed values to
the correct pip convention, and the forward-spread >= spot-spread assertion holds.

Nothing in this file may compute an FX number. The expected values are hand-verified
fixtures loaded from `tests/fixtures/` — see that README for why.
"""

from __future__ import annotations

import pytest


@pytest.mark.skip(reason="M3: pricing not landed — must match the M0 hand-verified EUR/USD fixture (1.09444, +94.44 pips)")
def test_eur_usd_6m_matches_hand_verified_fixture() -> None:
    """Worked example 1 (`docs/domain-spec.md` §2.6).

    S = 1.08500, d = 182, ACT/360 both legs. Expected F ~ 1.09444, points +94.44 pips at
    a pip size of 0.0001. Expected values come from the fixture file, not from a
    recomputation inside the test.
    """


@pytest.mark.skip(reason="M3: pricing not landed — must match the M0 hand-verified USD/JPY fixture (143.1246, -687.5 points)")
def test_usd_jpy_1y_matches_hand_verified_fixture() -> None:
    """Worked example 2 (`docs/domain-spec.md` §2.7) — the conventions trap.

    S = 150.00, d = 365. Three checks a Treasurer runs: sign (USD rates >> JPY, so the
    forward is BELOW spot and points are large and negative), pip size (JPY pip is 0.01,
    so -687.5 — not -6.88, not -68,754), and decimals (USDJPY prints 2dp). The pair is
    USDJPY, never JPYUSD.
    """


@pytest.mark.skip(reason="M3: day-count config not landed — keyed on (currency, curve_type)")
def test_each_leg_uses_its_own_day_count_basis() -> None:
    """Two legs, two bases. A single `d/360` is a bug.

    ACT/360 for USD/EUR/CHF/JPY-legacy; ACT/365F for GBP/AUD/NZD/CAD/HKD/SGD. RFR curves
    differ from legacy deposits (TONA/CORRA/AONIA ACT/365; SOFR/€STR ACT/360). The
    domain spec records a 5-point difference on the JPY leg from this alone.
    """


@pytest.mark.skip(reason="M3: calendar.py not landed — tenors run from the SPOT value date")
def test_spot_date_and_tenor_roll_conventions() -> None:
    """T+2 (T+1 for USD/CAD), Modified Following, end-to-end rule when spot is month-end.

    Tenors run from the spot value date, not the trade date — Tier-1 checklist question 7.
    """


@pytest.mark.skip(reason="M3: bid/ask side resolution not landed")
def test_corporate_always_receives_the_worse_side() -> None:
    """Any mid is labeled indicative.

    Companion one-line invariant, which catches the most common forward-points bug:
    `forward_spread >= spot_spread`.
    """


@pytest.mark.skip(reason="M3: MarketSnapshot not landed — content-addressed, immutable, `supersedes` on revision")
def test_market_snapshot_is_immutable_and_content_addressed() -> None:
    """The engine never reads live rates.

    Market data enters only as an immutable content-addressed snapshot; a revision
    creates a NEW snapshot carrying a `supersedes` pointer. This is what makes replay
    possible at all.
    """


@pytest.mark.skip(reason="M3: MTM + discounting not landed")
def test_mtm_discounts_on_the_settlement_currency_curve() -> None:
    """`MTM = N x (F_market - K) x DF_settlement_currency`.

    Discount on the settlement (quote) currency's OIS curve. Uncollateralized MTM without
    CVA is not ASC 820 fair value — the output must label that and flag the gap rather
    than quietly claim fair value.
    """


@pytest.mark.skip(reason="M3: CIP diagnostic not landed — market points are the PRIMARY input")
def test_cip_is_used_inversely_as_a_diagnostic_not_as_the_price_source() -> None:
    """Covered interest parity does not hold; the cross-currency basis is persistently

    non-zero and spikes at turns. Forwards come from market points; CIP is inverted to
    back out implied rates and validate inputs. Surfacing the implied basis is the
    diagnostic that shows the model is not naive.
    """
