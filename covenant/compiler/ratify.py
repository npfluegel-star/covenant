"""Human ratification workflow — the only path from candidate to production policy.

Skeleton only (M7). Design doc §6.D.

The flow, verbatim in intent:

    plain English policy doc
      -> [LLM] compile  -> candidate PolicyBundle + candidate EvalCases
      -> parse + typecheck                 (hard fail: unknown fact, type error)
      -> coverage compile                  (hard fail: permit missing a dimension)
      -> harness: zero false-allows / mutation >= 90% / metamorphic / over-block <= incumbent
      -> shadow replay diff vs incumbent over the full ledger
      -> HUMAN: relabels EVERY LLM-generated case, reviews the diff, signs (Ed25519)
                over policy_bundle_hash + corpus_hash + harness_report_hash
      -> RatifiedPolicy written to ledger

Two mechanical guarantees, not one:

1. **The engine loads only Ed25519-signed bundles and refuses unsigned ones.** Refusal is the
   default. An unverifiable signature, an absent signature and an unknown key are all the same
   answer: refuse. There is no "warn and continue".
2. The import-linter contract keeps the LLM out of the evaluation path entirely.

Signing is over all three hashes together. Signing the bundle alone would let a ratified
policy be paired with a different corpus or a stale harness report.

Every candidate case must carry a ``human_label`` before ratification. Un-relabeled cases are
a hard refusal, not a warning — an LLM may never label its own eval cases.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Sequence

if TYPE_CHECKING:  # pragma: no cover - typing only
    from covenant.compiler.nl_to_policy import CandidateBundle, CandidateCase


@dataclass(frozen=True)
class RatifiedPolicy:
    """A signed, ledger-writable policy. Constructed only by :func:`ratify`.

    The signature covers ``policy_bundle_hash + corpus_hash + harness_report_hash``.
    """

    policy_bundle_hash: str
    corpus_hash: str
    harness_report_hash: str
    signature: bytes
    public_key: bytes
    ratifier_user_id: str
    ratified_at: str


class RatificationRefused(Exception):
    """Raised when ratification is refused. Refusal is the default outcome."""


def check_relabeled(cases: Sequence["CandidateCase"]) -> None:
    """Refuse unless a human has relabeled **every** LLM-generated case.

    Raises:
        RatificationRefused: if any case has ``human_label is None``.
        NotImplementedError: M7.
    """
    raise NotImplementedError("M7: relabeling check not implemented")


def ratify(
    candidate: "CandidateBundle",
    cases: Sequence["CandidateCase"],
    harness_report_json: str,
    *,
    ratifier_user_id: str,
    private_key_pem: bytes,
    ratified_at: str,
) -> RatifiedPolicy:
    """Run the human ratification gate and Ed25519-sign an approved candidate.

    ``ratified_at`` is injected, never read from a wall clock (invariant 3).

    Raises:
        RatificationRefused: any hard fail in the flow above, or an un-relabeled case.
        NotImplementedError: M7.
    """
    raise NotImplementedError("M7: ratification workflow not implemented")


def verify_signature(policy: RatifiedPolicy) -> bool:
    """Verify a bundle's Ed25519 signature over the three bound hashes.

    Fail-closed: any error — malformed signature, unknown key, hash mismatch — returns
    ``False``. Never re-raises into an ``ALLOW``.

    Note:
        The *engine-side* loader that refuses unsigned bundles lives outside this package
        (it must, by contract). This helper exists for the ratification tooling only.

    Raises:
        NotImplementedError: M7.
    """
    raise NotImplementedError("M7: signature verification not implemented")
