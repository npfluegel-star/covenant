"""Instruments: the seam between the policy engine and tradable products.

The engine must not know FX forwards exist. It knows facts, dimensions, and a
normalized `RiskVector`; every instrument-specific computation happens inside
the instrument.

**New instruments are off by default.** A newly registered instrument declares
dimensions no existing permit claims, so the coverage proof fails and every
proposal against it returns `BLOCK / NO_PERMIT` until a ratified policy change
adds covering permits. Registration cannot accidentally open a hole.

CI forbids anything in this package from reaching `anthropic`, `openai`, or
`covenant.compiler.*`. The LLM is never in the evaluation path.
"""

from __future__ import annotations

__all__: list[str] = []
