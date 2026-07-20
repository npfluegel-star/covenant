"""The eval harness — design §6.

The bar is **proving improvement, not proving non-breakage.**

Four independent components. Ratification requires all four, because each one is
blind to a failure the others catch:

- `case` / `metrics` — the labeled corpus and what "better" means. Hard gate: **zero
  false-allows** on catastrophic + material cases. Primary reported score:
  **over-block rate** (the gate metric is trivially passed by a policy that blocks
  everything, so over-block is the number that must improve). No accuracy, ever.
- `mutate` — AST mutation testing. **The corpus quality metric**: it is what detects a
  vacuous LLM-written test suite, which scores near zero regardless of case count.
- `metamorphic` — Hypothesis properties. **Deletion monotonicity** (removing any fact
  can never improve the effect) is the fail-closed property expressed as a testable
  law, and the single highest-value test in the suite.
- `shadow` — counterfactual replay over the whole ledger. **The ratifier approves the
  diff, not just a score.**

Two rules that hold across this whole package:

1. **Domain-agnostic.** Nothing here knows what an FX forward is. It knows cases,
   effects, facts, dimensions, thresholds, and ledger records. A new instrument gains
   eval coverage without a line changing here.
2. **No test may ever require an API key.** Any LLM touchpoint takes an injected fake —
   use the `LLM` protocol and `MockLLM` from `~/keel/keel/llm.py` as-is.
"""

from __future__ import annotations

__all__ = [
    "case",
    "harness",
    "metamorphic",
    "metrics",
    "mutate",
    "shadow",
]
