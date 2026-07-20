"""Tenor bucketing and the roll-risk metric.

Domain spec §1.8.

Conventions this module commits to (practice varies — state yours):

* **Bucket by value date, never trade date.** Bucketing on trade date is
  domain-spec §2.10 error #5 in a different costume.
* Buckets are **half-open intervals** ``[start, end)``. No exposure lands in two
  buckets and none falls between them.
* Monthly ``M1``–``M12`` aligned to the **fiscal** calendar — which matters for
  4-4-5 calendars, and is why bucket boundaries come from a
  :class:`FiscalCalendar` rather than from calendar-month arithmetic.
  Quarterly ``M13``–``M24``; annual beyond.
* Within a bucket, exposure collapses onto **one hedge value date** —
  month-end (more common for corporates) or IMM (3rd Wednesday of Mar / Jun /
  Sep / Dec). Configurable, declared, never implicit.
* Non-business value dates roll under **Modified Following** *before* bucketing,
  so a value date that rolls across a month boundary lands in the bucket it
  actually settles in.

## Roll risk

Collapsing a bucket onto one hedge date is lossy, and the loss has a name.
Per bucket, the **roll-risk metric** is the notional-weighted average number of
days between the exposures' value dates and the bucket's hedge value date::

    roll_risk_days = sum(w_i * |value_date_i - hedge_value_date|) / sum(w_i)

Flag above a threshold (~15 days by default). That gap is **unhedged carry**,
and it can break critical-terms-match (§4.7 condition 3 requires the derivative
maturity to fall within the same 31-day period or fiscal month as the forecast
transaction). Reporting it unprompted is the point: it says the bucketing is
known to be lossy.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from enum import Enum
from typing import Sequence

from covenant.exposure.model import Exposure

__all__ = [
    "BucketGranularity",
    "HedgeDateConvention",
    "FiscalCalendar",
    "TenorBucket",
    "BucketSchedule",
    "RollRisk",
    "DEFAULT_ROLL_RISK_THRESHOLD_DAYS",
    "build_bucket_schedule",
    "bucket_for",
    "hedge_value_date_for",
    "roll_risk",
]


class BucketGranularity(Enum):
    """Bucket width by horizon (§1.8)."""

    MONTHLY = "MONTHLY"
    """M1–M12, aligned to the fiscal calendar."""

    QUARTERLY = "QUARTERLY"
    """M13–M24."""

    ANNUAL = "ANNUAL"
    """Beyond M24."""


class HedgeDateConvention(Enum):
    """Which single date a bucket's exposures collapse onto."""

    MONTH_END = "MONTH_END"
    """Last business day of the bucket's fiscal month. More common for
    corporates."""

    IMM = "IMM"
    """Third Wednesday of Mar / Jun / Sep / Dec."""


@dataclass(frozen=True)
class FiscalCalendar:
    """Fiscal period boundaries for a group.

    Bucket edges come from here, not from calendar-month arithmetic, so that
    4-4-5 and 52/53-week calendars bucket correctly. The calendar is data, and
    it is recorded into provenance: a decision replayed a year later must bucket
    against the fiscal calendar that was in force when it was made.

    Attributes:
        fiscal_calendar_id: Stable identifier, referenced by
            :class:`covenant.exposure.entities.Group`.
        period_starts: Ascending inclusive start dates of each fiscal period.
            The final period ends at `horizon_end`.
        horizon_end: Exclusive end of the last defined period.
    """

    fiscal_calendar_id: str
    period_starts: tuple[date, ...]
    horizon_end: date


@dataclass(frozen=True)
class TenorBucket:
    """One half-open bucket ``[start, end)``.

    Attributes:
        label: Bucket label, e.g. ``"M1"``, ``"M13"``, ``"Y3"``.
        start: Inclusive start date.
        end: **Exclusive** end date. Half-open by construction so buckets
            neither overlap nor gap.
        granularity: Monthly, quarterly, or annual.
        hedge_value_date: The single value date exposures in this bucket collapse
            onto, already rolled onto a good business day.
    """

    label: str
    start: date
    end: date
    granularity: BucketGranularity
    hedge_value_date: date


@dataclass(frozen=True)
class BucketSchedule:
    """The full ordered ladder of buckets for one run.

    Attributes:
        as_of: The date the ladder is anchored to.
        buckets: Ascending, contiguous, non-overlapping.
        hedge_date_convention: Which convention produced each bucket's
            `hedge_value_date`.
        fiscal_calendar_id: The calendar the boundaries came from.
    """

    as_of: date
    buckets: tuple[TenorBucket, ...]
    hedge_date_convention: HedgeDateConvention
    fiscal_calendar_id: str


DEFAULT_ROLL_RISK_THRESHOLD_DAYS: int = 15
"""Default flag threshold for :class:`RollRisk` (§1.8, "~15 days").

A default, not a rule — it is configurable policy. Above it, the collapse onto a
single hedge date represents material unhedged carry and may break
critical-terms-match.
"""


@dataclass(frozen=True)
class RollRisk:
    """Roll-risk measurement for one bucket.

    Attributes:
        bucket_label: The bucket measured.
        weighted_avg_gap_days: Notional-weighted mean absolute days between the
            exposures' value dates and the bucket's hedge value date. `Decimal`,
            never `float`.
        max_gap_days: Largest single gap in the bucket — the weighted mean can
            look benign while one large-tenor position sits far from the hedge
            date.
        total_notional: Weighting denominator, in the aggregation currency.
        threshold_days: Threshold this measurement was evaluated against.
        flagged: `weighted_avg_gap_days > threshold_days`.
        rationale: Human-readable statement of what the gap represents —
            unhedged carry, and a possible critical-terms-match break.
    """

    bucket_label: str
    weighted_avg_gap_days: Decimal
    max_gap_days: int
    total_notional: Decimal
    threshold_days: int
    flagged: bool
    rationale: str = ""


def build_bucket_schedule(
    as_of: date,
    calendar: FiscalCalendar,
    hedge_date_convention: HedgeDateConvention,
) -> BucketSchedule:
    """Construct the M1–M12 monthly / M13–M24 quarterly / annual ladder.

    Boundaries come from `calendar`, so 4-4-5 groups bucket on their own period
    edges. Buckets are half-open and contiguous.

    Raises:
        NotImplementedError: not yet implemented.
    """
    raise NotImplementedError


def bucket_for(
    exposure: Exposure,
    schedule: BucketSchedule,
) -> TenorBucket:
    """The bucket an exposure falls into.

    Uses the exposure's **value date** (or, for a FORECAST row, its forecast
    period), already rolled under Modified Following. Never the trade date.

    Raises:
        LookupError: if the date falls outside the schedule horizon — an
            exposure past the ladder must surface, not be clamped into the last
            bucket.
        NotImplementedError: not yet implemented.
    """
    raise NotImplementedError


def hedge_value_date_for(
    bucket: TenorBucket,
    convention: HedgeDateConvention,
) -> date:
    """The single value date a bucket's exposures collapse onto.

    Month-end resolves to the last business day of the bucket's fiscal month;
    IMM to the third Wednesday of the quarter month. Both are then rolled onto a
    good business day.

    Raises:
        NotImplementedError: gated behind M0 — this is value-date logic.
    """
    raise NotImplementedError("M0 gate: value-date logic not yet implemented")


def roll_risk(
    exposures: Sequence[Exposure],
    bucket: TenorBucket,
    threshold_days: int = DEFAULT_ROLL_RISK_THRESHOLD_DAYS,
) -> RollRisk:
    """Notional-weighted average day gap between exposures and the hedge date.

    ``sum(w_i * |value_date_i - hedge_value_date|) / sum(w_i)``, weights being
    notional. Computed in `Decimal`.

    Raises:
        NotImplementedError: not yet implemented.
    """
    raise NotImplementedError
