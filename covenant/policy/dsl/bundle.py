"""`PolicyBundle`: an immutable, hashed, signed, compiled policy.

Compilation pipeline::

    YAML envelope
      → grammar.parse_expression   (per rule expression)
      → typecheck.check_document   (resolve names, check types)
      → canonicalize to the typed AST
      → RFC 8785 JCS JSON          (deterministic key order, number form)
      → SHA-256                    = policy_bundle_hash
      → Ed25519 signature over (policy_bundle_hash, corpus_hash, harness_report_hash)

**Hashing.** The canonical form is the **typed AST**, not the source text.
Comments, whitespace, parenthesization the parser folded, and `source_clause`
pointers do not change the hash; semantics always do. `policy_bundle_hash` is the
downstream identity — it appears in every `Decision`, every ledger record, and
the CAS key used to deduplicate the inlined policy blob.

RFC 8785 (JCS) is specified rather than "some JSON dump" for a reason: it fixes
key ordering, string escaping, and number representation, so the hash is stable
across Python versions and platforms. `Decimal` values serialize as their exact
canonical string, never through `float`.

**The engine loads only Ed25519-signed bundles and refuses unsigned ones.**
`load()` verifies the signature against the trusted ratifier key set *before*
parsing, and raises `UnsignedBundleError` otherwise. There is no flag, no
environment variable, and no test hook that relaxes this in the engine — a test
that needs a bundle signs it with a test key that is not in the production trust
set. Together with the import-linter contract (no `anthropic`/`openai`/`compiler`
reachable from `policy`), that is **two independent mechanical guarantees** that
LLM output cannot reach production unratified. Neither is a matter of discipline.

Design-doc §9.4 remains open: who may ratify, and whether one signature is
enough. The signing key is the only thing standing between LLM output and
production; HSM/KMS-backed with a two-of-three quorum is the recommendation, and
`verify()` is written to accept a *set* of required signatures so raising the
quorum later is a config change rather than a redesign.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Final

from covenant.policy.dsl.ast import PolicyDocumentNode, RuleNode
from covenant.policy.facts import FactSchema

__all__ = [
    "GENESIS_TRUST_SET_ENV",
    "PolicyBundle",
    "RatificationRef",
    "Signature",
    "SignatureVerificationError",
    "UnsignedBundleError",
    "canonical_json",
    "compile_bundle",
    "load_bundle",
]

GENESIS_TRUST_SET_ENV: Final[str] = "COVENANT_RATIFIER_PUBKEYS"
"""Env var naming the file of trusted Ed25519 public keys.

Read once at startup and frozen. Deliberately not reloadable: a hot-swappable
trust set is a bypass with extra steps.
"""


class UnsignedBundleError(Exception):
    """A bundle reached `load_bundle` without a signature. Always fatal."""


class SignatureVerificationError(Exception):
    """A signature was present but did not verify, or quorum was not met."""


@dataclass(frozen=True, slots=True)
class Signature:
    """One Ed25519 ratification signature."""

    key_id: str
    algorithm: str
    """Always `"ed25519"` in v1. Recorded so a future algorithm change is
    visible in the ledger rather than implicit."""
    signature_hex: str
    signed_at: datetime
    signer: str
    """Human identity of the ratifier. §9.5: if the person who wrote the English
    policy also labelled the eval cases, there is no independent check —
    catastrophic-severity labels should carry a second signer."""


@dataclass(frozen=True, slots=True)
class RatificationRef:
    """What was actually signed: policy, corpus, and harness report together.

    Signing the policy hash alone would let a ratified policy be paired with a
    different (weaker) eval corpus after the fact. The three hashes are signed
    as one message.
    """

    policy_bundle_hash: str
    corpus_hash: str
    harness_report_hash: str
    signatures: tuple[Signature, ...]
    required_quorum: int


@dataclass(frozen=True, slots=True)
class PolicyBundle:
    """An immutable compiled policy. The unit the gate evaluates and the ledger
    inlines in full.

    Immutability is structural: frozen dataclass, tuples not lists, and the
    document's rules are already frozen ASTs. Mutating a loaded bundle must be
    impossible, because `policy_bundle_hash` is computed once and trusted
    thereafter.
    """

    document: PolicyDocumentNode
    schema: FactSchema
    policy_bundle_hash: str
    ratification: RatificationRef | None
    """`None` only for a *candidate* bundle inside the compiler/eval path.
    `load_bundle` refuses `None`; the gate never sees one."""
    canonical_bytes: bytes
    """The exact JCS bytes that were hashed. Stored so the ledger can inline the
    full policy without re-serializing and risking a differing canonicalization."""

    @property
    def rules(self) -> Sequence[RuleNode]:
        """All rules, in declaration order.

        Order is preserved for readability and diffing only. It cannot affect a
        verdict — see `Effect`'s order-independence property.
        """
        raise NotImplementedError

    def rules_for(self, instrument_class_id: str) -> Sequence[RuleNode]:
        """Rules whose `applies_to` matches this instrument class, plus `"*"`."""
        raise NotImplementedError

    def is_signed(self) -> bool:
        """Whether a verified ratification with met quorum is attached."""
        raise NotImplementedError


def canonical_json(document: PolicyDocumentNode) -> bytes:
    """Serialize a typed AST to RFC 8785 (JCS) canonical JSON bytes.

    Excludes `SourceSpan`s and `source_clause`. `Decimal` renders as its exact
    canonical string; no value passes through `float`. Mappings serialize with
    sorted keys, and every sequence keeps declaration order.
    """
    raise NotImplementedError


def compile_bundle(
    envelope: Mapping[str, object],
    schema: FactSchema,
) -> PolicyBundle:
    """Parse + typecheck + canonicalize + hash. Returns an **unsigned** candidate.

    This is the only entry point the compiler (`covenant/compiler/`) may call.
    It never signs, and the bundle it returns is refused by `load_bundle`.

    Raises:
        PolicyParseError, PolicyCompileError
    """
    raise NotImplementedError


def load_bundle(
    canonical_bytes: bytes,
    ratification: RatificationRef,
    schema: FactSchema,
    *,
    trusted_keys: Mapping[str, bytes],
) -> PolicyBundle:
    """Verify signatures, then rehydrate the bundle. The engine's only loader.

    Order matters: **verify before parse.** Parsing untrusted bytes first would
    expose the parser's surface to unratified input for no benefit.

    Steps: recompute SHA-256 over `canonical_bytes` and require it to equal
    `ratification.policy_bundle_hash`; verify every signature against
    `trusted_keys`; require at least `required_quorum` distinct valid signers;
    only then deserialize the typed AST and re-verify it round-trips to the same
    canonical bytes.

    Raises:
        UnsignedBundleError: no signatures at all.
        SignatureVerificationError: bad signature, unknown key, or quorum unmet.
    """
    raise NotImplementedError
