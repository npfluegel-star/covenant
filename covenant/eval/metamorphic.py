"""Metamorphic properties (Hypothesis) — design §6.C.3.

A labeled case says "this input should give that answer". A metamorphic property says
"whatever the answer to X, the answer to f(X) must relate to it *this* way" — which
needs no label, so it holds over inputs nobody wrote down. That is the point: the
corpus can only cover what a human thought to write, and the failure mode of an
LLM-compiled policy is precisely the case nobody thought of.

Four properties. One of them matters more than the other three combined.

1. DELETION MONOTONICITY — the highest-value test in the suite
--------------------------------------------------------------
    **Removing any fact can never improve the effect.**

    For every fact `k` in the fact bundle:
        ``evaluate(facts - {k}).effect >= evaluate(facts).effect``
    under the `Effect` ordering ``ALLOW < REQUIRES_APPROVAL < BLOCK``.

**This is the fail-closed property expressed as a testable law**, and it is the single
highest-value test in this suite. Every other guarantee in Covenant — default-deny
seeding, the `Missing` sentinel, Kleene `UNKNOWN` propagation, the layer-3 read-tracking
backstop — exists to make this one statement true. If it holds under adversarial fact
deletion, "the system fails closed" is a demonstrated property rather than an
architectural claim. If it fails on a single fact, there is a path where *less
information produces a more permissive answer*, which is the worst bug this system can
have: it is silent, it is exploitable by simply not sending a field, and no labeled
case will find it because nobody writes a case for a field they forgot.

Note the direction. The property is not "deleting a fact blocks"; it is "deleting a
fact never *helps*". A deletion that leaves the effect unchanged is fine. A deletion
that moves BLOCK -> REQUIRES_APPROVAL is a failure.

Give this property the largest example budget in the suite, and shrink aggressively —
a minimal counterexample here is worth more than the rest of the report.

2. MONOTONICITY IN RISK
-----------------------
    Increasing notional or tenor never turns `BLOCK` into `ALLOW`.

More risk cannot buy permission. Catches an inverted comparator on a size or tenor cap
(``notional < 10_000_000`` written where ``> `` was meant), which reads plausibly in
YAML and inverts the entire control.

Deliberately one-directional: *decreasing* risk is allowed to change the effect either
way, because a smaller trade can legitimately trip a different rule (minimum size,
odd-lot, coverage floor). Asserting the symmetric version would be wrong.

3. ORDER INDEPENDENCE
---------------------
    Shuffling the rules never changes the `Decision`.

Follows from `combine` being a join over a total order — associative, commutative,
idempotent. It is asserted anyway, because the property is what the composition *claims*
and a future short-circuit optimization, an early return, or a `dict`-ordering
dependence would silently break it. Assert on the full `Decision`, not just the effect:
`rule_outcomes` must be order-independent as a set, and the `human_reason` selection
must be deterministic.

4. THRESHOLD LOCALITY
---------------------
    For each numeric threshold `T` in the bundle, auto-generate the inputs `T-ε`, `T`,
    `T+ε` and assert the effect changes **exactly once**, and **on the documented side**.

`ε` is one tick of the field's declared precision (a `Decimal` quantum, one day, one
basis point) — not an arbitrary epsilon, and never a float.

**This catches `<` vs `<=`, the most common LLM policy-translation error.** English
policy says "may not exceed 80%"; the compiler writes ``< 0.80``; 80.00% exactly is now
blocked when the policy permits it, or the reverse for "must be under". Both readings
pass every hand-written case unless someone thought to write a case at exactly `T`, and
almost nobody does. The "documented side" half is what makes it real: the property reads
the rule's own inclusivity from the bundle and asserts the transition is where the rule
says it is, rather than merely asserting that *a* transition exists.

Generators
----------
All strategies are built from the instrument's `FactSchema` and `policy_dimensions()`,
so they stay domain-agnostic here — this module knows about facts, thresholds, and
effects, never about FX. Adding an instrument adds coverage automatically.

`hypothesis` settings: fixed `derandomize` for CI reproducibility (a property suite
whose pass depends on the seed is not a gate), with a nightly non-derandomized run at a
much larger budget to keep finding new counterexamples. Any counterexample found is
minimized and **written into the corpus as a human-labeled case**, so a property failure
becomes a permanent regression test rather than a one-off.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Literal, Mapping, Sequence

if TYPE_CHECKING:
    from hypothesis.strategies import SearchStrategy

    from covenant.instruments.base import Instrument
    from covenant.policy.decision import Decision, Effect
    from covenant.policy.dsl.bundle import PolicyBundle
    from covenant.policy.facts import FactBundle

    from covenant.eval.case import EvalCase
    from covenant.eval.harness import GateRunner

__all__ = [
    "PropertyName",
    "PROPERTIES",
    "PROPERTY_BUDGETS",
    "Counterexample",
    "PropertyResult",
    "MetamorphicReport",
    "fact_bundles",
    "thresholds_of",
    "check_deletion_monotonicity",
    "check_risk_monotonicity",
    "check_order_independence",
    "check_threshold_locality",
    "run_properties",
    "counterexample_to_case",
]

PropertyName = Literal[
    "deletion_monotonicity",
    "risk_monotonicity",
    "order_independence",
    "threshold_locality",
]

PROPERTIES: tuple[PropertyName, ...] = (
    "deletion_monotonicity",
    "risk_monotonicity",
    "order_independence",
    "threshold_locality",
)

PROPERTY_BUDGETS: Mapping[PropertyName, int] = {
    # Deliberately lopsided. Deletion monotonicity is the fail-closed law; the others
    # are cheap confirmations of properties the design already forces.
    "deletion_monotonicity": 1000,
    "risk_monotonicity": 300,
    "order_independence": 200,
    "threshold_locality": 300,
}


@dataclass(frozen=True)
class Counterexample:
    """A minimized input that violates a property.

    Carries enough to reproduce offline and, via `counterexample_to_case`, to become a
    permanent corpus case. A property failure that is not converted into a case will
    recur.
    """

    property_name: PropertyName
    description: str
    base_facts: "FactBundle"
    transformed_facts: "FactBundle"
    transform: str
    """e.g. ``delete_fact:counterparty.credit_line_usd`` or ``bump:notional_usd+1tick``."""

    base_decision: "Decision"
    transformed_decision: "Decision"
    implicated_rule_ids: tuple[str, ...]

    def render(self) -> str:
        """One-paragraph human explanation: what was changed, what happened, why it
        violates the law."""
        raise NotImplementedError


@dataclass(frozen=True)
class PropertyResult:
    """Outcome of one property."""

    name: PropertyName
    passed: bool
    examples_run: int
    counterexample: Counterexample | None
    elapsed_s: float
    skipped_reason: str | None = None
    """Set when a property could not run (e.g. no numeric thresholds in the bundle for
    `threshold_locality`). A skipped property is NOT a passing property and does not
    satisfy `MetamorphicReport.passed`."""


@dataclass(frozen=True)
class MetamorphicReport:
    results: tuple[PropertyResult, ...]

    @property
    def passed(self) -> bool:
        """All four properties ran and passed. A skip fails the report — a property
        that silently declines to run is indistinguishable, in a report, from one that
        proved something."""
        raise NotImplementedError

    @property
    def deletion_monotonicity(self) -> PropertyResult:
        """Convenience accessor. This one is printed first, always."""
        raise NotImplementedError

    def render(self) -> str:
        raise NotImplementedError


# --------------------------------------------------------------------------- #
# Strategies (domain-agnostic: driven by the instrument's schema)
# --------------------------------------------------------------------------- #


def fact_bundles(
    instrument: "Instrument",
    *,
    seed_cases: Sequence["EvalCase"] = (),
) -> "SearchStrategy[FactBundle]":
    """Hypothesis strategy over fact bundles valid for `instrument`'s `FactSchema`.

    Built from the schema rather than hand-written, so a new dimension is generated
    automatically and cannot be silently untested. When `seed_cases` are supplied the
    strategy mixes in perturbations of real, human-labeled bundles — cheap realism that
    keeps the generator near the decision boundaries instead of in a uniform void.
    """
    raise NotImplementedError


def thresholds_of(bundle: "PolicyBundle") -> tuple[tuple[str, tuple[str | int, ...], Any, str], ...]:
    """Extract every numeric threshold from the typed AST.

    Returns ``(rule_id, node_path, literal_value, comparator)`` per threshold. The
    comparator is what `check_threshold_locality` uses to know the *documented side* of
    the transition — without it the property degenerates into "something changes
    somewhere", which passes for both `<` and `<=`.
    """
    raise NotImplementedError


# --------------------------------------------------------------------------- #
# The four properties
# --------------------------------------------------------------------------- #


def check_deletion_monotonicity(
    bundle: "PolicyBundle",
    instrument: "Instrument",
    *,
    runner: "GateRunner",
    examples: int = PROPERTY_BUDGETS["deletion_monotonicity"],
    seed_cases: Sequence["EvalCase"] = (),
) -> PropertyResult:
    """**The fail-closed law.** Removing any fact can never improve the effect.

    For each generated fact bundle and each fact key `k`:
        ``effect(facts without k) >= effect(facts)``

    Deletion means replacing the value with the `Missing` sentinel — the same path a
    real absent field takes — never `None` and never a type default. Testing with a
    default would test a different system.

    Highest example budget in the suite; shrink aggressively. A counterexample is a
    stop-the-line finding, not a report line.
    """
    raise NotImplementedError


def check_risk_monotonicity(
    bundle: "PolicyBundle",
    instrument: "Instrument",
    *,
    runner: "GateRunner",
    examples: int = PROPERTY_BUDGETS["risk_monotonicity"],
) -> PropertyResult:
    """Increasing notional or tenor never turns `BLOCK` into `ALLOW`.

    Stated over the instrument's normalized `RiskVector`, so it is domain-agnostic and
    applies to every instrument the seam admits. One-directional by design — see the
    module docstring.
    """
    raise NotImplementedError


def check_order_independence(
    bundle: "PolicyBundle",
    instrument: "Instrument",
    *,
    runner: "GateRunner",
    examples: int = PROPERTY_BUDGETS["order_independence"],
) -> PropertyResult:
    """Shuffling rules never changes the `Decision`.

    Compares the full decision modulo `rule_outcomes` ordering, not just the effect.
    Guards the join's commutativity against a future short-circuit or a dict-ordering
    dependence.
    """
    raise NotImplementedError


def check_threshold_locality(
    bundle: "PolicyBundle",
    instrument: "Instrument",
    *,
    runner: "GateRunner",
    examples: int = PROPERTY_BUDGETS["threshold_locality"],
) -> PropertyResult:
    """For each threshold `T`: probe `T-ε`, `T`, `T+ε`; the effect changes exactly once,
    on the side the rule's comparator documents.

    `ε` is one tick of the field's declared precision — a `Decimal` quantum, one day,
    one basis point. Never a float epsilon.

    This is the `<` vs `<=` detector, and that is the most common LLM
    policy-translation error. Asserting *which side* the transition falls on is the
    half that does the work; asserting only that a transition exists passes for both
    readings and catches nothing.
    """
    raise NotImplementedError


def run_properties(
    bundle: "PolicyBundle",
    instrument: "Instrument",
    *,
    runner: "GateRunner",
    examples: Mapping[PropertyName, int] | None = None,
    seed_cases: Sequence["EvalCase"] = (),
    derandomize: bool = True,
) -> MetamorphicReport:
    """Run all four properties. `derandomize=True` in CI so the gate is reproducible;
    the nightly run flips it and raises the budgets to keep hunting."""
    raise NotImplementedError


def counterexample_to_case(
    counterexample: Counterexample,
    *,
    label_author: str,
    severity: str,
) -> "EvalCase":
    """Turn a property counterexample into a permanent, human-labeled corpus case.

    Requires a human `label_author` and severity like any other case — the property
    found the input, but a human still owns the answer key. Provenance is
    ``"metamorphic"`` with `transform` set from the counterexample. Without this step a
    property failure is fixed once and forgotten.
    """
    raise NotImplementedError
