"""Smoke tests — proves the harness runs and the package is importable.

Deliberately thin. Everything here must pass on a bare checkout so that a red suite
always means a real regression, never an unfinished module. Anything depending on a
module still being built is guarded with `pytest.importorskip`.
"""

from __future__ import annotations

import decimal

import pytest


def test_package_imports() -> None:
    """`covenant` imports. If this fails, packaging or layout is broken, not logic."""
    import covenant

    assert covenant is not None


def test_pinned_decimal_context_is_installed(pinned_decimal_context: decimal.Context) -> None:
    """The pinned context is actually in force inside a test that requests it."""
    assert decimal.getcontext().prec == pinned_decimal_context.prec
    assert decimal.getcontext().rounding == pinned_decimal_context.rounding


def test_no_api_key_in_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    """House rule, asserted rather than assumed: no test runs with live credentials."""
    import os

    assert os.environ.get("ANTHROPIC_API_KEY") is None
    assert os.environ.get("OPENAI_API_KEY") is None


def test_injected_llm_records_calls(make_llm) -> None:
    """The injected fake satisfies the `complete(system, prompt) -> str` protocol."""
    llm = make_llm("ok")
    assert llm.complete("sys", "prompt") == "ok"
    assert llm.calls == [("sys", "prompt")]


def test_effect_combine_is_order_independent() -> None:
    """`Effect.combine` is a join over a total order, so composition cannot depend on order.

    `ALLOW < REQUIRES_APPROVAL < BLOCK` with `combine = max` — the gate's composition
    property. Skipped until `covenant.policy.decision` lands; the full metamorphic
    version (arbitrary permutations via Hypothesis) belongs in `tests/policy/`.
    """
    decision = pytest.importorskip(
        "covenant.policy.decision",
        reason="M4: covenant.policy.decision not landed yet",
    )
    effect = getattr(decision, "Effect", None)
    if effect is None:
        pytest.skip("M4: covenant.policy.decision.Effect not defined yet")
    combine = getattr(effect, "combine", None)
    if combine is None:
        pytest.skip("M4: Effect.combine not defined yet")

    import itertools

    if not hasattr(effect, "__members__"):
        pytest.skip("M4: Effect is not yet an enumeration of the total order")
    members = list(effect.__members__.values())
    for a, b in itertools.product(members, repeat=2):
        assert combine(a, b) == combine(b, a)
    for a, b, c in itertools.product(members, repeat=3):
        assert combine(combine(a, b), c) == combine(a, combine(b, c))
