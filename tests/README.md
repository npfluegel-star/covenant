# Tests

```bash
make test           # python3 -m pytest
python3 -m pytest   # same thing
python3 -m pytest tests/policy -q
python3 -m pytest -k netting

make check          # lint (import-linter + wall-clock grep) + mypy + tests
```

`make install` first (`pip install -e ".[dev]"`) for `pytest` and `hypothesis`.

The suite is green on a bare checkout. Skips are expected — every unbuilt milestone has
placeholder tests naming its exit gate — but **failures are not**. If the suite is red,
something regressed; it never means "a module hasn't landed yet."

---

## Layout

```
tests/
  conftest.py       # shared fixtures: injected LLM, pinned decimal.Context, tmp_ledger
  test_smoke.py     # the package imports and the harness runs
  fixtures/         # hand-verified inputs + expected values — see fixtures/README.md
  ingest/           # M1
  exposure/         # M2
  market/           # M3
  policy/           # M4 — the core
  ledger/           # M6
  eval/             # eval harness, plus M5 and M7
```

A `test_e2e.py` drives the HTTP surface once there is one (M8).

---

## Conventions

**pytest with defaults.** `test_*.py`, `test_*` functions, no bespoke config beyond
`testpaths` in `pyproject.toml`. No custom runner, no plugin stack to learn.

**`hypothesis` for the metamorphic properties.** The gate's guarantees are laws over
arbitrary inputs, not a list of examples. Deletion monotonicity — *removing a fact can
never improve the effect* — is the highest-value single test in the suite: it is the
fail-closed invariant expressed as something a machine can falsify. Threshold locality at
`T−ε, T, T+ε` catches `<` vs `<=`, the most common policy-translation error.

**No test may ever require an API key.** The LLM is injected — use the `make_llm` /
`mock_llm` fixtures (the `MockLLM` pattern from `~/keel/keel/llm.py`, taken as-is rather
than rebuilt). `conftest.py` scrubs provider credentials from the environment for every
test, so a test that reaches out fails loudly instead of quietly going live and returning
a non-deterministic answer. Evaluation-path tests should additionally assert
`mock_llm.calls == []` — the runtime half of the import-linter contract that keeps the
LLM out of `policy/`, `ledger/`, and `instruments/`.

**`Decimal` under the pinned context.** Any test touching money, ratios, points, or MTM
requests `pinned_decimal_context` (or `dec`, which constructs under it and refuses
`float`). Replay is byte-identical only if rounding is pinned, and rounding drift is a
likelier cause of a failed one-year replay than the market data.

**Fixtures are hand-verified, never computed in the test.** See `fixtures/README.md`. A
test that computes its own expected FX value proves only self-consistency.

**Isolated ledgers.** Use `tmp_ledger`; never share a chain between tests. The hash chain
is order-dependent, so cross-test bleed makes failures unreproducible.

---

## The bar: evals prove *improvement*

Every behavior-bearing change — a policy rule, a fact builder, a ranking, an extraction,
a prompt — needs an eval showing it got **better**, not merely that nothing broke. A green
suite is the floor, not the claim.

For the policy engine specifically:

- **Hard gate: zero false-allows** on catastrophic and material cases. One `BLOCK`-labeled
  case returning `ALLOW` fails outright; no aggregate score compensates. A
  `REQUIRES_APPROVAL → ALLOW` counts as a false-allow (approval bypass).
- **Primary score: over-block rate** — the number that must *decrease*. A policy that
  blocks everything trivially passes the gate metric, which is exactly why over-block is
  the figure that gets reported.
- **Secondary: reason-code precision.** The right outcome via the wrong rule is a latent
  bug that surfaces later as the wrong explanation to a human.
- Scores are reported from the **sealed holdout**, not the split used for iteration.
- **LLM-generated eval cases enter the corpus only after a human relabels them.** An LLM
  writing both the policy and its own grading key is the central failure mode of this
  product.

Skip reasons in the placeholder files name the specific exit gate each test will assert.
They are a map of what must be proven — when you implement a milestone, start by deleting
the relevant skip.
