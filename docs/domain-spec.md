# FX Domain Correctness Spec — v1 (FX Forwards Only)

Reference material for M0. This is what must be **right**. Worked examples here are hand-computed and become the frozen test fixtures for M3 — compute them by hand *before* writing pricing code so tests can't be back-fitted.

> **Framing.** A Treasurer evaluates the system on three questions: does it know what an exposure is; does it price a forward the way my bank does; does it know what it is *not* allowed to assert. Be aggressive about mechanical correctness and explicitly humble about judgment.

---

## 1. Exposure

### 1.1 The three classes

| | **Transaction (balance sheet)** | **Forecast (cash flow)** | **Translation (net investment)** |
|---|---|---|---|
| What | Recognized monetary assets/liabilities in a currency ≠ the entity's functional currency (AR, AP, FC cash, FC debt) | Highly probable future FC revenue/cost not yet recognized; firm commitments | Net assets of a foreign sub whose functional ccy ≠ group reporting ccy |
| Accounting of the item | Remeasured at closing spot; **FX g/l to P&L** (ASC 830-20 / IAS 21.28) | None until it occurs | Closing rate; movement to **CTA/OCI** (ASC 830-30 / IAS 21.39) |
| Hedge accounting? | **Usually NO** — derivative and item both hit P&L, natural offset | **YES** — cash flow hedge | Net investment hedge |
| Cash impact | Real | Real | **None** until disposal |
| Typical coverage | 90–100%, rolled monthly | Tapering ladder 0–24M | Often unhedged |

Only the forecast class needs hedge-accounting machinery in v1. Applying effectiveness testing to balance-sheet hedges invites "why are you doing work ASC 830 does for free?"

### 1.2 The definition that must not be backwards

```
exposure(entity e, currency c) ≠ 0   ⟺   c ≠ functional_ccy(e)
```

Group exposure is the **aggregation of entity-level functional-currency exposures** — *not* a currency ledger of the consolidated balance sheet. Getting this backwards is the most common architectural error in the category.

### 1.3 Data model requirements

```
Entity
  entity_id, legal_name, jurisdiction, parent_entity_id
  functional_currency, functional_currency_effective_from   -- TEMPORAL: it can change
  presentation_currency, consolidation_group_id, ownership_pct
  is_hyperinflationary                                      -- ASC 830-10-45-11 / IAS 29

Group
  group_id, reporting_currency, fiscal_calendar_id
  accounting_framework {US_GAAP | IFRS}

Exposure
  exposure_id, entity_id
  exposure_class {TRANSACTION | FIRM_COMMITMENT | FORECAST | NET_INVESTMENT}
  currency, amount, sign {LONG | SHORT}     -- LONG = entity receives that currency
  value_date | forecast_period_start/end
  source {AR | AP | FC_CASH | FC_DEBT | IC_LOAN | IC_TRADE | BACKLOG | BUDGET}
  is_monetary BOOLEAN
  is_intercompany BOOLEAN, counterparty_entity_id
  ic_long_term_investment_nature BOOLEAN    -- ASC 830-20-35-3 / IAS 21.15 → FX to CTA
  probability_tier {CONTRACTED | HIGHLY_PROBABLE | PROBABLE | POSSIBLE}
  as_of_date, recorded_at, source_system, source_ref
```

**Bitemporal is non-negotiable.** `as_of_date` (when the fact was true) + `recorded_at` (when you learned it). Silently overwriting a forecast and thereby restating an effectiveness conclusion is an audit finding.

### 1.4 Netting — what nets

Same currency **and** same functional currency **and** same exposure class **and** same tenor bucket. FC cash vs. FC payable in one entity. IC trade balances between two entities sharing a functional currency.

### 1.5 Netting — what does NOT net (each is a demo-killer)

1. **Same currency, different functional currencies.** EUR-functional entity long USD 10m + GBP-functional entity short USD 10m → net USD notional zero, but a live **EUR/GBP cross exposure**. Engines that aggregate by transaction currency alone produce this bug silently.
2. **Transaction vs. forecast.** Different certainty, accounting path, and timing — and you cannot designate the netted amount.
3. **Transaction vs. net investment.** Puts hedge P&L in the wrong statement (CTA vs. earnings).
4. **Intercompany loans do not self-eliminate for FX.** EUR-functional parent lends USD 50m to a USD-functional sub: sub has **zero** exposure, parent has **full USD 50m**. Eliminates in consolidation; does not eliminate for FX. Rule: an IC position nets only when both entities share a functional currency.
5. **IC loans of long-term-investment nature** — FX goes to CTA, not P&L. Same notional, different classification. Explicit flag + documented rationale (it's a judgment).
6. **Across tenor buckets without residual disclosure.** A 1M receivable vs. a 12M payable is a funding/roll exposure, not a flat position.
7. **Pegged proxies.** HKD/USD (7.75–7.85 band), DKK/EUR (ERM II). Defensible policy, but a flagged parameter with a peg-break scenario — never silent equivalence.
8. **Deliverable vs. non-deliverable.** NDF-only currencies can't offset deliverable exposure for cash management even when FX risk offsets. (Verify current per-currency deliverability — it changes.)

### 1.6 Netting output contract

Per (entity-group, currency, bucket, class):

```
gross_long, gross_short, net
netting_efficiency = 1 − |net| / (gross_long + gross_short)
residual_cross_exposures[]     -- the EUR/GBP-type leftovers from §1.5(1)
excluded_from_netting[]        -- with reason code
```

Showing `netting_efficiency` and `residual_cross_exposures` **unprompted** signals you know netting is lossy.

### 1.7 Monetary vs. non-monetary

Pulling the FC trial balance and calling it exposure is wrong — only monetary items are remeasured.

- **Not exposure:** inventory at cost, PP&E, intangibles, goodwill, prepaid expenses, **deferred revenue** (commonly gotten wrong), equity investments at cost.
- **Is exposure:** cash, AR, AP, accrued liabilities, loans, FC debt, dividends declared, income tax payable.
- **Judgment zone:** deferred tax balances (IAS 12 / ASC 740 interaction) — flag, don't assume.

### 1.8 Tenor bucketing

State your convention; practice varies.

- Bucket by **value date**, never trade date. Half-open intervals `[start, end)`.
- Monthly M1–M12 aligned to the **fiscal** calendar (matters for 4-4-5), quarterly M13–M24, annual beyond.
- Within-bucket exposure collapses to one hedge value date — month-end (more common for corporates) or IMM (3rd Wed of Mar/Jun/Sep/Dec).
- Non-business value dates roll under **Modified Following** before bucketing.
- **Roll-risk metric** per bucket: weighted-average days between exposure value dates and the hedge value date. Flag above a threshold (~15 days) — that gap is unhedged carry and may break critical-terms-match.

Market quoting tenors: O/N, T/N, S/N, 1W, 2W, 3W, 1M, 2M, 3M, 6M, 9M, 12M, 18M, 2Y, 3Y, 5Y.

---

## 2. Forward Pricing

### 2.1 Quote conventions

- `BASE/QUOTE` — the rate is **units of QUOTE per one unit of BASE**. `EURUSD = 1.0850` → 1 EUR = 1.0850 USD.
- Base-currency precedence: **EUR > GBP > AUD > NZD > USD > CAD > CHF > JPY**. So `EURGBP` never `GBPEUR`; `AUDUSD` never `USDAUD`; `USDCHF` never `CHFUSD`.
- **Pip** = 0.0001 for most pairs; **0.01 for JPY-quoted pairs**.
- `Decimal` always, never float. Per-pair `precision` and `pip_size`. Never round intermediates.

### 2.2 Covered interest parity — and the caveat that matters

```
F = S × (1 + r_quote × d_quote/B_quote) / (1 + r_base × d_base/B_base)
points = (F − S) / pip_size
```

`d` = days from **spot value date** to forward value date; `B` = that currency's basis.

**The higher-interest-rate currency trades at a forward discount.**

**CIP does not hold in practice.** The cross-currency basis is persistently non-zero post-2008 and spikes at quarter- and year-ends. Consequences:

1. **Market forward points are the primary input** — the FX swap market prices points directly. Deriving corporate forwards from deposit rates and presenting them as *the price* will be off by the basis, and a Treasurer comparing to their bank screen catches it instantly.
2. CIP is used **inversely** — to back out implied rates for MTM attribution and to validate inputs.
3. Surface the implied basis as a diagnostic.
4. Interpolating across a year-end without a turn adjustment is materially wrong — flag it.

### 2.3 Day count

- **ACT/360:** USD, EUR, CHF, SEK, NOK, DKK, JPY (legacy deposits).
- **ACT/365F:** GBP, AUD, NZD, CAD, HKD, SGD, ZAR, THB, ILS, PLN, TWD.

⚠️ **Key the config on `(currency, curve_type)`, not currency alone.** RFR conventions differ from legacy deposits: TONA, CORRA, AONIA are ACT/365; SOFR and €STR are ACT/360. Verify every entry against a current conventions source.

**A forward has two accrual legs with two bases.** `EURGBP` = ACT/360 on the EUR leg, ACT/365 on the GBP leg. A single `d/360` in the code is a bug.

### 2.4 Value dates

- Spot = **T+2** business days. **T+1** for USD/CAD and certain others *(verify per pair — don't recite a list from memory)*.
- Both currencies' principal financial centers must be open. Convention has generally also required USD to be a good business day for non-USD crosses — pair- and bank-specific, so make holiday centers per-pair config.
- **Tenors run from the spot value date, not the trade date.** 1M traded 15 Jan (spot 17 Jan) settles **17 Feb**, not 15 Feb.
- **Modified Following:** roll forward; if that crosses month-end, roll backward.
- **End-to-end rule:** if the *spot* date is the last business day of its month, all forward dates are the last business day of theirs. Spot 28 Feb (last bd) → 1M = **31 Mar**.

### 2.5 Bid/ask — the corporate always gets the worse side

Quote `EURUSD 1.0849 / 1.0851`, read from the **bank's** perspective:
- Bid 1.0849 — bank buys EUR. Corporate **selling** EUR receives 1.0849.
- Offer 1.0851 — bank sells EUR. Corporate **buying** EUR pays 1.0851.

Never quote a mid without labeling it indicative.

**Ascending/descending points rule:** points quoted low/high (`94.0 / 95.5`) → **add**. Quoted high/low (`95.5 / 94.0`) → **subtract**.

> **Assert in code: the outright forward spread must be ≥ the spot spread.** A narrower forward spread means you added when you should have subtracted. One line, catches the most common forward-points bug.

```
Spot         1.08490 / 1.08510
6M points      94.00 /   95.50    (ascending → add)
6M outright  1.09430 / 1.09465
```
A corporate selling EUR forward gets **1.09430**. Not the mid.

Corporates also pay a **credit/funding charge** over interbank (most corporate FX is uncollateralized). Make it a configurable `credit_spread_bp` the Treasurer sets from their own experience — do not invent a benchmark.

### 2.6 Worked example 1 — EUR/USD 6M

Trade Mon 15 Jan, spot 17 Jan, 6M value 17 Jul → **d = 182**. `S = 1.08500`, `r_USD = 5.00%` ACT/360, `r_EUR = 3.25%` ACT/360.

```
USD factor = 1 + 0.0500 × 182/360 = 1.02527778
EUR factor = 1 + 0.0325 × 182/360 = 1.01643056
F = 1.08500 × 1.02527778 / 1.01643056
  = 1.08500 × 1.00870424
  = 1.09444410
points = (1.09444410 − 1.08500) / 0.0001 = +94.44 pips
```

Sanity check in words: USD pays more than EUR → USD worth less forward → more USD per EUR → F > S. ✓

### 2.7 Worked example 2 — USD/JPY 1Y (different conventions)

`S = 150.00` JPY per USD, **d = 365**, `r_USD = 5.00%` ACT/360, `r_JPY = 0.25%` ACT/360.

```
JPY factor = 1 + 0.0025 × 365/360 = 1.00253472
USD factor = 1 + 0.0500 × 365/360 = 1.05069444
F = 150.00 × 1.00253472 / 1.05069444
  = 150.00 × 0.95416389
  = 143.1246
points = (143.1246 − 150.00) / 0.01 = −687.5 points
```

Three checks a Treasurer runs here:
1. **Sign** — USD rates ≫ JPY → USDJPY forward **below** spot, large negative points. `+687` means the reciprocal is inverted.
2. **Pip size** — JPY points are 0.01, so `−687.5`, not `−6.88`, not `−68,754`.
3. **Decimals** — USDJPY prints 2dp (3 with fractional pip). `143.12460` reveals no per-pair precision model.

Day-count sensitivity: ACT/365 on the JPY leg gives `F = 143.1195` — a **5 point** difference. Small only because JPY rates are low; at 5% the same error is ~35 points.

### 2.8 Broken dates

- **Standard:** linear interpolation of forward points between bracketing tenors.
- **Better:** interpolate discount factors per currency, rebuild via CIP + market basis — internally consistent with the MTM curve.
- **Must handle:** turn-of-year discontinuity (turn-adjusted curve or flag indicative-only); month-end/end-to-end uneven day spacing; pre-spot dates (O/N, T/N) need reverse sign logic — if v1 doesn't support them, say so rather than returning a number.
- Always return interpolation method, bracketing tenors, and day gap. Auditors ask.

### 2.9 Mark-to-market

```
Payoff at maturity (quote ccy) = N × (F_T − K)      [long base]
MTM (PV)                       = N × (F_T − K) × DF_quote(T)
```

**`DF_quote` is the settlement (quote) currency's curve.** Discounting a USD-settled payoff on the EUR curve is a classic instant-credibility-loss bug.

Curve selection:
- **CSA-collateralized in currency X** → OIS curve of X (SOFR, €STR, SONIA, TONA). Standard post-2010, not optional.
- **Uncollateralized** (most corporates) → OIS, then **CVA/DVA**. ASC 820 / IFRS 13 *require* non-performance risk. Risk-free MTM labeled "fair value" is non-compliant — fine for v1 if labeled and the gap flagged.

**Worked MTM.** Sold EUR 10,000,000 forward at `K = 1.10000`, 3M remaining (`d = 91`), current 3M outright `F_T = 1.09000`, USD 3M rate 5.00% ACT/360.

```
DF_USD = 1 / (1 + 0.05 × 91/360) = 1 / 1.01263889 = 0.98752160
Payoff = 10,000,000 × (1.10000 − 1.09000) = USD +100,000
MTM    = 100,000 × 0.98752160 = USD +98,752
```

Report MTM in the **entity's functional currency** *and* the settlement currency. Split into **spot** and **forward-points (carry)** components — required when points are an excluded component. Show counterparty and netting-set membership.

### 2.10 Errors spotted in the first ninety seconds

1. Wrong sign on forward points
2. Mid quoted to a corporate
3. Reciprocal/inverted pair (`JPYUSD`, `USDEUR`)
4. JPY pips as 6.88 instead of 687.5; 4dp on a JPY pair
5. Tenor from trade date instead of spot date
6. ACT/360 on GBP/AUD/CAD
7. Discounting on the wrong currency's curve
8. Forward spread narrower than spot spread
9. CIP-derived rate presented as tradable
10. Value date on a holiday; missing end-to-end rule

---

## 3. Hedge Policy

### 3.1 Coverage ratio ≠ hedge ratio

```
coverage_ratio(ccy, bucket) = hedged_notional / net_exposure         -- the POLICY metric
hedge_ratio (ASC 815 / IFRS 9) = designated derivative qty / designated hedged item qty
```

The second is an accounting-designation term (IFRS 9 6.4.1(c)). Don't label a policy coverage percentage "hedge ratio" on a screen an auditor sees.

- Compute against **net** exposure, per currency, per bucket, per class. Never gross, never blended across classes.
- **Coverage > 100% is a policy breach and an accounting problem** — you cannot designate more than the highly probable forecast. Block or hard-warn; if it proceeds, auto-split into designated and undesignated tranches (the undesignated portion marks through P&L).
- Policy targets are **bands, not points** (e.g. 70–90%) — point targets generate constant false breaches.

### 3.2 Typical policy shape (illustrative — make it configurable)

| Class | Horizon | Coverage |
|---|---|---|
| Balance sheet | Spot–3M | 90–100%, rolled |
| Firm commitment / backlog | 0–12M | 80–100% |
| Forecast | M1–M3 | 60–80% |
| | M4–M6 | 40–60% |
| | M7–M12 | 20–40% |
| | M13–M24 | 0–25% |

**Layered/rolling programs.** Each month adds a layer covering a slice of a future month; after 12 months the blended rate is a moving average of 12 months of market rates. **The purpose is rate smoothing and P&L predictability, not FX outperformance** — a Treasurer will test whether you know that. Model `layer_id`, `layer_vintage`, `target_pct_per_layer`, and a notional-weighted `blended_rate`.

Layering bugs: treating a roll as two independent hedges; double-counting notional in the overlap window; failing to age out matured layers.

### 3.3 Limits

Max tenor per currency; max notional per currency/counterparty/bucket; minimum trade size and round-lot proposals with residual shown. Restricted-instrument list — v1 encodes verbatim what most real policies say: *forwards and FX swaps only, no options, no leverage, no net-written options, no non-linear payoffs, no barriers, no speculative positions.* Plus: no trading without a designated underlying exposure.

### 3.4 Counterparty credit

- **ISDA Master** (2002/1992) + Schedule + FX Definitions. The Master provides **close-out netting**, which is why credit exposure is **net MTM per netting set**, not gross.
- **CSA parameters:** `threshold`, `minimum_transfer_amount` (commonly USD 250–500k — verify the actual CSA), `independent_amount`, `eligible_collateral` + haircuts, `rounding`, `valuation_agent`, `call_frequency`. Collateral currency determines the discount curve.
- **Most corporates trade uncollateralized** under credit lines — daily VM is operationally unattractive. So: discounting isn't risk-free, credit limits are the real constraint, and banks price funding cost into the points.
- **Credit measure:** `current_exposure = max(0, net_MTM)` + a PFE add-on (`notional × factor(tenor, pair vol)`). Don't claim SA-CCR unless implemented.
- **UMR/EMIR:** scope depends on AANA thresholds and, in the EU, NFC− status for commercial hedging; physically settled FX forwards/swaps have carve-outs. **Jurisdictionally fragmented and changed over time** — model as configurable per-jurisdiction/per-counterparty flags, don't hardcode.

### 3.5 What a real corporate FX policy contains

A Treasurer will hand you theirs and ask "can your system enforce this?" The sections are remarkably standard:

1. Purpose/philosophy — *"reduce volatility of earnings and cash flow; no speculative positions."*
2. Scope — entities, currencies, exposure types in/out
3. Governance — Board delegation, Treasury Committee, authority matrix by notional and tenor
4. Roles and **segregation of duties** — front/middle/back; same person cannot deal and confirm. **This is a system requirement: role-based maker/checker.**
5. Exposure identification methodology, including forecast source and accuracy standard
6. Authorized instruments and explicit prohibitions
7. Horizons and coverage bands by class and tenor
8. Counterparty criteria — min rating, approved list, limits, ISDA/CSA requirement
9. Valuation policy — rate source, independent price verification, frequency, variance tolerance vs. counterparty marks
10. Accounting policy — whether hedge accounting applies, to which programs, designation procedures, effectiveness method, de-designation triggers
11. Limit-breach handling — detection, escalation, cure, ratification, reporting
12. Reporting cadence
13. Annual review and change control

**System implication: the policy is a versioned, effective-dated ruleset object, not config constants.** Every check evaluates against the policy version in force *at the evaluation date*. Breach records need `detected_at`, `breach_type`, `magnitude`, `escalated_to`, `resolution`, `ratified_by` — that's what gets sampled in an audit.

### 3.6 Consolidated naive-implementation errors

Coverage on trade date not value date · matured hedges left in the denominator · rolls double-counted · gross instead of net · no >100% block · internal in-house-bank trades counted as hedges without a mirrored external trade · ignoring that derivative P&L lands in the *trading* entity's functional currency · one global day-count/holiday calendar · treating an indicative feed as executable.

---

## 4. Hedge Accounting — Mechanical vs. Judgment

**The organizing insight: be surgical about which rules are mechanical, and never let the system assert a judgment conclusion.**

### 4.1 Designation and documentation

Required at inception, contemporaneously (ASC 815-20-25-3; IFRS 9 6.4.1(b)):

| Element | Checkable? |
|---|---|
| Risk management objective and strategy | Presence: mechanical. Adequacy: judgment |
| Hedging instrument identification (trade ID, notional, terms) | **Mechanical** |
| Hedged item identification — nature, currency, amount, timing | **Mechanical** (completeness); sufficiency is judgment |
| Nature of the risk hedged | **Mechanical** |
| Effectiveness method, specified *at inception* | **Mechanical** — cannot be changed retroactively |
| Documentation dated on/before designation date | **Mechanical** — the most commonly failed control |

Encode: designation cannot have an effective date earlier than `created_at`; all fields required; **immutable once designated** (changes = de-designation + new designation, never an edit); linked instrument must exist and be unallocated.

### 4.2 Eligible hedging instruments

- FX forwards: eligible ✓
- **Written options prohibited** unless part of a net-purchased combination (ASC 815-20-25-94; IFRS 9 B6.2.4(a)). Encode now so v2 inherits it.
- **Intragroup derivatives are NOT eligible in consolidated statements** (IFRS 9 B6.2.3). They *are* eligible in the transacting entities' standalone statements. With an in-house bank, track internal→external mirroring and prove the external trade exists.
- **Proportions** of an instrument may be designated (60% of notional). **Portions of the term may not.**
- ⚠️ Non-derivatives: IFRS 9 6.2.2 allows FVTPL instruments for FX risk. ASC 815 is narrower (net investment hedges, FX fair value hedges of firm commitments; not cash flow hedges) — *verify the exact boundary against the Deloitte Roadmap before asserting.*

### 4.3 Eligible hedged items

Recognized asset/liability, unrecognized firm commitment, highly probable forecast transaction, net investment.

The forecast transaction must be with an **external** party (IFRS 9 6.3.6) — with the narrow exception that a highly probable forecast **intragroup** transaction in a currency other than the transacting entity's functional currency may qualify for CFH if the FX risk affects consolidated P&L. Common (forecast intragroup sales); a Treasurer with an in-house bank will ask.

**Net position hedging — a real divergence:**
- **IFRS 9 (6.6.1):** a net position may be designated, but for **cash flow hedges only where the risk is FX**, and only when offsetting items affect P&L in the same specified periods.
- **ASC 815:** does **not** permit net position hedging. Groups of similar items require each item's FV change to respond **within 10%** of the group (ASC 815-20-25-12).

Consequence: the same netted exposure from §1 may be designatable under IFRS and not under US GAAP. **Branch on `accounting_framework`.**

### 4.4 The FX decision tree

```
Recognized monetary FC asset/liability?
  → ASC 830 / IAS 21 already puts remeasurement in P&L
  → hedge with a forward, DO NOT designate. Natural offset. ← DEFAULT recommendation

Unrecognized firm commitment (binding, all significant terms fixed)?
  → FAIR VALUE hedge of FX risk, or CASH FLOW hedge (ASC 815 permits an election for FX)
  → election documented and consistently applied

Highly probable forecast transaction?
  → CASH FLOW hedge. The main event.

Net assets of a foreign operation?
  → NET INVESTMENT hedge. Effective portion to CTA. Out of v1 scope —
    but must not be silently misclassified as CFH.
```

Mechanically checkable: exposure_class → permitted hedge types; firm commitment requires a binding-terms contract reference; reject CFH against a recognized monetary item absent documented rationale.

### 4.5 "Highly probable" — the judgment the system must NOT make

Neither standard defines it numerically. Big-4 interpretive guidance commonly cites ~**90%** likelihood — *practice interpretation, not text in the standard.* Say it that way. (ASC 815 says "probable," defined via ASC 450 as "likely to occur"; IFRS 9 says "highly probable." Practically convergent — don't claim identical.)

**What the system CAN legitimately do:**
- **Forecast accuracy history** per (entity, currency, month): realized vs. originally forecast, rolling MAPE and hit rate.
- **"Hedge the trough"** — cap designated notional at the lowest volume history supports (e.g. p10 of the realized/forecast ratio applied to the current forecast).
- Flag `designated_notional > forecast × p10_accuracy_ratio`.
- **Missed-forecast register** — a pattern of misses can preclude CFH accounting for *similar* future transactions under ASC 815. Exactly what an auditor asks for, and almost no system has it.
- Enforce that the documented forecast specifies a period (31-day window / fiscal month acceptable post-ASU 2017-12) and amount.

**What it must NOT do:** output "this forecast is highly probable." It outputs evidence; a **named human asserts**, recorded with identity, date, and evidence links.

**De-designation cascade — mechanical once triggered:**
```
No longer HIGHLY PROBABLE but still EXPECTED
  → discontinue prospectively; AOCI amounts REMAIN, reclassified when the txn occurs

No longer EXPECTED to occur
  → immediately reclassify ALL related AOCI to P&L
  → record in the missed-forecast register
```

### 4.6 Effectiveness testing

**Prospective** (inception + each period): expectation of high effectiveness. **Retrospective** (each period, US GAAP): assessment that it has been.

⚠️ **The 80–125% band is a longstanding interpretive practice convention, not a codified bright line in ASC 815 — and IFRS 9 explicitly abolished it.** Saying "80–125% is the rule under IFRS 9" is a fast credibility loss.

**IFRS 9 (6.4.1(c)) — three qualitative criteria:** an economic relationship exists; credit risk does not dominate; the hedge ratio equals the actual quantities used and isn't a deliberate imbalance for accounting effect. Plus **rebalancing is mandatory**, and **voluntary de-designation is prohibited** (ASC 815 permits it — a good encodable demo detail).

**ASU 2017-12 (US GAAP, effective 2019 for PBEs):**
1. **Eliminated separate measurement/reporting of CFH ineffectiveness.** The **entire** derivative FV change goes to OCI and reclassifies to earnings **in the same income statement line item** as the hedged item. No "ineffectiveness" line for CFH.
2. **Qualitative subsequent assessments** permitted after an initial quantitative one, if supporting facts are unchanged. Method documented at inception.
3. **Timing relief** for the initial quantitative assessment (by end of the first quarterly testing period). *Private-company provisions differ — verify.*
4. **Excluded components** may be recognized on a systematic/rational amortization basis — an election per relationship.
5. **Critical terms match relaxed** — derivative maturity and forecast transaction within the same **31-day period or fiscal month**.

**Quantitative methods:**
- **Dollar-offset** (cumulative): `−Σ ΔFV(deriv) / Σ ΔFV(item)` in 80–125%. Notorious small-denominator problem — special-case it.
- **Regression:** practice thresholds R² ≥ 0.80, slope −0.80 to −1.25, F significant at 95%, ≥ 30 observations. *Practice conventions, not codified.*
- **Hypothetical derivative** (standard for FX CFH): a perfect derivative matching the hedged transaction, **fair value zero at inception** — if not zero, the relationship is off-market and the method is invalid. Ineffectiveness = actual ΔFV − hypothetical ΔFV.

### 4.7 Critical terms match — the highest-leverage automation

ASC 815-20-25-84. Effectiveness may be assumed if **all eight** hold:

1. Forward notional **equals** the hedged forecast notional
2. **Underlying matches** (same pair, same risk)
3. Maturity **matches the forecast transaction date** — post-2017-12, within the same **31-day period or fiscal month**
4. Fair value at inception is **zero** (at-market)
5. Either forward-points FV change is **excluded** and recognized systematically, **or** the forecast transaction is designated at **forward rates** (pick one, document it)
6. Not a net-written option
7. **Reassessed every period** — a forecast date slipping out of the fiscal month breaks it
8. No counterparty credit deterioration undermining the offset

**All eight are mechanically checkable.** Build a validator that runs each period and emits a signed, timestamped attestation with field-by-field comparisons. It replaces a manual spreadsheet check — auditors love it.

⚠️ Two precision points: under **IFRS 9 there is no formal CTM shortcut** (matching terms simply make the qualitative economic-relationship test straightforward) — don't present CTM as an IFRS 9 shortcut. And ASC 815's separate "**shortcut method**" is an **interest-rate-swap** concept, not FX — conflating them is a recognizable error.

### 4.8 Where the accounting lands

**CFH, US GAAP post-ASU 2017-12:** entire derivative FV change → **OCI**; reclassified when the hedged transaction affects earnings, **same income statement line item**. Non-financial asset results (e.g. forecast inventory) generally stay in AOCI until the asset affects earnings via COGS, rather than adjusting basis. **Over-hedged notional is undesignated → straight to P&L.**

**CFH, IFRS 9 (6.5.11):** the reserve is the **lower of** cumulative instrument gain/loss and cumulative hedged-item FV change since inception. **Excess is ineffectiveness recognized immediately in P&L.** *IFRS 9 did not eliminate ineffectiveness; ASU 2017-12 did. This is the single most common IFRS/US GAAP implementation bug.* Also: IFRS 9 6.5.11(d)(i) **requires a basis adjustment** to a non-financial hedged item's carrying amount — a genuine divergence from US GAAP. Model both.

**Fair value hedge:** derivative FV → P&L; hedged item carrying amount adjusted for the hedged risk → P&L; ineffectiveness falls out as the net.

**Net investment hedge:** effective portion → **CTA** in OCI; excess → P&L; released only on disposal.

**Excluded components (forward points / cross-currency basis):**
- US GAAP: elect MTM through earnings **or** systematic amortization (difference to OCI).
- IFRS 9 (6.5.15/16): "**cost of hedging**" deferrable in a separate OCI component, split by **transaction-related** (reclassified with the item / basis-adjusted) vs. **time-period-related** (amortized over the hedge period).

These produce different numbers. Per-designation election with framework-dependent mechanics.

### 4.9 The crux table

| Requirement | Mechanical ✅ | Judgment ⚠️ |
|---|---|---|
| Documentation exists, complete, contemporaneous | ✅ | |
| Documentation *adequate in substance* | | ⚠️ |
| Eligible derivative; not a net-written option | ✅ | |
| Instrument external (not intragroup), consolidated | ✅ | |
| Hedged item class → permitted hedge type | ✅ | |
| Forecast is "highly probable" | | ⚠️ (evidence + trough cap) |
| Forecast fields present | ✅ | |
| Sufficiency of that specificity | | ⚠️ |
| Designated notional ≤ forecast (no over-hedge) | ✅ | |
| Critical terms match — all 8 | ✅ | |
| Hypothetical derivative zero FV at inception | ✅ | |
| Dollar-offset / regression computed | ✅ | |
| Whether qualitative assessment still appropriate | | ⚠️ |
| Economic relationship (IFRS 9) | correlation computable | ⚠️ conclusion |
| Credit risk does not dominate | flag CVA/MTM ratio | ⚠️ |
| Hedge ratio = actual quantities | ✅ | |
| Rebalancing required (IFRS 9) | ✅ trigger | ⚠️ new ratio |
| De-designation cascade once triggered | ✅ | ⚠️ setting the trigger |
| OCI/P&L entries once classified | ✅ | |
| Basis adjustment vs. reclass | ✅ framework-driven | |
| IC loan "long-term investment nature" | | ⚠️ |
| Functional currency determination | | ⚠️ |
| FV inputs are Level 2 observable | ✅ | ⚠️ stressed markets |

**Design principle.** Every judgment cell produces an **assertion object** — `{claim, asserter_user_id, asserted_at, evidence_refs[], reviewer_id, review_date}` — not a boolean field. The value proposition is *"we make the evidence unavoidable and the assertion auditable,"* not *"we decide for you."* **Lead the demo with this.**

---

## 5. Credibility Checklist — the M0 exit gate

Answer cold, without notes. Ranked by `P(asked) × damage if wrong`.

### Tier 1 — near-certain, fatal if wrong

1. **"Is a USD receivable in my US subsidiary an exposure?"** No. Exposure exists only where transaction currency ≠ *that entity's* functional currency. Group reporting currency is irrelevant to entity exposure; it drives translation only.
2. **"Are you hedging my balance sheet or my forecast?"** Separate classes, netting sets, programs, coverage bands, accounting. Balance-sheet hedges typically undesignated (ASC 830 natural offset); forecast hedges are designated CFHs. Never netted together.
3. **"UK parent lends USD to US sub — what's the exposure?"** Sub none (USD is its functional). GBP-functional parent has full USD exposure. Eliminates in consolidation, not for FX. If long-term-investment nature, FX → CTA, flagged with rationale.
4. **"Which side of the price do I get?"** The worse one. Selling EUR → bid; buying → offer. Mid labeled indicative. Forward spread ≥ spot spread, always.
5. **"Where do forward points come from — computed from rates?"** Market points are primary; CIP doesn't hold exactly and the basis spikes at turns. CIP used inversely for attribution and validation. We surface the implied basis.
6. **"Day count on a GBP forward?"** ACT/365F on the GBP leg; the counter leg its own basis. Two legs, two bases. Config keyed on (currency, curve type) — TONA/CORRA are ACT/365, SOFR/€STR ACT/360.
7. **"Spot date, and the 1M value date?"** T+2 (T+1 USD/CAD and some others), both centers open. 1M runs from the *spot* date, Modified Following, end-to-end rule if spot is month-end.
8. **"How do you mark a forward, on what curve?"** `N × (F−K) × DF`, discounted on the **settlement currency's** OIS curve; CSA collateral currency if collateralized. Uncollateralized needs CVA/DVA per ASC 820 / IFRS 13 — v1 shows risk-free and labels the gap.
9. **"What is 'highly probable' and who decides?"** Not numerically defined; practice ~90%, well above more-likely-than-not. **The system does not decide.** It supplies accuracy history, the trough cap, the missed-forecast register, and records a named human's assertion.
10. **"What did ASU 2017-12 change about ineffectiveness?"** Eliminated separate CFH ineffectiveness under US GAAP — entire FV change to OCI, reclassified to the same line item. **IFRS 9 did not** — the lower-of test still pushes excess to P&L. We branch.
11. **"IFRS or US GAAP — where do the answers differ?"** Both, first-class. Divergences modeled: CFH ineffectiveness; lower-of test; net position hedging; basis adjustment for non-financial items; voluntary de-designation; the 80–125% band; cost-of-hedging mechanics.

### Tier 2 — likely, seriously damaging

12. **CTM conditions and re-verification cadence?** All eight, every reporting period, signed attestation, including the 31-day/fiscal-month relaxation. Distinct from the IRS "shortcut method."
13. **Over-hedge?** Policy breach and accounting problem — can't designate more than highly probable. Block or hard-warn; auto-split designated/undesignated; undesignated marks through P&L.
14. **Forecast slipped a month?** Still highly probable and within the documented period → designation survives, CTM re-verified. Outside → CTM breaks, fall back to quantitative. No longer highly probable but expected → discontinue prospectively, AOCI stays. No longer expected → all AOCI to P&L immediately + missed-forecast register.
15. **In-house bank internal deals?** Not eligible in consolidated statements. We track internal→external mirroring and won't report a designated group hedge without a matched external trade. Eligible in standalone statements.
16. **Netting across different functional currencies?** We don't net to zero. Residual cross exposure computed and reported, plus netting efficiency.
17. **Credit exposure gross or net?** Net per ISDA netting set (close-out netting). `max(0, net MTM)` + PFE add-on. CSA params drive both the credit calc and the discount curve.
18. **Margin / UMR scope?** Most corporates uncollateralized under credit lines. Depends on AANA and, in the EU, NFC− status; physically settled FX has carve-outs. Configurable per jurisdiction and counterparty — not hardcoded.
19. **Bucketing and roll risk?** By value date into fiscal-month buckets, one hedge value date per bucket. Weighted-average day gap reported as an explicit roll-risk metric, flagged above threshold.
20. **Segregation of duties?** Role-based maker/checker mapped to the authority matrix, limits by notional and tenor, full breach/escalation/ratification trail.

### Tier 3 — the sharpest ones; strong upside

21. **"Show me a JPY forward."** Exposes pip size, 2dp precision, sign, quote direction, and the day-count question. **Pre-load this in the demo.**
22. **"Interpolate a broken date across year-end?"** We interpolate discount factors and rebuild via CIP+basis. Across a turn we use a turn-adjusted curve or flag indicative-only — points jump discontinuously and naive interpolation is materially wrong.

### Two crisp "not in v1" answers

Net investment hedging, and any option or structured product. **A clean scope boundary reads as discipline; bluffing reads as the opposite.**

---

## 6. M0 Reading List

**Days 1–3 — pricing and market mechanics**
- **Wystup, *FX Options and Structured Products*** — the FX conventions chapters only. Best treatment of quote conventions, value dates, pip conventions, the base/quote trap.
- **Hull, *Options, Futures, and Other Derivatives*** — forward pricing and interest rate parity chapters.
- **BIS Quarterly Review** articles on CIP deviations and the cross-currency basis (a well-known cluster from ~2016 on). This is what makes you sound current rather than textbook.
- **FX Global Code** (GlobalFXC.org) — free. Market conduct and dealing-side vocabulary.
- **ISDA 1998 FX and Currency Option Definitions** — value date / business day / disruption conventions. Reference, not cover-to-cover.

**Days 4–7 — hedge accounting (highest density payoff)**
- ⭐ **Deloitte, *A Roadmap to Hedge Accounting* (ASC 815)** — free PDF, several hundred pages, worked examples cited to the Codification. **The single highest-return document on this list.**
- PwC *Derivatives and hedging* (viewpoint.pwc.com); EY *FRD: Derivatives and hedging*; KPMG *Handbook: Derivatives and hedging*. IFRS equivalents from the same firms + Deloitte IAS Plus.
- **ASU 2017-12 + its Basis for Conclusions** — the BFC explains *why* ineffectiveness reporting was eliminated, which is what lets you handle follow-ups.
- Targeted standards: ASC 815-20, 815-30, 830; IFRS 9 Ch. 6 + B6, IAS 21, IFRS 13.
- Chartis / Reval / Kantox whitepapers — read for taxonomy and vocabulary, **not** accounting authority.

**Days 8–10 — treasury practice**
- **AFP** CTP body of knowledge and FX/risk guides — fastest structured route into corporate treasury vocabulary.
- **ACT (UK)** — the **Treasurer's Wiki** is free and excellent; AMCT/CertT syllabus for structure. More policy-oriented than AFP.
- ⭐ **Three real published corporate FX policy documents** (search "[company] foreign exchange risk management policy"; universities and public agencies publish theirs). **More structural insight than any textbook.**
- **Item 7A + derivatives footnotes** from 5–10 FX-heavy 10-Ks — a large software co, a large industrial, a large consumer goods co. Shows what actually gets disclosed and the language Treasurers use.

**Days 11–14 — documentation, credit, the auditor's lens**
- **ISDA Master (2002) + CSA** — read the Schedule and CSA elections. You need parameter names, not legal nuance.
- ISDA margin-rules explainers for the UMR / physically-settled-FX landscape (verify current jurisdiction status).
- A Big-4 "**hedge accounting: common pitfalls / audit focus areas**" publication — essentially a pre-written version of §5.
- GARP FRM Part II FX/treasury readings if you want the VaR/CFaR framing.

⭐ **The highest-leverage non-reading item:** 60 minutes with a practicing corporate Treasurer or a Big-4 hedge accounting specialist, spent having them **attack §5** rather than tour a product. Worth more than half this list.

---

## 7. Flagged Uncertainties — verify before asserting in a demo

1. The full **T+1 spot-date list** beyond USD/CAD
2. The **USD-good-business-day rule** for non-USD crosses — real but pair- and bank-specific
3. **Per-currency day count under RFR vs. legacy curves** — the §2.3 table is directionally right; verify every entry
4. **ASC 815's exact boundary on non-derivative hedging instruments** for FX (confident on net investment hedges, less so on firm commitments)
5. **UMR / EMIR / clearing scope** for physically settled FX forwards — jurisdictionally fragmented, has changed
6. **ASU 2017-12 private-company relief** provisions — differ from PBEs
7. **Typical corporate credit spreads** on forward pricing — make it an input, never an assumption
8. **US GAAP basis-adjustment mechanics** for non-financial hedged items — confirm against the Deloitte Roadmap
9. **Cross-currency basis magnitudes** — never quote a bp number from memory; pull live before any demo
