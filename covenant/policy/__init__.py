"""The policy engine: an LLM-authorable but LLM-untrusted decision gate.

This package is **domain-agnostic by construction**. It knows about facts,
dimensions, rules, and effects. It does not know that FX forwards exist, nor
what a coverage ratio means. All domain semantics live behind the `Instrument`
protocol (see `covenant.policy.coverage.InstrumentLike`) and are supplied by the
`covenant.instruments` package, which `policy` must never import at runtime.

Hard architectural rules enforced by import-linter in CI (do not rely on
discipline):

* `anthropic`, `openai`, and `covenant.compiler.*` are unreachable from
  `covenant.policy.*`. The LLM is never in the evaluation path.
* `covenant.policy.*` must not import `covenant.instruments.*`. The dependency
  runs the other way; the gate accepts an instrument object structurally.
* `datetime.now` / `time.*` are banned inside `covenant.policy.*`. Every time
  value used by a rule is an injected `as_of`, never a wall-clock read, or
  replay is not deterministic.

Public surface:

    from covenant.policy.gate import evaluate
    from covenant.policy.decision import Decision, Effect, ReasonCode
    from covenant.policy.facts import Fact, FactSchema, MISSING
    from covenant.policy.dsl.bundle import PolicyBundle
"""
