# Covenant — working rules

An FX hedging control plane. Exposures are computed from real bank file formats (camt.053, MT940,
BAI2, ERP CSV); treasury policy is executable, testable, signed code; every hedge proposal passes a
default-deny gate; every decision lands in a hash-chained ledger that replays byte-identically a year
later. v1 is **FX forwards only** — net investment hedging, options and structured products are
deliberately out of scope.

---

## ⚠️ THE M0 GATE — read this before writing any code

**Do not write FX pricing or hedge-accounting logic until the owner confirms M0 has passed.**

M0 is domain immersion (FX market conventions, ASC 815 / IFRS 9) and it is a *hard prerequisite*, not
a warm-up. Shallow domain knowledge produces confidently wrong numbers — a forward that is 5 pips off,
a JPY quote with four decimals, ineffectiveness recognized under a framework that eliminated it. In
this domain a wrong number is worse than no number, and it is the top risk on the project.

- **Allowed pre-M0:** module skeletons, type/protocol definitions, docstrings, docs, ingest plumbing
  that does no FX math, test scaffolding.
- **Not allowed pre-M0:** anything that computes a rate, a forward point, a day count, an MTM, an
  effectiveness ratio, or an accounting classification.
- **The gate is `docs/domain-spec.md` §5** — the credibility checklist. Tier 1 answered cold, no notes.
- Numeric fixtures for M3 are **hand-verified in M0, before pricing code exists**, so tests cannot be
  back-fitted to the implementation.

**Unverified domain facts.** Before asserting any domain fact not already in the landmines list below,
check `docs/domain-spec.md` §7 — several table entries and boundary claims are explicitly unverified and
must not be presented as settled. Live ones: the T+1 spot-date list beyond USD/CAD, per-currency day
counts under RFR vs. legacy curves, ASC 815's non-derivative boundary, UMR/EMIR scope, corporate credit
spreads, and current cross-currency basis levels.

**Never flip an `UNVERIFIED` marker to make a test pass.** The live example is
`DAY_COUNT_TABLE_VERIFIED` in `covenant/market/conventions.py` — pricing code refuses to run while it is
`False`. Flipping it requires doing the external verification against a current market-conventions
source, not a code change. If a test is blocked by an unverified marker, leave it blocked and surface it
to the owner — the marker is doing its job.

If you're unsure whether a task crosses the line, ask the owner. Do not proceed on assumption.

---

## The four invariants

Non-negotiable. If a change can't hold all four, stop and take it to the owner — don't ship the tradeoff.

1. **Default-deny.** The gate seeds at `BLOCK`. `ALLOW` requires three independent things: coverage
   proven, no deny fired, at least one permit fired. No code path may produce `ALLOW` from the
   *absence* of information. Coverage is **proven, never hand-enumerated** — the obligation set is
   generated from the instrument's `policy_dimensions()` (compile time) and backstopped by runtime
   read-tracking on `Fact` (a permit that fired without inspecting a required dimension downgrades to
   `BLOCK / PERMIT_DID_NOT_INSPECT`). Hand-listing slots is the recorded dead-end; do not reintroduce it.

2. **Generator ≠ evaluator.** The LLM lives **only** in `covenant/compiler/`. It never touches
   evaluation. An import-linter contract in CI fails the build if `anthropic`, `openai`, or
   `compiler.*` is reachable from `policy.*`, `ledger.*`, or `instruments.*`. If you find yourself
   wanting to import an LLM client into `policy/`, **you are wrong** — restructure, don't relax the
   contract. The engine also loads only Ed25519-signed bundles and refuses unsigned ones.

3. **Everything replayable.** `Decimal` everywhere, never `float`. A pinned `decimal.Context` recorded
   in provenance (rounding drift is a likelier replay failure than market data). No wall-clock reads
   inside `policy/` — `as_of` is injected. Market data enters only as an immutable content-addressed
   `MarketSnapshot`; revisions create a new snapshot with a `supersedes` pointer. The ledger is
   append-only and hash-chained, and inlines the **full compiled policy AST**, never a git ref.

4. **Evals prove improvement, not non-breakage.** Every behavior-bearing component gets an eval showing
   it got *better*. For the policy engine: hard gate = **zero false-allows** on catastrophic/material
   cases (an approval bypass counts as a false-allow); primary score = **over-block rate**, the number
   that must decrease; secondary = reason-code precision. Anti-gaming: sealed holdout, AST mutation
   testing (≥90% killed), Hypothesis metamorphic properties, shadow replay diff. LLM-generated eval
   cases enter the corpus **only after a human relabels them**.

---

## Where the specs live

| File | What it settles |
|---|---|
| `docs/plan.md` | Milestones, module layout, verification strategy, risks, reuse map |
| `docs/domain-spec.md` | FX correctness: exposure, pricing, hedge accounting, §5 credibility checklist |
| `docs/policy-engine-design.md` | Policy DSL grammar, gate semantics, coverage proof, ledger, eval harness |
| `docs/milestones/M*.md` | Per-milestone briefs — scope, exit gate, what's in and out |

When a spec and this file disagree, the spec wins; flag the drift to the owner.

---

## Milestone map

| | | |
|---|---|---|
| **M0** | Domain immersion + spec freeze | **GATE — no application code** |
| M1 | Ingest + normalize (camt.053, MT940, BAI2, ERP CSV, one sandbox API adapter) | |
| M2 | Exposure engine — temporal functional currency, bitemporal rows, netting, residuals | |
| M3 | Market data + forward pricing — snapshot, calendar, day counts, bid/ask, MTM | |
| **M4** | **Policy engine + default-deny gate** | **the core — what the project is judged on** |
| M5 | Hedge accounting as policy — designation, eligibility, critical-terms-match, effectiveness | |
| M6 | Audit ledger — hash chain, CAS blobs, `replay()` strict + counterfactual | |
| M7 | LLM layer — English→policy compiler with generated tests; narrator (additive only) | |
| M8 | Web surface + demo — Next.js on Vercel; design is a first-class milestone, budget 2 weeks | |
| M9 | Public release + recorded mock discovery call | |

Milestones are independently stoppable. If scope must be cut, cut M7's narrator and M1's API adapter
first — M4 is irreducible.

---

## Domain landmines

Get these wrong and the demo dies. All are expanded in `docs/domain-spec.md`.

- **Exposure is relative to the *entity's* functional currency**, not the group reporting currency.
  `exposure(e, c) ≠ 0 ⟺ c ≠ functional_ccy(e)`. A USD receivable in a USD-functional US sub is not an
  exposure. Group exposure is the aggregation of entity-level exposures, not a currency ledger of the
  consolidated balance sheet.
- **Same currency across different functional currencies does NOT net.** EUR-functional long USD 10m +
  GBP-functional short USD 10m nets to zero USD but leaves a live EUR/GBP cross exposure. Emit
  `netting_efficiency` and `residual_cross_exposures`.
- **Intercompany loans do not self-eliminate for FX.** EUR-functional parent lends USD 50m to a
  USD-functional sub: parent carries the full USD 50m, sub carries none.
- **Market forward points are the primary input.** CIP does not hold — the cross-currency basis is
  persistently non-zero and spikes at turns. Do not derive tradable forwards from deposit rates; use
  CIP inversely, to back out implied rates and validate inputs.
- **Two legs means two day-count bases.** EURGBP is ACT/360 on the EUR leg, ACT/365F on the GBP leg.
  Key config on `(currency, curve_type)` — RFR ≠ legacy deposit conventions. A single `d/360` is a bug.
- **Tenors run from the spot value date, not the trade date.** T+2 (T+1 USD/CAD), Modified Following,
  end-to-end rule when spot is month-end.
- **The corporate always gets the worse side of the price.** Any mid is labeled indicative. Assert
  `forward_spread >= spot_spread` — one line, catches the most common points bug.
- **Discount on the settlement (quote) currency's curve.** USD-settled payoff discounts on the USD
  curve. Uncollateralized MTM without CVA is not ASC 820 fair value — label it, flag the gap.
- **JPY pip is 0.01**, prices print 2dp, and the pair is USDJPY never JPYUSD. USD rates ≫ JPY rates
  means large *negative* points.
- **The system never asserts a judgment.** "Highly probable," documentation adequacy, functional
  currency determination — these produce an assertion object `{claim, asserter_user_id, asserted_at,
  evidence_refs[], reviewer_id, review_date}`, never a boolean the system computed.
- **ASU 2017-12 eliminated CFH ineffectiveness under US GAAP; IFRS 9 retained it** (lower-of test,
  excess to P&L). Branch on `accounting_framework`. This is the most common implementation bug in the field.

---

## Conventions

- **pytest with defaults** — `test_*.py`, no config file. A `test_e2e.py` drives the HTTP surface.
- **`hypothesis`** for the metamorphic properties (deletion monotonicity is the highest-value single test).
- **No test may ever require an API key.** Inject a fake LLM — `~/keel/keel/llm.py` has the `LLM`
  protocol plus `MockLLM`; take it as-is rather than rebuilding.
- **`Decimal` everywhere for money and ratios.** Never `float`, never round intermediates, per-pair
  `precision` and `pip_size`.
- Reuse before rebuilding: gate machinery and eval shape from `~/keel`, eval metrics from
  `~/counterpart/diligence/eval/score.py`, the design system from `~/italiano/app/templates/`.
  See the reuse table in `docs/plan.md`.

## Never

- Never `git push`, deploy, or merge to `main` without the owner.
- Never `git commit` unless asked.
- Never relax an import-linter contract, a signature check, or a fail-closed default to make something pass.
  Flipping an `UNVERIFIED` marker (e.g. `DAY_COUNT_TABLE_VERIFIED`) is an instance of this — only real
  external verification clears it.
- Never let an LLM both author a policy and label its own eval cases.
