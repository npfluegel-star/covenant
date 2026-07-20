"""M6 · Audit ledger — hash chain, CAS blobs, pinned decimal context, replay.

M6 exit gate: a decision from weeks earlier replays byte-identically under the policy
version then in force.
"""

from __future__ import annotations

import pytest


@pytest.mark.skip(reason="M6: replay(strict) not landed — this is the M6 exit gate")
def test_strict_replay_reproduces_the_recorded_decision_hash() -> None:
    """`replay(seq, mode="strict")` asserts the recomputed Decision hash equals the

    recorded one, under the policy AST and MarketSnapshot in force at the time — not
    today's. If this cannot be made to pass, "replayable" is an aspiration and the
    product's central claim is unsupported.
    """


@pytest.mark.skip(reason="M6: counterfactual replay not landed")
def test_counterfactual_replay_reports_effect_changes_without_mutating_the_chain() -> None:
    """`mode="counterfactual"` is what powers the shadow-replay diff at ratification:

    "here are the 34 real trades this change would newly block, and the 6 it would newly
    allow." Must be read-only against the chain.
    """


@pytest.mark.skip(reason="M6: store.py not landed — append-only, hash-chained")
def test_ledger_is_append_only_and_tamper_evident() -> None:
    """Each record carries the hash of its predecessor.

    Editing or removing any earlier record breaks verification of every record after it.
    Rewriting history must be detectable, not merely discouraged.
    """


@pytest.mark.skip(reason="M6: policy AST inlining not landed")
def test_ledger_inlines_the_full_compiled_policy_ast_not_a_git_ref() -> None:
    """Git history can be rewritten; the ledger cannot.

    Volume is handled by CAS dedup keyed on `policy_bundle_hash` with a write-once object
    lock — NOT by "optimizing" into a git ref. That optimization is the failure.
    """


@pytest.mark.skip(reason="M6: code_provenance not landed — decimal.Context is the recorded pin")
def test_decimal_context_is_recorded_in_provenance_and_replay_honors_it() -> None:
    """Rounding drift across Python/library versions is the most likely cause of a failed

    one-year replay — likelier than the market data. The context parameters live in
    `code_provenance`; replay reinstalls them rather than trusting the ambient default.
    """


@pytest.mark.skip(reason="M6: canonicalization not landed — RFC 8785 JCS")
def test_canonicalization_is_stable_across_comment_and_ordering_changes() -> None:
    """Comments must not change the bundle hash; semantics always must.

    Determinism requirements asserted together: no dict-ordering dependence, no set
    iteration in output construction, no wall-clock read inside `policy/`.
    """


@pytest.mark.skip(reason="M6: nightly replay sampler not landed")
def test_replay_sampler_covers_a_random_slice_of_history() -> None:
    """Run from day one. Without a sampler, a replay break is discovered by an auditor."""
