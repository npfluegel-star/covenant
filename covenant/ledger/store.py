"""Append-only, hash-chained ledger writer and reader.

The store's contract is narrow: records go in, in order, and never come out
changed. It offers no update and no delete — not as a matter of API taste, but
because there is no code path that could perform one.

**Append-only is enforced at three levels**, deliberately redundant:

1. *Type* — `LedgerRecord` is frozen; there is nothing to mutate in memory.
2. *API* — this module exposes `append`, `read`, `head`, `verify_chain`. No
   `update`, no `delete`, no `truncate`.
3. *Database* — the application role's grant is **INSERT and SELECT only**;
   `UPDATE` and `DELETE` are revoked at the DB level. This is the one that
   actually holds, because it survives a bug in this file. The migration that
   revokes them is part of the schema, not an ops runbook step.

**The hash chain.** Each record commits to its predecessor's `record_hash`, so
altering record *n* invalidates every record after it. `seq` is allocated inside
the same transaction as the insert, under a serializable isolation level or an
explicit chain lock, so two concurrent writers cannot fork the chain or leave a
gap. A gap is corruption, not an acceptable artifact.

---

## Scope note — what is v1 and what is deliberately not

The hash chain, content-addressing, full-AST inlining, `decimal.Context`
pinning, and `replay(strict)` are **v1 and load-bearing**. They are the product.

The following are **documented design intent, NOT v1 work. Do not build them:**

* **External chain-head anchoring** — periodically publishing the chain head to
  S3 Object Lock or a public transparency log, so that an attacker who controls
  the database still cannot rewrite history undetectably.
* **HSM- or KMS-backed signing with a two-of-three quorum** over ratifications.
* **A nightly replay sampler** strict-replaying a random sample of the last 400
  days and alerting on any `reproduced=False`.

These are production-operations concerns for a system with no production. A
single local Ed25519 key and an on-demand `replay` CLI prove the same property
in an eighth of the time. State the boundary in the README rather than
implementing it — a stated design boundary reads as judgment; building it reads
as gold-plating. If Covenant becomes a real product with real money behind it,
these become the first three items on the operations backlog.
"""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Protocol, runtime_checkable

if TYPE_CHECKING:
    from covenant.ledger.schema import CasRef, LedgerRecord

__all__ = [
    "ChainVerification",
    "ChainBreak",
    "ContentStore",
    "LedgerError",
    "LedgerStore",
    "ChainForkError",
    "AppendOnlyViolation",
]


class LedgerError(Exception):
    """Base class for ledger failures."""


class ChainForkError(LedgerError):
    """Raised when an append would fork the chain.

    Means the `prev_hash` being written does not match the current head — a
    concurrent writer got there first, or the caller is working from a stale
    head. Always a hard failure: the correct response is to re-read the head and
    rebuild the record, never to write anyway.
    """


class AppendOnlyViolation(LedgerError):
    """Raised when the store detects an attempt to modify existing history.

    Should be unreachable through this API. If it ever fires, something is
    writing to the ledger table outside the store, and that is an incident.
    """


@dataclass(frozen=True, slots=True)
class ChainBreak:
    """One detected defect in the chain."""

    seq: int
    kind: str
    """``hash_mismatch`` (record does not hash to its stated `record_hash`),
    ``link_mismatch`` (`prev_hash` does not match predecessor), ``gap``
    (missing `seq`), or ``genesis_mismatch``."""
    expected: str
    actual: str
    detail: str = ""


@dataclass(frozen=True, slots=True)
class ChainVerification:
    """Result of walking and re-hashing a range of the chain."""

    intact: bool
    from_seq: int
    to_seq: int
    records_checked: int
    breaks: tuple[ChainBreak, ...] = ()
    head_hash: str | None = None


@runtime_checkable
class ContentStore(Protocol):
    """The CAS holding the blobs a `LedgerRecord` points at.

    Write-once by construction: the address is the content hash, so a "write" of
    already-present content is a no-op and there is no way to store different
    bytes at an existing address. Backed by an object store with a write-once
    lock in any deployed configuration.

    Deduplication is what makes full-AST inlining affordable — one stored copy
    per distinct `policy_bundle_hash`, referenced by every decision made under
    it.
    """

    def put(self, payload: bytes, *, media_type: str = "application/json") -> CasRef:
        """Store `payload` and return its address. Idempotent."""
        ...

    def get(self, ref: CasRef) -> bytes:
        """Fetch and verify. Raises if the fetched bytes do not hash to `ref`."""
        ...

    def has(self, ref: CasRef) -> bool: ...


@runtime_checkable
class LedgerStore(Protocol):
    """Append-only hash-chained record store.

    Note the absence of `update` and `delete`. That absence is the interface.
    """

    def append(self, record: LedgerRecord) -> LedgerRecord:
        """Append `record`, returning it with `seq`, `prev_hash`, and
        `record_hash` filled in by the store.

        The store — not the caller — allocates `seq` and links `prev_hash`,
        inside a single transaction, so the chain cannot fork or gap under
        concurrency. A caller-supplied `prev_hash` that disagrees with the
        current head raises `ChainForkError` rather than being silently
        corrected: disagreement means the caller built the record against a
        different history, and quietly re-parenting it would produce a record
        that hashes correctly but attests to something that never happened.
        """
        ...

    def read(self, seq: int) -> LedgerRecord:
        """Fetch one record. Raises if absent — a gap is corruption."""
        ...

    def scan(self, *, from_seq: int = 0, to_seq: int | None = None) -> Iterator[LedgerRecord]:
        """Iterate records in ascending `seq`, inclusive of both bounds."""
        ...

    def head(self) -> LedgerRecord | None:
        """The highest-`seq` record, or None for an empty chain."""
        ...

    def verify_chain(self, *, from_seq: int = 0, to_seq: int | None = None) -> ChainVerification:
        """Re-hash and re-link every record in the range.

        Recomputes each `record_hash` from the record's own contents and checks
        each `prev_hash` against its predecessor, starting from
        `GENESIS_PREV_HASH` when `from_seq` is 0. Reports **all** breaks rather
        than stopping at the first — the pattern of breaks is what distinguishes
        a single corrupted row from a rewritten range.
        """
        ...

    def find_by_decision_id(self, decision_id: str) -> LedgerRecord | None:
        """Look up the record for a decision id, or None."""
        ...


@dataclass(frozen=True, slots=True)
class SqliteLedgerStore:
    """Local `LedgerStore` for development, tests, and the demo.

    Applies the same insert-only discipline as the Postgres deployment: the
    schema installs `BEFORE UPDATE` and `BEFORE DELETE` triggers on the ledger
    table that raise, standing in for the revoked grants. Same property,
    different mechanism, so the tests that prove append-only actually prove
    something about the shipped behaviour rather than about a mock.
    """

    path: str
    content_store: ContentStore

    def initialize(self) -> None:
        """Create the schema, including the append-only triggers.

        Idempotent. Refuses to run against an existing database whose triggers
        are missing — that would mean append-only was enforced by nothing.
        """
        raise NotImplementedError

    def append(self, record: LedgerRecord) -> LedgerRecord:
        """See `LedgerStore.append`."""
        raise NotImplementedError

    def read(self, seq: int) -> LedgerRecord:
        """See `LedgerStore.read`."""
        raise NotImplementedError

    def scan(self, *, from_seq: int = 0, to_seq: int | None = None) -> Iterator[LedgerRecord]:
        """See `LedgerStore.scan`."""
        raise NotImplementedError

    def head(self) -> LedgerRecord | None:
        """See `LedgerStore.head`."""
        raise NotImplementedError

    def verify_chain(self, *, from_seq: int = 0, to_seq: int | None = None) -> ChainVerification:
        """See `LedgerStore.verify_chain`."""
        raise NotImplementedError

    def find_by_decision_id(self, decision_id: str) -> LedgerRecord | None:
        """See `LedgerStore.find_by_decision_id`."""
        raise NotImplementedError


@dataclass(frozen=True, slots=True)
class FileContentStore:
    """Content-addressed blob store on the local filesystem.

    Blobs live at ``<root>/sha256/<aa>/<bb>/<digest>``. Writes are
    write-then-rename so a blob is never half-visible, and an existing address
    is left untouched — content-addressing makes overwriting either a no-op or
    a hash collision, and neither warrants a write.
    """

    root: str

    def put(self, payload: bytes, *, media_type: str = "application/json") -> CasRef:
        """See `ContentStore.put`."""
        raise NotImplementedError

    def get(self, ref: CasRef) -> bytes:
        """See `ContentStore.get`. Verifies the digest before returning."""
        raise NotImplementedError

    def has(self, ref: CasRef) -> bool:
        """See `ContentStore.has`."""
        raise NotImplementedError


def build_record(
    *,
    store: LedgerStore,
    content_store: ContentStore,
    decision: object,
    proposal: object,
    exposures: object,
    fact_bundle: object,
    policy_bundle: object,
    market_snapshot_id: str,
    ratification: object,
    code_provenance: object,
) -> LedgerRecord:
    """Assemble a `LedgerRecord` from a completed evaluation, ready to append.

    Puts each payload into the CAS — canonicalized first, so the address is a
    function of meaning rather than of formatting — and inlines the `Decision`
    in full. The policy bundle goes in as its **complete compiled AST**; there
    is no code path here that accepts a git ref, a version string, or a URL in
    its place.

    Does not append. Assembly and append are separate so that a caller can hash
    and inspect a record before it becomes history.
    """
    raise NotImplementedError


def verify_blobs(record: LedgerRecord, *, content_store: ContentStore) -> Sequence[str]:
    """Check that every blob a record points at is present and hashes correctly.

    Returns the URIs that failed; empty means the record is fully resolvable.
    A record whose policy bundle blob is missing is not replayable, which makes
    this the cheapest available check that the ledger's central claim still
    holds.
    """
    raise NotImplementedError
