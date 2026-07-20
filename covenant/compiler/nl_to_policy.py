"""English treasury policy -> a **candidate** policy bundle plus **candidate** eval cases.

Skeleton only (M7). Bodies raise ``NotImplementedError``; the shapes are fixed now so the
import boundary is real from commit 1.

Design doc §6.D (ratification flow) and §1 (the DSL). The load-bearing words:

- Everything produced here is a **candidate**. Not a policy. Not a corpus. The engine loads
  only Ed25519-signed bundles and **refuses unsigned ones** — a candidate reaching production
  unratified is a bug in the loader, not a shortcut.
- The compiler emits candidate *tests* alongside the candidate bundle, and **a human relabels
  every generated eval case** before it enters the corpus. An LLM may never both author a
  policy and label its own eval cases (CLAUDE.md, invariant 4).
- The candidate is then hard-gated by machinery that does not involve an LLM: parse +
  typecheck (unknown fact / type error = compile error), coverage compile, zero false-allows,
  mutation score >= 90%, metamorphic properties, over-block <= incumbent, shadow replay diff.
- The DSL is a total expression language with **no function calls**. Anything requiring
  computation is a precomputed fact from the versioned fact builder (§1). If the model wants
  arithmetic beyond guarded comparison, the answer is a new fact, not a richer grammar.

Nothing in this module may be imported by ``policy``, ``ledger``, or ``instruments``.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

if TYPE_CHECKING:  # pragma: no cover - typing only
    from covenant.compiler.llm import LLM


@dataclass(frozen=True)
class CandidateCase:
    """One LLM-proposed eval case. ``human_label is None`` until a human relabels it.

    A case with ``human_label is None`` MUST NOT enter the corpus. Default-deny applies to
    the training data too: an unlabeled case is not a passing case, it is an absent one.
    """

    case_id: str
    facts: dict[str, object]
    proposed_label: str
    human_label: str | None = None
    source_clause: str | None = None


@dataclass(frozen=True)
class CandidateBundle:
    """Unsigned, unratified output of the compiler.

    ``bundle_yaml`` is the rule envelope of §1 ("Rule envelope"). It is *text* until
    ``covenant.policy.dsl.bundle`` parses, typechecks and hashes it — this module never
    decides whether the policy is valid, only proposes it.
    """

    bundle_yaml: str
    cases: tuple[CandidateCase, ...] = ()
    model: str | None = None
    prompt_hash: str | None = None
    warnings: tuple[str, ...] = field(default=())

    @property
    def is_ratified(self) -> bool:
        """Always ``False``. A candidate is never ratified; ratification produces a new object."""
        return False


def compile_policy(
    policy_text: str,
    fact_schema_yaml: str,
    llm: "LLM",
    *,
    max_cases: int = 50,
) -> CandidateBundle:
    """Compile an English policy document into a :class:`CandidateBundle`.

    Args:
        policy_text: the human-authored treasury policy prose.
        fact_schema_yaml: the ``FactSchema`` the rules must typecheck against; the grammar and
            the available facts go in the prompt so hallucinated identifiers fail at compile
            time rather than returning ``UNKNOWN`` at 2am.
        llm: injected. Tests pass ``MockLLM``; no test may require an API key.
        max_cases: cap on candidate eval cases proposed per compile.

    Returns:
        A :class:`CandidateBundle`. **Never** a ratified or signed policy.

    Raises:
        NotImplementedError: M7. Gated behind M0 and M4.
    """
    raise NotImplementedError("M7: English->policy compiler not implemented")


def propose_cases(
    bundle_yaml: str,
    fact_schema_yaml: str,
    llm: "LLM",
    *,
    max_cases: int = 50,
) -> tuple[CandidateCase, ...]:
    """Propose eval cases for a candidate bundle, each with ``human_label=None``.

    The returned cases are inputs to human relabeling, not corpus entries.

    Raises:
        NotImplementedError: M7.
    """
    raise NotImplementedError("M7: candidate eval-case generation not implemented")
