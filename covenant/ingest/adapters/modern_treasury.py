"""Modern Treasury sandbox adapter — the one API adapter.

**Why this module exists.** Everything else in `ingest` reads files. This
adapter reads an API, and it exists for exactly one reason: to prove the
adapter/format seam is real rather than notional. If a Modern Treasury account
statement flows through the *same* `normalize()` path and lands in the *same*
canonical records as a camt.053 file drop, with no change to any format module,
then the layer is pluggable. That demonstration is the whole deliverable.

**This is the first thing to cut if time compresses.** `docs/plan.md`'s risk
table names M1's API adapter and M7's narrator as the two designated cuts; M4,
the policy gate, is irreducible. Nothing downstream may depend on this module —
if the exposure engine or the demo path needs it, the seam has been built wrong.

**No network call is made anywhere in this module, in v1 or in this skeleton.**
The transport is injected as a `Transport` callable, and the shipped
implementation is a recorded-fixture transport that replays captured sandbox
responses from disk. Reasons, in order:

* **No test may ever require an API key** (repo convention). A live client in
  the import path makes that impossible to guarantee.
* **Replayability.** The whole product claims a decision reconstructs a year
  later. A byte-identical recorded fixture satisfies that; a live sandbox that
  can be reset or deprecated does not.
* **Determinism.** Ingest output must be a pure function of its input bytes.

Modern Treasury's relevant resources, for the shape this adapter targets:
``/api/accounts``, ``/api/account_details``, ``/api/transactions`` (booked
entries with amount in minor units, direction, ``as_of_date``, ``vendor_id``),
and ``/api/transaction_line_items``. Amounts arrive as integer minor units and
are converted using the account currency's ISO 4217 exponent — the same
implied-decimal trap as BAI2, with the same JPY consequence.

Responses are synthesized into a canonical JSON payload and handed to a
JSON-shaped parser rather than being converted straight to records, so that this
adapter stays an adapter: it answers *where the bytes came from*, never what
they mean.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Protocol, runtime_checkable

if TYPE_CHECKING:
    from collections.abc import Iterator, Mapping
    from pathlib import Path

    from covenant.ingest.normalize import SourceRef

__all__ = ["Transport", "RecordedTransport", "ModernTreasuryDelivery", "ModernTreasuryAdapter"]


@runtime_checkable
class Transport(Protocol):
    """How the adapter obtains a response body. Injected, never constructed here.

    A live HTTP implementation may be supplied by an operator at the edge of the
    system; none ships in this package, and no test may use one.
    """

    def get(self, path: str, *, params: Mapping[str, str] | None = None) -> bytes:
        """Return the raw response body for `path`, or raise `TransportError`."""
        ...


@dataclass(frozen=True, slots=True)
class RecordedTransport:
    """Replays captured sandbox responses from disk. The shipped default.

    Fixtures are keyed by (`path`, canonicalized `params`) so that pagination
    replays in order. A miss raises rather than falling through to a network
    call — there is no network path in this module to fall through to.
    """

    fixture_dir: Path

    def get(self, path: str, *, params: Mapping[str, str] | None = None) -> bytes:
        """Return the recorded body for this request, or raise on a miss."""
        raise NotImplementedError


@dataclass(frozen=True, slots=True)
class ModernTreasuryDelivery:
    """A synthesized payload plus provenance, shaped like any other delivery."""

    payload: bytes
    source: SourceRef
    resource: str


@dataclass(frozen=True, slots=True)
class ModernTreasuryAdapter:
    """Pulls account statements from Modern Treasury via an injected transport.

    Yields payloads in the same `(bytes, SourceRef)` shape as `FileAdapter`, so
    `normalize()` cannot tell the difference. That indistinguishability is the
    point of the module.

    `SourceRef.content_sha256` is taken over the synthesized canonical payload,
    which is deterministic for a given set of responses — so re-pulling an
    unchanged period deduplicates against a previous ingest exactly as a
    re-delivered file would.
    """

    transport: Transport
    account_ids: tuple[str, ...] = ()
    page_size: int = 100
    extra: dict[str, str] = field(default_factory=dict)

    adapter_id: str = "modern_treasury"

    def fetch(self) -> Iterator[ModernTreasuryDelivery]:
        """Yield one delivery per account, in sorted account-id order.

        Paginates through the transport deterministically. Makes no network
        call itself — every byte comes from `self.transport`.
        """
        raise NotImplementedError

    def synthesize_payload(
        self,
        *,
        account: Mapping[str, object],
        transactions: tuple[Mapping[str, object], ...],
    ) -> bytes:
        """Build the canonical JSON payload for one account's statement.

        Keys are sorted and the encoding is fixed so the payload — and
        therefore its content hash — is a pure function of the responses.
        Amounts stay in the API's integer minor units here; scaling by the
        currency's ISO 4217 exponent happens in the parser, where the same
        implied-decimal rule as BAI2 applies (JPY has no minor unit; a fixed
        divide-by-100 is a 100× error).
        """
        raise NotImplementedError
