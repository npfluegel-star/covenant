"""LLM abstraction for the compiler — and *only* for the compiler.

House pattern, taken as-is rather than rebuilt. Adapted from ``~/keel/keel/llm.py``
(the ``LLM`` protocol / ``AnthropicLLM`` / ``MockLLM(responder)`` shape, including the
``.calls`` recording used by keel's tests), with the keyless ``claude -p`` subprocess
backend and its **injectable-callable convention** adapted from
``~/keel/quorum/binary_eval.py`` (``default_llm`` / ``_call``: an ``llm(prompt) -> str``
callable, where ``None`` falls back to the CLI).

Two backends, deliberately:

- :class:`AnthropicLLM` — the ToS-sanctioned programmatic path, needs ``ANTHROPIC_API_KEY``.
- :class:`ClaudeCLILLM` — keyless; one ``claude -p`` turn on the subscription CLI.

Both are *live*. Neither is ever exercised by the test suite: **no test in this repo may
require an API key or spawn a real model** (CLAUDE.md, Conventions). Tests inject
:class:`MockLLM` or a plain ``callable(prompt) -> str``.

The ``anthropic`` import is deliberately **lazy** (inside ``AnthropicLLM.__init__``) so that
``import covenant.compiler.llm`` succeeds with the dependency absent. It is still a real,
statically visible import: ``grimp``/import-linter build their graph by parsing source, so
``anthropic`` appears in the module graph and the "LLM is never in the evaluation path"
contract has a resolvable target. Hiding it behind ``TYPE_CHECKING`` or a string would be
the same fail-open trap the contract exists to prevent — do not "clean this up".
"""

from __future__ import annotations

import subprocess
from typing import Callable, Protocol, runtime_checkable

DEFAULT_MODEL = "claude-opus-4-8"
DEFAULT_TIMEOUT = 180

#: The minimal injectable form: ``llm(prompt) -> str``. ``None`` means "fall back to the CLI".
LLMCallable = Callable[[str], str]


@runtime_checkable
class LLM(Protocol):
    """The compiler's only view of a model."""

    def complete(self, system: str, prompt: str) -> str: ...


class AnthropicLLM:
    """Real client. Adaptive thinking + streaming, per Anthropic SDK guidance."""

    def __init__(
        self,
        model: str = DEFAULT_MODEL,
        api_key: str | None = None,
        max_tokens: int = 8000,
    ) -> None:
        import anthropic  # lazy on purpose — see module docstring

        self.client = (
            anthropic.Anthropic() if api_key is None else anthropic.Anthropic(api_key=api_key)
        )
        self.model = model
        self.max_tokens = max_tokens

    def complete(self, system: str, prompt: str) -> str:
        with self.client.messages.stream(
            model=self.model,
            max_tokens=self.max_tokens,
            thinking={"type": "adaptive"},
            system=system,
            messages=[{"role": "user", "content": prompt}],
        ) as stream:
            msg = stream.get_final_message()
        return "".join(b.text for b in msg.content if b.type == "text")


def default_llm(prompt: str, claude: str = "claude", timeout: int = DEFAULT_TIMEOUT) -> str:
    """Keyless backend: one ``claude -p`` turn on the subscription CLI.

    Adapted from ``~/keel/quorum/binary_eval.py``. Rate-limited, not dollar-billed.
    """
    r = subprocess.run(
        [claude, "-p", prompt, "--output-format", "text"],
        capture_output=True,
        text=True,
        timeout=timeout,
    )
    return r.stdout or ""


def call(llm: LLMCallable | None, prompt: str) -> str:
    """The injectable-callable convention: ``None`` falls back to the CLI backend."""
    return (llm or default_llm)(prompt)


class ClaudeCLILLM:
    """:class:`LLM`-shaped adapter over an injectable callable (default: ``claude -p``).

    ``system`` is prepended to the prompt because the CLI has no separate system channel.
    """

    def __init__(self, llm: LLMCallable | None = None) -> None:
        self.llm = llm

    def complete(self, system: str, prompt: str) -> str:
        return call(self.llm, f"{system}\n\n---\n\n{prompt}" if system else prompt)


class MockLLM:
    """Deterministic stand-in. ``responder(system, prompt) -> str``. Records ``.calls``."""

    def __init__(self, responder: Callable[[str, str], str]) -> None:
        self.responder = responder
        self.calls: list[tuple[str, str]] = []

    def complete(self, system: str, prompt: str) -> str:
        self.calls.append((system, prompt))
        return self.responder(system, prompt)
