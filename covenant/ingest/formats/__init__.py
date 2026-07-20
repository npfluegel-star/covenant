"""One module per wire format, each implementing `normalize.StatementParser`.

The four formats are not arbitrary: between them they cover essentially every
way a corporate treasury actually receives balance and transaction data.

* `camt053` — ISO 20022 XML, the modern European/global standard.
* `mt940` — SWIFT tag-based text, the incumbent everything still speaks.
* `bai2` — US bank cash-management flat file.
* `erp_csv` — AR/AP open-item extract from the ERP, the forward-looking half.

**Structure is real; content is synthetic.** Every parser targets the published
structure of its format, tag for tag and code for code. The fixtures contain
invented entities, counterparties, and amounts. This split is deliberate and it
is the credibility test for the connectivity layer: a treasurer glancing at a
fixture must recognise the file, and nothing in the repo may be mistaken for
real bank data.

Registration is explicit rather than magic — `default_parsers()` returns the
built-in set in sniff order, and callers may pass their own sequence.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from covenant.ingest.normalize import StatementParser

__all__ = ["default_parsers"]


def default_parsers() -> tuple[StatementParser, ...]:
    """The built-in parsers, ordered most- to least-structurally-distinctive.

    Order matters only for the ambiguous tail: camt.053 and BAI2 are
    unmistakable, MT940 nearly so, and free-form CSV is the one format that can
    plausibly claim bytes belonging to something else, so it sniffs last.
    """
    raise NotImplementedError
