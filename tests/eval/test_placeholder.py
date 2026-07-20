"""Eval harness · plus the M5 (hedge accounting) and M7 (LLM layer) exit gates.

The harness is the regression baseline for everything after M4. The bar is *proving
improvement*, not proving non-breakage — a suite that only shows "nothing broke" does not
satisfy the fourth invariant.
"""

from __future__ import annotations

import pytest


# --- harness mechanics ----------------------------------------------------------------


@pytest.mark.skip(reason="Eval: harness.py not landed — scores must come from the SEALED holdout")
def test_reported_scores_come_from_the_sealed_holdout() -> None:
    """~25% of the corpus lives in `eval/holdout/`, hash-committed, CI-only, and is never

    shown to the compiler. The visible split is for iteration; the holdout is the number
    that is reported. Anti-gaming mechanism 1 of 4 — any one alone is defeatable.
    """


@pytest.mark.skip(reason="Eval: corpus labeling discipline not enforceable until the corpus exists")
def test_llm_generated_cases_require_a_human_relabel_before_entering_the_corpus() -> None:
    """The central failure mode of this entire product is an LLM writing both the policy

    and its own grading key. Every case with severity != "nuisance" carries a human
    `label_author`; an unrelabeled `llm_generated` case must be rejected by the loader,
    not merely discouraged in a doc.
    """


@pytest.mark.skip(reason="Eval: improvement claim not computable without an incumbent baseline")
def test_improvement_claim_requires_gate_plus_strictly_lower_over_block() -> None:
    """Improvement = zero-false-allow gate holds AND over-block strictly decreases, or

    stays equal while corpus coverage increases. Secondary check: reason-code precision,
    because the right outcome via the wrong rule is a latent bug that surfaces later as
    the wrong human explanation.
    """


@pytest.mark.skip(reason="Eval: shadow.py not landed")
def test_shadow_replay_diff_groups_changed_decisions_by_reason() -> None:
    """The ratifier approves *the diff*, not a score.

    Counterfactually replays a candidate bundle over the entire ledger. In practice this
    is what actually catches a misreading of the English policy.
    """


# --- M5 · hedge accounting as policy ---------------------------------------------------


@pytest.mark.skip(reason="M5: eligibility + effectiveness rules not landed — this is the M5 exit gate")
def test_eligibility_and_effectiveness_run_as_policy_checks_under_both_frameworks() -> None:
    """M5 exit gate: prospective and retrospective effectiveness tests produce correct

    outcomes on fixtures under `US_GAAP` and `IFRS`. The divergence that must branch:
    ASU 2017-12 ELIMINATED CFH ineffectiveness under US GAAP while IFRS 9 RETAINED it
    (lower-of test, excess to P&L immediately). This is the most common implementation
    bug in the field.
    """


@pytest.mark.skip(reason="M5: critical-terms-match validator not landed — all 8 ASC 815-20-25-84 conditions")
def test_critical_terms_match_validator_re_checks_every_reporting_period() -> None:
    """The highest-leverage automation in M5.

    All eight conditions, re-checked every reporting period (not only at inception),
    producing a signed timestamped attestation with field-by-field comparisons. Distinct
    from ASC 815's "shortcut method," which is an interest-rate-swap concept — conflating
    them is a recognizable error.
    """


@pytest.mark.skip(reason="M5: assertion objects not landed — the system must never assert a judgment")
def test_judgment_cells_produce_an_assertion_object_never_a_computed_boolean() -> None:
    """"Highly probable," documentation adequacy, economic relationship, credit-risk

    dominance, functional-currency determination, IC-loan long-term-investment nature —
    each yields `{claim, asserter_user_id, asserted_at, evidence_refs[], reviewer_id}`.
    What the system may legitimately do instead: forecast accuracy history (rolling MAPE,
    hit rate), the "hedge the trough" p10 cap, and a missed-forecast register.
    """


# --- M7 · the LLM layer ----------------------------------------------------------------


@pytest.mark.skip(reason="M7: nl_to_policy.py not landed — must run against an INJECTED fake, never a live key")
def test_english_policy_compiles_and_survives_the_full_harness() -> None:
    """M7 exit gate, first half.

    "never hedge more than 80% of forecast exposure beyond 6 months" compiles to a
    working rule that passes typecheck, coverage compile, zero-false-allows, mutation
    score, and the metamorphic properties. Driven by a scripted fake LLM.
    """


@pytest.mark.skip(reason="M7: bundle signature verification not landed")
def test_unsigned_bundle_is_refused_at_load() -> None:
    """M7 exit gate, second half.

    The engine loads only Ed25519-signed bundles. With the import-linter contract, that
    is two mechanical guarantees that LLM output cannot reach production unratified.
    Never relax either to make something pass.
    """


@pytest.mark.skip(reason="M7: narrator not landed")
def test_narrator_is_additive_and_never_overrides_a_verdict() -> None:
    """The narrator explains a *completed* decision in Treasurer language.

    It runs after the gate, cannot change an effect or a reason code, and its absence
    must not change the Decision hash.
    """
