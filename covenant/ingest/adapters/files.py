"""Filesystem adapter — the way bank files actually arrive.

Statements reach a corporate treasury as files: an SFTP drop from the bank, a
host-to-host directory, a manual download. This adapter reads a directory or an
explicit list of paths, hashes the bytes, and yields them with provenance. It is
the adapter the demo runs on.

It deliberately does not parse, unzip conditionally, or reorder by content. It
reads bytes in a deterministic path order and stamps a `SourceRef`.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Iterator
    from datetime import datetime

    from covenant.ingest.normalize import SourceRef

__all__ = ["FileDelivery", "FileAdapter", "sha256_hex"]


@dataclass(frozen=True, slots=True)
class FileDelivery:
    """A file's bytes and its provenance."""

    payload: bytes
    source: SourceRef
    path: Path


@dataclass(frozen=True, slots=True)
class FileAdapter:
    """Reads statement and extract files from the local filesystem.

    `root` is scanned with `patterns` when given, otherwise `paths` is used
    verbatim. Traversal is sorted so that two runs over an unchanged directory
    produce identical output ordering — ingestion is expected to be re-run, and
    non-deterministic ordering turns a re-run into a diff.

    `seen_hashes` lets a caller skip payloads already ingested. Deduplication is
    on content hash, not filename: the same statement routinely arrives twice
    under different names, and the same name routinely holds different content.
    """

    root: Path | None = None
    paths: tuple[Path, ...] = ()
    patterns: tuple[str, ...] = ("*.xml", "*.sta", "*.940", "*.bai", "*.bai2", "*.csv")
    recursive: bool = True
    seen_hashes: frozenset[str] = frozenset()
    max_bytes: int = 64 * 1024 * 1024
    """Refuse anything larger. A statement file is untrusted external input."""

    adapter_id: str = "files"
    extra: dict[str, str] = field(default_factory=dict)

    def fetch(self) -> Iterator[FileDelivery]:
        """Yield one `FileDelivery` per matched file, in sorted path order.

        Files whose content hash is in `seen_hashes` are skipped. Files
        exceeding `max_bytes`, or that cannot be read, are skipped with the
        reason surfaced by `problems()` rather than raising — one unreadable
        file must not abort a delivery of forty.
        """
        raise NotImplementedError

    def discover(self) -> tuple[Path, ...]:
        """Resolve the configured root/patterns/paths into a sorted path tuple.

        Symlinks are not followed out of `root`, and the result is deduplicated
        by resolved path.
        """
        raise NotImplementedError

    def make_source(
        self,
        path: Path,
        payload: bytes,
        *,
        format_id: str,
        parser_version: str,
        retrieved_at: datetime,
    ) -> SourceRef:
        """Build the `SourceRef` for a payload.

        `content_sha256` is over the raw bytes exactly as read — no decoding, no
        newline normalization — because it is the audit and dedup key.
        """
        raise NotImplementedError


def sha256_hex(payload: bytes) -> str:
    """Hex SHA-256 of `payload`. The content-address used throughout ingest."""
    raise NotImplementedError
