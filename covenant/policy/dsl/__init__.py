"""The policy DSL: a small, purpose-built, **total** expression language.

Why not restricted Python: every Python-subset sandbox has an escape history via
dunder traversal, and — more importantly — Python is not total. An LLM-authored
predicate can loop, recurse, or raise. You would also be hashing source text and
hoping semantics are stable across interpreter versions.

Why not a raw YAML/JSON boolean tree: safe and hashable, but unauditable. A
Treasurer cannot ratify a six-level nested `{"and": [{">": [...]}]}`, and the
entire product depends on a human ratifying LLM output.

The chosen language is LLM-generatable (the whole grammar fits in a prompt and
reads like a predicate), auditable (a rule reads like the policy sentence it
came from), safe by construction (it cannot express a side effect), and trivially
hashable and typecheckable.

**The single most important constraint:** anything requiring computation — a
share, a ratio, a weighted tenor — is a *precomputed fact* produced by the
versioned fact builder, not by the policy. All computation lives in reviewed,
tested, non-LLM Python; policy is pure comparison. Division exists only for
readability and is guarded (`x / 0 → UNKNOWN`).

Pipeline: `grammar.parse` → `typecheck.check` → `bundle.PolicyBundle`.
"""
