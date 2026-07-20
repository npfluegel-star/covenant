"""Shadow replay diff — design §6.C.4.

    Counterfactually replay a candidate policy over the **entire ledger** and diff
    every decision whose effect changes, grouped by reason.

    **The ratifier approves the DIFF, not just a score.**

That sentence is the whole module. A score says "over-block fell 2 points"; a diff says
*"here are the 34 real trades this change would newly block, and the 6 it would newly
allow — with the counterparty, the notional, the date, and the rule."* A Treasurer can
read the second one and know instantly whether it matches what they meant. They cannot
read the first one and know anything.

**In practice this is what actually catches misreadings of the English policy.** The
corpus tests what someone thought to write down. The mutation score tests whether the
corpus can detect breakage. The properties test structural laws. None of them test
whether the compiled rule means what the sentence in `policy.md` meant — because a
consistent misreading satisfies all three. The ledger is the only source of inputs the
compiler did not author and the labeler did not choose, and a diff against it is the
only place a misreading shows up as something a human recognizes: *"why is it blocking
our Barclays roll? we do that every month."*

Mechanics
---------
For each ledger record: re-evaluate the recorded inputs — proposal, exposures, the
content-addressed market snapshot, counterparty state — under the *candidate* bundle,
via ``replay(seq, mode="counterfactual", override_policy=candidate)``. Recorded inputs,
new policy. Nothing live is read, so the diff is deterministic and re-derivable a year
later.

Then diff **effect changes only**. Reason-code-only changes are collected separately:
they are real (the human explanation changed) but they are not what the ratifier is
being asked to approve, and mixing them into the headline drowns the effect changes.

Grouping
--------
By `(direction, reason_code, rule_id)`. Grouping is not cosmetic — it is what makes the
diff reviewable. Thirty-four newly-blocked trades in one group under one rule is a
single decision the ratifier makes once. The same thirty-four scattered across a
chronological list is thirty-four decisions, and the review does not happen.

Direction asymmetry
-------------------
Newly-**allowed** and newly-**blocked** are not symmetric and must never be presented as
one net number.

- **Newly allowed** is a *loosening*. Every one is a control that used to fire and now
  does not. These are listed individually, in full, always — never summarized, never
  truncated, however many there are. A candidate that newly-allows anything requires an
  explicit per-group acknowledgement.
- **Newly blocked** is a *tightening*. Usually intended, occasionally a misreading.
  Groupable and countable.

A "net -28 decisions" headline is exactly the shape of number that hides six newly
allowed trades behind thirty-four newly blocked ones. Do not compute it.

Sampling
--------
Over a large ledger a full replay is expensive. Sampling is permitted for *iteration*
and forbidden for *ratification*: `ShadowDiff.complete` records which, and a
`HarnessReport` built on a sampled diff cannot pass ratification. A ratifier approving
a diff must be approving all of it.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING, Literal, Mapping, Sequence

if TYPE_CHECKING:
    from covenant.ledger.store import LedgerStore
    from covenant.policy.decision import Decision, Effect, ReasonCode
    from covenant.policy.dsl.bundle import PolicyBundle

__all__ = [
    "Direction",
    "DecisionDelta",
    "DiffGroup",
    "ShadowDiff",
    "shadow_replay",
    "group_deltas",
    "render_diff",
]

Direction = Literal["newly_allowed", "newly_blocked", "escalation_added", "escalation_removed"]
"""The four ways an effect can move, kept distinct rather than folded into
loosen/tighten. ``escalation_removed`` (REQUIRES_APPROVAL -> ALLOW) is a loosening and
is grouped with `newly_allowed` for review purposes — it is the approval bypass, the
same failure the metrics gate treats as a false-allow."""


@dataclass(frozen=True)
class DecisionDelta:
    """One historical decision whose effect changes under the candidate.

    Carries the business-legible identifiers, not just hashes. A ratifier reviews
    trades, not sequence numbers — a delta the human cannot recognize is a delta the
    human cannot approve.
    """

    seq: int
    decision_id: str
    as_of: datetime

    incumbent_effect: "Effect"
    candidate_effect: "Effect"
    direction: Direction

    incumbent_reason_code: "ReasonCode"
    candidate_reason_code: "ReasonCode"
    incumbent_firing_rules: tuple[str, ...]
    candidate_firing_rules: tuple[str, ...]

    summary: str
    """One line a Treasurer recognizes: counterparty, pair, notional, tenor, value date.
    Built by the instrument's `canonical_form`, so this module stays domain-agnostic."""

    candidate_human_reason: str
    """The explanation the candidate would have shown. Reviewing the *wording* the
    policy produces is half the value of the diff."""

    @property
    def is_loosening(self) -> bool:
        """`candidate_effect < incumbent_effect`. Triggers full individual listing."""
        raise NotImplementedError


@dataclass(frozen=True)
class DiffGroup:
    """Deltas sharing `(direction, reason_code, rule_id)` — the unit of review."""

    direction: Direction
    reason_code: "ReasonCode"
    rule_id: str
    rule_reason: str
    """The rule's own `reason:` text — the English the ratifier compares against."""

    deltas: tuple[DecisionDelta, ...]

    @property
    def count(self) -> int:
        raise NotImplementedError

    def headline(self) -> str:
        """e.g. ``34 trades newly BLOCKED by deny.coverage_cap_long_dated —
        "Hedge coverage may not exceed 80% of forecast exposure beyond 6 months."``"""
        raise NotImplementedError


@dataclass(frozen=True)
class ShadowDiff:
    """The full counterfactual result over the ledger."""

    incumbent_bundle_hash: str
    candidate_bundle_hash: str
    ledger_records_replayed: int
    ledger_records_total: int
    replay_failures: tuple[tuple[int, str], ...]
    """`(seq, error)` for records that would not replay. A replay failure is a finding
    in its own right — it means a historical decision is no longer reproducible — and it
    blocks ratification rather than being skipped."""

    unchanged: int
    groups: tuple[DiffGroup, ...]
    reason_code_only_changes: tuple[DecisionDelta, ...]
    """Same effect, different reason code. Reported in its own section: a latent bug
    and a changed human explanation, but not what is being approved."""

    complete: bool
    """False if sampled. A sampled diff cannot support ratification."""

    generated_at: datetime

    @property
    def newly_allowed(self) -> tuple[DecisionDelta, ...]:
        """Every loosening, individually. Never summarized, never truncated."""
        raise NotImplementedError

    @property
    def newly_blocked(self) -> tuple[DecisionDelta, ...]:
        raise NotImplementedError

    @property
    def has_loosenings(self) -> bool:
        """True if the candidate would allow anything it previously did not. Requires
        explicit per-group acknowledgement at ratification."""
        raise NotImplementedError

    def render(self) -> str:
        """See `render_diff`."""
        raise NotImplementedError


# --------------------------------------------------------------------------- #
# Execution
# --------------------------------------------------------------------------- #


def shadow_replay(
    candidate: "PolicyBundle",
    *,
    store: "LedgerStore",
    since: datetime | None = None,
    sample: int | None = None,
) -> ShadowDiff:
    """Counterfactually replay `candidate` over the ledger and diff every effect change.

    Uses ``replay(seq, mode="counterfactual", override_policy=candidate)`` — recorded
    inputs, new policy, no live data. Deterministic and re-derivable.

    `sample` is for iteration only and sets `complete=False`, which disqualifies the
    resulting `HarnessReport` from ratification. `since` likewise narrows the window and
    marks the diff incomplete: a partial diff is a preview, not an approval artifact.

    Replay failures are collected, never swallowed. A record that will not reproduce is
    a broken audit trail and is reported before any diff content.
    """
    raise NotImplementedError


def group_deltas(deltas: Sequence[DecisionDelta]) -> tuple[DiffGroup, ...]:
    """Group by `(direction, reason_code, rule_id)`, largest group first.

    Grouping is what makes a 500-delta diff reviewable: one decision per group instead
    of one per trade.
    """
    raise NotImplementedError


def render_diff(diff: ShadowDiff, *, max_per_group: int = 10) -> str:
    """Markdown for the ratifier. This is the section they actually approve.

    Order:
        1. Replay failures, if any — before anything else.
        2. **Every** loosening (`newly_allowed` + `escalation_removed`), individually
           and in full. `max_per_group` does NOT apply here; a truncated loosening list
           is how an approval bypass gets signed off.
        3. Tightenings by group, largest first, each with the rule's English `reason:`
           and up to `max_per_group` example trades.
        4. Reason-code-only changes, summarized.
        5. Totals — as separate counts per direction. **Never a net number.**
    """
    raise NotImplementedError
