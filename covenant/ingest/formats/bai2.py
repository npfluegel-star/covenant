"""BAI2 — Bank Administration Institute cash-management balance reporting.

**What the format actually is.** A comma-delimited flat file, defined by the
Bank Administration Institute, that US banks use for cash-management reporting.
It is the American counterpart to MT940 and the format most US treasuries
actually receive. Its distinguishing feature is the **type code**: a three-digit
number that classifies every balance and every transaction, so unlike MT940 the
classification is structured — but the code set is large (several hundred
codes), partly bank-extended, and the same economic event has different codes at
different banks.

Structure the parser targets — a strict record hierarchy, each line beginning
with a two-digit record code::

    01  File Header          sender/receiver id, file creation date & time, file id
    02  Group Header         ultimate receiver, originator, as-of date, as-of time,
                             currency, as-of-date modifier
    03  Account Identifier   customer account number, currency, then repeating
                             (type-code, amount, item-count, funds-type) tuples
                             carrying the *summary* balances
    16  Transaction Detail   type code, amount, funds type, bank ref, customer ref,
                             free text
    49  Account Trailer      account control total, record count
    88  Continuation         continues the immediately preceding record
    98  Group Trailer        group control total, account count, record count
    99  File Trailer         file control total, group count, record count

Type-code bands, which is the structure that makes the codes readable::

    001–099   status / summary balances (e.g. 010 opening ledger,
              015 closing ledger, 040 opening available, 045 closing available)
    100–399   credits   (e.g. 108 lockbox deposit, 195 incoming money transfer)
    400–699   debits    (e.g. 475 check paid, 495 outgoing money transfer)
    700–799   loan-related
    900–999   custom / bank-defined — these are the ones that vary per bank

The traps:

* **Amounts are implied-decimal integers in the account currency's minor unit.**
  ``12345`` in a USD account is 123.45, not 12,345. The exponent is *currency
  dependent*: JPY has no minor unit, so ``12345`` in a JPY account is 12,345.
  Applying a fixed divide-by-100 is a 100× error on JPY, which is exactly the
  kind of confidently wrong number this project exists to prevent. The scale
  must come from the account's currency, and an unknown currency is an `ERROR`,
  never a default of 2.
* **Direction is in the type code, not a sign or an indicator.** The 100–399 /
  400–699 bands decide credit vs debit. An unrecognised code therefore has
  *unknown direction* and must produce an issue, not a guess.
* **`88` continuation records carry payload**, not just wrapped text: fields
  continue across the record boundary mid-tuple. Joining naively on commas after
  concatenation is correct only if the join happens before field splitting.
* **Control totals are load-bearing.** `49`, `98`, and `99` carry checksums over
  amounts and record counts. They are the format's own integrity check and are
  verified, not skipped — a mismatch means the parse or the delivery is wrong.
* **Funds type can be a compound field** (``S`` with immediate/one-day/two-day
  availability amounts, or ``D`` with a distribution list), which changes how
  many comma-delimited fields the record has. Positional parsing that assumes a
  fixed field count breaks on these.
* **Record terminators**: fields end with ``,`` and records with ``/``; text
  fields may contain commas after the terminating slash.

Content in fixtures is synthetic; the record structure and code bands above are
real.

**No record parsing is implemented here** — typed skeleton only.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from covenant.ingest.normalize import NormalizationResult, SourceRef

__all__ = ["BAI2Parser", "RECORD_CODES"]

RECORD_CODES: dict[str, str] = {
    "01": "file_header",
    "02": "group_header",
    "03": "account_identifier",
    "16": "transaction_detail",
    "49": "account_trailer",
    "88": "continuation",
    "98": "group_trailer",
    "99": "file_trailer",
}
"""The BAI2 record codes, mapped to readable names."""


@dataclass(frozen=True, slots=True)
class BAI2Parser:
    """`StatementParser` for BAI2 cash-management files.

    `type_code_map` supplies the bank-specific meaning of custom (900–999) type
    codes and any overrides. It is injected rather than embedded because the
    custom band genuinely differs per bank, and a shipped guess would be wrong
    for every bank but one.

    `verify_control_totals` defaults on: the `49`/`98`/`99` trailers are the
    format's own integrity check and a mismatch means the file or the parse is
    wrong. Turning it off should require a stated reason.
    """

    type_code_map: dict[str, str] | None = None
    verify_control_totals: bool = True

    format_id: str = "bai2"
    parser_version: str = "0.1.0"
    media_types: tuple[str, ...] = ("text/plain",)

    def sniff(self, payload: bytes, *, filename: str | None = None) -> bool:
        """True when the first record is a `01` file header in BAI2 field shape.

        A leading ``01,`` alone is a weak signal — plenty of CSVs start that way
        — so the sniff also checks that the header's field count and the
        date/time field shapes are consistent with the spec.
        """
        raise NotImplementedError

    def parse(self, payload: bytes, *, source: SourceRef) -> NormalizationResult:
        """Parse a BAI2 file into statements, summary balances, and transactions.

        One `NormalizedStatement` per `03` account record. Unknown type codes,
        control-total mismatches, and unresolvable currencies become
        `NormalizationIssue` entries.
        """
        raise NotImplementedError

    def minor_unit_scale(self, currency: str) -> int:
        """Number of implied decimal places for `currency` (ISO 4217 exponent).

        USD → 2, JPY → 0, KWD → 3. Raises for an unknown currency rather than
        defaulting to 2 — a default here is a silent 100× error on JPY amounts.
        """
        raise NotImplementedError

    def classify_type_code(self, code: str) -> tuple[str, str] | None:
        """Map a BAI2 type code to (`kind`, direction) or None if unrecognised.

        `kind` is ``"balance"`` or ``"transaction"``; direction is
        ``"credit"`` / ``"debit"`` and is meaningless for balances. Consults
        `type_code_map` before the built-in bands. Returning None is correct and
        expected for custom codes — the caller raises an issue, never a guess.
        """
        raise NotImplementedError
