"""The metrics — design §6.B. What "better" means, precisely.

Read this before adding any number to a report.

The hard gate: ZERO false-allows
--------------------------------
On every case whose `severity` is ``catastrophic`` or ``material``, the candidate
policy must not return an effect weaker than the label.

    **One BLOCK-labeled case returning ALLOW fails ratification outright.
    No aggregate score can compensate.**

This is not a threshold that can be tuned, traded off, or averaged away. It is a
predicate: `false_allows == 0`. A candidate with a beautiful over-block rate and one
false-allow on a material case is rejected. There is no waiver path in the code —
if a false-allow is genuinely a mislabeled case, the fix is to fix the *label*, with
a named human author, not to relax the gate.

**`REQUIRES_APPROVAL -> ALLOW` counts as a false-allow.** This is the approval bypass,
and it is the subtle one: the trade goes through without the sign-off the policy
requires. It is not a "nearly right" answer; it is the control failing open. The
`Effect` lattice makes this mechanical — any candidate effect strictly *less* than
the labeled effect is a false-allow, since ``ALLOW < REQUIRES_APPROVAL < BLOCK``.

The primary reported score: OVER-BLOCK RATE
-------------------------------------------
The fraction of cases labeled ``ALLOW`` or ``REQUIRES_APPROVAL`` that the candidate
blocks (or over-escalates).

**Why over-block and not the gate metric?** Because the gate metric is trivially
gameable: *a policy that blocks everything passes it perfectly.* A rule set of one
line — deny everything — has zero false-allows and is worthless. So the gate metric
is a floor you must clear, and over-block is the number that must actually *improve*.
Reporting the gate metric as the headline would let a candidate look better by being
more useless. Over-block is what measures whether the policy is a control or a wall.

Operationally, over-block is also the number the buyer feels: it is the count of
legitimate hedges the treasury team has to argue about at 4pm on a value date.

The secondary score: REASON-CODE PRECISION
------------------------------------------
Of the cases where the candidate returned the labeled effect *and* the case pins an
expected reason code, the fraction where the reason code also matches.

Right outcome via the wrong rule is a latent bug. It blocks correctly today and, at
the next policy edit, blocks for a reason that no longer holds — and in the meantime
it shows the human the wrong explanation, which is the product's actual output. Cases
with ``expected_reason_code is None`` are *excluded from the denominator*, not counted
as passes.

What is deliberately NOT here: ACCURACY
--------------------------------------
Accuracy is meaningless and gameable on an imbalanced safety corpus. If 85% of cases
are BLOCK, a constant-BLOCK policy scores 85% and a genuinely good policy that gets
one hard case wrong may score lower. Do not add it. Do not add F1 over a fused
positive class either — it hides which direction the errors run, and the two
directions have wildly different costs.

Reuse note
----------
`~/counterpart/diligence/eval/score.py` and `eval_lens.py` carry `roc_auc`, `pr_auc`
and `ece`. They are **deliberately not reused here**: they score a *ranking* or a
*calibrated probability*, and this gate emits a categorical `Effect` with no score
attached. Copying them in would produce numbers that look rigorous and mean nothing.
If a scored variant of the gate ever appears (e.g. a confidence on a compiler
suggestion), copy those three functions in cleanly with attribution at that point.

The improvement claim
---------------------
    gate holds (false_allows == 0)
      AND (over_block_rate strictly decreases
           OR over_block_rate is equal while corpus coverage increases)

"Equal while coverage increases" is the honest case for a candidate that is no more
permissive but is now *proven* over more of the fact lattice.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Mapping, Sequence

if TYPE_CHECKING:
    from covenant.policy.decision import Decision, Effect, ReasonCode

    from covenant.eval.case import EvalCase, Severity

__all__ = [
    "CaseResult",
    "FalseAllow",
    "GateMetric",
    "OverBlockMetric",
    "ReasonCodePrecision",
    "MetricSet",
    "ImprovementClaim",
    "evaluate_case_result",
    "gate_metric",
    "over_block_rate",
    "reason_code_precision",
    "compute_metrics",
    "compare",
]


@dataclass(frozen=True)
class CaseResult:
    """One case, its label, and what the candidate actually returned."""

    case: "EvalCase"
    decision: "Decision"

    @property
    def actual_effect(self) -> "Effect":
        raise NotImplementedError

    @property
    def actual_reason_code(self) -> "ReasonCode":
        raise NotImplementedError

    @property
    def is_false_allow(self) -> bool:
        """`actual_effect < expected_effect` — the candidate was more permissive.

        Covers both BLOCK->ALLOW and BLOCK->REQUIRES_APPROVAL, and critically
        REQUIRES_APPROVAL->ALLOW (the approval bypass).
        """
        raise NotImplementedError

    @property
    def is_over_block(self) -> bool:
        """`actual_effect > expected_effect` — the candidate was more restrictive.

        Includes over-escalation (ALLOW -> REQUIRES_APPROVAL), which is a real cost:
        it burns a Treasurer's signature on a trade the policy permits outright.
        """
        raise NotImplementedError


@dataclass(frozen=True)
class FalseAllow:
    """A single gate violation, carried in full so the report names it.

    A false-allow is never summarized as a count alone. The report prints the case,
    both effects, and the firing rules — because the ratifier's next action is to read
    the rule that let it through.
    """

    case_id: str
    severity: "Severity"
    expected_effect: "Effect"
    actual_effect: "Effect"
    expected_reason_code: "ReasonCode | None"
    actual_reason_code: "ReasonCode"
    firing_rule_ids: tuple[str, ...]
    is_approval_bypass: bool
    label_author: str

    def render(self) -> str:
        """One-line human summary for the failure report."""
        raise NotImplementedError


@dataclass(frozen=True)
class GateMetric:
    """The hard gate. `passed` is a predicate, never a score.

    `passed == (len(false_allows) == 0)`. Nothing else feeds it.
    """

    gated_case_count: int
    false_allows: tuple[FalseAllow, ...]
    approval_bypass_count: int

    @property
    def passed(self) -> bool:
        """True iff there are zero false-allows on catastrophic + material cases."""
        raise NotImplementedError


@dataclass(frozen=True)
class OverBlockMetric:
    """The primary reported score. Lower is better; this is what must improve."""

    permissive_case_count: int
    """Denominator: cases labeled ALLOW or REQUIRES_APPROVAL."""

    over_blocked: tuple[str, ...]
    """Case ids the candidate blocked or over-escalated."""

    rate: float
    """`len(over_blocked) / permissive_case_count`. NaN if the denominator is 0 —
    an empty denominator is reported as unmeasured, never as a perfect 0.0."""

    by_severity: Mapping["Severity", float]
    by_reason_code: Mapping["ReasonCode", int]
    """Grouped so the ratifier can see *which rule* is doing the over-blocking."""


@dataclass(frozen=True)
class ReasonCodePrecision:
    """Secondary score. Denominator excludes cases with no pinned reason code."""

    scored_case_count: int
    correct: int
    rate: float
    confusions: Mapping[tuple["ReasonCode", "ReasonCode"], int]
    """(expected, actual) -> count. The confusion pairs are the useful output —
    they name the rule that is standing in for the rule that should have fired."""

    unpinned_case_count: int
    """Cases excluded because `expected_reason_code is None`. Reported, so an
    unpinned corpus cannot masquerade as a high-precision one."""


@dataclass(frozen=True)
class MetricSet:
    """The four numbers a harness run produces, plus what they were computed over."""

    gate: GateMetric
    over_block: OverBlockMetric
    reason_codes: ReasonCodePrecision
    coverage: "CoverageMetric"

    total_cases: int
    corpus_hash: str
    split: str

    @property
    def passes_gate(self) -> bool:
        raise NotImplementedError

    def render(self) -> str:
        """Report text. Leads with the gate verdict, then over-block as the headline
        number, then reason-code precision. Never prints an accuracy."""
        raise NotImplementedError


@dataclass(frozen=True)
class CoverageMetric:
    """How much of the fact lattice the corpus actually exercises.

    Not a quality score — it is the tiebreaker in the improvement claim ("over-block
    equal while coverage increases"). Measured as the fraction of the instrument's
    declared `policy_dimensions()` that at least one case varies, plus the number of
    distinct rules that fire at least once across the corpus. A rule no case ever
    fires is a rule the corpus does not test.
    """

    dimensions_exercised: int
    dimensions_total: int
    rules_fired: frozenset[str]
    rules_never_fired: frozenset[str]

    @property
    def dimension_coverage(self) -> float:
        raise NotImplementedError


@dataclass(frozen=True)
class ImprovementClaim:
    """The verdict of comparing a candidate against the incumbent.

    `holds` is true only when the gate passes AND (over-block strictly decreases OR
    over-block is equal while coverage increases). Anything else is not an improvement,
    however good the narrative.
    """

    holds: bool
    gate_passed: bool
    over_block_delta: float
    coverage_delta: float
    rationale: str

    def render(self) -> str:
        raise NotImplementedError


# --------------------------------------------------------------------------- #
# Computation
# --------------------------------------------------------------------------- #


def evaluate_case_result(case: "EvalCase", decision: "Decision") -> CaseResult:
    """Pair a case with the decision the candidate produced. Pure; no evaluation."""
    raise NotImplementedError


def gate_metric(results: Sequence[CaseResult]) -> GateMetric:
    """The hard gate over catastrophic + material cases only.

    Nuisance cases are excluded from the gate by design — a nuisance false-allow is
    a bug worth reporting, not a ratification blocker. It still shows in the report.
    """
    raise NotImplementedError


def over_block_rate(results: Sequence[CaseResult]) -> OverBlockMetric:
    """The primary reported score. See module docstring for why this is the headline.

    Denominator is cases labeled ALLOW or REQUIRES_APPROVAL, across ALL severities —
    a nuisance-severity legitimate trade being blocked is exactly the cost this
    metric exists to make visible.
    """
    raise NotImplementedError


def reason_code_precision(results: Sequence[CaseResult]) -> ReasonCodePrecision:
    """Right outcome, right rule.

    Scored only over cases where the effect matched AND the case pins an expected
    reason code. A case that got the effect wrong is already counted by the gate or
    the over-block rate; double-counting it here would blur both.
    """
    raise NotImplementedError


def compute_metrics(
    results: Sequence[CaseResult],
    *,
    corpus_hash: str,
    split: str,
    coverage: "CoverageMetric",
) -> MetricSet:
    """Assemble the full metric set from per-case results."""
    raise NotImplementedError


def compare(candidate: MetricSet, incumbent: MetricSet | None) -> ImprovementClaim:
    """Evaluate the improvement claim (module docstring, final section).

    `incumbent is None` (first ratification, no prior policy) yields a claim that
    holds iff the gate passes — with a rationale saying explicitly that no
    improvement was demonstrated, only a floor cleared. Do not report a first
    ratification as an improvement.
    """
    raise NotImplementedError
