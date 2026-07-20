"""MT940 — SWIFT *Customer Statement Message*.

**What the format actually is.** A tag-based flat text message, descended from
telex, that banks have sent as the end-of-day account statement for decades. It
is the incumbent: even banks that offer camt.053 still send MT940, and any
treasury system that cannot read it is not deployable. It carries far less
structure than camt.053 — counterparty identity usually exists only as free
text inside `:86:`, in a layout each bank invents for itself.

Structure the parser targets (one message per account/statement, tags in order)::

    :20:   Transaction reference number
    :21:   Related reference                     (optional)
    :25:   Account identification                bank-specific, often "BANK/IBAN"
    :28C:  Statement number / sequence number    gap detection lives here
    :60F:  Opening booked balance                C/D + YYMMDD + CCY + amount
    :60M:  Intermediate opening balance          (continued statements)
    :61:   Statement line                        repeating — the transactions
    :86:   Information to account owner          repeating — free text for the
                                                 *preceding* :61:, or statement
                                                 level if it follows :62:
    :62F:  Closing booked balance
    :62M:  Intermediate closing balance
    :64:   Closing available balance             (optional)
    :65:   Forward available balance             (optional, repeating)
    :86:   Statement-level information           (optional)

`:61:` subfield layout, which is where the parsing difficulty concentrates::

    6!n      value date              YYMMDD
    [4!n]    booking date            MMDD — year is *inferred* from value date
    2a       debit/credit mark       C | D | RC | RD  (RC/RD = reversals)
    [1!a]    funds code / 3rd ccy digit
    15d      amount                  decimal COMMA, not point
    1!a3!c   transaction type id     e.g. NTRF, NMSC, NCHK
    16x      reference for account owner
    [//16x]  bank reference          on the same line, after "//"
    [34x]    supplementary details   on a continuation line

The traps, each of which is a real bug in the wild:

* **The decimal separator is a comma.** ``1234,56`` is the amount. Feeding that
  to `Decimal` unchanged raises; feeding a locale-naive replacement to `float`
  loses money. Parse to `Decimal` via explicit separator handling.
* **The booking date has no year.** ``MMDD`` only. The year comes from the value
  date and must be rolled across a year boundary: value date 20 Jan, booking
  date 30 Dec means the *previous* year. Getting this wrong silently shifts a
  transaction 12 months in a cash forecast.
* **Two-digit years.** ``YYMMDD`` needs a pivot; the message has no century.
* **`RC` / `RD` are reversals**, not credits and debits. Treating ``RC`` as a
  credit inverts the entry.
* **`:86:` is free text with no agreed layout.** Some banks embed a structured
  ``?20?`` / ``?21?`` subfield scheme (the German convention), some do not. The
  parser preserves the raw text always and attempts structured extraction only
  behind an explicit per-bank profile — never by guessing.
* **`:60M:`/`:62M:` mean the statement is continued** across messages. Treating
  an ``M`` balance as final produces a wrong closing balance and a spurious
  reconciliation failure.
* **Lines wrap at 65 characters** with continuation lines that must be joined
  before field extraction.

Content in fixtures is synthetic; the tag structure above is real.

**No tag parsing is implemented here** — typed skeleton only.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from covenant.ingest.normalize import NormalizationResult, SourceRef

__all__ = ["MT940Parser", "MT940_TAGS"]

MT940_TAGS: tuple[str, ...] = (
    "20", "21", "25", "28C", "60F", "60M", "61", "86", "62F", "62M", "64", "65",
)
"""Tags this parser recognises, in canonical message order."""


@dataclass(frozen=True, slots=True)
class MT940Parser:
    """`StatementParser` for SWIFT MT940 customer statement messages.

    `bank_profile` selects an optional per-bank interpretation of the `:86:`
    narrative. It is explicit and opt-in: an unrecognised profile is an error,
    and with no profile the narrative is preserved verbatim and nothing is
    inferred from it. Guessing a bank's `:86:` convention produces confidently
    wrong counterparty attribution, which is worse than no attribution.

    `century_pivot` resolves the two-digit year in `:60F:`/`:61:`: values below
    the pivot are 20xx, at or above are 19xx.
    """

    bank_profile: str | None = None
    century_pivot: int = 80
    strict_balance_check: bool = True

    format_id: str = "mt940"
    parser_version: str = "0.1.0"
    media_types: tuple[str, ...] = ("text/plain",)

    def sniff(self, payload: bytes, *, filename: str | None = None) -> bool:
        """True when the payload opens with an MT940 tag block.

        Looks for a `:20:` reference tag followed by the `:25:`/`:28C:` account
        and sequence tags — the combination that distinguishes MT940 from its
        siblings MT942 (interim) and MT950 (statement to a bank).
        """
        raise NotImplementedError

    def parse(self, payload: bytes, *, source: SourceRef) -> NormalizationResult:
        """Parse one or more MT940 messages into normalized statements.

        A file commonly contains many messages concatenated. Continuation
        statements (`:60M:`/`:62M:`) are stitched by `:28C:` sequence, and a gap
        in that sequence is a `WARNING` issue — a missing page means the
        statement is incomplete, and silently reconciling around it hides real
        missing cash.
        """
        raise NotImplementedError

    def parse_amount(self, text: str) -> object:
        """Parse an MT940 amount field (``1234,56``) into a `Decimal`.

        Comma is the decimal separator. There are no thousands separators. The
        implementation must go text → `Decimal` directly and never through
        `float`.
        """
        raise NotImplementedError

    def resolve_booking_date(self, value_date_text: str, booking_mmdd: str | None) -> object:
        """Resolve the year-less `MMDD` booking date against the value date.

        Must handle the year boundary in both directions: a December booking
        date with a January value date belongs to the prior year, and the
        reverse case occurs with post-dated entries.
        """
        raise NotImplementedError
