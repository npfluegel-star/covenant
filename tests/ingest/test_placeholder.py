"""M1 · Ingest + normalize — camt.053, MT940, BAI2, ERP AR/AP CSV, one sandbox adapter.

M1 exit gate: a real-shaped camt.053 becomes correct normalized records against
hand-checked fixtures. Synthetic *content*, real *structure* — a toy schema proves
nothing about whether the parser survives a bank file.
"""

from __future__ import annotations

import pytest


@pytest.mark.skip(reason="M1: camt053.py not landed — this is the M1 exit gate")
def test_real_shaped_camt053_normalizes_against_hand_checked_fixtures() -> None:
    """ISO 20022 camt.053: statement -> normalized records, field by field.

    The fixture is real in structure (namespaces, nesting, entry/transaction details,
    credit-debit indicators, multi-currency balances) and synthetic only in content.
    """


@pytest.mark.skip(reason="M1: mt940.py not landed")
def test_mt940_statement_parses_including_continuation_lines() -> None:
    """:61:/:86: pairing, continuation lines, and the D/C indicator.

    Sign conventions are the trap: a mis-signed :61: silently inverts an exposure.
    """


@pytest.mark.skip(reason="M1: bai2.py not landed")
def test_bai2_record_hierarchy_parses() -> None:
    """01/02/03/16/49/98/99 record hierarchy, with continuation (88) records.

    Amounts are implied-decimal integers in BAI2 — the normalizer must place the decimal
    from the currency, not assume two places.
    """


@pytest.mark.skip(reason="M1: erp_csv.py not landed")
def test_erp_ar_ap_csv_normalizes_with_entity_and_currency_resolution() -> None:
    """AR/AP rows carry the entity, which is what makes them exposures at all.

    A row without a resolvable entity must be rejected, not defaulted — defaulting the
    entity defaults the functional currency, which silently invents or erases exposure.
    """


@pytest.mark.skip(reason="M1: adapters/modern_treasury.py not landed — proves the layer is pluggable")
def test_sandbox_api_adapter_produces_the_same_normalized_shape_as_files() -> None:
    """The adapter seam: file formats and API adapters converge on one normalized record.

    Runs against recorded fixtures, never a live endpoint — no test may require a
    credential of any kind.
    """


@pytest.mark.skip(reason="M1: normalize.py not landed")
def test_malformed_input_is_rejected_not_partially_ingested() -> None:
    """Fail-closed at the boundary too.

    A truncated or schema-invalid file yields a hard rejection with a located error.
    Half-ingesting a statement produces a wrong exposure, which is worse than none.
    """
