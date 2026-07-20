"""Shared test fixtures for Covenant.

Three house rules are encoded here, and they are the reason this file exists:

1. **No test may ever require an API key.** The LLM is injected. `mock_llm` builds a
   deterministic stand-in matching the `LLM` protocol in `~/keel/keel/llm.py` (taken
   as-is rather than rebuilt). Anything under `covenant/compiler/` must accept an
   injected client; if a test needs `ANTHROPIC_API_KEY`, the code under test is wrong.
2. **`Decimal` everywhere, under a pinned context.** Replay is byte-identical only if
   rounding is pinned, and rounding drift is a likelier cause of a failed 1-year replay
   than the market data. `pinned_decimal_context` is that pin, applied for the duration
   of a test.
3. **The ledger is append-only.** `tmp_ledger` hands out an isolated on-disk root per
   test so no test can observe another test's chain.

Fixture *signatures* here are real and are the contract sibling modules must satisfy.
Bodies that depend on code that does not exist yet return plain stand-ins (a path, a
context, a fake) rather than importing modules that are still landing.
"""

from __future__ import annotations

import decimal
from decimal import Decimal
from pathlib import Path
from typing import Any, Callable, Iterator

import pytest

# --------------------------------------------------------------------------------------
# LLM — injected, never live
# --------------------------------------------------------------------------------------

# Pinned context parameters. Provisional: the canonical values belong in
# `code_provenance` and are owned by the ledger/provenance module (M6). When that lands,
# this fixture should import them rather than restate them, so the tests exercise the
# same context the ledger records.
DECIMAL_PREC = 34
DECIMAL_ROUNDING = decimal.ROUND_HALF_EVEN


class FakeLLM:
    """Deterministic stand-in for the `LLM` protocol (`complete(system, prompt) -> str`).

    Mirrors `keel.llm.MockLLM`: a `responder` callable plus a recorded call log so a test
    can assert *what* was asked, not only what came back. Kept local so `tests/` does not
    depend on keel being installed; swap for `keel.llm.MockLLM` if that dependency lands.
    """

    def __init__(self, responder: Callable[[str, str], str]) -> None:
        self.responder = responder
        self.calls: list[tuple[str, str]] = []

    def complete(self, system: str, prompt: str) -> str:
        self.calls.append((system, prompt))
        return self.responder(system, prompt)


@pytest.fixture
def make_llm() -> Callable[..., FakeLLM]:
    """Factory for an injected fake LLM.

    `make_llm("fixed reply")` for a constant, or `make_llm(fn)` where
    `fn(system, prompt) -> str` for scripted behavior.
    """

    def _make(responder: Callable[[str, str], str] | str = "") -> FakeLLM:
        if isinstance(responder, str):
            constant = responder
            return FakeLLM(lambda system, prompt: constant)
        return FakeLLM(responder)

    return _make


@pytest.fixture
def mock_llm(make_llm: Callable[..., FakeLLM]) -> FakeLLM:
    """A no-op injected LLM. Present so a test can assert *zero* calls were made.

    The load-bearing use: evaluation-path tests assert `mock_llm.calls == []`, which is
    the runtime half of the import-linter contract that keeps the LLM out of `policy/`,
    `ledger/`, and `instruments/`.
    """
    return make_llm("")


@pytest.fixture(autouse=True)
def no_api_key(monkeypatch: pytest.MonkeyPatch) -> None:
    """Fail loudly instead of silently going live.

    Every test runs with provider credentials scrubbed from the environment. A test that
    reaches a real API errors on a missing key rather than spending money and returning a
    non-deterministic answer.
    """
    for var in ("ANTHROPIC_API_KEY", "OPENAI_API_KEY", "ANTHROPIC_AUTH_TOKEN"):
        monkeypatch.delenv(var, raising=False)


# --------------------------------------------------------------------------------------
# Decimal — the replay-determinism pin
# --------------------------------------------------------------------------------------


@pytest.fixture
def pinned_decimal_context() -> Iterator[decimal.Context]:
    """Install the pinned `decimal.Context` for the duration of the test.

    Replay determinism requires that the context in force during evaluation is the one
    recorded in provenance. Any test touching money, ratios, forward points, or MTM
    should request this fixture rather than relying on the interpreter default, which
    varies with how the process was started.
    """
    ctx = decimal.Context(prec=DECIMAL_PREC, rounding=DECIMAL_ROUNDING)
    previous = decimal.getcontext()
    decimal.setcontext(ctx)
    try:
        yield ctx
    finally:
        decimal.setcontext(previous)


@pytest.fixture
def dec(pinned_decimal_context: decimal.Context) -> Callable[[str | int], Decimal]:
    """`Decimal` constructor under the pinned context. Takes `str`/`int` only.

    Refusing `float` is deliberate: `Decimal(1.1)` is the single easiest way to
    reintroduce binary rounding into a system that claims byte-identical replay.
    """

    def _dec(value: str | int) -> Decimal:
        if isinstance(value, float):  # pragma: no cover - guard, not behavior
            raise TypeError("float is banned in Covenant; pass a str literal")
        return Decimal(value)

    return _dec


# --------------------------------------------------------------------------------------
# Ledger
# --------------------------------------------------------------------------------------


@pytest.fixture
def tmp_ledger(tmp_path: Path) -> Any:
    """An isolated, empty ledger root for one test.

    Returns the root `Path` today. When `covenant.ledger.store` lands it should return an
    opened store bound to this root instead — the signature (one fixture, one isolated
    append-only chain per test) is the part that is fixed. Tests must not share a chain:
    the hash chain is order-dependent, so cross-test bleed makes failures unreproducible.
    """
    root = tmp_path / "ledger"
    root.mkdir()
    return root


@pytest.fixture
def fixtures_dir() -> Path:
    """Root of the hand-verified fixture corpus. See `tests/fixtures/README.md`."""
    return Path(__file__).parent / "fixtures"
