"""Mutation testing of the policy AST — design §6.C.2.

**Mutation score is the corpus quality metric.** Read that again before touching this
module, because it is what the whole thing is for.

The problem it solves
---------------------
An LLM asked to compile an English policy will happily also write the tests. Those
tests will pass. They will pass because they were generated from the same reading of
the English that produced the bundle — so a misreading is encoded identically in both,
and the corpus confirms the bug instead of catching it. Nothing in a per-case metric
detects this: a vacuous suite reports 100% on everything.

Mutation testing detects it directly, and it is close to the only thing that does.
Deliberately break the policy AST — one small, semantically meaningful change at a
time — and ask whether the corpus notices. A corpus that cannot detect a flipped
comparator cannot detect a flipped comparator that the LLM wrote by accident.

    **A vacuous LLM-written test suite scores near zero regardless of case count.**

That is the signal. Corpus size is not evidence of anything; mutation score is.

The mutation operators
----------------------
Small and semantically meaningful, applied to the *typed AST*, never to source text:

- **flip comparator** — ``<`` ↔ ``<=``, ``>`` ↔ ``>=``, ``==`` ↔ ``!=``, ``<`` ↔ ``>``.
  The off-by-one boundary family. This is the most common LLM policy-translation error
  and it is exactly what `metamorphic.threshold_locality` also hunts, from the other side.
- **perturb threshold ±1 tick** — a numeric literal moved by one tick of its declared
  precision (a `Decimal` quantum, a day, a basis point). Never a percentage nudge:
  a threshold moved by 5% is a *different policy*, easily killed and proves nothing.
  One tick is the smallest change that must still be caught.
- **delete conjunct** — drop one operand of an ``and``. Turns a tight permit into a
  loose one, which is the dangerous direction.
- **remove rule** — delete a rule entirely. Removing a deny should be caught by a
  BLOCK-labeled case; removing a permit should be caught by an ALLOW-labeled one.

Thresholds
----------
- **≥ 90% of all mutants killed.**
- **100% for mutants of any rule implicated by a catastrophic-severity case.** Not
  negotiable and not tunable — a surviving catastrophic mutant means the corpus has
  no case that distinguishes the policy from a subtly broken version of itself, on
  the rules where being wrong is worst.

Equivalent mutants
------------------
Some mutants are semantically identical to the original (perturbing a threshold on an
unreachable rule; deleting a conjunct implied by another). They cannot be killed and
would drag the score down forever. They are marked `equivalent=True` and excluded from
the denominator — but **only with a written justification recorded on the mutant**, and
they are listed in the report. Unjustified equivalence-marking is how a mutation score
gets laundered, so the marking is a reviewed act, not an automatic classification.

Survivors are the output
------------------------
The score is the headline, but the *list of surviving mutants* is the useful artifact:
each survivor names a specific policy change that no case in the corpus notices. That
is a corpus gap with a ready-made repro — write the case that kills it.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal, Mapping, Sequence

if TYPE_CHECKING:
    from covenant.instruments.base import Instrument
    from covenant.policy.dsl.ast import Node
    from covenant.policy.dsl.bundle import PolicyBundle

    from covenant.eval.case import EvalCase
    from covenant.eval.harness import GateRunner

__all__ = [
    "MutationOperator",
    "OPERATORS",
    "Mutant",
    "MutantOutcome",
    "MutationReport",
    "generate_mutants",
    "run_mutation_testing",
    "mark_equivalent",
]

MutationOperator = Literal[
    "flip_comparator",
    "perturb_threshold",
    "delete_conjunct",
    "remove_rule",
]

OPERATORS: tuple[MutationOperator, ...] = (
    "flip_comparator",
    "perturb_threshold",
    "delete_conjunct",
    "remove_rule",
)


@dataclass(frozen=True)
class Mutant:
    """One deliberately broken policy bundle, plus what was broken and where.

    `bundle` is a complete, typechecked bundle — mutation happens on the typed AST and
    the result is re-typechecked. A mutant that fails typechecking is discarded rather
    than counted: it could never have been produced by a compiler and killing it proves
    nothing.
    """

    mutant_id: str
    operator: MutationOperator
    rule_id: str
    node_path: tuple[str | int, ...]
    """Path from the rule root to the mutated node — makes a survivor locatable."""

    original: "Node | None"
    mutated: "Node | None"
    """`None` on one side for `remove_rule`."""

    bundle: "PolicyBundle"
    description: str
    """Human-readable, e.g. ``deny.coverage_cap_long_dated: tenor_days > 183 -> >= 183``."""

    touches_catastrophic_rule: bool
    """True if any catastrophic-severity case implicates this rule. Subject to the
    100% threshold."""

    equivalent: bool = False
    equivalence_justification: str = ""


@dataclass(frozen=True)
class MutantOutcome:
    """Whether the corpus noticed."""

    mutant: Mutant
    killed: bool
    killed_by: tuple[str, ...]
    """Case ids whose result changed under the mutant. Empty for a survivor."""

    error: str | None = None
    """Set if the mutant bundle failed to evaluate at all. Counts as killed —
    a policy that crashes is a policy the gate hard-blocks — but is reported
    separately, because crash-kills inflate a score without proving discrimination.
    """


@dataclass(frozen=True)
class MutationReport:
    """The corpus quality verdict."""

    total_generated: int
    equivalent_excluded: int
    scored: int
    killed: int
    survivors: tuple[MutantOutcome, ...]
    crash_kills: int

    catastrophic_scored: int
    catastrophic_killed: int
    catastrophic_survivors: tuple[MutantOutcome, ...]

    by_operator: Mapping[MutationOperator, tuple[int, int]]
    """operator -> (killed, scored). A single operator with a low kill rate names the
    *kind* of bug the corpus is blind to — usually `perturb_threshold`, which means
    no boundary cases."""

    threshold: float
    catastrophic_threshold: float

    @property
    def score(self) -> float:
        """`killed / scored`. NaN if no mutants were scored — never 1.0.

        A bundle so small it generates no mutants has an *unmeasured* corpus, not a
        perfect one.
        """
        raise NotImplementedError

    @property
    def catastrophic_score(self) -> float:
        raise NotImplementedError

    @property
    def passed(self) -> bool:
        """`score >= threshold AND catastrophic_score >= catastrophic_threshold`."""
        raise NotImplementedError

    def render(self) -> str:
        """Report section. Lists EVERY survivor with its description — each one is a
        corpus gap with a ready-made repro."""
        raise NotImplementedError


# --------------------------------------------------------------------------- #
# Generation and execution
# --------------------------------------------------------------------------- #


def generate_mutants(
    bundle: "PolicyBundle",
    *,
    operators: Sequence[MutationOperator] = OPERATORS,
    catastrophic_rule_ids: frozenset[str] = frozenset(),
    seed: int = 0,
    max_mutants: int | None = None,
) -> tuple[Mutant, ...]:
    """Enumerate mutants of the typed AST.

    Deterministic given `(bundle, operators, seed)` — a mutation score that varies
    run to run cannot be a ratification gate. `max_mutants` samples deterministically
    when the full set is too large; the report records that it sampled, and a sampled
    run never satisfies the catastrophic 100% threshold (those are always exhaustive).

    Mutants that fail re-typechecking are discarded, not counted.
    """
    raise NotImplementedError


def run_mutation_testing(
    bundle: "PolicyBundle",
    cases: Sequence["EvalCase"],
    instrument: "Instrument",
    *,
    runner: "GateRunner",
    threshold: float = 0.90,
    catastrophic_threshold: float = 1.00,
    seed: int = 0,
) -> MutationReport:
    """Run the corpus against every mutant and report the kill rate.

    A mutant is **killed** if any case's `Decision` effect differs from the effect
    that case produced under the original bundle. Reason-code-only differences do not
    kill: they matter for reason-code precision, but a mutation the corpus detects
    only as a changed explanation has not been shown to change any outcome.

    Cost note: this is O(mutants x cases) full gate evaluations and it is the slowest
    thing in the harness by a wide margin. Run it last, cache per-case baseline
    decisions, and short-circuit a mutant as soon as one case kills it.
    """
    raise NotImplementedError


def mark_equivalent(mutant: Mutant, justification: str) -> Mutant:
    """Mark a mutant as semantically equivalent, excluding it from the denominator.

    Requires a non-empty justification and refuses without one. Equivalence marking is
    the one place a mutation score can be laundered, so every exclusion is written
    down and printed in the report.
    """
    raise NotImplementedError
