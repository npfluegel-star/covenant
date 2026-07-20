"""The exposure engine: net exposure by (entity, currency, class, bucket).

Domain spec §1 end-to-end. This module is the composition layer over
`entities`, `model`, `netting` and `buckets`; it holds no new domain rules of
its own.

---

## The direction of computation is bottom-up, and that is load-bearing

The engine classifies each position against **its own entity's** functional
currency as of the valuation date, buckets it by value date, and only then
aggregates upward to the group. It never starts from consolidated balances and
splits them by transaction currency — group exposure is the aggregation of
entity-level functional-currency exposures, not a currency ledger of the
consolidated balance sheet (§1.2). See `model.py` for the full statement of
why.

## Everything is asked as of a date

`as_of` is **injected**, never read from the wall clock (invariant 3). It
resolves the temporal functional currency, selects the bitemporal exposure rows
in force, and anchors the bucket ladder. Two runs with the same `as_of` and the
same recorded data produce byte-identical output; that is what makes a decision
replayable a year later.

## Bitemporal row selection

Rows are append-only. Selecting "the exposures" means selecting, for each
`exposure_id`, the row with the greatest `recorded_at` that does not exceed the
run's `known_as_of` cutoff, among rows whose `as_of_date` is in force. Replaying
a decision uses the *belief state at the time*, not today's corrected view.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Sequence

from covenant.exposure.buckets import BucketSchedule, RollRisk
from covenant.exposure.entities import EntityRegistry
from covenant.exposure.model import Exposure, ExposureClass
from covenant.exposure.netting import (
    NettingKey,
    NettingResult,
    PegPolicy,
    ResidualCrossExposure,
)
from covenant.market.conventions import Currency

__all__ = [
    "ExposureQuery",
    "NetExposure",
    "ExposureReport",
    "select_in_force",
    "compute_net_exposure",
    "compute_exposure_report",
]


@dataclass(frozen=True)
class ExposureQuery:
    """The parameters of one exposure run. Fully explicit, no ambient state.

    Attributes:
        as_of: Valuation date. Resolves temporal functional currencies, selects
            in-force rows and anchors the bucket ladder. **Injected, never read
            from the clock.**
        known_as_of: The bitemporal knowledge cutoff — only rows with
            `recorded_at <= known_as_of` are visible. Defaults to `None`
            meaning "everything recorded", but a replay always sets it so the
            run sees the belief state the original decision was made under.
        group_id: The consolidation group to report at.
        entity_ids: Restrict to these entities; empty means the whole group.
        currencies: Restrict to these transaction currencies; empty means all.
        exposure_classes: Restrict to these classes; empty means all. Classes
            are computed separately and never blended.
        peg_policies: Explicit pegged-proxy policies (§1.5(7)). Empty means no
            peg is treated as equivalence — the safe default.
    """

    as_of: date
    group_id: str
    known_as_of: datetime | None = None
    entity_ids: tuple[str, ...] = ()
    currencies: tuple[Currency, ...] = ()
    exposure_classes: tuple[ExposureClass, ...] = ()
    peg_policies: tuple[PegPolicy, ...] = ()


@dataclass(frozen=True)
class NetExposure:
    """Net exposure for one ``(entity-group, currency, class, bucket)`` cell.

    Attributes:
        key: The netting key identifying the cell — including the **functional
            currency**, without which the cell is not well defined.
        netting: The full §1.6 netting contract for the cell: grosses, net,
            efficiency, residuals, exclusions.
        roll_risk: Roll-risk measurement for the cell's bucket, or `None` where
            the cell has no dated exposures.
        hedge_value_date: The single value date this cell's exposures collapse
            onto.
    """

    key: NettingKey
    netting: NettingResult
    hedge_value_date: date | None = None
    roll_risk: RollRisk | None = None

    @property
    def net(self) -> Decimal:
        """The signed net amount. Coverage is measured against **this** — never
        against gross, and never blended across classes (§3.1).

        Raises:
            NotImplementedError: not yet implemented.
        """
        raise NotImplementedError


@dataclass(frozen=True)
class ExposureReport:
    """The complete output of one exposure run.

    Attributes:
        query: The :class:`ExposureQuery` that produced it — echoed back so the
            output is self-describing and replayable.
        cells: Net exposure per ``(entity-group, currency, class, bucket)``.
        residual_cross_exposures: Group-level roll-up of the §1.5(1) residuals.
            **Reported unprompted**, alongside the nets, never buried.
        unresolved_judgments: Rows carrying a judgment field with no human
            assertion behind it (`ic_long_term_investment_nature`, a JUDGMENT
            monetary classification, a `probability_tier` with no asserter).
            Surfaced rather than defaulted — the system supplies evidence and a
            named human asserts (§4.5, §4.9).
        excluded_exposure_ids: Rows that entered the run but contributed to no
            cell, with their reason available on the owning cell's netting
            result.
        schedule: The bucket ladder used.
        entity_registry_ref: Content address of the entity structure the run
            resolved functional currencies against, for replay.
    """

    query: ExposureQuery
    cells: tuple[NetExposure, ...]
    residual_cross_exposures: tuple[ResidualCrossExposure, ...] = ()
    unresolved_judgments: tuple[str, ...] = ()
    excluded_exposure_ids: tuple[str, ...] = ()
    schedule: BucketSchedule | None = None
    entity_registry_ref: str | None = None

    def cell(
        self, currency: Currency, exposure_class: ExposureClass, bucket_label: str
    ) -> NetExposure | None:
        """Look up one cell, or `None` if the run produced no such cell.

        Raises:
            NotImplementedError: not yet implemented.
        """
        raise NotImplementedError


def select_in_force(
    exposures: Sequence[Exposure],
    query: ExposureQuery,
) -> tuple[Exposure, ...]:
    """Bitemporal row selection.

    For each `exposure_id`, take the row with the greatest `recorded_at` that is
    ``<= query.known_as_of`` (all rows if `known_as_of` is `None`), among rows
    whose `as_of_date` is in force at `query.as_of`.

    Never mutates or drops history — selection is a read over an append-only
    set.

    Raises:
        NotImplementedError: not yet implemented.
    """
    raise NotImplementedError


def compute_net_exposure(
    exposures: Sequence[Exposure],
    registry: EntityRegistry,
    schedule: BucketSchedule,
    query: ExposureQuery,
) -> tuple[NetExposure, ...]:
    """Net exposure per ``(entity-group, currency, class, bucket)``.

    Pipeline, in order:

    1. :func:`select_in_force` — bitemporal row selection.
    2. Drop non-monetary items (§1.7); deferred revenue is non-monetary.
    3. Resolve each holding entity's functional currency **as of**
       `query.as_of`, and drop rows whose transaction currency equals it — those
       are not exposures (§1.2).
    4. Bucket by **value date** under Modified Following (§1.8).
    5. Net within each five-part netting key, applying the §1.5 prohibitions
       (`covenant.exposure.netting.may_net`).
    6. Compute residual cross-exposures, netting efficiency, roll risk.

    Aggregation to the group is step 6's roll-up of step 5's entity-level
    results — never a re-derivation from consolidated balances.

    Raises:
        NotImplementedError: not yet implemented.
    """
    raise NotImplementedError


def compute_exposure_report(
    exposures: Sequence[Exposure],
    registry: EntityRegistry,
    schedule: BucketSchedule,
    query: ExposureQuery,
) -> ExposureReport:
    """Run the full exposure computation and assemble the report.

    Raises:
        NotImplementedError: not yet implemented.
    """
    raise NotImplementedError
