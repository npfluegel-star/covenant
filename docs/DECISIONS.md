# Decision record

Architecture Decision Records for Covenant. This file is the durable answer to *"why is it built
this way, and what was already ruled out?"* — so a fresh session at M4 or M7 does not re-derive a
settled call, and an auditor of the gate can check the implementation against an intended rule.

**Convention**

- **Append-only.** Entries are never edited in place and never deleted. Fixing a typo in prose is
  fine; changing the substance of a decision is not.
- **Superseding.** To change a decision, append a new entry with a new ID whose first line is
  `Supersedes ADR-NNN`, and edit the superseded entry's *status only* to
  `Superseded by ADR-MMM`. Its text stays as written.
- **Two parts.** Part 1 is `Decided`. Part 2 is `Open` — questions with a recommendation on the
  table and a milestone by which they must be answered. Nothing in Part 2 is settled; do not
  implement a Part 2 recommendation as if it were.
- **Rejected alternatives are the point.** An entry without them is worth little — the field exists
  so a later session does not re-propose something already ruled out for a stated reason.

**How to add an entry:** copy the entry shape below, take the next sequential ID, date it, source
every claim to `docs/plan.md`, `docs/domain-spec.md` or `docs/policy-engine-design.md` (or to an
explicit decision by the owner), and append it to the end of the relevant part. Never renumber.

```
### ADR-NNN · <short title>
Date: YYYY-MM-DD · Status: Decided | Open | Superseded by ADR-MMM
Question: ...
Decision: ...
Why: (1–3 lines)
Rejected: <alternative> — <reason>
Source: <file §>
```

---

# Part 1 — Decided

### ADR-001 · The wedge is policy-as-code + audit + connectivity
Date: 2026-07-20 · Status: Decided

**Question.** What is the differentiated claim, given that Kantox, Corpay and Trovata already
automate corporate FX hedging?

**Decision.** The product is a *hedging control plane*: exposures computed from real bank file
formats, treasury policy as executable and testable code, every proposal gated default-deny, and an
append-only ledger that answers "prove why we hedged that way in Q3" a year later. The three
together are the wedge; none of them alone is.

**Why.** Incumbents automate the hedge but their policy is UI configuration — untestable,
unversioned, unprovable to an auditor. AI entrants emit recommendations with no verification layer.
The gap is the verification layer, which is also the one thing a solo build can actually do better
than a bank-integrated incumbent.

**Rejected.**
- *AI-reasoning-first ("AI recommends a hedge")* — undifferentiated. Every entrant demos this, and
  no solo build beats incumbent bank plumbing on execution.
- *Hedge optimization / better hedge ratios* — commoditized, and judged against real quants. Losing
  ground chosen voluntarily.
- *Spend management instead of treasury* — easier sell, closer to Nick's background, but technically
  shallow; the demo would be indistinguishable from a hundred others. The difficulty of treasury is
  the filter, so it is the feature.

**Source.** `plan.md` "Context" / "Decisions locked".

---

### ADR-002 · v1 instruments are FX forwards only, behind an extension seam
Date: 2026-07-20 · Status: Decided

**Question.** Which instruments does v1 support?

**Decision.** FX forwards only. Net investment hedging, options and structured products are out of
scope, stated explicitly rather than omitted. Every instrument projects into a shared `RiskVector`
(`notional_usd`, `delta_equivalent_usd`, `tenor_days`, `dv01_usd`, `vega_usd`, `counterparty_id`,
`settlement_risk_usd`) so portfolio rules are written once; swaps/IR/options plug into that seam
later. Adding FX swaps costs a module, an entry-point line and new permit rules, and **zero** changes
to `gate.py`, `dsl/*`, `coverage.py`, `ledger/*` — enforced by an architecture test.

**Why.** A clean, articulated scope boundary reads as discipline in an SE conversation; bluffing
breadth reads as the opposite. The seam keeps the boundary from becoming a rewrite.

**Rejected.**
- *Options in v1* — an option's `notional_usd` and `delta_equivalent_usd` diverge, so coverage rules
  written against notional are wrong for it; the domain depth needed is a milestone of its own.
- *Building the engine around FX forwards directly (no seam)* — the engine must not know FX forwards
  exist; it knows facts, dimensions and normalized risk. Hardcoding the instrument would make the
  "new instruments are blocked by default" safety property unstatable.

**Source.** `plan.md` "Decisions locked", "Instrument seam"; `policy-engine-design.md` §7.

---

### ADR-003 · Policy DSL is a purpose-built total expression language in a YAML envelope
Date: 2026-07-20 · Status: Decided

**Question.** In what language is treasury policy written, given it is LLM-authored and
human-ratified?

**Decision.** A small purpose-built total expression grammar — comparisons, boolean ops, arithmetic,
lists — inside a YAML rule envelope carrying `id`, `kind`, `covers`, `applies_to`, `when`, `assert`,
`reason`, `source_clause`. **No function calls, no lambdas, no comprehensions, no loops, no I/O.**
Typechecked at bundle-compile time against the `FactSchema`; canonicalized to the typed AST, RFC 8785
JCS, SHA-256 hashed, so comments never change the hash and semantics always do.

**Why.** It must be four things at once: LLM-generatable (small grammar fits in a prompt), auditable
(reads like the policy sentence a Treasurer signs), safe by construction (cannot express a side
effect), and hashable/typecheckable. Nothing off the shelf is all four.

**Rejected.**
- *Restricted Python* — every Python-subset sandbox has an escape history via dunder traversal, and
  more fundamentally it is **not total**: an LLM-authored predicate can loop, recurse or raise. It
  would also mean hashing source text and hoping semantics are stable across interpreter versions.
- *Raw JSON/YAML boolean tree* (`{"and": [{">": [...]}]}`) — safe and hashable but unauditable. A
  Treasurer cannot read a six-level nested tree, and the entire product depends on a human ratifying
  LLM output. If the human cannot read it, the ratification is theatre.

**Source.** `policy-engine-design.md` §1; `plan.md` "The policy DSL".

---

### ADR-004 · Kleene three-valued semantics — missing data fails closed structurally
Date: 2026-07-20 · Status: Decided

**Question.** How does policy handle a missing fact?

**Decision.** Every operand is `TRUE | FALSE | UNKNOWN`. A `Missing` sentinel (never `None`, never a
default) yields `UNKNOWN`, which propagates through comparison and arithmetic
(`UNKNOWN and FALSE = FALSE`; `UNKNOWN or TRUE = TRUE`; otherwise `UNKNOWN`). A permit whose `when`
is `UNKNOWN` does **not** fire — only `TRUE` fires. A deny whose `assert` is `UNKNOWN` **does** block.
Division by zero yields `UNKNOWN`.

**Why.** Missing data then blocks in both directions without a single explicit null check in any
policy. Fail-closed becomes a property of the semantics rather than a convention every rule author
has to remember, and it is testable as a law (deletion monotonicity: removing a fact can never
improve the effect).

**Rejected.**
- *Two-valued logic with a null-check convention* — depends on the treasurer writing
  `and x is not null` on every rule forever. This is exactly the discipline-based guarantee the
  project rules out; the recorded dead-end is hand-maintained checks that forget a case.
- *Defaulting missing facts to a safe value* — a default is an invented fact; it would appear in
  `bindings` as if it had been observed, corrupting the audit trail.

**Source.** `policy-engine-design.md` §1 (Kleene), §2 (Missing data); `plan.md` "The policy DSL".

---

### ADR-005 · All computation lives in the fact builder, not the DSL
Date: 2026-07-20 · Status: Decided

**Question.** Where do ratios, shares and weighted tenors get computed — in policy or in Python?

**Decision.** In the versioned fact builder. Anything requiring computation is a **precomputed fact**;
policy is pure comparison against it. Arithmetic survives in the grammar only for readability. A
coverage rule reads `post_trade.coverage_ratio` — a fact the *instrument* computes — rather than
doing arithmetic on notional in the DSL.

**Why.** This moves the real semantics into reviewed, tested, non-LLM Python and keeps the
LLM-authored surface to comparisons a human can ratify by reading. It is also what keeps the DSL
total.

**Consequence — cross-referenced risk.** The fact builder becomes the trust boundary. `build_facts`
holds the answer to "what *is* forecast exposure?", in Python, and a bug there silently corrupts
every rule. `policy-engine-design.md` §8.1 and `plan.md` "Risks" both name this as the most likely
source of a silent wrong answer. Mitigation is `fact_builder_version` in every ledger record plus a
dedicated eval corpus with golden fact bundles. Taking this decision without funding that mitigation
is not taking this decision.

**Rejected.**
- *Computed expressions in policy* — puts semantics in LLM-authored text, makes the language
  non-total (needs functions), and makes an instrument-specific correctness question
  (notional vs. delta for options) a policy-authoring question.

**Source.** `policy-engine-design.md` §1 (the boxed constraint), §7, §8.1; `plan.md` "Risks".

---

### ADR-006 · The LLM is confined to `compiler/`, enforced mechanically
Date: 2026-07-20 · Status: Decided

**Question.** Where may the LLM appear, and how is that guaranteed?

**Decision.** The LLM does two jobs — English→policy compiler (with generated tests) and narrator of
completed decisions — and lives **only** in `covenant/compiler/`. It is never in the evaluation path.
Two mechanical guarantees, no reliance on discipline:

1. An **import-linter contract in CI** fails the build if `anthropic`, `openai` or `compiler.*` is
   reachable from `policy.*`, `ledger.*` or `instruments.*`.
2. The engine loads **only Ed25519-signed bundles** and refuses unsigned ones.

The narrator is additive only and never overrides a verdict. LLM-generated eval cases enter the
corpus only after a human relabels them.

**Why.** "Generator ≠ evaluator" is the project's second invariant and the whole basis of the trust
claim. A rule that holds only because engineers remember it does not hold. If a task seems to require
importing an LLM client into `policy/`, restructure — do not relax the contract.

**Rejected.**
- *Convention/code review only* — indistinguishable from every AI product whose "verification layer"
  is the same model checking itself.
- *LLM in the evaluation path with a confidence threshold* — an LLM authoring both a policy and its
  own grading key is the identified central failure mode of the product.

**Source.** `plan.md` "Decisions locked" (LLM role), "Mechanical LLM exclusion";
`policy-engine-design.md` module-layout hard CI rule, §6D.

---

### ADR-007 · The ledger inlines the full compiled policy AST, never a git ref
Date: 2026-07-20 · Status: Decided

**Question.** How does a ledger record identify the policy that produced the decision?

**Decision.** `policy_bundle_blob` stores the **entire** compiled typed AST inline (CAS-backed,
deduped on `policy_bundle_hash`). Market data likewise enters only as an immutable content-addressed
`MarketSnapshot`; revisions create a new snapshot with a `supersedes` pointer rather than mutating.
`decimal.Context` parameters are pinned and recorded in `code_provenance`.

**Why.** Git history can be rewritten; the ledger cannot. Replay must not depend on any external
mutable system, or "replayable" is a claim about someone else's repo hygiene.

**Rejected.**
- *Git ref / commit sha to the policy file* — cheaper storage, but a force-push or a deleted repo
  destroys replayability, which is the product.
- *Optimizing the volume cost later by switching to a ref* — explicitly ruled out in §8.3. Accept the
  storage cost; dedup via CAS with write-once object lock.

**Source.** `policy-engine-design.md` §5, §8.3; `plan.md` "Ledger".

---

### ADR-008 · Stack is a Python core plus Next.js on Vercel
Date: 2026-07-20 · Status: Decided

**Question.** What is the implementation stack?

**Decision.** Python for the engine (ingest, exposure, market, policy, ledger, eval, API); Next.js
deployed on Vercel for the web surface. `Decimal` everywhere for money and ratios, never `float`.
pytest with defaults, `hypothesis` for metamorphic properties, no test ever requiring an API key.

**Why.** Python is where the reusable assets already are (`~/keel` gate machinery and `LLM` protocol,
`~/counterpart` eval metrics) and where `Decimal` and `hypothesis` are first-class. Next.js on Vercel
is chosen over serving the UI from FastAPI because M8 is a design milestone, not a wrapper.

**Rejected.**
- *FastAPI-rendered UI* — considered and set aside at M8; the visual bar is the binding constraint
  there, not the transport.

**Source.** `plan.md` "Decisions locked", M8, "Reuse", `CLAUDE.md` conventions.

---

### ADR-009 · Data inputs are real bank file formats plus one sandbox API adapter
Date: 2026-07-20 · Status: Decided

**Question.** How does exposure data get in?

**Decision.** Parsers for camt.053 (ISO 20022), MT940, BAI2 and ERP AR/AP CSV — **synthetic content,
real structure** — plus one Modern Treasury sandbox adapter to prove the adapter layer is pluggable.

**Why.** "Connectivity" is a third of the wedge (ADR-001), and a buyer recognizes camt.053 the way an
engineer recognizes a stack trace. Real structure is what makes the demo credible; real content is
not needed and would be a data-handling problem.

**Rejected.**
- *A generic CSV upload only* — no signal to a treasury buyer; the format work is the point.
- *A live bank connection* — not obtainable solo, and not necessary to demonstrate the layer.

**Note.** If scope must be cut, the API adapter is one of the first two cuts (with M7's narrator).

**Source.** `plan.md` "Decisions locked", M1, "Risks" (scope sprawl row).

---

### ADR-010 · Hedge accounting is in scope, as executable policy rules
Date: 2026-07-20 · Status: Decided

**Question.** Is ASC 815 / IFRS 9 hedge accounting in v1?

**Decision.** In scope, expressed as executable rules with an explicit mechanical/judgment split.
**Mechanical and asserted:** documentation completeness and contemporaneity, instrument eligibility,
hedged-item class → permitted hedge type, designated notional ≤ forecast, the 8-condition
critical-terms-match validator re-run every reporting period with a signed attestation, hypothetical-
derivative zero-FV at inception, dollar-offset and regression, de-designation cascade, OCI/P&L
treatment. **Judgment and never asserted:** "highly probable", documentation adequacy, economic
relationship, credit-risk dominance, functional currency determination, IC-loan long-term-investment
nature — each produces an assertion object `{claim, asserter_user_id, asserted_at, evidence_refs[],
reviewer_id}`, not a boolean. Framework divergence branches on `US_GAAP | IFRS`.

**Why.** The mechanical/judgment line is the credibility line: "the system will not tell you a
forecast is highly probable; it tells you whether your own documented evidence supports the
assertion." It is also where the domain is deep enough that doing it well is not reproducible in a
weekend.

**Rejected.**
- *Out of scope for v1* — would leave the product as exposure + pricing, which is the commoditized
  half.
- *Automating the judgment cells* — the system would be asserting things it cannot know; a single
  wrong "highly probable" kills the demo and would be a real audit finding in production.

**Source.** `plan.md` "Decisions locked", "Hedge accounting", M5.

---

### ADR-011 · Production-operations hardening is documented design intent, not v1 work
Date: 2026-07-20 · Status: Decided

**Question.** Does v1 build external chain-head anchoring, HSM/KMS-backed signing with a
two-of-three quorum, and a nightly long-history replay sampler?

**Decision.** No. All three are written down as design intent and stated in the README, and none is
built in v1. **v1 and load-bearing:** the hash chain, content addressing, full-AST inlining,
`Decimal` context pinning, and `replay(strict)`. **v1 substitutes:** a single local Ed25519 key, and
an on-demand `replay` CLI.

**Why.** These are production-operations concerns for a system with no production. The local key and
the on-demand replay prove the same property — that a decision reconstructs byte-for-byte under the
policy then in force — at roughly an eighth of the cost. An explicit anti-gold-plating call: a stated
design boundary reads as judgment, building it reads as gold-plating.

**Rejected.**
- *Building the quorum/HSM path now* — it is the recommendation in the open question on ratification
  authority (see OPEN-4), but recommending an eventual design is not the same as scheduling it. If
  this becomes a real product, build it then.
- *Not writing it down at all* — the boundary only reads as judgment if it is visible; silence reads
  as not having thought about it.

**Tension to be aware of.** `policy-engine-design.md` §9.4 recommends HSM/KMS with a two-of-three
quorum while §5 places it out of v1. This ADR resolves the *scheduling*; OPEN-4 still owns the
*policy* question of who may ratify.

**Source.** `policy-engine-design.md` §5 scope note, §9.4.

---

### ADR-012 · M8 gets two weeks, and design is a first-class milestone
Date: 2026-07-20 · Status: Decided

**Question.** How much of the eight-week budget goes to the web surface?

**Decision.** Two weeks, not one. Sequence is fixed: load the `frontend-design` and `dataviz` skills
**before** the first line of UI; pull external inspiration rather than AI-default layouts; start from
`~/italiano/app/templates/mockups/end-ledger.html` and the `drill.html` `:root` design system; build
2–3 distinct **rendered** mockups with real data to react to.

**Why.** The owner's most frequent redline by a wide margin is visual — "the visuals are dodo",
"still AI slop", "it looks flat". He judges by eye, not concept. The first pass will read flat, so
the second pass is planned for rather than discovered. Charting is also built from scratch — no
charting code exists in any of the 31 repos.

**Rejected.**
- *One week, UI as a wrapper over the API* — historically produces the redline, then costs the second
  week anyway with worse morale.
- *Presenting design concepts or descriptions for approval* — the standing rule is rendered mockups
  with real data; concepts cannot be judged by eye.

**Source.** `plan.md` M8, "Reuse" (one gap).

---

### ADR-013 · Outcome is a portfolio artifact plus a public OSS release
Date: 2026-07-20 · Status: Decided

**Question.** What is this built to produce?

**Decision.** A public OSS release with docs a stranger can follow, plus a recorded mock discovery
call and live demo with someone from a treasury/finance-ops background playing a skeptical buyer.
Release is milestone M9, not an afterthought. May shift to a product later.

**Why.** The stated gap is zero external validation across 31 private repos. A private repo does not
close it, and neither does a repo that only impresses engineers — hence the mock discovery call is
non-negotiable and the demo is built around an objection rather than a feature tour.

**Rejected.**
- *Another private repo* — named explicitly as a risk in the plan.
- *Product-first* — not ruled out later, but it would move the deadline off the thing that actually
  needs proving now.

**Source.** `plan.md` "Decisions locked", M9, "Risks".

---

# Part 2 — Open, decision required

These are not settled. Each carries the recommendation currently on the table and the reasoning
behind it. **Do not implement a recommendation as if it were a decision** — when one is answered,
append a new `Decided` ADR in Part 1 and mark the open item resolved by it.

### OPEN-1 · Does `REQUIRES_APPROVAL` compose by union or highest-tier-wins?
Date: 2026-07-20 · Status: Open · **Needed by: M4**

**Question.** When three approval rules fire, is the requirement the union of all three approver sets,
or only the highest tier's?

**Why it matters.** `Effect` already composes as a join over a total order
(`ALLOW < REQUIRES_APPROVAL < BLOCK`, `combine = max`), which is order-independent. But the *approval
requirements* attached to that effect are a separate object, and the two rules give materially
different operational behavior for the same trade. Getting it wrong in one direction lets a trade
through on one signature that policy intended to need three; in the other it deadlocks routine trades.
An approval bypass counts as a false-allow under the eval's hard gate, so this is a gate-correctness
question, not a UX one.

**Recommendation on the table.** Join on effect **plus union of approval requirements** — all firing
approver sets are required. Union is safer and more operationally annoying. It should be written into
the policy document itself rather than left as engine behavior, so it is ratified rather than
inherited.

**Source.** `plan.md` open question 1; `policy-engine-design.md` §9.1.

---

### OPEN-2 · Approval expiry and market-data staleness tolerance
Date: 2026-07-20 · Status: Open · **Needed by: M4**

**Question.** An approval granted four hours after the proposal was evaluated is an approval of stale
market data. What is the tolerance, and what happens when it is exceeded?

**Why it matters.** The engine never reads live market data — a decision is bound to a specific
`MarketSnapshot`. That makes the decision replayable, and also makes it possible for an approval to
authorize a trade at prices that no longer exist. Whatever the answer, it has to be expressible as
policy, because a hardcoded tolerance would be exactly the "configuration buried in the product"
failure the wedge is defined against.

**Recommendation on the table.** Re-evaluate the gate at the moment of approval against a fresh
snapshot, and re-require approval if the effect changes or any *binding* fact moves beyond a
tolerance. The mechanism is engine work; **the tolerance itself is a policy decision** and belongs in
the ratified bundle.

**Source.** `plan.md` open question 2; `policy-engine-design.md` §9.2.

---

### OPEN-3 · Break-glass override
Date: 2026-07-20 · Status: Open · **Needed by: M4**

**Question.** Is there any mechanism to override a `BLOCK` in an emergency?

**Why it matters.** Real operational consequences during a crisis — a treasury team facing a
genuine emergency with a gate that will not open is a business problem, not just an engineering one.
But a bypass flag is the single cleanest way to void every audit claim the product makes.

**Recommendation on the table.** **None in the engine.** An emergency is handled by *ratifying an
emergency policy version* — which is auditable, appears in the ledger, and replays — rather than by a
bypass flag, which is not auditable and leaves the ledger claiming a decision the system did not
actually make. This is a business decision as much as a technical one; recorded here as recommended,
not decided.

**Source.** `plan.md` open question 3; `policy-engine-design.md` §9.3.

---

### OPEN-4 · Who may ratify, and is one signature enough?
Date: 2026-07-20 · Status: Open · **Needed by: M7**

**Question.** Who holds the Ed25519 signing key, and does a single signature ratify a policy bundle?

**Why it matters.** The signing key is the only thing standing between LLM output and production.
The import-linter contract keeps the LLM out of the evaluation path; the signature requirement keeps
unratified LLM output from loading at all. Both mechanical guarantees terminate at whoever holds the
key.

**Recommendation on the table.** HSM- or KMS-backed signing with a two-of-three quorum. **Note the
scheduling boundary:** ADR-011 places that infrastructure outside v1 — v1 uses a single local key. So
this question needs an answer for the *design*, and v1 ships the substitute regardless. Answering it
does not authorize building the quorum path in v1.

**Source.** `plan.md` open question 4; `policy-engine-design.md` §9.4, §5 scope note.

---

### OPEN-5 · Corpus label authority
Date: 2026-07-20 · Status: Open · **Needed by: M4**

**Question.** May the person who writes the English policy also label the eval cases that grade it?

**Why it matters.** If yes, there is no independent check — the same reading of the policy produces
both the rule and its grading key. This is the human-scale version of the failure the whole product is
built against ("an LLM writing both the policy and its own grading key is the central failure mode").
The eval is the regression baseline for everything after M4; if its labels inherit the author's
misreading, every downstream "improvement" is measured against that misreading.

**Recommendation on the table.** Require that labels for **catastrophic-severity** cases be signed by
a second person, independent of the policy author. (Independent of, and additional to, the existing
hard rule that LLM-generated cases enter the corpus only after a human relabels them.)

**Source.** `plan.md` open question 5; `policy-engine-design.md` §9.5, §6A.

---

# Addendum — Pressure test, 2026-07-20

Six adversarial research petals were run against this project's premises *before*
committing to the build. Four were told to falsify, not evaluate. Findings below
supersede nothing above on their own — they are inputs to a decision Nick has not
yet made.

## OPEN-6 · The buyer premise is wounded (confidence 0.74)

**Question:** will a Treasurer/CFO actually value policy-as-code with a replayable
audit trail?

**Evidence against:**
- A published TMS RFP (State of Delaware Treasurer, an org operating under a Cash
  Management Policy Board) mentions "audit trail" exactly once, as a sub-bullet of
  payment approval. It contains **no** requirement for pre-trade policy limit
  checking, breach detection, or blocking a non-compliant transaction.
- The AFP Treasury Benchmarking survey ranks cash management and forecasting at 73%
  and does not mention compliance, controls, governance, or audit at all.
- ACT (the buyer's own professional body) assigns treasury *monitoring and
  reporting* against policy — not enforcement. Reporting is satisfied by a
  quarterly board pack.
- No study quantifying the base rate or cost of corporate FX policy breaches could
  be found. The absence of a findable base rate is itself evidence.
- **Product critique:** a Treasurer needs to change a counterparty limit the morning
  a bank is downgraded. Policy-as-code turns a five-minute config change into a
  release cycle. To them that is a regression.

**Evidence for:** governance appears fifth of five in Deloitte's 2026 treasury
trends; "governance pressure — PE-backed or pre-IPO" is a named TMS buying trigger.
Narrow but real, and in that segment the buyer is the sponsor, not the treasurer.

**Implication:** policy-as-code belongs on slide 9 as the reason to trust the
system, never on slide 1 as the pitch.

## OPEN-7 · The strongest evidence-backed pivot: payment-release control

AFP Payments Fraud: **76%** of US organizations experienced attempted or actual
payments fraud in 2025; **74%** hit by business email compromise. The remedy is
literally a blocking gate, and outbound payment screening before instructions reach
the bank is an established, commercially-sold treasury pattern.

Same architecture. Same default-deny gate, same replayable ledger, same demo beat.
Aimed at a pain that is measured, near-universal, and admitted — and demo-able with
synthetic data and no bank integration.

**Not yet decided.** Recorded so the option is not lost.

## OPEN-8 · The career premise is wounded (confidence 0.78)

Every confirmed fintech SE posting gates on customer-facing *years* — Stripe 5+,
Plaid 7+, Unit 3+, Adyen 5+. An artifact cannot populate that field. Plaid's two
enterprise SE postings carry no coding requirement at all.

The demo stage scores delivery mechanics, not build quality. Presales hiring screens
for coachability, resilience, and partnering with account teams, and treats technical
skill as the teachable part. A nine-week solo build is an anti-signal against those.

Treasury-specific depth addresses ~10–25 vendors; note gtreasury.com now redirects to
treasury.ripple.com, so that list is shrinking.

**Pivotal unknown:** does a VC background read as customer-facing (pitching,
diligence calls, board interaction)? No evidence found either way. If it does, the
years-gate is partly satisfied already. Three conversations with SE hiring managers
settles it.

## OPEN-9 · The plan is 13 weeks, not 8 (confidence 0.74)

- M0 is 2.5–3 weeks, not 1 — the brief's own reading list spans 14 days.
- M4 is 3+ weeks: a tokenizer, Pratt parser, typechecker, Kleene interpreter,
  three-layer coverage proof and an eval harness is a compiler plus a verification
  harness.
- Solo parallelism is illusory; the 8-week figure banks savings one person cannot
  realize.
- **Most likely death:** weeks 4–6. M0 slips or is shallowly self-certified —
  it produces no code and its exit gate is self-graded — and eats M4.

**Hollow-correctness risk, unaddressed by the current plan:** nothing requires
*independent re-derivation of the fixture numbers*. Computing them before the code
prevents back-fitting but not a wrong-from-the-start fixture. A systematic convention
error is internally consistent and therefore invisible to every downstream test.
**Fix:** scope the practitioner session to re-derive the three numbers, not only to
attack the checklist.

## OPEN-10 · Competitive wedge — RESOLVED: WOUNDED (confidence ~0.6)

Two fetch-only research passes (enterprise TMS; FX-native) reached independent but
convergent verdicts. **Three parts of the original pitch are falsified and must be
dropped.**

### Falsified — remove from the pitch

**Hedge accounting is fully claimed.** ION: *"ASC 815 (FAS 133) and IAS 39 (IFRS 9)
requirements... Automates the process of effectiveness testing and documentation...
hedge designation with defined strategy templates and automated documentation
generation."* Ripple (GTreasury rebrand, confirmed): *"Hedge Accounting Software That
Automates ASC 815 Compliance."* Kyriba, Kantox (with Zanders, incl. regression
effectiveness testing), and Trovata (incl. *"automated OCI release"*) all claim it.
**Five vendors. This is table stakes, not differentiation — and it means M5 is not a
headline milestone.** Treat hedge accounting as an integration surface.

**"Incumbents only report breaches after the fact" is false.** Nomentia: *"limit
checks are executed automatically during deal entry, execution, and processing."*

**"Nobody has a rules engine" will not survive an ION-literate buyer.** Openlink is
*"Built to support major accounting standards with a flexible, corrective, rules-based
posting framework."*

### The two closest competitors

**Kantox** — an *executor*, not a *gate*. Rules are client-parameterised
(*"Combine different types of hedging rules such as volume-based or market-driven"*)
and drive *"Automated trade execution based on your predefined rules and parameters."*
But across six product pages there is **zero** evaluate/approve/reject/block
vocabulary. The engine only emits hedges it generated itself; it never sees a
human-proposed trade, so it cannot deny one. An engine that only executes in-policy
hedges is trivially compliant the way a calculator is compliant — nothing adversarial
is ever presented to it.

**Atlar** — previously unflagged, and the closest thing to a pre-action policy check
shipping today: *"Upload your treasury policies, or have Atlar generate them from a
plain-language brief. Agents reference them on every action, escalate anything
outside, and flag drift before it becomes a breach."* But policy is **prose**, not
code; enforcement runs through an LLM agent reading that prose, so it is
**non-deterministic by construction**; it escalates rather than denies; nothing in the
docs indicates versioning, hashing, tests, or replay; and scope is cash/payments/debt,
not hedging.

**Best single piece of evidence for the wedge:** Bound — an FX-native automation
vendor — ships its only "hedging policy" product as a downloadable **12-page Word
document**.

### What survives (both clusters agreed)

1. **Policy as an executable, testable artifact.** Across ~15 vendors, zero expose a
   policy DSL, config-as-data, or an authoring/assertion API. Kantox's API is an
   exposure/trade data pipe; Hedgebook's is deals/accounts/valuations; Trovata's public
   portal is onboarding and payments; Atlar's input is prose. **Nobody lets you write a
   test proving the policy does what you think it does.**
2. **Version-hashing and point-in-time replay.** Not one vendor claims reconstructing a
   past decision against the policy version in force at that moment. Every audit trail
   found logs *transactions* or *user actions* — never *policy state*. **Cleanest
   unclaimed ground.**
3. **Default-deny on a human-proposed trade.** Universal posture is monitor → route →
   override; Nomentia names overrides as an expected logged outcome. A gate that fails
   *closed* when policy is silent or unevaluable is described nowhere.
4. **Determinism.** The same verdict on the same inputs forever — the specific property
   an auditor can rely on, and the one Atlar's LLM path cannot provide.

### The reframe

> **Be the gate and the ledger in front of the executor, not a competing executor.**
>
> FX vendors encode hedging policy as UI parameters driving their own execution engine,
> and the newest hand policy to an LLM as prose. Neither produces an artifact you can
> unit-test, version-hash, or replay — and neither will evaluate a trade *someone else*
> proposes and return DENY. Ship policy as deterministic, testable, version-hashed code
> sitting in front of whatever executes: Kantox, a bank portal, or a human on the phone.

### Evidence quality — read before relying on this

All vendor technical documentation sits behind sales gates. **Every "no evidence found"
above is evidence about marketing pages, not about product capability.** Specifically
unreached: `developer.kyriba.com` (client-side rendered — the likeliest place a policy
object would be exposed, and the highest-value unresolved lookup); Kantox's API docs
(**not public by design** — listed as an implementation-phase deliverable;
`developers.kantox.com` does not resolve); Coupa (403); FIS (404); Serrala; Panax
(domain unresolved); Corpay. The `AVS`/Endur scripting fragment could be neither
confirmed nor refuted.

Three practitioner calls would settle more than another research pass: *"can your TMS
stop a non-compliant trade before execution, or only report the breach after?"*

## Ideas banked (not decided)

- Add one **non-FX instrument** (payment approval) via the existing `Instrument`
  protocol — 2–4 days after M4, off the critical path. Cashes the check ADR-002
  wrote and answers "this only works for FX" with running code.
- Extract `policy/` + `ledger/` as a **domain-agnostic installable package** with FX
  as the reference implementation.
- Write the **meta-narrative**: Keel, Quorum, and Covenant are the same architecture
  independently re-derived in three domains.
- Pre-define a **2-week floor** as an ADR before schedule pressure forces an
  improvised cut.
