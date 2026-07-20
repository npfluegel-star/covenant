"""The Decision object, the Effect lattice, and reason codes.

Everything the gate produces is here. Nothing in this module evaluates
anything — it is the vocabulary the gate speaks and the ledger stores.
"""

from __future__ import annotations

import enum
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING, Literal, TypeAlias

from covenant.policy.facts import FactValue, Kleene

if TYPE_CHECKING:  # pragma: no cover - typing only; avoids a coverage<->decision cycle
    from covenant.policy.coverage import CoverageProof

__all__ = [
    "ApprovalRequirement",
    "Decision",
    "Effect",
    "JsonValue",
    "ReasonCode",
    "RuleKind",
    "RuleOutcome",
    "combine",
]

JsonValue: TypeAlias = (
    None | bool | str | int | float | Sequence["JsonValue"] | Mapping[str, "JsonValue"]
)
"""JSON-representable value, for ledger serialization.

`Decimal` facts serialize to their canonical string form, never to `float` — a
float round-trip would break byte-identical replay.
"""

RuleKind: TypeAlias = Literal["permit", "deny", "approval"]


class Effect(enum.IntEnum):
    """The effect lattice. **The ordering IS the composition.**

    ::

        ALLOW = 0  <  REQUIRES_APPROVAL = 1  <  BLOCK = 2

    Composition is `max` — a join over a **total order**. That gives four
    properties for free, and they are the reason this is an `IntEnum` with
    deliberately chosen integer values rather than an opaque enum plus a
    hand-written combination table:

    * **associative** — `combine(a, combine(b, c)) == combine(combine(a, b), c)`
    * **commutative** — `combine(a, b) == combine(b, a)`
    * **idempotent** — `combine(a, a) == a`
    * **order-independent** — folding `combine` over any permutation of the same
      multiset of effects yields the same result

    Order-independence is the operationally important one: **rule evaluation
    order cannot change the outcome.** Shuffling the rule list, adding a rule in
    the middle, or evaluating rules concurrently is guaranteed not to move a
    verdict. It deserves its own property test rather than being asserted in a
    docstring — generate random rule permutations and assert `Decision.effect`
    is invariant (see the metamorphic "order independence" invariant in the eval
    harness).

    Semantically: `BLOCK` absorbs everything; `REQUIRES_APPROVAL` absorbs
    `ALLOW`. There is no combination of effects that produces `ALLOW` unless
    every contribution was already `ALLOW`.

    The integer values must never be reordered or renumbered. They are the
    lattice.
    """

    ALLOW = 0
    REQUIRES_APPROVAL = 1
    BLOCK = 2


def combine(a: Effect, b: Effect) -> Effect:
    """Join two effects: the more restrictive wins.

    See `Effect` for the algebraic properties this inherits from being `max`
    over a total order.
    """
    return Effect(max(a, b))


class ReasonCode(enum.Enum):
    """Why a decision came out the way it did — machine-readable, one per decision.

    Reason-code *precision* is a graded metric in the eval harness: the right
    outcome reached via the wrong rule is a latent bug that surfaces as the
    wrong human explanation. So these are not free-form and must not be
    collapsed into a generic "denied".
    """

    NO_PERMIT = "NO_PERMIT"
    """No permit rule's `when` evaluated to TRUE. The default state of the world.

    This is what a newly registered instrument hits before any ratified policy
    claims its dimensions — new instruments are off by default.
    """

    DENY_ASSERT = "DENY_ASSERT"
    """A deny rule whose `when` held had an `assert` that was FALSE or UNKNOWN.

    UNKNOWN blocks: a deny cannot be defeated by withholding a fact.
    """

    UNCOVERED_DIMENSION = "UNCOVERED_DIMENSION"
    """The rule set does not cover some required policy dimension of the
    instrument (coverage layer 1/2 at compile time, or the read-tracking
    backstop finding an unclaimed dimension at runtime)."""

    RULE_ERROR = "RULE_ERROR"
    """A rule raised, or evaluation failed for any reason at all.

    Also the code used by the `except BaseException` wrapper in `gate.py`. An
    engine bug must present as a block, never as an exception escaping to a
    caller who might treat "no decision" as "no objection"."""

    PERMIT_DID_NOT_INSPECT = "PERMIT_DID_NOT_INSPECT"
    """A permit fired, but the runtime read log shows it never actually read
    some dimension it claimed to cover — typically because short-circuit
    evaluation skipped the conjunct. Coverage layer 3. Downgrades to BLOCK."""

    FUEL_EXHAUSTED = "FUEL_EXHAUSTED"
    """The interpreter's evaluation budget ran out. The language is total, so
    this should be unreachable in practice; it is the belt to totality's
    braces, and reaching it is an engine bug worth alerting on."""

    APPROVAL_REQUIRED = "APPROVAL_REQUIRED"
    """Permitted and un-denied, but one or more approval rules fired. Paired
    with a non-empty `Decision.approvals_required`."""

    PERMITTED = "PERMITTED"
    """The only reason code that may accompany `Effect.ALLOW`. Requires all
    three independent conditions of §2 to have held."""


@dataclass(frozen=True, slots=True)
class ApprovalRequirement:
    """One approval obligation contributed by one firing approval rule.

    Composition question (design doc §9.1, open): approval requirements compose
    by **union**, not highest-tier-wins — three firing approval rules mean all
    three approver sets are required. Union is safer and more operationally
    annoying. This is a policy decision that belongs written into the policy
    document; the engine implements union and does not choose.
    """

    rule_id: str
    roles: tuple[str, ...]
    quorum: int
    escalated: bool
    """True when the rule's `escalate_when` also held — a higher tier of the
    same requirement, not a replacement for it."""
    reason: str | None


@dataclass(frozen=True, slots=True)
class RuleOutcome:
    """The result of evaluating exactly one rule.

    A `Decision` carries one of these for **every** rule in the bundle,
    including rules that did not fire and rules whose `when` was UNKNOWN. A
    silently skipped rule is itself an auditable event: "rule X was never
    considered" is a finding, and it is invisible if only firing rules are
    recorded.
    """

    rule_id: str
    rule_hash: str
    """SHA-256 over this single rule's typed AST (JCS canonicalized). Lets a
    ledger reader prove which exact rule text produced this outcome without
    diffing whole bundles."""
    kind: RuleKind
    fired: bool
    """`when` evaluated to TRUE (for permits/approvals) or the rule was
    applicable and its assert was evaluated (for denies). Never true on
    UNKNOWN."""
    truth: Kleene
    """Three-valued result of the rule's governing expression. Distinguishing
    FALSE from UNKNOWN in the record is what makes a missing-fact block
    diagnosable after the fact."""
    effect_contribution: Effect
    bindings: Mapping[str, FactValue]
    """Every fact this rule read, with the value it saw. From `Fact.bindings()`
    on the per-rule fork. Includes reads that returned MISSING."""
    reason: str | None
    error: str | None


@dataclass(frozen=True, slots=True)
class Decision:
    """The complete, self-describing verdict. The unit the ledger stores.

    A `Decision` is designed to be replayable in isolation: given the recorded
    blobs it names, re-running the engine must reproduce it byte-identically.
    That is why every provenance field below is mandatory rather than optional
    metadata.
    """

    decision_id: str
    """uuid7 — time-ordered, so ledger sequence and id order agree."""
    effect: Effect
    reason_code: ReasonCode
    human_reason: str
    """Treasurer-readable sentence, assembled from the firing rules' `reason`
    fields. Produced by the engine, not by an LLM. The narrator in
    `compiler/narrate.py` may *add* explanation downstream but may never
    override or contradict this."""
    approvals_required: tuple[ApprovalRequirement, ...]
    rule_outcomes: tuple[RuleOutcome, ...]
    """ALL rules, including non-firing ones."""
    coverage_proof: "CoverageProof"

    # ---- provenance: everything needed to replay this decision exactly ----
    proposal_hash: str
    fact_bundle_hash: str
    market_snapshot_id: str
    policy_bundle_hash: str
    policy_version: str
    engine_version: str
    """semver + git sha of `covenant/policy/`. `replay(strict)` REFUSES — does
    not warn — on a mismatch outside an explicit byte-compat allowlist."""
    fact_builder_version: str
    """Design-doc risk 1. The builder is the trust boundary; a decision that
    cannot name its builder cannot be trusted or reproduced."""
    as_of: datetime
    """The injected business time every rule reasons about. Never a wall-clock
    read: `datetime.now` is banned inside `covenant.policy.*` by import-linter,
    because a clock read makes replay non-deterministic."""
    evaluated_at: datetime
    """Wall-clock stamp for operations. Supplied by the caller and **not an
    input to any rule** — it exists to answer "when did this run", never "is
    this trade late"."""
    error: str | None = None
    """`repr()` of the escaping exception, when `reason_code is RULE_ERROR`."""

    @classmethod
    def hard_block(
        cls,
        *,
        reason_code: ReasonCode,
        human_reason: str,
        error: str | None = None,
        **provenance: object,
    ) -> "Decision":
        """Construct a maximally-restrictive decision from partial information.

        Used by the `except BaseException` wrapper in `gate.py`, where the
        evaluation may have failed before facts, rules, or even the bundle were
        readable. Must therefore succeed with essentially no inputs: unknown
        provenance fields are recorded as the literal string `"unknown"` rather
        than omitted, so the ledger record is still well-formed and the gap is
        explicit.

        Invariants: `effect is Effect.BLOCK`, `approvals_required == ()`, and
        `coverage_proof` is a proof that explicitly did not hold. This
        constructor must contain no logic that can itself raise.
        """
        raise NotImplementedError
