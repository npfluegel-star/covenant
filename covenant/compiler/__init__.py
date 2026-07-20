"""THE LLM LIVES ONLY HERE.

Nothing in ``covenant/policy/``, ``covenant/ledger/``, or ``covenant/instruments/`` may
import from this package — directly or transitively.

This is invariant 2 of the project ("Generator != evaluator"). It is enforced
mechanically, not by discipline, by the ``.importlinter`` contract named
**"LLM is never in the evaluation path"** (and by ``tests/test_import_boundary.py``,
which proves the boundary by parsing source rather than trusting the import graph).

**If you are reading this because you want to import it from the engine, you are
wrong.** Restructure the code. Do not relax the contract, do not add an exemption,
do not route around it with a lazy import inside a function — the AST checker sees
those too. The compiler *proposes*; the engine *decides*; nothing crosses back.

What lives here:

- ``llm.py``          — the only LLM client surface in the repo.
- ``nl_to_policy.py`` — English policy doc -> **candidate** bundle + **candidate** tests.
- ``narrate.py``      — prose explanation of an already-completed decision. Additive only.
- ``ratify.py``       — the human ratification workflow; Ed25519-signs an approved bundle.

Everything this package emits is a *candidate* until a human ratifies and signs it.
The engine loads only signed bundles and refuses unsigned ones (design doc §6.D).
"""

from __future__ import annotations

__all__ = ["llm", "nl_to_policy", "narrate", "ratify"]
