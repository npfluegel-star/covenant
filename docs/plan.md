# Covenant — an FX hedging control plane

*Working name. Alternates: **Basis** (cost-of-carry pun + "the basis for the decision"), **Tenor**, **Bulwark**. "Covenant" wins on fit — a covenant is a binding financial constraint, which is exactly what the product enforces.*

Repo: `~/covenant` (Python core) + `web/` (Next.js → Vercel).

---

## Context

**Why this exists.** Nick is leaving venture and targeting a **Solutions Engineer** role in fintech, selling to CFO/Treasury buyers. He has ~3 months abroad at 30–40 hrs/wk and 31 private repos of real engineering (from-scratch STARK prover, FHE toolkit, agent-verification systems) — but **zero external validation** and **nothing built for a buyer**. Every artifact to date was built for himself.

**The gap.** An SE loop tests three things: can you build a credible technical POC fast, do you understand the buyer's domain, and can you run the conversation around the demo. Nick has overwhelming evidence for the first and none for the other two. This project produces all three.

**Why treasury and not spend management.** Spend management is the easier sell and closer to his background, but it's technically shallow — the demo would be indistinguishable from a hundred others. Treasury is harder, and the difficulty is the filter.

**The thesis (Nick's reframe, and it's the right one).** "AI recommends a hedge" is weak — Kantox, Corpay, and Trovata already automate hedging and no solo build beats their bank plumbing. Optimization is commoditized and judged against real quants. The wedge is the combination:

> **Policy-as-code + audit trail + real connectivity = a hedging control plane.**

Incumbents automate the hedge, but their policy is configuration buried in a UI — untestable, unversioned, unprovable to an auditor. AI entrants generate recommendations with no verification layer. Covenant: exposures computed from **real bank file formats**, treasury policy as **executable, testable, signed code**, every proposal gated **default-deny**, and an **append-only ledger** that answers *"prove why we hedged that way in Q3"* a year later.

This is the Keel/Quorum pattern pointed at treasury — **generator proposes, independent evaluator gates, nothing reaches the human unchecked.** Nick's actual DNA, in the one domain where his finance background is an unfair advantage.

**Two lines that carry the whole demo:**

1. *"The system will not tell you a forecast is highly probable. It tells you whether your own documented evidence supports the assertion, and flags when your forecast accuracy history contradicts it."* — surgical about mechanical vs. judgment. This earns more credibility than any feature.
2. **The best moment is when the system says no.** Everyone demos the happy path. Covenant's centerpiece is the gate blocking a proposal and citing the exact rule and the exact number.

---

## Decisions locked

| Decision | Choice |
|---|---|
| Outcome | Portfolio + **public OSS release** (may shift to product later) |
| Instruments | **FX forwards only** v1; seam for swaps/IR/options |
| Wedge | **Policy-as-code + audit + connectivity** |
| Stack | **Python core + Next.js on Vercel** |
| Data inputs | **Real bank formats** (camt.053 / MT940 / BAI2 / ERP CSV) **+ one sandbox API adapter** |
| Hedge accounting | **In scope** — ASC 815 / IFRS 9 eligibility + effectiveness as executable rules |
| LLM role | **Both** — English→policy compiler (with generated tests) *and* narrator. **Never in the evaluation path.** |
| Pace | 30–40 hrs/wk → **~8 weeks** |

---

## Architecture

Four invariants, from Nick's standing engineering rules:

1. **Default-deny.** The gate allowlists. Coverage is *proven*, not enumerated — his recorded dead-end is hand-listed slot checks that forget siblings.
2. **Generator ≠ evaluator.** Enforced *mechanically*, not by discipline (below).
3. **Everything replayable.** Hash-chained ledger; any decision reconstructs byte-for-byte.
4. **Every behavior-bearing component has an eval** proving it got *better*.

```
covenant/
  ingest/
    formats/     camt053.py  mt940.py  bai2.py  erp_csv.py
    adapters/    files.py    modern_treasury.py
    normalize.py
  exposure/
    entities.py  # temporal functional currency, entity graph
    netting.py   # multilateral netting + residual cross-exposure
    engine.py    # net exposure by (entity, currency, class, bucket)
  market/
    snapshot.py  # content-addressed immutable MarketSnapshot
    calendar.py  # spot date, Modified Following, end-to-end rule
  instruments/
    base.py      # Instrument protocol + RiskVector — the extension seam
    fx_forward.py
  policy/
    dsl/         grammar.py  ast.py  typecheck.py  eval.py  bundle.py
    rules/       # coverage, tenor, counterparty, approvals
    accounting/  # ASC 815 / IFRS 9
    facts.py     # FactSchema, Missing sentinel, fact builder
    coverage.py  # obligation solver
    gate.py      # default-deny composition
    decision.py
  ledger/        store.py  replay.py
  propose/       generator.py
  compiler/      # THE LLM LIVES ONLY HERE — nl_to_policy.py, narrate.py, ratify.py
  eval/          harness.py  mutate.py  metamorphic.py  shadow.py  corpus/  holdout/
  api/
web/             # Next.js on Vercel
```

### The policy DSL — a small total expression language

Not restricted Python (sandbox escapes, non-total — an LLM predicate can loop or raise), not a raw JSON tree (unauditable — a Treasurer must read and ratify it). A purpose-built expression grammar in a YAML rule envelope: comparisons, boolean ops, arithmetic. **No function calls, no loops, no I/O** — the language cannot express a side effect.

**All computation lives in the versioned fact builder, not the policy.** Ratios, shares, weighted tenors are precomputed facts. This moves the real semantics into reviewed, tested, non-LLM Python and leaves policy as pure comparison.

**Kleene three-valued logic.** Every operand is `TRUE | FALSE | UNKNOWN`; a `Missing` fact yields `UNKNOWN` and propagates. A permit whose `when` is `UNKNOWN` does **not** fire; a deny whose `assert` is `UNKNOWN` **does** block. Missing data fails closed structurally — the treasurer never writes a null check.

Typecheck at compile time against the `FactSchema`, so an LLM hallucinating `proposed.notional_eur` fails **before ratification** rather than silently returning `UNKNOWN` at 2am. `Decimal` everywhere, never float.

```yaml
- id: deny.coverage_cap_long_dated
  kind: deny
  covers: [tenor, coverage_ratio]
  when: proposed.tenor_days > 183
  assert: post_trade.coverage_ratio <= MAX_LONG_DATED_COVERAGE
  reason: "Coverage may not exceed 80% of forecast exposure beyond 6 months."
  source_clause: "policy.md#L44-L47"
```

Bundles are canonicalized to the typed AST (RFC 8785 JCS) and SHA-256 hashed — comments don't change the hash, semantics always do.

### The gate

`Effect` is a join over a total order (`ALLOW < REQUIRES_APPROVAL < BLOCK`, `combine = max`), so composition is order-independent — worth its own property test.

```
seed = BLOCK
not covered            → BLOCK / UNCOVERED_DIMENSION
any rule errors        → BLOCK / RULE_ERROR
deny assert FALSE|UNKNOWN → BLOCK / DENY_ASSERT
no permit fires        → BLOCK / NO_PERMIT
else                   → join(approval rules) ?: ALLOW
```

Three independent things must hold for `ALLOW`: coverage proven, no deny fired, a permit fired. **No code path produces ALLOW from absence of information.** Top-level `evaluate()` catches `BaseException` and returns a hard block. Callers receive a sealed `Approved | NeedsApproval | Blocked` union so a `match` missing the `Blocked` arm is a type error.

### Coverage proven, not enumerated

The fix for the hand-enumerated-slots dead-end: **derive the obligation set from the instrument's declared type.**

1. **Compile-time.** Each instrument declares `policy_dimensions()`. A permit may grant ALLOW only if it claims *every* required dimension. Adding a dimension instantly fails compilation of every existing permit — forgetting a sibling is impossible because the obligation set is generated, never hand-typed.
2. **Runtime backstop (load-bearing).** `Fact` records every key read. After evaluation, assert `read_keys ⊇ required_dimensions`; a permit that fired without actually inspecting one downgrades to `BLOCK / PERMIT_DID_NOT_INSPECT`. This catches short-circuit evasion and over-claimed `covers:`.

### Mechanical LLM exclusion

An **import-linter contract in CI** fails the build if `anthropic`/`openai`/`compiler.*` is reachable from `policy.*`, `ledger.*`, or `instruments.*`. Plus: the engine loads **only Ed25519-signed bundles** and refuses unsigned ones. Two mechanical guarantees, zero reliance on discipline.

### Ledger

Append-only, hash-chained, content-addressed. Records the **entire compiled policy AST**, not a git ref (git history can be rewritten; the ledger cannot). Market data enters *only* as an immutable content-addressed `MarketSnapshot` — the engine never reads live rates; revisions create a new snapshot with a `supersedes` pointer. `Decimal` with an explicitly pinned `decimal.Context` recorded in provenance — **rounding drift is a more likely cause of failed replay than market data**. No wall-clock reads inside `policy/` (import-linter enforced).

`replay(seq, mode="strict"|"counterfactual")` — strict asserts the recomputed Decision hash equals the recorded one.

### Instrument seam

Every instrument projects into a shared `RiskVector` (`notional_usd`, `delta_equivalent_usd`, `tenor_days`, `dv01_usd`, `vega_usd`, `counterparty_id`). Portfolio rules are written once against it. Registered via entry points; registry frozen at startup into `code_provenance`.

**The safety property:** a newly registered instrument has no permits claiming its dimensions → every proposal hits `NO_PERMIT` → `BLOCK`. **New instruments are off by default.** Test with a `NullInstrument` fixture.

---

## Domain correctness — what must be right

Distilled from the domain spec. M0 expands this into Nick's own primer.

### Exposure

| | **Transaction (BS)** | **Forecast (CF)** | **Translation (NI)** |
|---|---|---|---|
| Accounting | Remeasured to **P&L** (ASC 830 / IAS 21) | None until it occurs | **CTA/OCI** |
| Hedge accounting? | Usually **NO** — natural offset | **YES** — cash flow hedge | Net investment hedge |
| Cash impact | Real | Real | **None** until disposal |
| Typical coverage | 90–100%, rolled | Tapering ladder 0–24M | Often unhedged |

`exposure(entity, ccy) ≠ 0 ⟺ ccy ≠ functional_ccy(entity)`. **Group exposure is the aggregation of entity-level functional-currency exposures, not a currency ledger of the consolidated balance sheet** — getting this backwards is the most common architectural error. Functional currency is **temporal** (it can change). Exposure rows are **bitemporal** (`as_of` + `recorded_at`) — silently overwriting a forecast is an audit finding.

**Netting traps (each is a demo-killer):**
- **Same currency, different functional currencies do NOT net.** EUR-functional long USD 10m + GBP-functional short USD 10m = net USD zero but a live **EUR/GBP cross exposure**. Engines aggregating by transaction currency alone produce this silently.
- **Intercompany loans do NOT self-eliminate for FX.** EUR-functional parent lends USD 50m to a USD-functional sub: sub has zero exposure, parent has full USD 50m. Nets only when both entities share a functional currency.
- Transaction never nets against forecast (different certainty, accounting, timing) or against net investment.
- Only **monetary** items are exposures — inventory, PP&E, prepaid, and **deferred revenue** are not.
- Pegged proxies (HKD/USD, DKK/EUR) must be flagged parameters with a peg-break scenario, never silent equivalence.

Emit `netting_efficiency` and `residual_cross_exposures` unprompted — it demonstrates knowing netting is lossy.

### Pricing

```
F = S × (1 + r_quote × d_quote/B_quote) / (1 + r_base × d_base/B_base)
MTM = N × (F_market − K) × DF_settlement_currency
```

- **Market forward points are the primary input, not CIP-derived rates.** Covered interest parity does not hold — the cross-currency basis is persistently non-zero and spikes at turns. CIP is used *inversely*, to back out implied rates and validate inputs. Surfacing the implied basis as a diagnostic is a strong signal.
- **Two legs, two day-count bases.** ACT/360 for USD/EUR/CHF/JPY-legacy; ACT/365F for GBP/AUD/NZD/CAD/HKD/SGD. Key the config on `(currency, curve_type)` — RFR conventions differ from legacy deposits (TONA/CORRA/AONIA are ACT/365; SOFR/€STR ACT/360). A single `d/360` is a bug.
- **Tenors run from the spot value date, not trade date.** T+2 (T+1 for USD/CAD), Modified Following, end-to-end rule.
- **The corporate always gets the worse side.** Any mid is labeled indicative. Assert **forward spread ≥ spot spread** — one line that catches the most common points bug.
- **Discount on the settlement (quote) currency's OIS curve.** Uncollateralized MTM without CVA is not ASC 820 fair value — label it and flag the gap.
- **JPY**: pip 0.01, 2dp, USDJPY never JPYUSD, large negative points when USD rates exceed JPY. Pre-load this example in the demo.

### Hedge accounting — the crux is mechanical vs. judgment

**Mechanical (automate and assert):** documentation completeness and contemporaneity; instrument eligibility (no net-written options, **intragroup derivatives ineligible in consolidated statements**); hedged-item class → permitted hedge type; designated notional ≤ forecast (**no over-hedge**); **critical terms match — all 8 conditions**; hypothetical derivative has zero FV at inception; dollar-offset/regression computation; de-designation cascade once triggered; OCI/P&L treatment once classified.

**Judgment (support, never assert):** whether a forecast is "highly probable"; adequacy of documentation; economic relationship conclusion; credit risk dominance; functional currency determination; IC loan long-term-investment nature.

Every judgment cell produces an **assertion object** — `{claim, asserter_user_id, asserted_at, evidence_refs[], reviewer_id}` — not a boolean. The system makes evidence unavoidable and the assertion auditable; it does not decide.

**Highest-leverage automation: the critical-terms-match validator.** All eight ASC 815-20-25-84 conditions, re-checked **every reporting period** (not just inception), producing a signed timestamped attestation with field-by-field comparisons. Replaces a manual spreadsheet check — auditors love it. *Distinct from ASC 815's "shortcut method," which is an interest-rate-swap concept; conflating them is a recognizable error.*

**For "highly probable," the system does what it legitimately can:** forecast accuracy history (rolling MAPE, hit rate), the **"hedge the trough"** cap (p10 of historical realized/forecast applied to current forecast), and a **missed-forecast register** — which is exactly what an auditor asks for and almost no system has.

**Framework divergences to branch on (`US_GAAP | IFRS`):**

| | ASC 815 (post-ASU 2017-12) | IFRS 9 |
|---|---|---|
| CFH ineffectiveness | **Eliminated** — entire FV change to OCI, reclassified to the same P&L line item | **Retained** — "lower of" test, excess to P&L immediately |
| 80–125% band | Practice convention, not codified | **Abolished** |
| Net position hedging | **Not permitted** (10% proportionality for groups) | Permitted for FX CFH |
| Basis adjustment, non-financial items | Generally not | **Required** (6.5.11(d)(i)) |
| Voluntary de-designation | Permitted | **Prohibited**; rebalancing mandatory |

The ineffectiveness row is the most common implementation bug in the field.

### M0 exit gate — the credibility checklist

Nick must answer these cold. Tier 1, near-certain and fatal if wrong:

1. Is a USD receivable in my US subsidiary an exposure? *(No — functional currency, not group reporting currency.)*
2. Balance sheet or forecast — how do you keep them separate?
3. UK parent lends USD to US sub — what's the exposure? *(Parent full, sub none.)*
4. Which side of the price does my company get? *(The worse one.)*
5. Where do forward points come from — are you computing them from rates? *(Market points primary; CIP doesn't hold.)*
6. Day count on a GBP forward? *(ACT/365F that leg; counter-leg its own basis.)*
7. Spot date and 1M value date? *(T+2, then 1M from spot, ModFol, end-to-end.)*
8. How do you mark a forward and on what curve? *(Settlement currency OIS; CVA gap flagged.)*
9. What is "highly probable" and who decides? *(~90% practice interpretation; system never asserts.)*
10. What did ASU 2017-12 change about ineffectiveness? *(Eliminated for CFH under US GAAP; IFRS 9 retained.)*
11. IFRS or US GAAP — show me where answers differ.

Tier 2: CTM conditions and re-verification cadence; over-hedge handling; forecast slippage cascade; in-house-bank internal deals; cross-functional-currency netting; gross vs. net credit exposure; UMR scope; bucketing and roll risk; segregation of duties. Tier 3: show a JPY forward; interpolate a broken date across year-end.

**Two answers to prepare as crisp scope boundaries:** net investment hedging and any option/structured product — *"not in v1, here's why."* A clean boundary reads as discipline; bluffing reads as the opposite.

### Do not assert confidently — verify first

The full T+1 spot-date list beyond USD/CAD; the USD-good-business-day rule for crosses; per-currency day-count under RFR vs. legacy curves; ASC 815's boundary on non-derivative hedging instruments; UMR/EMIR scope for physically-settled FX; ASU 2017-12 private-company relief; typical corporate credit spreads (make it an input, not an assumption); US GAAP basis-adjustment mechanics; current cross-currency basis levels (pull live before any demo).

---

## Reuse — what Nick already owns

**Do not rebuild these.**

| Need | Reuse |
|---|---|
| **Gate machinery** | `~/keel/keel/gate.py` (`run_gate`), `~/keel/keel/spec.py` (`Acceptance`) — importable, **no Claude Code dependency** (`pip install -e ~/keel`). The `Acceptance` contract is command-shaped and generalizes: an FX invariant is just another `check`. Already does baseline → repeated runs → invariant fuzz → adversarial refutation. |
| LLM abstraction | `~/keel/keel/llm.py` — 48 lines, `LLM` protocol + `AnthropicLLM` + `MockLLM`. Take as-is. |
| Keyless LLM calls | `~/keel/quorum/binary_eval.py:47-56` — `claude -p` with the injectable-callable convention (`None` falls back to CLI). |
| Bulk enrichment | `~/italiano/pipeline/src/sentences.py:97` — parallel `claude -p`, batched, disk-cached. |
| Eval shape | `~/keel/keel/eval.py` — corpus that **deliberately includes wrong variants**, scored against a naive baseline. |
| Eval metrics | `~/counterpart/diligence/eval/score.py` — `roc_auc`, `pr_auc`, `ece`. |
| FastAPI skeleton | `~/italiano/app/main.py` |
| **Design system** | `~/italiano/app/templates/drill.html` `:root{}` (line 20) — full CSS-custom-property palette with dark-theme override; instrument-panel aesthetic that suits treasury. |
| **Visual direction** | `~/italiano/app/templates/mockups/end-ledger.html` and `instrument.html` — already built, and `end-ledger` is aptly named. |

**Conventions:** pytest `test_*.py` (no config); a `test_e2e.py` driving the HTTP surface; `hypothesis` already in the toolchain (fits the metamorphic properties); **no test ever requires an API key**.

**One gap:** no charting code in any repo (no Chart.js/D3/Plotly/Recharts). M8 builds it from scratch — load the `dataviz` skill first.

---

## Milestones

Sized at 30–40 hrs/wk. Each is independently stoppable.

### M0 · Domain immersion + spec freeze — Week 1 · **no application code**
The highest-risk item in the build and the one most people skip. Nick's own words were *"hedges or swaps, idk."*

Priority reading: **Deloitte's *A Roadmap to Hedge Accounting* (ASC 815)** is the single highest-return document — hundreds of pages, worked examples, cited to the Codification. Then ASU 2017-12 + its Basis for Conclusions; targeted ASC 815-20/815-30/830 and IFRS 9 Ch. 6 + IAS 21; Wystup's FX-conventions chapters; BIS pieces on CIP deviation; the ACT Treasurer's Wiki; **three real published corporate FX policy documents** (more structural insight than any textbook); and Item 7A + derivatives footnotes from 5–10 FX-heavy 10-Ks.

**Highest-leverage non-reading item:** 60 minutes with a practicing Treasurer or Big-4 hedge-accounting specialist, spent having them *attack the checklist* rather than tour a product. Worth more than half the reading list.

- **Deliverables:** a domain primer in Nick's own words (doubles as OSS docs and interview script); hand-verified numeric fixtures (EUR/USD and USD/JPY worked examples) computed **before** any pricing code exists, so tests can't be back-fitted.
- **Exit gate:** answers the Tier-1 checklist cold, without notes. **Do not start M1 until this passes.**

### M1 · Ingest + normalize — Week 2
camt.053 (ISO 20022), MT940, BAI2, ERP AR/AP CSV. Synthetic *content*, real *structure*. Plus one Modern Treasury sandbox adapter proving the layer is pluggable.
**Exit:** a real-shaped camt.053 becomes correct normalized records against hand-checked fixtures.

### M2 · Exposure engine — Weeks 2–3
Temporal functional currencies, bitemporal exposure rows, multilateral netting with the functional-currency guard, residual cross-exposure, netting efficiency, monetary/non-monetary classification, fiscal-month bucketing with roll-risk metric.
**Exit:** multi-entity fixture group produces hand-verifiable net exposure; the EUR/GBP residual case is caught, not netted to zero.

### M3 · Market data + forward pricing — Weeks 3–4
Content-addressed `MarketSnapshot`, calendar (T+2/T+1, ModFol, end-to-end), CIP with per-`(currency, curve)` day counts, bid/ask side resolution, ascending/descending points rule, MTM with settlement-currency discounting and spot/points decomposition.
**Exit:** worked EUR/USD and USD/JPY examples match M0's hand-computed values to the correct pip convention; the forward-spread ≥ spot-spread assertion holds.

### M4 · Policy engine + default-deny gate — Weeks 4–5 · **the core**
DSL (grammar, typecheck, Kleene interpreter), fact builder, coverage solver with the runtime read-tracking backstop, gate, Decision object, import-linter contracts.
**Exit:** the eval corpus shows zero false-allows *and* fail-closed behavior on malformed and novel input; `NullInstrument` blocks by default. **This is the milestone the project is judged on.**

### M5 · Hedge accounting as policy — Weeks 5–6
Designation records (immutable; changes are de-designate + re-designate), eligibility rules, the **8-condition critical-terms-match validator** with per-period signed attestation, hypothetical-derivative zero-FV check, dollar-offset and regression, framework branching, the assertion object for every judgment cell, forecast accuracy history + missed-forecast register, de-designation cascade.
**Exit:** eligibility and a prospective/retrospective effectiveness test run as policy checks with correct outcomes on fixtures, under both frameworks.

### M6 · Audit ledger — Week 6
Hash-chained append-only store, full policy AST inlined, CAS blobs, pinned `decimal.Context`, `replay()` strict + counterfactual, nightly replay sampler.
**Exit:** a decision from weeks earlier replays byte-identically under the policy version then in force.

### M7 · LLM layer — Weeks 6–7
**Compiler:** English → candidate policy + candidate tests → typecheck → coverage compile → full harness → shadow-replay diff → human relabels every generated case and signs. **Narrator:** explains completed decisions in Treasurer language, additive only, never overrides a verdict.
**Exit:** *"never hedge more than 80% of forecast exposure beyond 6 months"* compiles to a working rule that survives the harness, and an unsigned bundle is refused at load.

### M8 · Web surface + demo — Weeks 7–8·**budget two weeks, not one**
> **Design is a first-class milestone here, not a wrapper.** Nick's most frequent redline by a wide
> margin is visual — *"the visuals are dodo," "still AI slop," "it looks flat," "fine but not great."*
> The first pass will read flat; plan for the second pass rather than discovering the need for it.
> Sequence: load `frontend-design` and `dataviz` **before** the first line of UI · pull external
> inspiration (not AI-default layouts) · start from `~/italiano/app/templates/mockups/end-ledger.html`
> and the `drill.html` `:root` design system · build **2–3 distinct rendered mockups with real data**
> to react to, per his standing rule that he judges by eye, not concept.

Next.js on Vercel over FastAPI. Charting built from scratch. One narrative:

> upload camt.053 → exposures materialize (with the residual cross-exposure shown) → type a policy in English → it compiles with generated tests → generator proposes a hedge → **gate BLOCKS it, citing rule and number** → adjust → ALLOW with ASC 815 eligibility and CTM attestation → fast-forward a quarter → effectiveness test runs → replay the whole decision from the ledger.

**Exit:** full story runs live, cold start, under 10 minutes.

### M9 · Release + the SE proof — Week 8
Public repo, README, docs a stranger can follow, launch post. Then the part that actually proves SE readiness: **a recorded mock discovery call + live demo** with someone with real treasury/finance-ops background playing skeptical buyer.
**Exit:** repo public; one recorded demo Nick would send to a hiring manager.

---

## Verification

- **Per-milestone exit gates** above — objective and hand-verifiable, not self-assessed.
- **Policy engine eval** — the regression baseline for everything after M4:
  - **Hard gate: zero false-allows** on catastrophic/material cases. One `BLOCK`-labeled case returning `ALLOW` fails, no aggregate score compensates. Approval bypass counts as a false-allow.
  - **Primary score: over-block rate** — the number that must *improve*. (A policy that blocks everything trivially passes the gate metric, which is exactly why over-block is the reported figure.)
  - **Secondary: reason-code precision** — right outcome via the wrong rule is a latent bug.
- **Anti-gaming, four independent mechanisms:** sealed holdout (~25%, never shown to the compiler); **mutation testing of the policy AST** (≥90% mutants killed — this is what detects a vacuous LLM-written test suite); **metamorphic properties** via Hypothesis, of which **deletion monotonicity** (removing a fact can never improve the effect) is the highest-value single test, plus threshold-locality at `T−ε, T, T+ε` to catch `<` vs `<=`; and **shadow replay diff** over the whole ledger, which turns abstract policy review into *"here are the 34 real trades this change would newly block."*
- **LLM-generated eval cases enter the corpus only after a human relabels them.** An LLM writing both the policy and its own grading key is the central failure mode of this product.
- **Numeric fixtures hand-verified in M0**, before pricing code exists.
- **Ledger replay:** nightly strict-replay sampler; without it, "replayable" is an aspiration.
- **Independent human review** before release — at least one person who is not Nick and not Claude reviews the FX math and the gate. This closes the single largest standing gap across all 31 repos.
- **Live end-to-end run** at M8, cold start.

---

## Open questions for Nick (not blocking the start; decide by M4/M5)

1. **Does `REQUIRES_APPROVAL` compose by union or highest-tier-wins?** Union (all firing approver sets required) is safer and more operationally annoying. Should be written into the policy doc, not left to the engine.
2. **Approval expiry / market-data staleness.** An approval granted 4 hours later has stale data. Re-run the gate on approval, and re-require approval if effect or a binding fact moves beyond tolerance — but the tolerance is a policy decision.
3. **Break-glass override?** Recommendation: none in the engine. An emergency is handled by ratifying an emergency policy version (auditable) rather than a bypass flag (not).
4. **Who may ratify, and is one signature enough?** The signing key is the only thing between LLM output and production.
5. **Corpus label authority.** If the person writing the English policy also labels the eval cases, there's no independent check.

---

## Risks, honestly

| Risk | Mitigation |
|---|---|
| **Domain shallowness caught in a demo** — top risk by a wide margin | M0 is a hard gate with the credibility checklist; no code until it passes |
| **The fact builder becomes the trust boundary** — pushing computation out of the DSL means `build_facts` holds the real semantics, in Python, unversioned relative to policy | `fact_builder_version` in every ledger record + its own eval corpus with golden fact bundles. Most likely source of a silent wrong answer. |
| ASC 815 subtly wrong | Encode only mechanically-checkable rules; document the judgment boundary explicitly rather than papering over it |
| Decimal rounding drift breaks a 1-year replay | Pin and record `decimal.Context`; nightly replay sampler from day one |
| LLM over-claims `covers:` to make a permit compile | Runtime read-tracking backstop; flag tautological conjuncts at compile time |
| Scope sprawl (every option chosen at max) | Milestones independently stoppable. M4 is the irreducible core — cut M7's narrator and M1's API adapter first |
| Impresses engineers, not buyers | M9's mock discovery is non-negotiable; the demo is built around an objection, not a feature tour |
| Another private repo nobody sees | OSS release is a milestone, not an afterthought |
