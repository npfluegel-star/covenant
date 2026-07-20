"""camt.053 — ISO 20022 *BankToCustomerStatement*.

**What the format actually is.** An XML message a bank sends its customer
containing end-of-day account statements: for each account, a set of stated
balances and the entries booked in the period. It is the modern replacement for
MT940 and is the richest of the four formats — structured counterparty details,
structured references, and a proper classification triple instead of free text.

Structure the parser targets (namespace ``urn:iso:std:iso:20022:tech:xsd:camt.053.001.NN``,
where ``NN`` is the version — 02, 04, and 08 are all in live use and differ in
ways that matter, so the version is detected, not assumed)::

    Document
      BkToCstmrStmt
        GrpHdr                  MsgId, CreDtTm
        Stmt                    (one per account, repeating)
          Id, ElctrncSeqNb, CreDtTm
          Acct/Id/IBAN | Acct/Id/Othr/Id, Acct/Ccy, Acct/Svcr/FinInstnId/BIC
          Bal                   (repeating)
            Tp/CdOrPrtry/Cd     OPBD | CLBD | CLAV | ITBD | FWAV
            Amt Ccy="EUR"       magnitude only
            CdtDbtInd           CRDT | DBIT
            Dt/Dt | Dt/DtTm
          Ntry                  (repeating — a booked entry)
            Amt Ccy=..., CdtDbtInd, Sts (BOOK|PDNG|INFO)
            BookgDt, ValDt
            AcctSvcrRef
            BkTxCd/Domn/Cd + Fmly/Cd + SubFmlyCd   ISO classification triple
            NtryDtls/TxDtls     (repeating — an entry may batch many txns)
              Refs/EndToEndId, Refs/InstrId
              RltdPties/Cdtr|Dbtr/Nm, RltdPties/CdtrAcct|DbtrAcct/Id/IBAN
              AmtDtls/InstdAmt, AmtDtls/TxAmt   (may be in a *different* currency)
              RmtInf/Ustrd                      (repeating free text)

Points where a naive reader gets it wrong, recorded here because they are the
bugs worth having tests for:

* **Amounts are magnitudes; `CdtDbtInd` carries direction.** Never sign at parse
  time — `TransactionRecord` keeps the indicator.
* **`Ntry` is not `TxDtls`.** One entry can batch hundreds of transactions. The
  entry amount is the batch total; emitting both levels as transactions double
  counts. This parser emits one `TransactionRecord` per entry and preserves the
  underlying `TxDtls` references, splitting into per-transaction records only
  when the batch is explicitly unpacked.
* **`AmtDtls` may be in another currency.** An entry booked in EUR can carry an
  instructed amount in USD plus the bank's applied rate. That rate is *not* used
  for anything here — ingest does no FX math — but it is preserved in `raw`.
* **Reversals.** `RvslInd` true means the entry undoes another; it stays a
  record with its own direction, never a deletion.
* **Namespace, not element name, identifies the version.** Sniffing on the
  string ``BkToCstmrStmt`` alone also matches camt.052 (interim report) and
  camt.054 (notification), which are different messages.

Content in fixtures is synthetic; the structure above is real.

**No XML parsing is implemented here** — this module is a typed skeleton per
the M1 skeleton pass. When it is filled in, parsing must be done with defusing
enabled (external entity resolution and DTD loading off): a statement file is
untrusted input arriving from outside the company.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from covenant.ingest.normalize import NormalizationResult, SourceRef

__all__ = ["Camt053Parser", "CAMT053_NAMESPACE_PREFIX"]

CAMT053_NAMESPACE_PREFIX = "urn:iso:std:iso:20022:tech:xsd:camt.053.001."
"""Namespace prefix shared by every camt.053 version; the suffix is the version."""


@dataclass(frozen=True, slots=True)
class Camt053Parser:
    """`StatementParser` for ISO 20022 camt.053 bank-to-customer statements.

    `strict_balance_check` controls whether a statement whose booked entries do
    not reconcile opening to closing produces an `ERROR` issue (dropping
    nothing) or a `WARNING`. Default is `ERROR`: a camt.053 that does not
    balance means the parse is wrong, and treating that as advisory is how a
    silent under-report of exposure ships.
    """

    strict_balance_check: bool = True
    split_batched_entries: bool = False
    """When true, emit one record per ``TxDtls`` instead of one per ``Ntry``.
    Off by default because doing both double counts, and the entry level is
    what reconciles against the stated balances."""

    format_id: str = "camt053"
    parser_version: str = "0.1.0"
    media_types: tuple[str, ...] = ("application/xml", "text/xml")

    def sniff(self, payload: bytes, *, filename: str | None = None) -> bool:
        """True when the payload is XML whose root declares a camt.053 namespace.

        Must distinguish camt.053 from its siblings camt.052 and camt.054, which
        share element vocabulary but are different messages.
        """
        raise NotImplementedError

    def parse(self, payload: bytes, *, source: SourceRef) -> NormalizationResult:
        """Parse a camt.053 document into statements, balances, and entries.

        Emits one `NormalizedStatement` per ``Stmt`` element. Unknown balance
        type codes, unmapped ``BkTxCd`` triples, and unbalanced statements
        become `NormalizationIssue` entries rather than exceptions.
        """
        raise NotImplementedError

    def detect_version(self, payload: bytes) -> str | None:
        """Return the camt.053 minor version (``"02"``, ``"08"``, …) or None.

        Version differences are not cosmetic — the location of counterparty
        details and the presence of structured remittance fields both move
        between versions — so the parser branches on this rather than hoping.
        """
        raise NotImplementedError
