"""The harness — runs the corpus, scores it, and reports. Design §6.

The harness is the thing ratification calls. It is deliberately thin: it owns
orchestration and reporting, and delegates every judgment to `metrics`, `mutate`,
`metamorphic`, and `shadow`. Adding a number here that is not defined in one of those
modules is how a report starts flattering the policy it grades.

Four independent components, because any one of them is defeatable
------------------------------------------------------------------
1. **Labeled corpus + metrics** — does the candidate get the right answers?
2. **Mutation testing** — is the corpus capable of detecting a wrong answer at all?
3. **Metamorphic properties** — do the structural laws hold on inputs nobody wrote?
4. **Shadow replay diff** — what does this change do to the real trades in the ledger?

Ratification requires **all four**, and `HarnessReport.passes_ratification` is the
conjunction. It is a hard AND, not a weighted score: each component covers a failure
the others are blind to. A corpus can be vacuous (caught by 2), a mutation suite can
be structurally satisfied by a policy that misreads the English (caught by 4), and
properties can hold on a policy that gets every real case wrong (caught by 1).

Reported scores come from the **holdout**
-----------------------------------------
`run()` takes a split. Iteration uses ``visible``; the number that goes in the report
and under the ratifier's signature comes from ``holdout``, which the compiler has
never seen. See `holdout/README.md`. A harness run that reports a visible-split score
as the headline is a harness run that has measured nothing.

No API key, ever
----------------
Nothing in this package calls a model. Where an LLM is conceptually involved (candidate
case generation, narration), the harness takes an injected `LLM` callable — use the
`LLM` protocol and `MockLLM` from `~/keel/keel/llm.py` rather than rebuilding one.
Tests pass a fake. This is a house rule and there is no exception for "just this one".
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING, Callable, Literal, Sequence

if TYPE_CHECKING:
    from covenant.instruments.base import Instrument
    from covenant.ledger.store import LedgerStore
    from covenant.policy.decision import Decision
    from covenant.policy.dsl.bundle import PolicyBundle

    from covenant.eval.case import CorpusComposition, EvalCase
    from covenant.eval.metamorphic import MetamorphicReport
    from covenant.eval.metrics import CaseResult, ImprovementClaim, MetricSet
    from covenant.eval.mutate import MutationReport
    from covenant.eval.shadow import ShadowDiff

__all__ = [
    "Split",
    "GateRunner",
    "HarnessConfig",
    "HarnessReport",
    "run",
    "run_corpus",
    "render_report",
    "report_hash",
]

Split = Literal["visible", "holdout"]

GateRunner = Callable[["EvalCase", "PolicyBundle", "Instrument"], "Decision"]
"""How the harness evaluates one case.

Injected rather than imported so the harness can be unit-tested against a stub gate,
and so `mutate` and `shadow` can reuse the same evaluation path they are grading.
The real implementation is `covenant.policy.gate.evaluate`, adapted.
"""


@dataclass(frozen=True)
class HarnessConfig:
    """Everything that changes a run's verdict, in one hashable object.

    Every threshold lives here rather than as a literal in a function body, so the
    report can state the bar it was judged against. A threshold that is not in the
    report is a threshold that can be quietly lowered.
    """

    mutation_threshold: float = 0.90
    """§6.C.2 — at least 90% of mutants must be killed by the corpus."""

    catastrophic_mutation_threshold: float = 1.00
    """100% for mutants of any rule implicated by a catastrophic-severity case.
    Not tunable in practice: the value is 1.0 and lowering it is a policy change."""

    metamorphic_examples: int = 200
    """Hypothesis examples per property. Deletion monotonicity gets more (see
    `metamorphic.PROPERTY_BUDGETS`) because it is the highest-value test in the suite."""

    require_shadow_diff: bool = True
    """A candidate cannot be ratified without a reviewed diff over the real ledger.
    False is permitted only for a greenfield deployment with an empty ledger, and the
    report says so explicitly rather than omitting the section."""

    allow_over_block_waiver: bool = False
    """§6.D permits waiving the over-block regression *with a written reason*. There
    is NO equivalent waiver for the zero-false-allow gate, and none may be added."""

    waiver_reason: str = ""

    def validate(self) -> None:
        """Reject a config that has been softened past the design's floors.

        Specifically: `catastrophic_mutation_threshold < 1.0`, `mutation_threshold`
        below 0.90, or an over-block waiver with an empty reason.
        """
        raise NotImplementedError

    def config_hash(self) -> str:
        raise NotImplementedError


@dataclass(frozen=True)
class HarnessReport:
    """The full verdict. Signed over (with the bundle and corpus hashes) at ratification.

    `passes_ratification` is the conjunction of all four components. It is computed,
    never set: there is no constructor path that produces a passing report from a
    failing component.
    """

    # --- identity -------------------------------------------------------- #
    policy_bundle_hash: str
    corpus_hash: str
    config_hash: str
    engine_version: str
    split: Split
    run_at: datetime

    # --- the four components --------------------------------------------- #
    metrics: "MetricSet"
    """1. Labeled corpus. Hard gate + over-block (primary) + reason-code precision."""

    mutation: "MutationReport"
    """2. Corpus quality. Near-zero score means the corpus is vacuous, whatever its size."""

    metamorphic: "MetamorphicReport"
    """3. Structural laws, chiefly deletion monotonicity — fail-closed as a testable law."""

    shadow: "ShadowDiff | None"
    """4. Counterfactual replay over the real ledger. `None` only when the ledger is
    empty AND `require_shadow_diff` is False."""

    # --- context ---------------------------------------------------------- #
    composition: "CorpusComposition"
    improvement: "ImprovementClaim"
    case_results: tuple["CaseResult", ...]
    config: HarnessConfig

    @property
    def passes_ratification(self) -> bool:
        """All four components pass. A hard AND — no component is weighted.

            metrics.gate.passed                      (zero false-allows)
            AND mutation.passed                      (>=90%, 100% catastrophic)
            AND metamorphic.passed                   (all four properties)
            AND (shadow reviewed or explicitly waived by config)
            AND (improvement.holds or an over-block waiver with a written reason)

        The gate term has no waiver and must never acquire one.
        """
        raise NotImplementedError

    @property
    def blocking_failures(self) -> tuple[str, ...]:
        """Human-readable list of exactly which components failed and why.

        A failing report must say *what* failed, in the first ten lines. A ratifier
        who has to read a table to find the failure will eventually not find it.
        """
        raise NotImplementedError

    def report_hash(self) -> str:
        """SHA-256 over JCS of the report. One of the three hashes signed at
        ratification, alongside `policy_bundle_hash` and `corpus_hash`."""
        raise NotImplementedError


# --------------------------------------------------------------------------- #
# Running
# --------------------------------------------------------------------------- #


def run_corpus(
    cases: Sequence["EvalCase"],
    bundle: "PolicyBundle",
    instrument: "Instrument",
    *,
    runner: GateRunner,
) -> tuple["CaseResult", ...]:
    """Evaluate every case and pair each with its label.

    Total: a case that raises is recorded as a `RULE_ERROR` decision rather than
    aborting the run. The gate itself already catches `BaseException` and hard-blocks;
    the harness must not be the layer that turns one bad case into no report at all.
    """
    raise NotImplementedError


def run(
    bundle: "PolicyBundle",
    instrument: "Instrument",
    *,
    corpus_root: str,
    split: Split = "holdout",
    runner: GateRunner,
    ledger: "LedgerStore | None" = None,
    incumbent: "PolicyBundle | None" = None,
    config: HarnessConfig | None = None,
) -> HarnessReport:
    """Run all four components and produce the full report.

    Order matters for turnaround, not for the verdict: corpus metrics first (fastest,
    and the most common failure), then metamorphic, then mutation (slowest — it is a
    full corpus run per mutant), then the shadow diff over the ledger.

    `split` defaults to ``holdout`` deliberately. A caller iterating on a candidate
    passes ``visible`` explicitly and thereby states, in the call site, that the
    resulting number is not a reportable score.
    """
    raise NotImplementedError


def render_report(report: HarnessReport) -> str:
    """Markdown report for a human ratifier.

    Structure is fixed, and the order is the point:

        1. VERDICT and, if failing, `blocking_failures` — first, unmissable.
        2. Hard gate: zero false-allows. Every violation named in full, never a count.
        3. Over-block rate vs incumbent — the headline number, with the delta.
        4. Reason-code precision + the confusion pairs.
        5. Mutation score, with surviving mutants listed (they are corpus gaps).
        6. Metamorphic property results, deletion monotonicity first.
        7. **The shadow diff** — the trades that change, grouped by reason. This is
           the section the ratifier actually approves; see `shadow`.
        8. Corpus composition + coverage.

    Contains no accuracy figure and no composite score. Every number traces to a
    concrete, inspectable check.
    """
    raise NotImplementedError


def report_hash(report: HarnessReport) -> str:
    """Convenience alias for `HarnessReport.report_hash`, for the ratify workflow."""
    raise NotImplementedError
