"""Adapters: where the bytes come from.

An adapter answers *where did this payload come from*; a format module answers
*what does it mean*. The split is what makes the ingestion layer pluggable — the
same `Camt053Parser` serves a file dropped on disk, an SFTP pull, and an API
response, and none of them know about each other.

Two adapters exist in v1:

* `files` — the real one. Filesystem and SFTP-style deliveries, which is how
  bank statements actually arrive at nearly every corporate treasury.
* `modern_treasury` — one sandbox API adapter, present to prove the seam is
  real rather than notional. It is the first thing to cut if time compresses.

Every adapter produces `(payload_bytes, SourceRef)` pairs and nothing more. All
provenance — content hash, retrieval time, locator — is stamped by the adapter,
because it is the only layer that knows it.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Protocol, runtime_checkable

if TYPE_CHECKING:
    from collections.abc import Iterator

    from covenant.ingest.normalize import SourceRef

__all__ = ["Adapter", "Delivery"]


@runtime_checkable
class Delivery(Protocol):
    """One retrieved payload plus its provenance."""

    payload: bytes
    source: SourceRef


@runtime_checkable
class Adapter(Protocol):
    """Produces payloads with provenance attached.

    Implementations must:

    * stamp `SourceRef.content_sha256` over the raw bytes as received, before
      any decoding — it is the deduplication and audit key;
    * be re-runnable, yielding identical `SourceRef`s (bar `retrieved_at`) for
      unchanged sources, so re-ingestion is safe;
    * never parse. An adapter that peeks at content to decide a format is
      doing the parser's job and will get it wrong for the format it does not
      know about.
    """

    adapter_id: str

    def fetch(self) -> Iterator[Delivery]:
        """Yield deliveries in a deterministic order."""
        ...
