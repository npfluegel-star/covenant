"""Prose narration of an **already-completed** decision. Additive only.

Skeleton only (M7). Design doc §4 (the ``Decision`` object) and the M7 milestone.

The one rule that matters, and the reason this module is safe to ship at all:

    **The narrator is additive only and never overrides a verdict.**

It runs strictly *after* the gate has produced a ``Decision``. It reads the decision; it
cannot change the effect, the reason codes, the fired rules, or the coverage proof. Its
output is presentation attached alongside the decision — never a field the engine reads back,
never an input to replay, never part of the hash-chained record's verdict. If the narration
disagrees with the verdict, the narration is wrong and the verdict stands.

Concretely forbidden here, forever:

- returning or mutating an ``Effect``;
- suppressing, adding, or reordering reason codes;
- anything the engine would have to import to work (that import is contract-blocked anyway).

If the narrator is cut for scope (CLAUDE.md says cut it first), the engine is unaffected.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:  # pragma: no cover - typing only
    from covenant.compiler.llm import LLM


@dataclass(frozen=True)
class Narration:
    """Presentation-layer prose about a decision. Carries no authority.

    ``decision_hash`` binds the prose to exactly one decision so a narration can never be
    displayed against a different verdict than the one it described.
    """

    decision_hash: str
    text: str
    model: str | None = None

    @property
    def overrides_verdict(self) -> bool:
        """Always ``False``. Present so the invariant is greppable and testable."""
        return False


def narrate(
    decision_json: str,
    llm: "LLM",
    *,
    audience: str = "treasurer",
) -> Narration:
    """Explain a completed decision in plain English.

    Args:
        decision_json: the serialized ``Decision`` — already final. Passed as data, not as an
            object graph, precisely so this module needs no reach into ``policy``.
        llm: injected; tests use ``MockLLM``.
        audience: tone/detail target (e.g. ``"treasurer"``, ``"auditor"``).

    Returns:
        A :class:`Narration`. Additive. The verdict is untouched.

    Raises:
        NotImplementedError: M7.
    """
    raise NotImplementedError("M7: decision narrator not implemented")
