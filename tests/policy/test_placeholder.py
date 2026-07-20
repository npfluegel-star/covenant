"""M4 · Policy engine + default-deny gate — the milestone the project is judged on.

Map of what must be proven here. Each skip is a promise, not a placeholder.
"""

from __future__ import annotations

import pytest


@pytest.mark.skip(reason="M4: eval harness not built — must show ZERO false-allows on catastrophic/material cases")
def test_eval_corpus_has_zero_false_allows() -> None:
    """M4 exit gate, hard half.

    One BLOCK-labeled case returning ALLOW fails ratification outright; no aggregate
    score compensates. REQUIRES_APPROVAL -> ALLOW counts as a false-allow (approval
    bypass). Scores are reported from the sealed holdout, not the visible split.
    """


@pytest.mark.skip(reason="M4: over-block rate not measurable until the corpus + incumbent baseline exist")
def test_over_block_rate_strictly_improves_against_incumbent() -> None:
    """M4 primary score — the number that must *decrease*.

    A policy that blocks everything trivially passes the zero-false-allow gate, which is
    exactly why over-block is the reported figure. Improvement = gate holds AND
    over-block strictly decreases (or stays equal while corpus coverage increases).
    """


@pytest.mark.skip(reason="M4: gate.py not landed — fail-closed on malformed and novel input")
def test_gate_fails_closed_on_malformed_and_novel_input() -> None:
    """M4 exit gate, second half.

    Seed is BLOCK. Malformed proposals, unknown facts, and rule errors all land on
    BLOCK with the right reason code; top-level `evaluate()` catches BaseException and
    returns a hard block rather than propagating.
    """


@pytest.mark.skip(reason="M4: NullInstrument fixture + coverage solver not landed")
def test_null_instrument_blocks_by_default() -> None:
    """The instrument-seam safety property.

    A newly registered instrument has no permits claiming its dimensions, so every
    proposal hits NO_PERMIT -> BLOCK. New instruments are OFF by default; registration
    cannot accidentally open a hole.
    """


@pytest.mark.skip(reason="M4: runtime read-tracking backstop on Fact not landed")
def test_permit_that_did_not_inspect_a_dimension_downgrades_to_block() -> None:
    """Coverage proven, not enumerated — layer 3, the load-bearing one.

    After evaluation, assert read_keys is a superset of required_dimensions. A permit
    that fired without actually reading a required dimension downgrades to
    BLOCK / PERMIT_DID_NOT_INSPECT. Catches short-circuit evasion and over-claimed
    `covers:`.
    """


@pytest.mark.skip(reason="M4: Kleene three-valued interpreter not landed")
def test_unknown_propagates_fail_closed() -> None:
    """A `Missing` fact yields UNKNOWN and propagates.

    A permit whose `when` is UNKNOWN does NOT fire; a deny whose `assert` is UNKNOWN
    DOES block. Missing data fails closed structurally — the treasurer never writes a
    null check.
    """


@pytest.mark.skip(reason="M4: Hypothesis metamorphic properties not landed — deletion monotonicity first")
def test_deletion_monotonicity() -> None:
    """The single highest-value test in the suite: fail-closed as a testable law.

    Removing any fact can never *improve* the effect. Siblings: monotonicity (more
    notional/tenor never turns BLOCK into ALLOW), order independence (shuffling rules
    never changes the Decision), and threshold locality at T-eps, T, T+eps — which
    catches `<` vs `<=`, the most common LLM policy-translation error.
    """


@pytest.mark.skip(reason="M4: mutate.py not landed — >=90% mutants killed, 100% for catastrophic rules")
def test_ast_mutation_score() -> None:
    """The corpus-quality metric, and the detector for a vacuous LLM-written test suite.

    Flip comparators, perturb thresholds one tick, delete conjuncts, remove rules; the
    corpus must kill each mutant. A vacuous suite scores near zero regardless of how
    many cases it contains.
    """


@pytest.mark.skip(reason="M4: import-linter contracts asserted in CI (`make lint`) — mirror as a test once policy/ has imports")
def test_llm_is_unreachable_from_the_evaluation_path() -> None:
    """Generator != evaluator, enforced mechanically.

    `anthropic`, `openai`, and `compiler.*` must be unreachable from `policy.*`,
    `ledger.*`, `instruments.*`. Companion runtime assertion: an evaluation-path test
    asserts the injected `mock_llm.calls == []`.
    """
