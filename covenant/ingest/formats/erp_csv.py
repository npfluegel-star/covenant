"""ERP AR/AP open-item CSV — the forward-looking half of the exposure picture.

**What the format actually is.** A delimited extract from the ERP's accounts
receivable and accounts payable sub-ledgers listing *open items*: invoices
issued and not yet collected, invoices received and not yet paid. Unlike the
three bank formats there is no standard — SAP, Oracle, NetSuite, and Workday
each export different column names, date formats, and sign conventions, and
most real extracts are hand-configured on top of that. The format is therefore
defined by a **column mapping profile**, not by a fixed schema.

This is the input that makes exposure forward-looking. Bank statements say what
has already settled; open items say what is contracted and outstanding. A
control plane built on statements alone can only report history.

A representative extract, with the columns that must map to something::

    entity_code, document_no, document_type, partner_id, partner_name,
    currency, open_amount, original_amount, document_date, due_date,
    payment_terms, ar_ap_indicator

The traps, which are all about ambiguity rather than syntax:

* **Sign conventions differ and are frequently inconsistent within one export.**
  Some systems export payables as negatives, some as positives with an
  indicator column, some flip sign on credit memos only. The profile must state
  the convention explicitly; `OpenItemRecord` stores a non-negative magnitude
  plus an explicit `ExposureDirection`, so a mis-stated convention shows up as
  a direction error rather than as quietly netted-away exposure.
* **The entity column is not optional.** Exposure is defined relative to the
  *owning entity's* functional currency, so an item with no resolvable entity
  cannot be classified as an exposure at all. Missing entity is an `ERROR`, not
  a fill-forward.
* **Currency is the document currency, not the entity's functional currency**,
  and not the group reporting currency. Extracts often carry two or three
  amount columns (document, local, group). Only the document currency and
  amount are canonical here; local/group amounts embed the ERP's own FX rate
  and are preserved in `raw` but never used — ingest does no FX math and does
  not adopt someone else's rate.
* **Date formats are locale-dependent** (``01/02/2026`` is ambiguous). The
  profile states the format explicitly; inference is not attempted, because
  guessing wrong shifts a due date by up to eleven months.
* **Decimal separators are locale-dependent** for the same reason, and amounts
  parse text → `Decimal` directly, never through `float`.
* **Partial settlement** means `open_amount` and `original_amount` diverge; the
  open amount is the exposure, the original is context.
* **Credit memos and down payments** are open items with the opposite economic
  direction to their ledger. `document_type` is carried through unmapped so the
  exposure engine can decide, rather than ingest inventing a taxonomy.

Content in fixtures is synthetic; the column shape and the ambiguities above
are real — the profile mechanism exists precisely because the real thing has no
standard.

**No CSV parsing is implemented here** — typed skeleton only.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from covenant.ingest.normalize import NormalizationResult, SourceRef

__all__ = ["ErpCsvParser", "ColumnProfile", "SignConvention"]


@dataclass(frozen=True, slots=True)
class SignConvention:
    """How the source encodes receivable vs payable.

    Exactly one mechanism is used per profile, declared explicitly:

    * `indicator_column` — a column whose value distinguishes AR from AP, with
      the two matching value sets given.
    * `signed_amount` — direction is the sign of the amount column, with
      `payable_is_negative` stating which way round.

    Declaring neither, or both, is a profile error. There is no inference step:
    a sign convention guessed from the data is right until the first month with
    only receivables in it.
    """

    indicator_column: str | None = None
    receivable_values: frozenset[str] = frozenset()
    payable_values: frozenset[str] = frozenset()
    signed_amount: bool = False
    payable_is_negative: bool = True


@dataclass(frozen=True, slots=True)
class ColumnProfile:
    """Mapping from one ERP's export columns to canonical `OpenItemRecord` fields.

    Named profiles (``sap_s4``, ``netsuite``, ``oracle_ebs``) ship as fixtures;
    a customer-specific export supplies its own. Everything about locale and
    convention that cannot be safely inferred is stated here rather than
    guessed at parse time.
    """

    profile_id: str

    entity_column: str
    currency_column: str
    open_amount_column: str
    document_date_column: str

    document_id_column: str | None = None
    document_type_column: str | None = None
    due_date_column: str | None = None
    counterparty_id_column: str | None = None
    counterparty_name_column: str | None = None
    original_amount_column: str | None = None

    sign_convention: SignConvention = field(default_factory=SignConvention)

    date_format: str = "%Y-%m-%d"
    """`strptime` format. Explicit because ``01/02/2026`` is ambiguous and a
    wrong guess moves a due date by up to eleven months."""

    decimal_separator: str = "."
    thousands_separator: str | None = None
    delimiter: str = ","
    encoding: str = "utf-8"

    entity_code_map: dict[str, str] = field(default_factory=dict)
    """Maps the ERP's entity codes to Covenant entity ids. An unmapped code is
    an `ERROR`: an item whose owning entity is unknown cannot be classified as
    an exposure, because exposure is defined relative to that entity's
    functional currency."""

    passthrough_columns: tuple[str, ...] = ()
    """Columns preserved verbatim in `OpenItemRecord.raw` — typically the local
    and group amount columns, which carry the ERP's own FX rate and are
    deliberately *not* used."""


@dataclass(frozen=True, slots=True)
class ErpCsvParser:
    """`StatementParser` for ERP AR/AP open-item extracts.

    Satisfies the same protocol as the three bank formats but emits
    `open_items` and no statements. Keeping one protocol lets a caller hand a
    mixed delivery to `normalize()` without knowing what is in it.

    A profile is required. There is no schema-inference fallback: the failure
    mode of inference here is a silently mis-signed or mis-dated exposure, which
    is worse than refusing to parse.
    """

    profile: ColumnProfile

    format_id: str = "erp_csv"
    parser_version: str = "0.1.0"
    media_types: tuple[str, ...] = ("text/csv",)

    def sniff(self, payload: bytes, *, filename: str | None = None) -> bool:
        """True when the header row contains every column the profile requires.

        Sniffs last of the four parsers: free-form CSV is the one format that
        can plausibly claim bytes belonging to something else.
        """
        raise NotImplementedError

    def parse(self, payload: bytes, *, source: SourceRef) -> NormalizationResult:
        """Parse an open-item extract into `OpenItemRecord`s.

        Rows with an unmapped entity code, an unparseable amount or date, or an
        indeterminate direction become `ERROR` issues carrying the row number;
        the remaining rows still parse. Nothing about hedge eligibility or
        forecast probability is decided here — those are asserted human claims,
        not parsed fields.
        """
        raise NotImplementedError
