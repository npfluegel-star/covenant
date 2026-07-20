"""`replay()` — reconstructing a decision from the ledger alone.

This module is where the project's central claim becomes executable: a decision
made a year ago reproduces byte-identically, from recorded inputs and the
recorded policy, with no dependency on any external mutable system.

Two modes:

* **strict** — the audit question. Same inputs, same policy, same engine: does
  the recorded `Decision` come back byte-for-byte? Any answer other than yes is
  a failure to investigate, never a tolerance to widen.
* **counterfactual** — the change-management question. Same inputs, *different*
  policy: what would this decision have been under the candidate? Run over the
  whole ledger by the shadow-replay diff in the eval harness (design §6.C.4),
  which is what surfaces *"here are the 34 real trades this change would newly
  block"* for a human to ratify.

---

## Determinism requirements

Replay only works if evaluation was deterministic in the first place. Four
requirements, each backed by a mechanism rather than by discipline:

1. **`Decimal` everywhere, never `float`, under a pinned `decimal.Context`
   recorded in `code_provenance`.** Replay re-establishes exactly the recorded
   context — precision, rounding mode, emin/emax, traps — before recomputing
   anything. This is first on the list because **rounding drift across Python
   and library versions is a more likely cause of a failed one-year replay than
   the market data itself**: the market snapshot is immutable and
   content-addressed, whereas the arithmetic context is ambient process state
   unless something pins it. A single `float` anywhere in the evaluation path
   defeats the entire module.

2. **JCS key sorting for every serialization.** RFC 8785 canonicalization sorts
   object keys and fixes number formatting, so no hash and no comparison depends
   on dict insertion order or on a repr.

3. **No wall-clock reads inside `policy/`.** `datetime.now` and `time` are
   banned there by an import-linter contract in CI. Every time value a rule can
   see is the injected `as_of`, recorded on the `Decision`; `evaluated_at` is
   wall-clock and is never an input to any rule. A rule that could read the
   clock would produce a different answer on every replay, by construction.

4. **No set iteration in output construction.** Sets are fine for membership;
   iterating one to build `rule_outcomes`, `approvals_required`, or any
   serialized collection lets `PYTHONHASHSEED` change the bytes. Outputs are
   built from ordered collections or from explicitly sorted keys.

The nightly replay sampler that would turn "replayable" from an aspiration into
a monitored SLO is **documented design intent, not v1** — see the scope note in
`store.py`. The on-demand path here proves the same property.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Literal

if TYPE_CHECKING:
    from covenant.ledger.schema import CodeProvenance, LedgerRecord
    from covenant.ledger.store import ContentStore, LedgerStore
    from covenant.policy.decision import Decision
    from covenant.policy.dsl.bundle import PolicyBundle

__all__ = [
    "BYTE_COMPAT_ENGINE_VERSIONS",
    "EngineVersionMismatch",
    "FieldDivergence",
    "ReplayMode",
    "ReplayResult",
    "replay",
    "replay_range",
]

ReplayMode = Literal["strict", "counterfactual"]

BYTE_COMPAT_ENGINE_VERSIONS: Mapping[str, frozenset[str]] = {}
"""Allowlist of engine versions proven to produce byte-identical output.

Maps a recorded `engine_version` to the set of current versions that may replay
it strictly. Entries are added **only** after a full-ledger replay demonstrates
byte-identical output across the pair — never because a release "looks like it
only touched the web layer". A refactor that changes no behaviour still changes
the git sha, and this table is how that is expressed honestly: by proving it
once, not by loosening the check.

Empty by default. An empty allowlist means strict replay requires an exact
engine-version match, which is the correct conservative default.
"""


class EngineVersionMismatch(Exception):
    """Raised by strict replay when the running engine differs from the recorded one.

    Strict replay **refuses; it does not warn**. A warning would let a replay
    that cannot be trusted be reported as a pass with a log line nobody reads,
    which is precisely the failure the ledger exists to make impossible. The
    caller's options are to run the recorded engine version, to add a proven
    entry to `BYTE_COMPAT_ENGINE_VERSIONS`, or to use `mode="counterfactual"`
    and accept that the answer is a comparison, not a reproduction.
    """


@dataclass(frozen=True, slots=True)
class FieldDivergence:
    """One field where the recomputed decision differs from the recorded one.

    Divergences are reported field by field rather than as a single hash
    mismatch, because *which* field moved is the whole diagnosis: a differing
    `effect` is a behaviour change, a differing `human_reason` with an identical
    effect is a narration change, and a differing binding under an identical
    effect is usually rounding drift — the most common cause and the one the
    pinned `decimal.Context` exists to detect.
    """

    path: str
    """Dotted path into the `Decision`, e.g.
    ``rule_outcomes[deny.coverage_cap_long_dated].bindings.post_trade.coverage_ratio``."""

    recorded: str
    """Recorded value, JCS-canonicalized to a string so `Decimal` compares
    exactly rather than approximately."""

    recomputed: str

    kind: str = "value_mismatch"
    """``value_mismatch``, ``missing_in_recomputed``, ``extra_in_recomputed``,
    or ``type_mismatch``."""

    significant: bool = True
    """False only for fields excluded from the strict comparison by design —
    `decision_id` and `evaluated_at`, which are wall-clock or freshly generated
    and are not part of what replay claims to reproduce. Everything else is
    significant; there is no threshold or tolerance knob, because a tolerance on
    a monetary comparison is how a rounding bug becomes permanent."""


@dataclass(frozen=True, slots=True)
class ReplayResult:
    """Outcome of replaying one ledger record."""

    seq: int
    mode: ReplayMode
    reproduced: bool
    """strict: the recomputed `Decision` is byte-identical to the recorded one.
    counterfactual: always False by definition — a different policy was applied,
    so `effect_changed` and `divergences` are the meaningful fields."""

    recorded_decision_hash: str
    recomputed_decision_hash: str

    divergences: tuple[FieldDivergence, ...] = ()
    """Empty exactly when `reproduced` is True in strict mode."""

    effect_changed: bool = False
    """Whether the top-level `Effect` differs. The field the shadow-replay diff
    groups on — an unchanged effect via a different rule is a latent bug worth
    seeing, but a changed effect is a trade that would have gone the other way."""

    recorded_effect: str | None = None
    recomputed_effect: str | None = None
    recorded_reason_code: str | None = None
    recomputed_reason_code: str | None = None

    recomputed_decision: Decision | None = None
    policy_bundle_hash_used: str | None = None
    """Hash of the policy actually applied: the recorded bundle in strict mode,
    the override in counterfactual mode."""

    chain_verified: bool = False
    """Whether the record's own hash and its link to its predecessor were
    checked before replaying. Replaying a record without verifying it belongs to
    an intact chain answers a weaker question than it appears to."""

    blobs_verified: bool = False
    engine_version_recorded: str | None = None
    engine_version_running: str | None = None
    decimal_context_restored: bool = False
    """Whether the recorded `decimal.Context` was successfully re-established.
    False in strict mode is a refusal, not a caveat."""

    notes: tuple[str, ...] = ()
    warnings: tuple[str, ...] = field(default_factory=tuple)
    """Non-fatal observations. Never used to downgrade a strict failure — a
    strict replay either reproduced or it did not."""


def replay(
    seq: int,
    *,
    store: LedgerStore,
    cas: ContentStore,
    mode: ReplayMode = "strict",
    override_policy: PolicyBundle | None = None,
) -> ReplayResult:
    """Reconstruct the decision recorded at `seq`.

    strict: reconstruct the exact `Decision` from recorded inputs + recorded
      policy. Asserts recomputed `Decision` hash == recorded hash. Requires the
      recorded `engine_version`; REFUSES (does not warn) on mismatch outside a
      byte-compat allowlist.
    counterfactual: same inputs, different policy. Used by shadow replay (§6).

    Mechanics, in order:

    1. Read the record and verify its `record_hash` and its link to `seq - 1`.
    2. Resolve every CAS blob and verify each against its address. A record
       whose `policy_bundle_blob` is unresolvable is not replayable at all —
       and note that it is the full compiled AST, so this step never touches
       git, a package index, or any other system that could have moved.
    3. Re-establish the recorded `decimal.Context` exactly. Failure here is a
       refusal in strict mode, because arithmetic under a different context is
       not a reproduction of anything.
    4. Check `engine_version`. In strict mode a mismatch raises
       `EngineVersionMismatch` unless the pair is in
       `BYTE_COMPAT_ENGINE_VERSIONS`. It is not downgraded to a warning: a
       replay that cannot be trusted must not be reportable as a pass.
    5. Re-evaluate the gate over the recorded proposal, exposures, fact bundle,
       and market snapshot, under the recorded policy (strict) or
       `override_policy` (counterfactual).
    6. Canonicalize both decisions with JCS and compare field by field,
       excluding only `decision_id` and `evaluated_at`.

    Raises:
        EngineVersionMismatch: strict mode, disallowed engine-version pair.
        ValueError: `override_policy` supplied in strict mode, or omitted in
            counterfactual mode. Both are caller errors worth failing on rather
            than interpreting — a strict replay against a substituted policy is
            not strict, whatever it is called.
    """
    raise NotImplementedError


def replay_range(
    *,
    store: LedgerStore,
    cas: ContentStore,
    from_seq: int = 0,
    to_seq: int | None = None,
    mode: ReplayMode = "strict",
    override_policy: PolicyBundle | None = None,
) -> tuple[ReplayResult, ...]:
    """Replay a contiguous range, returning one result per record.

    Does not stop at the first failure: the distribution of failures is the
    diagnosis. A single non-reproducing record is usually a data problem; every
    record after a given date failing on the same field is rounding drift or an
    engine change, which is the pattern the pinned `decimal.Context` and
    `engine_version` fields exist to make visible.

    This is what the counterfactual shadow-replay diff drives over the whole
    ledger before a policy change is ratified.
    """
    raise NotImplementedError


def compare_decisions(
    recorded: Decision,
    recomputed: Decision,
    *,
    ignore_paths: Sequence[str] = ("decision_id", "evaluated_at"),
) -> tuple[FieldDivergence, ...]:
    """Field-by-field JCS comparison of two decisions.

    Traverses in deterministic order — sorted keys, list index order, never set
    iteration — so the divergence list itself is reproducible. `Decimal` values
    compare by exact canonical string, so `1.10` and `1.1000` are reported as a
    divergence: they are the same number but not the same recorded value, and in
    a system whose claim is byte-identical replay that distinction is the point.
    """
    raise NotImplementedError


def check_engine_compatibility(
    recorded: CodeProvenance,
    *,
    running_engine_version: str,
    mode: ReplayMode,
) -> None:
    """Raise `EngineVersionMismatch` if strict replay may not proceed.

    Passes only on an exact version match or an entry in
    `BYTE_COMPAT_ENGINE_VERSIONS`. No-ops in counterfactual mode, where the
    engine version is reported but is not a precondition.
    """
    raise NotImplementedError


def restore_decimal_context(provenance: CodeProvenance) -> None:
    """Re-establish the recorded `decimal.Context` for the current thread.

    Sets precision, rounding mode, emin, emax, capitals, clamp, and traps from
    `provenance.decimal_context`. Nothing in a replay may run before this
    succeeds; a decision recomputed under the ambient default context is not a
    reproduction of the recorded one, however close the numbers look.
    """
    raise NotImplementedError
