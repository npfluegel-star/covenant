"""`LedgerRecord` and its components — the on-disk shape of an audited decision.

One record per gate evaluation. A record is self-sufficient: everything needed
to reconstruct the decision is either inlined or content-addressed into a CAS
the ledger owns. Nothing in a record points at a system that can change
underneath it.

> **`policy_bundle_blob` stores the ENTIRE compiled policy AST, never a git
> reference.** This is the single most important decision in the module and it
> is not an optimization to revisit. Git history can be rewritten: a force-push,
> a rebase, a repo migration, a deleted fork, and the commit a decision claims
> to have been made under is gone or, worse, now contains different bytes under
> the same sha. Replay must not depend on any external mutable system — not git,
> not a package index, not a config service, not a feature flag. The cost is
> ledger volume, and the mitigation is CAS deduplication keyed on
> `policy_bundle_hash` (one stored copy per distinct policy, referenced by every
> decision made under it) with a write-once object lock. Accept the cost. Do
> **not** "optimize" this into a git ref; that trade converts a provable
> property into a hope.

The same reasoning applies, less sharply, to the other blob pointers: they are
`cas://sha256/...` addresses into a content-addressed store the ledger controls,
where the address *is* the integrity check, not a filename that could be
overwritten.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from typing import TYPE_CHECKING, Literal

if TYPE_CHECKING:
    from covenant.policy.decision import Decision

__all__ = [
    "GENESIS_PREV_HASH",
    "CAS_URI_SCHEME",
    "CasRef",
    "CodeProvenance",
    "DecimalContextSpec",
    "LedgerRecord",
    "RatificationRef",
    "canonical_bytes",
    "compute_record_hash",
]

GENESIS_PREV_HASH = "0" * 64
"""`prev_hash` of the first record in a chain: 64 zeros, not empty and not null.

A fixed sentinel of the right shape means the hash computation has no special
case for genesis, and a chain verifier never has to branch on `seq == 0`.
"""

CAS_URI_SCHEME = "cas://sha256/"
"""Prefix of every blob pointer. The digest that follows *is* the address."""


@dataclass(frozen=True, slots=True)
class CasRef:
    """A pointer into the content-addressed store: `cas://sha256/<hex digest>`.

    Content-addressing rather than a path or an id means the pointer is
    self-verifying — fetching a blob and hashing it either reproduces the
    address or the store has been tampered with. There is no "the file moved"
    failure mode, and no way to substitute different bytes at the same address.
    """

    uri: str
    """Full `cas://sha256/<digest>` address."""

    media_type: str = "application/json"
    byte_length: int | None = None

    @property
    def digest(self) -> str:
        """The hex SHA-256 portion of the URI."""
        raise NotImplementedError

    @classmethod
    def for_bytes(cls, payload: bytes, *, media_type: str = "application/json") -> CasRef:
        """Compute the CAS address of `payload` without storing it."""
        raise NotImplementedError


@dataclass(frozen=True, slots=True)
class DecimalContextSpec:
    """The `decimal.Context` in force when the decision was evaluated.

    Recorded field by field rather than as a repr, because this is the value
    most likely to make a one-year replay fail. Rounding drift across Python
    minor versions and library upgrades is a **more likely** cause of a failed
    replay than the market data itself — the market snapshot is immutable and
    content-addressed, whereas the arithmetic context is ambient process state
    unless something like this pins it.

    Replay re-establishes exactly this context before recomputing anything. A
    strict replay under a different context is a refusal, not a warning.
    """

    prec: int
    rounding: str
    """`decimal` rounding mode name, e.g. ``ROUND_HALF_EVEN``."""
    emin: int
    emax: int
    capitals: int = 1
    clamp: int = 0
    traps: tuple[str, ...] = ()
    """Signal names trapped (raising) in this context, sorted."""
    flags: tuple[str, ...] = ()
    """Signal names raised during evaluation, sorted. Diagnostic: an unexpected
    `Inexact` or `Rounded` here is the first sign of a drift problem."""


@dataclass(frozen=True, slots=True)
class CodeProvenance:
    """Exactly which code produced the decision, and under what arithmetic.

    This is what makes `replay(mode="strict")` able to refuse rather than guess.
    Everything here is an input to the refusal decision, not decoration.
    """

    engine_version: str
    """Semver plus the git sha of `covenant/policy/`. Recorded for identity and
    diagnosis; the *ledger* never resolves it against git — see the module
    docstring on why nothing may depend on git being intact."""

    fact_builder_version: str
    """The fact builder is the trust boundary (design §8.1): pushing computation
    out of the DSL means `build_facts` holds the real semantics in Python. Its
    version is versioned separately and independently for that reason."""

    ledger_schema_version: int
    python_version: str
    platform: str

    decimal_context: DecimalContextSpec

    instrument_registry: Mapping[str, tuple[str, str, str]] = field(default_factory=dict)
    """Frozen at startup: ``{class_id: (module, version, code_hash)}``. A
    decision made when only `fx_forward` was registered is replayable even after
    three more instruments exist."""

    dependency_hashes: Mapping[str, str] = field(default_factory=dict)
    """Content hashes of libraries whose behaviour can move a number."""


@dataclass(frozen=True, slots=True)
class RatificationRef:
    """The human signature that let this policy reach production.

    The engine loads only Ed25519-signed bundles and refuses unsigned ones; this
    records which signature authorized the bundle that produced the decision, so
    an auditor can answer "who approved the rule that blocked this trade" from
    the ledger alone.

    The signature covers `policy_bundle_hash + corpus_hash + harness_report_hash`
    together — signing the bundle alone would let a ratified policy be paired
    with a different eval corpus after the fact.
    """

    ratification_id: str
    policy_bundle_hash: str
    corpus_hash: str
    harness_report_hash: str

    signer_key_id: str
    signature: str
    """Ed25519 signature, hex or base64, over the canonicalized triple above."""
    signature_alg: Literal["ed25519"] = "ed25519"

    ratified_by: str = ""
    """Human identity. A *person*, not a service account — this signature is the
    only thing standing between LLM output and production."""
    ratified_at: datetime | None = None

    waivers: tuple[str, ...] = ()
    """Any harness gate waived at ratification, with its stated reason id.
    Recorded because a waiver is exactly what an auditor will look for."""


@dataclass(frozen=True, slots=True)
class LedgerRecord:
    """One append-only, hash-chained audit record for a single gate decision.

    Field order is the canonicalization order used by `compute_record_hash`.
    """

    seq: int
    """Monotonic and gapless within a chain. A gap is corruption, not a
    tolerable artifact of a lost write — the store allocates `seq` inside the
    same transaction as the insert."""

    prev_hash: str
    """`record_hash` of `seq - 1`. Genesis is `GENESIS_PREV_HASH` (64 zeros)."""

    record_hash: str
    """``sha256(JCS(every field above and below except record_hash))``. Hex.
    Computed over the RFC 8785 canonicalization so key ordering, whitespace, and
    numeric formatting cannot change it while semantics can."""

    written_at: datetime
    """Ledger write time. Never an input to any rule and never used by replay
    logic — `Decision.as_of` is the injected evaluation time."""

    decision: Decision
    """**Inlined in full**, not referenced: effect, reason code, human reason,
    approvals required, the outcome of *every* rule including non-firing ones,
    and the coverage proof. A decision summarized down to its effect is not
    auditable, and a decision stored by reference is not replayable."""

    proposal_blob: CasRef
    """The hedge proposal exactly as submitted."""

    exposure_blob: CasRef
    """The exposure set the decision was made against."""

    fact_bundle_blob: CasRef
    """The computed facts. Stored separately from the exposures because the fact
    builder is the trust boundary: replaying facts from exposures under a *new*
    builder is a different question from replaying the decision, and both must
    be answerable."""

    market_snapshot_id: str
    """Content address of the immutable `MarketSnapshot`. Rate revisions create
    a *new* snapshot with a `supersedes` pointer, so this id always resolves to
    the data the decision was actually made on."""

    policy_bundle_blob: CasRef
    """**The full compiled policy AST — never a git reference.** See the module
    docstring. Deduplicated in CAS by `policy_bundle_hash`, so a thousand
    decisions under one policy store one copy, and the copy is write-once."""

    ratification: RatificationRef
    """Who signed the policy that produced this decision."""

    code_provenance: CodeProvenance
    """Which code and which arithmetic context produced it."""

    def chain_input(self) -> bytes:
        """Canonical bytes hashed to produce `record_hash`.

        Every field except `record_hash` itself, JCS-canonicalized. Including
        `prev_hash` is what makes the chain a chain.
        """
        raise NotImplementedError

    def verify_hash(self) -> bool:
        """Recompute `record_hash` from this record's contents and compare."""
        raise NotImplementedError


def canonical_bytes(value: object) -> bytes:
    """RFC 8785 (JCS) canonical JSON encoding of `value`.

    The one serialization used for every hash in the system — record hashes,
    CAS addresses, policy bundle hashes, market snapshot ids. JCS sorts object
    keys, so no output depends on dict insertion order, and it fixes number
    formatting, so no output depends on a repr.

    `Decimal` serializes as its exact string form, never as a float — a
    `Decimal` routed through a JSON float loses the value that the whole ledger
    exists to preserve.
    """
    raise NotImplementedError


def compute_record_hash(record: LedgerRecord) -> str:
    """Hex SHA-256 over `record.chain_input()`.

    Pure and total: given the same record contents it returns the same digest on
    any machine, in any process, in any year. That is the property the chain
    rests on.
    """
    raise NotImplementedError
