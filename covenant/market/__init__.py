"""Market data: conventions, calendars, and immutable content-addressed snapshots.

Nothing in this package reads live market data or the wall clock. Rates enter
the system only as a `MarketSnapshot` whose `snapshot_id` is the sha256 of its
canonical serialization; conventions and calendars are configuration objects
that are recorded into provenance so a decision replays against the data *and*
the conventions that were in force when it was made.

Every rate and money value is `Decimal`. Never `float`.
"""

from __future__ import annotations

__all__: list[str] = []
