"""Exposure: entities, exposure rows, netting, bucketing, and the net-exposure engine.

The one thing to hold onto before reading anything else in this package::

    exposure(entity e, currency c) != 0   <=>   c != functional_ccy(e, as_of)

Exposure is defined relative to **that entity's** functional currency — which is
temporal — and group exposure is the **aggregation of entity-level
functional-currency exposures**, never a currency ledger of the consolidated
balance sheet. Getting that backwards is the most common architectural error in
the category, and every module here is shaped to make it hard to commit.

Rows are bitemporal (`as_of_date` + `recorded_at`) and append-only. Amounts are
`Decimal`. Judgment fields carry human assertions, not computed booleans.
"""

from __future__ import annotations

__all__: list[str] = []
