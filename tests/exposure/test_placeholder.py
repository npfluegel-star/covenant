"""M2 · Exposure engine — netting, residuals, bitemporal rows.

M2 exit gate: a multi-entity fixture group produces hand-verifiable net exposure, and
the EUR/GBP residual case is *caught*, not netted to zero.
"""

from __future__ import annotations

import pytest


@pytest.mark.skip(reason="M2: exposure engine not landed — exposure is relative to the ENTITY's functional currency")
def test_usd_receivable_in_usd_functional_sub_is_not_an_exposure() -> None:
    """`exposure(e, c) != 0  <=>  c != functional_ccy(e)`.

    Group exposure is the aggregation of entity-level functional-currency exposures, not
    a currency ledger of the consolidated balance sheet. Getting this backwards is the
    most common architectural error in the domain, and Tier-1 question 1 on the M0
    credibility checklist.
    """


@pytest.mark.skip(reason="M2: netting.py not landed — this is the M2 exit gate's demo-killer case")
def test_same_currency_across_functional_currencies_does_not_net() -> None:
    """EUR-functional long USD 10m + GBP-functional short USD 10m.

    Nets to USD zero but leaves a live EUR/GBP cross exposure. Engines that aggregate by
    transaction currency alone produce this silently. Must emit `netting_efficiency` and
    `residual_cross_exposures` unprompted.
    """


@pytest.mark.skip(reason="M2: intercompany handling not landed")
def test_intercompany_loan_does_not_self_eliminate() -> None:
    """EUR-functional parent lends USD 50m to a USD-functional sub.

    Parent carries the full USD 50m; sub carries none. Nets only when both entities share
    a functional currency.
    """


@pytest.mark.skip(reason="M2: exposure classes not landed")
def test_transaction_forecast_and_translation_never_net_against_each_other() -> None:
    """Different certainty, accounting treatment, and timing — they are separate books.

    Also asserted here: only *monetary* items are exposures. Inventory, PP&E, prepaid,
    and deferred revenue are not.
    """


@pytest.mark.skip(reason="M2: bitemporal exposure rows not landed")
def test_exposure_rows_are_bitemporal_and_never_overwritten() -> None:
    """`as_of` + `recorded_at`. Silently overwriting a forecast is an audit finding.

    Functional currency is temporal too: it can change, and history must reflect the
    functional currency in force at `as_of`, not today's.
    """


@pytest.mark.skip(reason="M2: pegged-pair parameters not landed")
def test_pegged_proxies_are_flagged_parameters_not_silent_equivalence() -> None:
    """HKD/USD, DKK/EUR. Must carry a peg-break scenario, never implicit equality."""
