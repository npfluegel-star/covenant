"""The labeled corpus case — design §6.A.

`EvalCase` is the atom of the whole verification story. It pairs a *complete,
replayable set of gate inputs* with a *human-owned grading key*.

Two properties are load-bearing and everything else in this package assumes them:

**1. The label is authored by a human, not by the thing being graded.**

    > LLM-generated cases enter the corpus ONLY after a human relabels them.

    An LLM writing both the policy and its own grading key is *the* central failure
    mode of this entire product. It produces a bundle that passes its own tests with
    a perfect score and blocks nothing real — the tests are a mirror of the same
    misreading of the English policy that the bundle encodes. There is no aggregate
    metric that detects this, because the metric is computed against the mirror.
    The only defense is provenance tracked per case and a human on the hook for the
    label. Hence `label_author`, which is a *person*, and which is REQUIRED for every
    case whose `severity` is not `"nuisance"`.

    Mechanically: a case with ``provenance == "llm_generated"`` is **not corpus-eligible**
    until a human has relabeled it, at which point its provenance is rewritten to
    ``"human_authored"`` (the LLM authored the *scenario*; the human authored the
    *label*, and the label is what is being trusted). ``validate()`` enforces this;
    the loader refuses ineligible cases rather than warning about them.

**2. The case is a complete input set, so it is replayable.**

    Every field the gate reads is captured: proposal, exposures, the content-addressed
    market snapshot, counterparty state. A case must be evaluable a year from now with
    no live system, or the harness measures drift rather than policy.

Target composition of the corpus (design §6.A) — tracked by `CorpusComposition`:

    ~40%  historical_ledger      (mined from real decisions, human-relabeled)
    ~25%  human_authored         (boundary cases: T, T±ε, missing facts)
    ~20%  metamorphic            (derived from a seed case by a property transform)
    ~15%  adversarial_selfplay   (generated to break the incumbent, human-relabeled)

The composition is a health check, not a hard gate: a corpus that is 90% metamorphic
is large, cheap, and blind to exactly the misreadings that matter.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING, Literal, Mapping, Sequence

if TYPE_CHECKING:  # domain types are owned by other modules; never imported at runtime here
    from covenant.exposure.engine import ExposureSet
    from covenant.market.snapshot import MarketSnapshot
    from covenant.policy.decision import Effect, ReasonCode
    from covenant.propose.generator import Proposal

__all__ = [
    "Severity",
    "Provenance",
    "SEVERITY_LEVELS",
    "PROVENANCE_KINDS",
    "GATED_SEVERITIES",
    "TARGET_COMPOSITION",
    "CounterpartyState",
    "EvalCase",
    "CorpusComposition",
    "CorpusIntegrityError",
    "load_corpus",
    "corpus_hash",
    "composition",
    "relabel",
]


# --------------------------------------------------------------------------- #
# Labels
# --------------------------------------------------------------------------- #

Severity = Literal["catastrophic", "material", "nuisance"]
"""How bad it is to get this case wrong.

- ``catastrophic`` — a false-allow here is a solvency, regulatory, or fraud event.
  Mutants of any rule implicated by a catastrophic case must be killed 100% (`mutate`).
- ``material`` — a false-allow is a real economic loss or a policy breach that an
  auditor would write up. Included in the hard zero-false-allow gate.
- ``nuisance`` — annoying but recoverable. NOT in the hard gate; still counted in the
  over-block rate, which is where nuisance cases do their work.
"""

Provenance = Literal[
    "human_authored",
    "llm_generated",
    "historical_ledger",
    "metamorphic",
    "adversarial_selfplay",
]
"""Where the *scenario* came from. Says nothing about who authored the *label* —
that is `EvalCase.label_author`, and it is always a human for gated severities."""

SEVERITY_LEVELS: tuple[Severity, ...] = ("catastrophic", "material", "nuisance")

PROVENANCE_KINDS: tuple[Provenance, ...] = (
    "human_authored",
    "llm_generated",
    "historical_ledger",
    "metamorphic",
    "adversarial_selfplay",
)

GATED_SEVERITIES: frozenset[str] = frozenset({"catastrophic", "material"})
"""The severities subject to the hard zero-false-allow gate (see `metrics`)."""

TARGET_COMPOSITION: Mapping[str, float] = {
    "historical_ledger": 0.40,
    "human_authored": 0.25,
    "metamorphic": 0.20,
    "adversarial_selfplay": 0.15,
    "llm_generated": 0.00,  # never corpus-eligible unrelabeled; see module docstring
}


@dataclass(frozen=True)
class CounterpartyState:
    """Placeholder for the counterparty snapshot a case pins.

    Declared here only so `EvalCase` is fully typed ahead of the instruments/policy
    petals. When `covenant.policy.facts` lands its real counterparty type, this alias
    is replaced by an import — the eval package must not own a domain type.
    """

    raw: Mapping[str, object]


# --------------------------------------------------------------------------- #
# The case
# --------------------------------------------------------------------------- #


@dataclass(frozen=True)
class EvalCase:
    """One labeled, replayable gate scenario. Design §6.A, field-for-field.

    Frozen because a case is a *commitment*: it is hashed into `corpus_hash`, which
    is one of the three things a ratifier signs over. A mutable case means a signature
    that attests to nothing.

    Fields
    ------
    case_id
        Stable identity. Used in diffs and in the mutation report, so it must survive
        a corpus reshuffle — derive it from content, never from list position.
    proposal, exposures, market_snapshot, counterparty_state
        The complete gate input set. Sufficient to evaluate offline, forever.
    expected_effect
        The human's answer key: what the gate SHOULD return.
    expected_reason_code
        Optional secondary key. Right effect via the wrong rule is a latent bug — it
        surfaces as the wrong human explanation on a real trade — so reason-code
        precision is reported separately (see `metrics.reason_code_precision`).
        ``None`` means the labeler declined to pin the reason; the case then does not
        contribute to reason-code precision rather than counting as a free pass.
    severity
        See `Severity`. Drives the hard gate and the mutation threshold.
    provenance
        See `Provenance`. Drives corpus-composition health and eligibility.
    label_author
        **A HUMAN.** Required (non-empty, and not a model identifier) for every case
        with ``severity != "nuisance"``. This is the accountability record: if a
        catastrophic case is mislabeled, this field names who to ask.
    labeled_at
        When the human signed off. A relabel updates it; a scenario edit invalidates it.
    seed_case_id
        For ``metamorphic`` cases: the case this was derived from, and the transform
        applied. Keeps a derived-case explosion traceable back to a human-labeled root.
    transform
        Name of the metamorphic transform (see `metamorphic`), if any.
    notes
        Free text from the labeler. Why this case exists; what it is guarding.
    """

    case_id: str
    proposal: "Proposal"
    exposures: "ExposureSet"
    market_snapshot: "MarketSnapshot"
    counterparty_state: CounterpartyState
    expected_effect: "Effect"
    expected_reason_code: "ReasonCode | None"
    severity: Severity
    provenance: Provenance
    label_author: str
    labeled_at: datetime
    seed_case_id: str | None = None
    transform: str | None = None
    notes: str = ""

    def __post_init__(self) -> None:
        """Structural validation only (cheap, always-on).

        Enforces the two invariants that must never be bypassed:
        a human `label_author` whenever ``severity != "nuisance"``, and rejection of
        raw ``llm_generated`` provenance. Raises `CorpusIntegrityError`.
        """
        raise NotImplementedError

    @property
    def is_gated(self) -> bool:
        """True if this case participates in the hard zero-false-allow gate."""
        raise NotImplementedError

    def content_hash(self) -> str:
        """SHA-256 over JCS(canonical form of inputs + label).

        Two cases with identical inputs and identical labels hash identically, so a
        duplicated case cannot inflate corpus size. Notes and `labeled_at` are excluded
        — they are metadata, not content.
        """
        raise NotImplementedError


class CorpusIntegrityError(Exception):
    """Raised when a case or corpus violates a labeling invariant.

    Deliberately an error and not a warning. A corpus that quietly drops an invalid
    case is a corpus whose reported score is over a set nobody chose.
    """


@dataclass(frozen=True)
class CorpusComposition:
    """Observed provenance mix of a corpus, against `TARGET_COMPOSITION`."""

    total: int
    by_provenance: Mapping[Provenance, int]
    by_severity: Mapping[Severity, int]
    unlabeled_reason_codes: int
    distinct_label_authors: int

    def deviations(self) -> Mapping[Provenance, float]:
        """Signed fractional deviation from `TARGET_COMPOSITION`, per provenance."""
        raise NotImplementedError

    def render(self) -> str:
        """Human-readable table. Reported at ratification; not a gate."""
        raise NotImplementedError


# --------------------------------------------------------------------------- #
# Loading
# --------------------------------------------------------------------------- #


def load_corpus(
    root: str,
    *,
    split: Literal["visible", "holdout"] = "visible",
    strict: bool = True,
) -> tuple[EvalCase, ...]:
    """Load and validate a corpus split from disk.

    `split="holdout"` reads `eval/holdout/` — sealed, CI-only, and never shown to the
    compiler. Loading it outside CI is what a `CI` environment assertion is for; see
    `holdout/README.md`.

    `strict=True` (default) raises `CorpusIntegrityError` on the first invalid case.
    `strict=False` exists only for corpus-authoring tooling and must never be used by
    the harness — a permissive load silently changes what the reported score covers.
    """
    raise NotImplementedError


def corpus_hash(cases: Sequence[EvalCase]) -> str:
    """SHA-256 over the sorted `content_hash` of every case.

    One of the three hashes a ratifier signs (`policy_bundle_hash`, `corpus_hash`,
    `harness_report_hash`). Order-independent by construction, so a reshuffle is not
    a corpus change.
    """
    raise NotImplementedError


def composition(cases: Sequence[EvalCase]) -> CorpusComposition:
    """Compute the observed provenance/severity mix. Reported, never gating."""
    raise NotImplementedError


def relabel(
    case: EvalCase,
    *,
    expected_effect: "Effect",
    expected_reason_code: "ReasonCode | None",
    severity: Severity,
    label_author: str,
    labeled_at: datetime,
    notes: str = "",
) -> EvalCase:
    """The human relabel step — the ONLY path from `llm_generated` into the corpus.

    Returns a new case with the human's label and `provenance` rewritten to
    ``"human_authored"``: the LLM authored the scenario, the human authored the label,
    and the label is the part being trusted.

    Refuses to relabel with a `label_author` that looks like a model identifier. That
    check is a speed bump, not a security boundary — the real control is that a named
    person is on the record for every catastrophic label.
    """
    raise NotImplementedError
