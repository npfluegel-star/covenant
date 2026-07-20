"""Canonical records and the format-agnostic normalization entry point.

Every wire format collapses into the records defined here. Downstream code
(`covenant.exposure`) is written against these types alone and never against
camt.053 or BAI2 vocabulary — that is the whole point of the layer.

Design notes that are load-bearing:

* **`Decimal` for every monetary amount, never `float`.** Amounts are parsed
  from the file's own decimal text and are never routed through binary floating
  point on the way in. A parser that does `Decimal(float(x))` has already lost
  the value.
* **Magnitude plus indicator, not a signed number.** Bank formats state a
  positive magnitude and a separate credit/debit indicator (camt.053 `CdtDbtInd`,
  MT940 `C`/`D`, BAI2 type codes). Normalizing to a signed amount at parse time
  bakes in a sign convention that is wrong for at least one of the four formats,
  so the indicator is preserved and `signed_amount()` applies the convention in
  exactly one place.
* **No interpretation.** Ingest does not decide whether an amount is an
  *exposure* — that depends on the owning entity's functional currency, which
  lives in `covenant.exposure`. Ingest also does no FX math of any kind.
* **Provenance travels with the data.** Every record carries a `SourceRef` with
  the content hash of the bytes it came from, so an exposure figure in the demo
  can be traced back to a specific file without re-reading it.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Protocol, runtime_checkable

__all__ = [
    "AccountRef",
    "BalanceKind",
    "BalanceRecord",
    "CreditDebit",
    "ExposureDirection",
    "IssueSeverity",
    "NormalizationIssue",
    "NormalizationResult",
    "NormalizedStatement",
    "OpenItemRecord",
    "SourceRef",
    "StatementParser",
    "TransactionRecord",
    "normalize",
    "merge_results",
]


# --------------------------------------------------------------------------
# Small vocabularies
# --------------------------------------------------------------------------


class CreditDebit(StrEnum):
    """Direction of an amount as the source file states it.

    `CREDIT` increases the account balance from the account holder's point of
    view; `DEBIT` decreases it. Kept separate from the magnitude so that no
    parser has to guess a sign convention.
    """

    CREDIT = "credit"
    DEBIT = "debit"


class BalanceKind(StrEnum):
    """Which balance a `BalanceRecord` reports.

    Deliberately mirrors the intersection of the four formats rather than any
    one of them: camt.053 `OPBD`/`CLBD`/`CLAV`/`ITBD`, MT940 `:60F:`/`:62F:`/
    `:64:`/`:65:`, BAI2 status/summary type codes.
    """

    OPENING_BOOKED = "opening_booked"
    CLOSING_BOOKED = "closing_booked"
    CLOSING_AVAILABLE = "closing_available"
    FORWARD_AVAILABLE = "forward_available"
    INTERIM_BOOKED = "interim_booked"


class ExposureDirection(StrEnum):
    """Which way an ERP open item points.

    `RECEIVABLE` — the entity is owed the amount (AR).
    `PAYABLE` — the entity owes the amount (AP).
    """

    RECEIVABLE = "receivable"
    PAYABLE = "payable"


class IssueSeverity(StrEnum):
    """How a normalization issue should be treated.

    `ERROR` means the affected record was dropped and the result is incomplete;
    a caller that ignores errors is silently under-reporting exposure, which is
    the failure mode this enum exists to make loud.
    """

    INFO = "info"
    WARNING = "warning"
    ERROR = "error"


# --------------------------------------------------------------------------
# Provenance
# --------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class SourceRef:
    """Where a batch of records came from, and what exactly it was.

    `content_sha256` is over the raw bytes as received, before any decoding or
    whitespace handling, so that re-parsing the same file is verifiable and two
    deliveries of the same statement deduplicate exactly.
    """

    adapter_id: str
    """Adapter that produced the bytes, e.g. ``files`` or ``modern_treasury``."""

    format_id: str
    """Format module that parsed them, e.g. ``camt053`` or ``bai2``."""

    uri: str
    """Stable locator: a file path, or an API resource identifier."""

    content_sha256: str
    """Hex SHA-256 of the raw bytes as received."""

    byte_length: int

    retrieved_at: datetime
    """When the bytes were obtained. Never used by any rule; provenance only."""

    parser_version: str
    """Version of the format module that produced the records."""

    extra: Mapping[str, str] = field(default_factory=dict)
    """Adapter-specific breadcrumbs (API page cursor, mtime, delivery id)."""


@dataclass(frozen=True, slots=True)
class AccountRef:
    """Identity of the bank account a statement or transaction belongs to.

    All identifier fields are optional because no single one is present in all
    four formats: camt.053 carries an IBAN and BIC, MT940 a free-form
    ``:25:`` account line, BAI2 a bank-assigned account number under a routing
    number. `account_key` is the normalized join key the exposure engine uses;
    how it is derived is a normalization decision, not a format decision.
    """

    account_key: str
    """Canonical, stable key for this account across formats and deliveries."""

    currency: str
    """ISO 4217 alphabetic code, uppercase."""

    owner_entity_id: str | None = None
    """Legal entity that owns the account. Required before exposure can be
    computed at all — exposure is defined relative to the *entity's* functional
    currency — but it is frequently absent from the file and supplied by
    configuration, so it is optional here."""

    iban: str | None = None
    bban: str | None = None
    account_number: str | None = None
    bank_id: str | None = None
    """BIC, routing number, or other bank identifier as stated."""

    account_name: str | None = None


# --------------------------------------------------------------------------
# Canonical records
# --------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class BalanceRecord:
    """A single stated balance on an account at a point in time."""

    account: AccountRef
    kind: BalanceKind
    amount: Decimal
    """Non-negative magnitude. Direction lives in `credit_debit`."""
    currency: str
    credit_debit: CreditDebit
    as_of_date: date
    source: SourceRef

    def signed_amount(self) -> Decimal:
        """Amount signed from the account holder's perspective.

        Credit positive, debit negative. The single place the sign convention
        is applied; parsers must not pre-sign amounts.
        """
        raise NotImplementedError


@dataclass(frozen=True, slots=True)
class TransactionRecord:
    """One booked entry on a bank statement.

    The field set is the intersection of what the four formats actually carry,
    plus the reference fields that make reconciliation possible. Anything a
    format provides that does not fit is preserved verbatim in `raw` rather
    than dropped, because a treasurer will ask about it.
    """

    transaction_id: str
    """Stable within (source, account): derived from the bank's own reference
    when there is one, and from a deterministic hash of the entry otherwise.
    Never a random UUID — re-ingesting the same file must produce the same id."""

    account: AccountRef
    amount: Decimal
    """Non-negative magnitude in `currency`."""
    currency: str
    credit_debit: CreditDebit

    booking_date: date
    """When the bank booked the entry."""
    value_date: date | None
    """When value is given. Distinct from booking date and the one that matters
    for cash forecasting."""

    bank_reference: str | None = None
    """The bank's own reference for the entry (camt ``AcctSvcrRef``, MT940
    ``//`` reference, BAI2 bank reference field)."""
    end_to_end_id: str | None = None
    """Originator-supplied reference that survives the payment chain."""

    counterparty_name: str | None = None
    counterparty_account: str | None = None

    bank_transaction_code: str | None = None
    """Format-native classification, unmapped: camt.053 ISO domain/family/
    subfamily triple, MT940 transaction type identification code, BAI2 type
    code. Deliberately not translated into a common taxonomy — the mapping is
    bank-specific and guessing it is worse than leaving it visible."""

    description: str | None = None
    """Human-readable narrative, concatenated from the format's free-text
    fields in file order."""

    source: SourceRef | None = None
    raw: Mapping[str, str] = field(default_factory=dict)
    """Verbatim format-native fields that have no canonical home."""

    def signed_amount(self) -> Decimal:
        """Amount signed from the account holder's perspective (credit positive)."""
        raise NotImplementedError


@dataclass(frozen=True, slots=True)
class OpenItemRecord:
    """An open AR or AP item from an ERP extract.

    This is the forward-looking half of the exposure picture: bank statements
    say what has settled, open items say what is contracted and outstanding.
    Both normalize into this package; the exposure engine combines them.

    Note what is *absent*: any judgment about whether the item is "highly
    probable" of occurring. That is an asserted human claim (see the assertion
    object in CLAUDE.md), never a field ingest fills in.
    """

    item_id: str
    entity_id: str
    """Legal entity carrying the item. Exposure is relative to *this* entity's
    functional currency, not to any group reporting currency."""

    direction: ExposureDirection
    currency: str
    amount: Decimal
    """Non-negative outstanding magnitude in `currency`. Direction is carried
    by `direction`, not by the sign."""

    document_date: date
    due_date: date | None
    counterparty_id: str | None = None
    counterparty_name: str | None = None
    document_type: str | None = None
    """ERP-native document type (invoice, credit memo, down payment)."""
    document_reference: str | None = None

    original_amount: Decimal | None = None
    """Full document amount when the item is partially settled."""

    source: SourceRef | None = None
    raw: Mapping[str, str] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class NormalizedStatement:
    """One account statement: its period, its balances, and its entries."""

    statement_id: str
    account: AccountRef
    currency: str
    from_datetime: datetime | None
    to_datetime: datetime | None
    sequence_number: str | None
    """Statement/page sequence as stated, used to detect delivery gaps."""

    balances: tuple[BalanceRecord, ...]
    transactions: tuple[TransactionRecord, ...]
    source: SourceRef

    def check_internal_consistency(self) -> tuple[NormalizationIssue, ...]:
        """Assert opening + sum(entries) == closing, and report deviations.

        This is the cheapest real correctness check available in ingest and the
        one that catches most parser bugs (dropped continuation lines, sign
        inversions, missed decimal-comma handling). It is arithmetic on stated
        amounts in a single currency — no FX, so it is allowed pre-M0.
        """
        raise NotImplementedError


@dataclass(frozen=True, slots=True)
class NormalizationIssue:
    """Something the parser could not handle cleanly.

    Issues are data, not exceptions: a 4,000-line statement with one malformed
    entry should yield 3,999 records plus one `ERROR` issue, not nothing.
    """

    code: str
    """Stable machine code, e.g. ``unbalanced_statement``, ``unknown_type_code``."""
    severity: IssueSeverity
    message: str
    locator: str | None = None
    """Where in the source: XPath, MT940 tag + occurrence, BAI2 line number,
    CSV row number."""
    source: SourceRef | None = None


@dataclass(frozen=True, slots=True)
class NormalizationResult:
    """Everything one parse produced, including what it could not parse."""

    statements: tuple[NormalizedStatement, ...] = ()
    open_items: tuple[OpenItemRecord, ...] = ()
    issues: tuple[NormalizationIssue, ...] = ()
    sources: tuple[SourceRef, ...] = ()

    @property
    def ok(self) -> bool:
        """True when no `ERROR`-severity issue was recorded."""
        raise NotImplementedError

    def transactions(self) -> tuple[TransactionRecord, ...]:
        """All transactions across all statements, in file order."""
        raise NotImplementedError


# --------------------------------------------------------------------------
# The format seam
# --------------------------------------------------------------------------


@runtime_checkable
class StatementParser(Protocol):
    """What every format module implements so `normalize` stays format-agnostic.

    All four format modules in `covenant.ingest.formats` satisfy this protocol,
    including `erp_csv`, which emits `open_items` and no statements. Keeping one
    protocol rather than splitting statement-parsers from item-parsers means a
    caller can hand an arbitrary delivery of mixed files to `normalize()`
    without knowing what is in them.

    Implementations must be:

    * **Pure.** Bytes in, records out. No filesystem, no network, no clock reads
      other than the `retrieved_at` supplied by the adapter in `SourceRef`.
    * **Deterministic.** The same bytes must produce identical records,
      including ids and ordering. Re-ingestion is expected, not exceptional.
    * **Total.** Malformed input yields `NormalizationIssue` entries, not
      exceptions. `parse` may raise only for programmer error.
    """

    format_id: str
    """Short stable identifier recorded in `SourceRef.format_id`."""

    parser_version: str
    """Bumped on any change that can alter output for unchanged input."""

    media_types: tuple[str, ...]
    """Media types this parser claims, for adapter-side routing."""

    def sniff(self, payload: bytes, *, filename: str | None = None) -> bool:
        """Cheap structural test: could this parser plausibly handle `payload`?

        Must inspect structure (root element, leading tag, record code), never
        the file extension alone, and must not raise on arbitrary bytes.
        """
        ...

    def parse(self, payload: bytes, *, source: SourceRef) -> NormalizationResult:
        """Parse `payload` into canonical records.

        `source` is supplied by the adapter and stamped onto every record; the
        parser fills in nothing about provenance itself.
        """
        ...


# --------------------------------------------------------------------------
# Entry points
# --------------------------------------------------------------------------


def normalize(
    payload: bytes,
    *,
    source: SourceRef,
    parsers: Sequence[StatementParser],
    format_id: str | None = None,
) -> NormalizationResult:
    """Normalize one payload using the first parser that claims it.

    When `format_id` is given, that parser is used and a sniff failure is a
    hard `ERROR` issue — an explicitly declared format that does not match is a
    misconfiguration worth surfacing. When it is omitted, parsers are sniffed in
    the order given and the first match wins; no match yields a result whose
    only content is an `unrecognized_format` error.

    Never guesses between two parsers that both claim a payload — ambiguity is
    reported, because silently picking one is how a BAI2 file gets read as a
    fixed-width CSV and produces plausible nonsense.
    """
    raise NotImplementedError


def merge_results(results: Iterable[NormalizationResult]) -> NormalizationResult:
    """Combine per-file results into one, preserving order and all issues.

    Deduplicates statements and transactions that arrive twice — the same
    statement is routinely delivered by both a file drop and an API — keyed on
    (`account_key`, `statement_id`) and on `transaction_id`. Identical content
    hashes dedupe silently; the same id with differing content is a `WARNING`,
    not a silent overwrite.
    """
    raise NotImplementedError
