"""The default-deny gate. Nothing is permitted until three things independently hold.

Evaluation semantics (design doc §2) — implement exactly this, in this shape::

    seed = BLOCK                                        (nothing starts permitted)
    not covered(proposal, ruleset)          → BLOCK / UNCOVERED_DIMENSION
    any rule errors or times out            → BLOCK / RULE_ERROR
    any deny's assert is FALSE or UNKNOWN
        under its `when`                    → BLOCK / DENY_ASSERT
    no permit rule fires                    → BLOCK / NO_PERMIT
    otherwise → join(REQUIRES_APPROVAL per firing approval rule, default ALLOW)

**Three independent things must hold for `ALLOW`:** coverage proven, no deny
fired, at least one permit fired. Read the list again as a negative claim,
because it is the property the whole product rests on: **there is no code path
that produces `ALLOW` from the absence of information.** Every escape from the
`BLOCK` seed requires a positive, affirmative signal — a permit that evaluated
`TRUE` (not "not FALSE"), a coverage proof that holds (not "no failure
recorded"), and a deny set that was evaluated (not "no deny raised").

A useful review heuristic for any change here: if a code path can be reached by
something *not happening*, and it does not end in `BLOCK`, it is wrong.

Missing data
------------
`Fact` returns `MISSING`, never `None` and never a default; `MISSING` yields
`UNKNOWN`. A permit whose `when` is `UNKNOWN` does **not** fire — only `TRUE`
fires. A deny whose `assert` is `UNKNOWN` **does** block. So missing data blocks
in both directions **without a single explicit null check in any policy**: the
treasurer never has to remember `and x is not null`, and forgetting it is not a
latent hole.

Exceptions cannot escape
------------------------
`evaluate` wraps its body in `except BaseException` — yes, `BaseException`, not
`Exception`. `KeyboardInterrupt`, `SystemExit`, `MemoryError`, and
`RecursionError` are all states in which the engine has *not* decided anything,
and a caller that receives an exception instead of a decision may treat "no
answer" as "no objection". Every one of them becomes
`Decision.hard_block(reason_code=RULE_ERROR, error=repr(e))`.

Two consequences to respect: `hard_block` must itself be incapable of raising
(it fills unknown provenance with the literal `"unknown"` rather than reaching
for values that may not exist), and the wrapper must re-raise nothing. If
interrupt-ability of a long evaluation is ever wanted, get it from the fuel
budget, not from letting `KeyboardInterrupt` through.

Caller-side discipline
----------------------
The generator and the UI never see a raw `Effect`. `evaluate` returns a **sealed
union** `Approved | NeedsApproval | Blocked`, so a `match` without a
`case Blocked()` arm is a type error under strict mypy — the exhaustiveness
checker enforces that every caller handles the block case.

Nothing reaches a human except via `Approved.proposal` or
`NeedsApproval.proposal`, and those two classes can only be constructed by this
module: their `__init__` requires a private construction token that is never
exported. Constructing an `Approved` anywhere else — in a UI, in a test helper,
in a retry wrapper — is impossible rather than merely discouraged.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from decimal import Context as DecimalContext
from typing import Any, Final, TypeAlias, final

from covenant.policy.coverage import InstrumentLike
from covenant.policy.decision import Decision, Effect
from covenant.policy.dsl.bundle import PolicyBundle
from covenant.policy.dsl.eval import DEFAULT_FUEL
from covenant.policy.facts import FactBundle

__all__ = [
    "Approved",
    "Blocked",
    "GateResult",
    "NeedsApproval",
    "evaluate",
]


@final
class _GateToken:
    """Private construction capability.

    The only instance lives in this module and is never exported, never placed
    on a returned object, and never accepted from a caller. It is what makes
    `Approved` unconstructible outside the gate — the mechanical version of
    "only the gate may say yes".
    """

    __slots__ = ()


_TOKEN: Final[_GateToken] = _GateToken()


@final
@dataclass(frozen=True, slots=True)
class Approved:
    """Permitted. The only way a proposal becomes actionable without a human.

    Construction requires `_TOKEN`; `__post_init__` asserts it and the field is
    excluded from `repr` and equality so it cannot leak through logging or a
    `dataclasses.replace`.
    """

    _token: _GateToken
    decision: Decision
    proposal: Any
    """The proposal, released for execution. The only sanctioned path from the
    engine to an actionable instruction."""

    def __post_init__(self) -> None:
        raise NotImplementedError


@final
@dataclass(frozen=True, slots=True)
class NeedsApproval:
    """Permitted but gated on human sign-off.

    `decision.approvals_required` is the **union** of every firing approval
    rule's requirement — three rules firing means all three approver sets, not
    the highest tier alone (design doc §9.1; a policy decision that belongs in
    the policy document, which the engine merely implements).

    Design-doc §9.2 (open): an approval granted four hours later is acting on
    stale market data. The recommendation is to re-run the gate at approval time
    and re-require approval if the effect or any binding fact has moved beyond a
    tolerance — but the tolerance is a policy decision, not an engine constant.
    Nothing here may quietly treat an old `NeedsApproval` as still valid.
    """

    _token: _GateToken
    decision: Decision
    proposal: Any

    def __post_init__(self) -> None:
        raise NotImplementedError


@final
@dataclass(frozen=True, slots=True)
class Blocked:
    """Refused. Carries no proposal — there is nothing to act on.

    Deliberately has no `.proposal`: a caller cannot "just use it anyway"
    without visibly reaching into `decision`, which is greppable in review.
    """

    _token: _GateToken
    decision: Decision

    def __post_init__(self) -> None:
        raise NotImplementedError


GateResult: TypeAlias = Approved | NeedsApproval | Blocked
"""Sealed return union. Under strict mypy, a `match` on this without a
`case Blocked()` arm fails exhaustiveness checking — which is the point.

Deliberately absent: any `.effect` accessor or `bool` coercion on the union.
A caller must destructure, so "I checked the result" cannot mean "I checked it
was not falsy".
"""


def evaluate(
    proposal: Any,
    fact_bundle: FactBundle,
    bundle: PolicyBundle,
    instrument: InstrumentLike,
    *,
    as_of: datetime,
    evaluated_at: datetime,
    market_snapshot_id: str,
    decimal_context: DecimalContext,
    engine_version: str,
    fuel: int = DEFAULT_FUEL,
) -> GateResult:
    """Evaluate a proposal against a ratified policy. The engine's entry point.

    Total by construction: it returns a `GateResult` for every input, including
    inputs that make no sense. It never raises.

    Args:
        proposal: opaque to the gate; passed through to `Approved`/`NeedsApproval`
            and hashed for provenance. The gate never inspects its fields —
            everything it may reason about is already in `fact_bundle`.
        fact_bundle: facts plus `fact_builder_version`. The builder is the real
            trust boundary (design-doc risk 1).
        bundle: a **signed** `PolicyBundle`. An unsigned bundle is refused here
            as well as at load, because defence in depth on the one boundary
            between LLM output and production is cheap.
        instrument: supplies the generated obligation set. Referenced
            structurally; `policy` never imports `instruments`.
        as_of: injected business time. The engine reads no wall clock.
        evaluated_at: operational stamp; **not an input to any rule**.
        decimal_context: pinned precision/rounding, recorded in provenance.
        fuel: per-rule evaluation budget.

    Returns:
        `Approved | NeedsApproval | Blocked`.
    """
    raise NotImplementedError


def _evaluate_inner(
    proposal: Any,
    fact_bundle: FactBundle,
    bundle: PolicyBundle,
    instrument: InstrumentLike,
    *,
    as_of: datetime,
    evaluated_at: datetime,
    market_snapshot_id: str,
    decimal_context: DecimalContext,
    engine_version: str,
    fuel: int,
) -> Decision:
    """The real evaluation. Wrapped by `evaluate`'s `except BaseException`.

    Implementation order, mirroring the semantics block. Note that the seed is
    `BLOCK` and each stage may only *fail* toward `BLOCK`; the final `ALLOW` is
    computed once, at the end, from three affirmative facts:

    1. Refuse an unsigned bundle → `RULE_ERROR`.
    2. Select applicable rules via `bundle.rules_for(instrument.class_id)`.
    3. Evaluate **every** rule — including ones expected not to fire — each on
       its own `facts.fork()`, recording a `RuleOutcome` for each. A silently
       skipped rule is itself an auditable event.
    4. Any evaluation error or fuel exhaustion → `RULE_ERROR` /
       `FUEL_EXHAUSTED`.
    5. Any deny whose `when` is not FALSE and whose `assert` is FALSE **or**
       UNKNOWN → `DENY_ASSERT`.
    6. No permit with `when is Kleene.TRUE` → `NO_PERMIT`. `UNKNOWN` is not
       firing.
    7. `coverage.check_read_coverage` over the union of the per-rule read sets →
       `UNCOVERED_DIMENSION` / `PERMIT_DID_NOT_INSPECT` on failure.
    8. Only now: `effect = fold(combine, approval contributions, ALLOW)`, and
       `reason_code = APPROVAL_REQUIRED if effect is REQUIRES_APPROVAL else
       PERMITTED`.

    Steps 3–7 must not short-circuit out of the loop in a way that skips
    recording outcomes: the audit record is part of the decision, not a
    by-product of it.
    """
    raise NotImplementedError


def _classify(decision: Decision, proposal: Any) -> GateResult:
    """Wrap a `Decision` in the sealed union. The only construction site.

    `Effect.ALLOW → Approved`, `REQUIRES_APPROVAL → NeedsApproval`,
    `BLOCK → Blocked`. Any unrecognized effect must produce `Blocked`, never
    fall through to a default that permits — the same negative-space rule as
    everywhere else in this module.
    """
    raise NotImplementedError
