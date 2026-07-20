"""The `Exposure` record and monetary classification.

Domain spec §1.1 (the three classes), §1.2 (the definition), §1.3 (data model),
§1.7 (monetary vs. non-monetary).

===========================================================================
THE DEFINITION THAT MUST NOT BE BACKWARDS
===========================================================================

::

    exposure(entity e, currency c) != 0   <=>   c != functional_ccy(e, as_of)

An exposure exists **only** where the transaction currency differs from *that
entity's* functional currency, evaluated as of a date (the functional currency
is temporal — see `entities.py`).

**Group exposure is the aggregation of entity-level functional-currency
exposures — NOT a currency ledger of the consolidated balance sheet. Getting
this backwards is the most common architectural error in the category.**

Concretely, what that rules out:

* A USD receivable held by a USD-functional US subsidiary is **not** an
  exposure, and remains not an exposure when the group reports in EUR. The
  group reporting currency drives *translation* (§1.1 column 3), never entity
  exposure.
* You cannot compute group exposure by consolidating the balance sheet and then
  splitting the result by transaction currency. That path destroys exactly the
  information the definition depends on — which functional currency each
  position sat in — and produces the §1.5(1) netting bug silently: an
  EUR-functional entity long USD 10m and a GBP-functional entity short USD 10m
  aggregate to zero USD while leaving a live EUR/GBP cross exposure.
* Consolidation elimination is not FX elimination. An intercompany loan
  eliminates on consolidation and does **not** eliminate for FX (§1.5(4)).

The correct direction is bottom-up: classify each position against its own
entity's functional currency, then aggregate. Never top-down from the
consolidated numbers.

===========================================================================
MONETARY VS. NON-MONETARY (§1.7)
===========================================================================

Only **monetary** items are remeasured, so pulling the foreign-currency trial
balance and calling the whole thing exposure is wrong.

**Monetary — IS exposure:**
    cash · accounts receivable · accounts payable · accrued liabilities ·
    loans (including intercompany loans) · FC debt · dividends declared ·
    income tax payable

**Non-monetary — NOT exposure:**
    inventory at cost · PP&E · intangibles · goodwill · prepaid expenses ·
    **deferred revenue (commonly gotten wrong — it is a non-monetary
    obligation to deliver goods or services, not to pay a fixed amount of
    currency, so it is not remeasured)** · equity investments at cost

**Judgment zone — flag, do not assume:**
    deferred tax balances (IAS 12 / ASC 740 interaction)

===========================================================================
BITEMPORALITY IS NON-NEGOTIABLE (§1.3)
===========================================================================

Every `Exposure` carries `as_of_date` (when the fact was true) **and**
`recorded_at` (when the system learned it). Rows are append-only: a corrected
forecast is a new row, never an edit. Silently overwriting a forecast — and
thereby restating an effectiveness conclusion that a human already asserted — is
an audit finding.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from enum import Enum

from covenant.exposure.entities import EntityRegistry
from covenant.market.conventions import Currency

__all__ = [
    "ExposureClass",
    "ExposureSign",
    "ExposureSource",
    "ProbabilityTier",
    "MonetaryClassification",
    "Exposure",
    "is_exposure",
    "classify_monetary",
]


class ExposureClass(Enum):
    """The exposure classes (§1.1, §1.3).

    These are **separate netting sets, separate coverage bands, separate
    accounting paths, and separate programs.** They are never blended (§1.5(2),
    §1.5(3), §3.1).
    """

    TRANSACTION = "TRANSACTION"
    """Recognized monetary asset/liability in a currency != the entity's
    functional currency (AR, AP, FC cash, FC debt). Remeasured at closing spot
    with FX gain/loss to **P&L** (ASC 830-20 / IAS 21.28). Hedge accounting is
    usually **not** applied — the derivative and the item both hit P&L, so the
    offset is natural. Designating here invites the question "why are you doing
    work ASC 830 does for free?"."""

    FIRM_COMMITMENT = "FIRM_COMMITMENT"
    """Binding unrecognized commitment with all significant terms fixed.
    Eligible for a **fair value** hedge of FX risk, or a cash flow hedge under
    the ASC 815 election for FX — the election is documented and applied
    consistently (§4.4)."""

    FORECAST = "FORECAST"
    """Highly probable future foreign-currency revenue or cost, not yet
    recognized. The **cash flow hedge** case, and the only class needing hedge
    accounting machinery in v1 (§1.1)."""

    NET_INVESTMENT = "NET_INVESTMENT"
    """Net assets of a foreign operation whose functional currency != the
    group's reporting currency. Translated at closing rate with movement to
    **CTA/OCI** (ASC 830-30 / IAS 21.39); no cash impact until disposal.
    **Net investment hedging is out of v1 scope** — but the class exists so that
    such an exposure can never be silently misclassified as a cash flow hedge
    (§4.4)."""


class ExposureSign(Enum):
    """Direction of the position in the exposure currency."""

    LONG = "LONG"
    """The entity **receives** that currency."""

    SHORT = "SHORT"
    """The entity **pays** that currency."""


class ExposureSource(Enum):
    """Where the position came from (§1.3)."""

    AR = "AR"
    AP = "AP"
    FC_CASH = "FC_CASH"
    FC_DEBT = "FC_DEBT"
    IC_LOAN = "IC_LOAN"
    IC_TRADE = "IC_TRADE"
    BACKLOG = "BACKLOG"
    BUDGET = "BUDGET"


class ProbabilityTier(Enum):
    """Likelihood tier for a forecast exposure (§1.3).

    ⚠️ **The system never asserts that a forecast is "highly probable"** (§4.5).
    Neither ASC 815 nor IFRS 9 defines it numerically; Big-4 interpretive
    guidance commonly cites ~90% likelihood, which is *practice interpretation,
    not text in the standard*. This field records a **named human's assertion**,
    backed by the evidence the system does legitimately produce: forecast
    accuracy history per (entity, currency, month), the "hedge the trough"
    p10 cap, and the missed-forecast register.
    """

    CONTRACTED = "CONTRACTED"
    HIGHLY_PROBABLE = "HIGHLY_PROBABLE"
    PROBABLE = "PROBABLE"
    POSSIBLE = "POSSIBLE"


class MonetaryClassification(Enum):
    """Outcome of the monetary/non-monetary test (§1.7)."""

    MONETARY = "MONETARY"
    """Remeasured. Is exposure."""

    NON_MONETARY = "NON_MONETARY"
    """Not remeasured. Not exposure. Includes **deferred revenue**."""

    JUDGMENT = "JUDGMENT"
    """Deferred tax balances and similar. **Flagged for a human, never
    assumed.** Produces an assertion object, not a boolean."""


@dataclass(frozen=True)
class Exposure:
    """A single exposure row. Immutable and append-only.

    Field list per domain-spec §1.3.

    Attributes:
        exposure_id: Stable identifier for this row.
        entity_id: The entity holding the position. **Exposure is relative to
            this entity's functional currency as of `as_of_date`** — see the
            module docstring.
        exposure_class: See :class:`ExposureClass`. Never blended across classes
            for netting or coverage.
        currency: The transaction currency of the position.
        amount: Absolute magnitude, as `Decimal`. Never `float`. Direction lives
            in `sign`, so `amount` is non-negative.
        sign: LONG (entity receives the currency) or SHORT (entity pays it).
        value_date: Settlement/value date, for TRANSACTION and FIRM_COMMITMENT
            rows. Bucketing is **by value date, never trade date** (§1.8).
        forecast_period_start: Inclusive start of the forecast window, for
            FORECAST rows. A documented forecast must specify a period (a
            31-day window or fiscal month is acceptable post-ASU 2017-12) and an
            amount (§4.5).
        forecast_period_end: Exclusive end of the forecast window.
        source: See :class:`ExposureSource`.
        is_monetary: Whether the item is remeasured (§1.7). Deferred revenue is
            **non-monetary** and is the entry most commonly gotten wrong.
        is_intercompany: True for IC positions. **IC loans do not self-eliminate
            for FX** (§1.5(4)) — see `netting.py`.
        counterparty_entity_id: The other entity, for intercompany rows. Needed
            because an IC position nets only when *both* entities share a
            functional currency.
        ic_long_term_investment_nature: ASC 830-20-35-3 / IAS 21.15. When the
            settlement of an intercompany balance is neither planned nor likely
            in the foreseeable future, its FX movement goes to **CTA rather than
            P&L** — same notional, different statement. This is a **judgment**:
            the flag must be backed by a documented rationale assertion, never
            inferred (§1.5(5), §4.9).
        probability_tier: See :class:`ProbabilityTier`. Human-asserted.
        as_of_date: **When the fact was true.** Half of the bitemporal key.
        recorded_at: **When the system learned it.** The other half. Corrections
            append a new row; nothing is ever overwritten. Silently overwriting
            a forecast, and thereby restating an effectiveness conclusion, is an
            audit finding (§1.3).
        source_system: Originating system (ERP, bank file, planning tool).
        source_ref: Identifier within that system, for tie-out.
        assertion_refs: Pointers to assertion objects backing every judgment
            field on this row (`probability_tier`,
            `ic_long_term_investment_nature`, a JUDGMENT monetary
            classification). ``{claim, asserter_user_id, asserted_at,
            evidence_refs[], reviewer_id, review_date}`` — never a bare boolean
            the system computed (§4.9).
    """

    exposure_id: str
    entity_id: str
    exposure_class: ExposureClass
    currency: Currency
    amount: Decimal
    sign: ExposureSign
    source: ExposureSource
    is_monetary: bool
    is_intercompany: bool
    ic_long_term_investment_nature: bool
    probability_tier: ProbabilityTier
    as_of_date: date
    recorded_at: datetime
    source_system: str
    source_ref: str
    value_date: date | None = None
    forecast_period_start: date | None = None
    forecast_period_end: date | None = None
    counterparty_entity_id: str | None = None
    assertion_refs: tuple[str, ...] = ()

    def signed_amount(self) -> Decimal:
        """`amount` with `sign` applied: positive for LONG, negative for SHORT.

        Raises:
            NotImplementedError: not yet implemented.
        """
        raise NotImplementedError


def is_exposure(
    exposure: Exposure,
    registry: EntityRegistry,
    as_of: date,
) -> bool:
    """Whether this row constitutes a live FX exposure.

    Implements the definition::

        exposure(e, c) != 0   <=>   c != functional_ccy(e, as_of)

    together with the monetary test: a non-monetary item is not remeasured and
    is therefore not an exposure regardless of its currency (§1.7).

    So the test is, in order:

    1. `exposure.currency != functional_ccy(entity, as_of)` — using **that
       entity's** functional currency as of the date, never the group's
       reporting currency.
    2. `exposure.is_monetary` (for TRANSACTION-class rows).

    Raises:
        NotImplementedError: not yet implemented.
    """
    raise NotImplementedError


def classify_monetary(source: ExposureSource, description: str = "") -> MonetaryClassification:
    """Classify a balance as monetary, non-monetary, or judgment (§1.7).

    Returns :attr:`MonetaryClassification.JUDGMENT` — not a guess — for deferred
    tax balances and anything else the spec places in the judgment zone. A
    JUDGMENT result must be resolved by a named human assertion before the row
    can be treated as exposure.

    Note that **deferred revenue is NON_MONETARY**. It is an obligation to
    deliver goods or services, not to pay a fixed number of currency units, so
    it is not remeasured. It is the single most commonly misclassified balance
    in this list.

    Raises:
        NotImplementedError: not yet implemented — this is an accounting
            classification and is inside the M0 gate.
    """
    raise NotImplementedError(
        "M0 gate: accounting classification not yet implemented"
    )


def functional_currency_of(exposure: Exposure, registry: EntityRegistry, as_of: date) -> Currency:
    """The functional currency the `exposure` is measured against.

    A thin, deliberately named helper: it exists so that call sites read
    "measured against the *entity's* functional currency" rather than reaching
    for a group reporting currency that is not relevant here.

    Raises:
        NotImplementedError: not yet implemented.
    """
    raise NotImplementedError
