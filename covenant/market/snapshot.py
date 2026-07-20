"""`MarketSnapshot` — immutable, content-addressed market data.

Policy-engine design §5 ("Market data determinism"), invariant 3 in
`CLAUDE.md`.

**The engine never reads live market data.** Market data enters the system only
as an immutable snapshot whose `snapshot_id` is the sha256 of the JCS
(RFC 8785 canonical JSON) serialization of its payload — the object is
self-verifying. A decision records the `snapshot_id` it was made against, and a
replay a year later resolves that id back to byte-identical inputs.

**Revisions never mutate.** A corrected rate produces a *new* snapshot carrying
a `supersedes` pointer to the one it replaces. The original stays resolvable
forever, because replay must reconstruct the decision from the data that was
actually in front of the engine — not from a later, better version of it.

⚠️ Every value is `Decimal`, never `float`. The `decimal.Context` in force is
recorded in `code_provenance` alongside the snapshot id: rounding drift across
Python or library versions is the most likely cause of a failed one-year
replay — more likely than the market data itself.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from typing import Mapping

from covenant.market.conventions import Currency, CurrencyPair, Tenor

__all__ = ["MarketSnapshot", "compute_snapshot_id", "verify_snapshot_id"]


@dataclass(frozen=True)
class MarketSnapshot:
    """An immutable, content-addressed set of market observations.

    Exactly the shape specified in policy-engine-design §5.

    Attributes:
        snapshot_id: ``sha256`` of the JCS serialization of the payload (every
            field except `snapshot_id` itself). Self-verifying: see
            :func:`verify_snapshot_id`.
        as_of: The instant the data is asserted to describe — the valuation
            timestamp. Injected, never read from the wall clock inside
            `policy/`.
        source: Provenance of the observations (rate feed, bank, file). Recorded
            because "which screen was this off" is an audit question.
        captured_at: When the data was pulled. Distinct from `as_of`: a
            late-arriving fix has an earlier `as_of` and a later `captured_at`.
        spot: Spot rates by canonical pair, quoted QUOTE-per-BASE. Mid rates
            here are **indicative** — the executable side comes from the
            bid/ask on the instrument, not from this map (§2.5).
        forward_points: Forward points by ``(pair, tenor)``, in **pips for that
            pair** — so JPY-quoted pairs are in units of 0.01, not 0.0001.
            Market points are the **primary** pricing input; they are not
            derived from `discount_curves` (see `fx_forward.py`).
        discount_curves: Per-currency discount factor curves as an ordered tuple
            of ``(date, discount_factor)`` nodes. A tuple, not a list or dict,
            so the snapshot stays hashable and its serialization order is fixed.
        supersedes: `snapshot_id` of the snapshot this one revises, or `None`
            for an original. Forms an append-only revision chain; the superseded
            snapshot is never mutated or deleted.
    """

    snapshot_id: str
    as_of: datetime
    source: str
    captured_at: datetime
    spot: Mapping[CurrencyPair, Decimal]
    forward_points: Mapping[tuple[CurrencyPair, Tenor], Decimal]
    discount_curves: Mapping[Currency, tuple[tuple[date, Decimal], ...]]
    supersedes: str | None = None

    def payload_for_hashing(self) -> object:
        """The JSON value that `snapshot_id` is the sha256 of.

        Every field except `snapshot_id`, rendered so that `Decimal` values
        serialize as their exact string form (never via `float`), keys sort
        canonically per JCS, and datetimes use a single fixed representation.

        Raises:
            NotImplementedError: not yet implemented.
        """
        raise NotImplementedError

    def get_spot(self, pair: CurrencyPair) -> Decimal:
        """Spot rate for `pair`.

        Raises:
            KeyError: if the pair is absent. **A missing rate must never be
                interpolated, defaulted, or inverted from the reciprocal pair
                silently** — an inverted pair is domain-spec §2.10 error #3, and
                under invariant 1 no `ALLOW` may arise from the absence of
                information.
            NotImplementedError: not yet implemented.
        """
        raise NotImplementedError

    def get_forward_points(self, pair: CurrencyPair, tenor: Tenor) -> Decimal:
        """Quoted forward points for `(pair, tenor)`.

        Points are the **primary** input, in that pair's pip units. Broken dates
        are the caller's problem (interpolation with a declared method,
        bracketing tenors and day gap returned) — this accessor does not
        interpolate.

        Raises:
            KeyError: if the exact `(pair, tenor)` is not quoted.
            NotImplementedError: not yet implemented.
        """
        raise NotImplementedError


def compute_snapshot_id(snapshot: MarketSnapshot) -> str:
    """Derive the content address for `snapshot` from its payload.

    ``sha256(JCS(snapshot.payload_for_hashing()))``, hex-encoded.

    Raises:
        NotImplementedError: not yet implemented.
    """
    raise NotImplementedError


def verify_snapshot_id(snapshot: MarketSnapshot) -> bool:
    """True when `snapshot.snapshot_id` matches its recomputed content address.

    Called on load. A mismatch means the stored bytes are not the bytes the
    decision was made against, and the correct response is to **refuse**, not to
    warn — same posture as `replay(strict)`.

    Raises:
        NotImplementedError: not yet implemented.
    """
    raise NotImplementedError
