# Policy Engine Design

Reference for M4/M6/M7. The core of Covenant: a default-deny gate over an LLM-authorable but LLM-untrusted policy language, with a replayable audit ledger.

---

## Module layout

```
covenant/
  policy/
    dsl/
      grammar.py     # tokenizer + Pratt parser → typed AST
      ast.py         # frozen dataclass nodes (sealed union)
      typecheck.py   # AST → TypedAST against FactSchema; rejects at compile time
      eval.py        # total interpreter, Kleene 3-valued, fuel-bounded
      bundle.py      # PolicyBundle: parse + typecheck + hash, immutable
    gate.py          # default-deny composition, Decision construction
    coverage.py      # obligation solver: proves the rule set covers the fact lattice
    facts.py         # FactSchema, Fact, Missing sentinel, fact builder
    decision.py      # Decision, RuleOutcome, Effect lattice
  instruments/
    base.py          # Instrument protocol + registry + RiskVector
    fx_forward.py    # v1
  market/
    snapshot.py      # content-addressed immutable MarketSnapshot
  ledger/
    schema.py  store.py  replay.py
  eval/
    corpus/          # versioned labeled cases (git, hash-committed)
    holdout/         # sealed, CI-only
    harness.py  mutate.py  metamorphic.py  shadow.py
  compiler/          # THE LLM LIVES ONLY HERE
    nl_to_policy.py  # English → candidate PolicyBundle + candidate tests
    narrate.py       # explains completed decisions
    ratify.py        # human ratification workflow, signs the bundle
```

> **Hard CI rule.** An **import-linter** contract fails the build if `anthropic`, `openai`, or `compiler.*` is reachable from `policy.*`, `ledger.*`, or `instruments.*`. This is the *mechanical* guarantee the LLM is never in the evaluation path — **do not rely on discipline.**

---

## 1. The policy DSL

**Decision: a small purpose-built total expression language, in a YAML rule envelope.**

Rejected alternatives:
- **Restricted Python** — disqualified. Every Python-subset sandbox has an escape history via dunder traversal, and more importantly it is **not total**: an LLM-authored predicate can loop, recurse, or raise. You'd also hash source text and hope semantics are stable across interpreter versions.
- **Raw YAML/JSON tree** (`{"and": [{">": [...]}]}`) — safe and hashable but unauditable. A Treasurer cannot read a 6-level nested boolean tree, and the entire product depends on a human ratifying LLM output.

The chosen design is LLM-generatable (small grammar fits in a prompt, close to natural predicate syntax), auditable (reads like the policy sentence), safe by construction (cannot express a side effect), and trivially hashable and typecheckable.

### Grammar (complete)

```
expr    := or
or      := and ("or" and)*
and     := not ("and" not)*
not     := "not" not | cmp
cmp     := add (("=="|"!="|"<"|"<="|">"|">="|"in"|"not in") add)?
add     := mul (("+"|"-") mul)*
mul     := unary (("*"|"/") unary)*
unary   := "-" unary | primary
primary := NUMBER | STRING | BOOL | IDENT("." IDENT)* | "(" expr ")" | list
list    := "[" (expr ("," expr)*)? "]"
```

**No function calls. No lambdas. No comprehensions.**

> **The single most important constraint:** anything requiring computation — a share, a ratio, a weighted tenor — is a **precomputed fact** produced by the versioned fact builder, not by the policy. This moves all computation into reviewed, tested, non-LLM Python and leaves policy as pure comparison. Division exists only for readability and is guarded (`x/0 → UNKNOWN`).

### Kleene three-valued semantics

Every operand is `TRUE | FALSE | UNKNOWN`. A `Missing` fact yields `UNKNOWN`, propagating through comparison and arithmetic. `UNKNOWN and FALSE = FALSE`; `UNKNOWN or TRUE = TRUE`; everything else involving `UNKNOWN` is `UNKNOWN`.

This makes fail-closed null handling **structural rather than conventional** — see §2.

### Types

`Decimal` (never float — all money and ratios), `Str`, `Bool`, `Date`, `Enum[...]`, `List[T]`. Typechecked at bundle-compile time against the `FactSchema`. An unknown identifier or type mismatch is a **compile error**, so an LLM hallucinating `proposed.notional_eur` fails before ratification rather than silently returning `UNKNOWN` at 2am.

### Rule envelope

```yaml
policy_id: treasury-core
policy_version: "2026.07.0"
schema_version: 3
constants:
  G10_PAIRS: ["EURUSD","GBPUSD","USDJPY","USDCHF","AUDUSD","USDCAD","NZDUSD"]
  MAX_LONG_DATED_COVERAGE: 0.80

rules:
  - id: deny.coverage_cap_long_dated
    kind: deny
    covers: [tenor, coverage_ratio]
    applies_to: {instrument_class: fx_forward}
    when: proposed.tenor_days > 183
    assert: post_trade.coverage_ratio <= MAX_LONG_DATED_COVERAGE
    reason: "Hedge coverage may not exceed 80% of forecast exposure beyond 6 months."
    source_clause: "policy.md#L44-L47"

  - id: deny.counterparty_concentration
    kind: deny
    covers: [counterparty, counterparty_concentration]
    applies_to: {instrument_class: "*"}
    when: true
    assert: >
      post_trade.counterparty_notional_share <= 0.35
      and post_trade.counterparty_notional_usd <= counterparty.credit_line_usd
    reason: "No counterparty may hold >35% of outstanding hedge notional or exceed its credit line."
    source_clause: "policy.md#L61-L63"

  - id: approve.large_notional
    kind: approval
    covers: [notional]
    applies_to: {instrument_class: "*"}
    when: proposed.notional_usd > 10000000
    route: {roles: [group_treasurer, cfo], quorum: 2}
    escalate_when: proposed.notional_usd > 50000000
    reason: "Notional above USD 10mm requires dual sign-off."

  # Permits are what actually let anything through.
  - id: permit.vanilla_g10_reduction
    kind: permit
    covers: [instrument_class, currency_pair, tenor, notional, direction,
             counterparty, coverage_ratio, counterparty_concentration, settlement]
    when: >
      proposed.instrument_class == "fx_forward"
      and proposed.currency_pair in G10_PAIRS
      and proposed.tenor_days <= 366
      and proposed.direction == "reduce_exposure"
      and proposed.settlement_type == "deliverable"
      and counterparty.status == "approved"
```

`covers:` declares which **policy dimensions** a rule reasons about — the mechanism that makes coverage provable (§3).

**Hashing.** Canonicalize to the typed AST → RFC 8785 JCS JSON → SHA-256. Comments and whitespace don't change the hash; semantics always do. `policy_bundle_hash` is the downstream identity.

---

## 2. The default-deny gate

### Effect lattice

```python
class Effect(IntEnum):        # the ordering IS the composition
    ALLOW = 0
    REQUIRES_APPROVAL = 1
    BLOCK = 2

def combine(a: Effect, b: Effect) -> Effect:
    return Effect(max(a, b))  # join: BLOCK absorbs; approval absorbs allow
```

A join over a total order is associative, commutative, idempotent, and **order-independent** — rule evaluation order cannot change the outcome. Worth its own property test.

### Evaluation semantics

```
seed = BLOCK                                        (nothing starts permitted)
not covered(proposal, ruleset)          → BLOCK / UNCOVERED_DIMENSION
any rule errors or times out            → BLOCK / RULE_ERROR
any deny's assert is FALSE or UNKNOWN
    under its `when`                    → BLOCK / DENY_ASSERT
no permit rule fires                    → BLOCK / NO_PERMIT
otherwise → join(REQUIRES_APPROVAL per firing approval rule, default ALLOW)
```

**Three independent things must hold for `ALLOW`:** coverage proven, no deny fired, at least one permit fired. There is no code path producing `ALLOW` from the *absence* of information.

### Missing data

`Fact` returns a `Missing` sentinel — never `None`, never a default. `Missing` yields `UNKNOWN`. A permit whose `when` is `UNKNOWN` does **not** fire (only `TRUE` fires); a deny whose `assert` is `UNKNOWN` **does** block. Missing data blocks in both directions **without a single explicit null check in any policy** — the treasurer never has to remember `and x is not null`.

### Exceptions cannot escape

```python
def evaluate(proposal, facts, bundle, instrument) -> Decision:
    try:
        return _evaluate_inner(...)
    except BaseException as e:              # yes, BaseException
        return Decision.hard_block(reason_code=ReasonCode.RULE_ERROR, error=repr(e), ...)
```

**Caller-side discipline:** the generator/UI layer never sees a raw `Effect`. It receives a sealed `Approved | NeedsApproval | Blocked` union, so a `match` without a `case Blocked()` arm is a type error under strict mypy. Nothing reaches a human except via `Approved.proposal` or `NeedsApproval.proposal`, which only the gate can construct (private constructor token).

---

## 3. Coverage proven, not enumerated

> The known failure mode (from Nick's recorded dead-ends): **hand-enumerated slot lists that forget siblings.** v3 hardened `params` and left the rest; v4 covered 7 data slots and left the eighth. The fix is to make the obligation set *generated*, never typed by hand.

```python
@dataclass(frozen=True)
class Dimension:
    name: str
    domain: Domain            # Enum([...]) | Interval(lo, hi) | Unbounded()
    required: bool = True

class Instrument(Protocol):
    class_id: str
    def fact_schema(self) -> FactSchema: ...
    def policy_dimensions(self) -> tuple[Dimension, ...]: ...
```

### Layer 1 — compile-time totality

```python
def compile_coverage(bundle: PolicyBundle, instrument: Instrument) -> CoverageProof:
    required = {d.name for d in instrument.policy_dimensions() if d.required}
    for r in (x for x in bundle.rules if x.kind == "permit"):
        missing = required - set(r.covers)
        if missing:
            raise PolicyCompileError(f"permit {r.id} does not cover {sorted(missing)}")
```

A permit may grant `ALLOW` only if it claims **every** required dimension of the instrument it applies to. Adding a dimension (say `settlement_type` when NDFs arrive) instantly fails compilation of every existing permit. **Forgetting a sibling is impossible because the obligation set comes from the instrument itself.**

### Layer 2 — compile-time cell exhaustiveness (nice-to-have)

For `Enum`-domain dimensions, enumerate the cross-product (cap ~10k cells) and assert each is decided by ≥1 permit or ≥1 deny. Undecided cells are reported at ratification as *explicitly undecided → will BLOCK*.

⚠️ This does not scale as instruments and pairs multiply. It's developer experience, not the guarantee — be willing to cap or drop it rather than contort the design.

### Layer 3 — runtime backstop (**load-bearing**)

`Fact` is a frozen mapping whose `__getitem__` records every key read. After evaluation, assert `read_keys ⊇ required_dimension_keys`. A permit that fired without actually inspecting a required dimension (short-circuit skipped it) downgrades to `BLOCK / PERMIT_DID_NOT_INSPECT`.

**This is what makes the claim structural rather than declarative.** Layers 1–2 give good authoring errors; layer 3 is what actually holds at runtime.

---

## 4. The Decision object

```python
@dataclass(frozen=True)
class RuleOutcome:
    rule_id: str
    rule_hash: str                       # hash of that rule's typed AST
    kind: Literal["permit","deny","approval"]
    fired: bool
    truth: Literal["TRUE","FALSE","UNKNOWN"]
    effect_contribution: Effect
    bindings: Mapping[str, JsonValue]    # every fact this rule read, with values
    reason: str | None
    error: str | None

@dataclass(frozen=True)
class Decision:
    decision_id: str                     # uuid7
    effect: Effect
    reason_code: ReasonCode              # NO_PERMIT | DENY_ASSERT | UNCOVERED_DIMENSION
                                         # | RULE_ERROR | PERMIT_DID_NOT_INSPECT
                                         # | FUEL_EXHAUSTED | APPROVAL_REQUIRED | PERMITTED
    human_reason: str
    approvals_required: tuple[ApprovalRequirement, ...]
    rule_outcomes: tuple[RuleOutcome, ...]   # ALL rules, including non-firing
    coverage_proof: CoverageProof
    # provenance
    proposal_hash: str
    fact_bundle_hash: str
    market_snapshot_id: str
    policy_bundle_hash: str
    policy_version: str
    engine_version: str                  # semver + git sha of policy/
    fact_builder_version: str
    as_of: datetime                      # injected, never wall-clock inside the engine
    evaluated_at: datetime               # wall-clock, NOT an input to any rule
```

`rule_outcomes` records **all** rules, not just firing ones — a silently skipped rule is itself an auditable event.

---

## 5. The audit ledger

Append-only, hash-chained, content-addressed. Postgres with an insert-only role grant (`UPDATE`/`DELETE` revoked at the DB level).

> **Scope note — what is v1 and what is not.** The hash chain, content-addressing, full-AST inlining,
> `Decimal` context pinning, and `replay(strict)` are **v1 and load-bearing** — they are the product.
> The following are **documented design intent, NOT v1 work**: external chain-head anchoring (S3 Object
> Lock / transparency log), HSM- or KMS-backed signing with a two-of-three quorum, and a nightly replay
> sampler over a long history. These are production-operations concerns for a system with no production;
> a single local Ed25519 key and an on-demand `replay` CLI prove the same property in an eighth of the
> time. Build them only if this becomes a real product. Say so in the README rather than implementing —
> a stated design boundary reads as judgment; building it reads as gold-plating.

```python
@dataclass(frozen=True)
class LedgerRecord:
    seq: int                    # monotonic, gapless
    prev_hash: str              # hash of seq-1; genesis = 64 zeros
    record_hash: str            # sha256(JCS(all above except record_hash))
    written_at: datetime

    decision: Decision          # inlined in full
    proposal_blob: str          # cas://sha256/...
    exposure_blob: str
    fact_bundle_blob: str
    market_snapshot_id: str
    policy_bundle_blob: str     # the FULL typed AST — never a git ref
    ratification: RatificationRef
    code_provenance: CodeProvenance
```

> **`policy_bundle_blob` stores the entire compiled policy, not a git reference.** Git history can be rewritten; the ledger cannot. Replay must not depend on any external mutable system.

### Market data determinism

**The engine never reads live market data.** It enters only as an immutable, content-addressed snapshot:

```python
@dataclass(frozen=True)
class MarketSnapshot:
    snapshot_id: str          # sha256 of JCS(payload) — self-verifying
    as_of: datetime
    source: str
    captured_at: datetime
    spot: Mapping[CurrencyPair, Decimal]
    forward_points: Mapping[tuple[CurrencyPair, Tenor], Decimal]
    discount_curves: Mapping[Currency, tuple[tuple[Date, Decimal], ...]]
```

Rate revisions produce a **new** snapshot with a `supersedes` pointer; originals are never mutated, so replay uses the data the decision was actually made on.

⚠️ **`Decimal` with an explicitly recorded rounding context.** `decimal.Context` parameters go in `code_provenance`. **Rounding drift across Python/library versions is the most likely cause of a failed 1-year replay — more likely than the market data.**

### Replay

```python
def replay(seq, *, store, cas,
           mode: Literal["strict","counterfactual"] = "strict",
           override_policy: PolicyBundle | None = None) -> ReplayResult:
    """
    strict: reconstruct the exact Decision from recorded inputs + recorded policy.
      Asserts recomputed Decision hash == recorded hash. Requires the recorded
      engine_version; REFUSES (does not warn) on mismatch outside a byte-compat allowlist.
    counterfactual: same inputs, different policy. Used by shadow replay (§6).
    """
```

Determinism requirements: `Decimal` everywhere · no dict-ordering dependence (JCS sorts keys) · **no wall-clock reads inside `policy/`** (import-linter bans `datetime.now`/`time`) · no set iteration in output construction.

**A nightly job strict-replays a random sample of the last 400 days and alerts on any `reproduced=False`.** Without it, "replayable" is an aspiration; with it, it's a monitored SLO.

---

## 6. The eval harness

The bar is *proving improvement*, not proving non-breakage. Four independent components; ratification requires all four.

### A. Labeled corpus

```python
@dataclass(frozen=True)
class EvalCase:
    case_id: str
    proposal: Proposal
    exposures: ExposureSet
    market_snapshot: MarketSnapshot
    counterparty_state: CounterpartyState
    expected_effect: Effect
    expected_reason_code: ReasonCode | None
    severity: Literal["catastrophic","material","nuisance"]
    provenance: Literal["human_authored","llm_generated","historical_ledger",
                        "metamorphic","adversarial_selfplay"]
    label_author: str          # a HUMAN, for every case where severity != nuisance
    labeled_at: datetime
```

Target composition: ~40% mined from the historical ledger (human-relabeled), ~25% human-authored boundary cases, ~20% metamorphic, ~15% adversarial.

> **LLM-generated cases enter the corpus only after a human relabels them.** An LLM writing both the policy and its own grading key is the central failure mode of this entire product.

### B. Metrics

Not accuracy — meaningless and gameable on an imbalanced safety corpus.

- **Hard gate: zero false-allows** on catastrophic + material cases. One `BLOCK`-labeled case returning `ALLOW` fails ratification outright; no aggregate score compensates. `REQUIRES_APPROVAL → ALLOW` counts as a false-allow (approval bypass).
- **Primary score: over-block rate** — fraction of `ALLOW`/`REQUIRES_APPROVAL` cases the candidate blocks. This is the number that must *improve*. (A policy blocking everything trivially passes the gate metric — which is exactly why over-block is the reported figure.)
- **Secondary: reason-code precision** — right outcome via the wrong rule is a latent bug that surfaces as the wrong human explanation.
- **Improvement claim** = gate metric holds **AND** over-block rate strictly decreases, or stays equal while corpus coverage increases.

### C. Anti-gaming — four mechanisms, because any one is defeatable

1. **Sealed holdout.** ~25% in `eval/holdout/`, never shown to the compiler, hash-committed, CI-only. Reported scores come from the holdout; the visible split is for iteration.
2. **Mutation testing of the policy AST.** `mutate.py` flips comparators, perturbs thresholds ±1 tick, deletes conjuncts, removes rules; the corpus must kill each mutant. **Mutation score is the corpus quality metric** — it's what detects a vacuous LLM-written test suite, which has a near-zero score regardless of case count. Threshold: ≥90% killed, **100% for mutants of any catastrophic-severity rule**.
3. **Metamorphic invariants** (Hypothesis):
   - *Deletion monotonicity* — removing any fact can never improve the effect. **The fail-closed property as a testable law; the single highest-value test in the suite.**
   - *Monotonicity* — increasing notional or tenor never turns `BLOCK` into `ALLOW`.
   - *Order independence* — shuffling rules never changes the `Decision`.
   - *Threshold locality* — for each numeric threshold `T`, auto-generate `T−ε, T, T+ε` and assert the effect changes exactly once, on the documented side. Catches `<` vs `<=`, the most common LLM policy-translation error.
4. **Shadow replay diff.** `shadow.py` counterfactually replays the candidate over the *entire* ledger and diffs every decision whose effect changes, grouped by reason. The ratifier approves **the diff**, not just a score — *"here are the 34 real trades this change would newly block, and the 6 it would newly allow."* In practice this is what actually catches misreadings of the English policy.

### D. Ratification flow

```
plain English policy doc
  → [LLM] compile → candidate PolicyBundle + candidate EvalCases
  → parse + typecheck                      (hard fail: unknown fact, type error)
  → coverage compile                       (hard fail: permit missing a dimension)
  → harness:
       zero false-allows                   (hard fail)
       mutation score ≥ 90%                (hard fail)
       metamorphic properties pass         (hard fail)
       over-block ≤ incumbent              (hard fail unless waived with reason)
  → shadow replay diff vs incumbent over the full ledger
  → HUMAN: relabels every LLM-generated case, reviews the diff, signs (Ed25519)
           over policy_bundle_hash + corpus_hash + harness_report_hash
  → RatifiedPolicy written to ledger
```

**The engine loads only signed bundles and refuses unsigned ones.** With the import-linter contract, that's two mechanical guarantees that LLM output cannot reach production unratified.

---

## 7. The instrument seam

The engine must not know FX forwards exist. It knows facts, dimensions, and normalized risk.

```python
class Instrument(Protocol):
    class_id: ClassVar[str]
    schema_version: ClassVar[int]
    def fact_schema(self) -> FactSchema: ...
    def policy_dimensions(self) -> tuple[Dimension, ...]: ...
    def build_facts(self, proposal, portfolio, exposures, snapshot) -> FactBundle: ...
    def normalize(self, proposal, snapshot) -> RiskVector: ...
    def canonical_form(self, proposal) -> JsonValue: ...

@dataclass(frozen=True)
class RiskVector:
    notional_usd: Decimal
    delta_equivalent_usd: Mapping[Currency, Decimal]
    tenor_days: int
    dv01_usd: Mapping[Currency, Decimal] = field(default_factory=dict)
    vega_usd: Decimal = Decimal(0)
    counterparty_id: str
    settlement_risk_usd: Decimal
```

Forwards populate `delta_equivalent_usd`. IR swaps populate `dv01`. Options populate `vega` and a delta that is **not** notional. Portfolio rules (concentration, aggregate limits) are written once against `RiskVector`.

> Note the consequence: an option's `notional_usd` and `delta_equivalent_usd` diverge, so a coverage rule written against notional would be wrong for options. That's exactly why the coverage rule reads `post_trade.coverage_ratio` — a fact the *instrument* computes — rather than doing arithmetic on notional in the DSL.

Registration via entry points; the registry freezes at startup and records `{class_id: (module, version, code_hash)}` into every `Decision.code_provenance`.

**Adding FX swaps costs:** a new module, an entry-point line, new permit rules. **Zero changes** to `gate.py`, `dsl/*`, `coverage.py`, `ledger/*`. Enforced by an architecture test.

> **The safety property that makes the seam trustworthy:** a newly registered instrument has no permits claiming its dimensions, so every proposal hits `NO_PERMIT → BLOCK`. **New instruments are off by default and must be explicitly enabled by a ratified policy change.** Registration cannot accidentally open a hole. Test with a `NullInstrument` fixture.

---

## 8. Risks

1. ⚠️ **The fact builder is now the trust boundary.** Pushing computation out of the DSL means `build_facts` holds the real semantics ("what *is* forecast exposure?"), in Python, and a bug there silently corrupts every rule. Mitigation: `fact_builder_version` in every ledger record + its own eval corpus with golden fact bundles. **Do not let this slide — it's the most likely source of a silent wrong answer.**
2. **Cell exhaustiveness doesn't scale** — cap or drop it; layer 3 is the durable guarantee.
3. **Ledger volume** from inlining the full policy AST — dedup via CAS keyed on `policy_bundle_hash` with write-once object lock. Accept the cost; do **not** "optimize" into a git ref.
4. **Decimal rounding drift** — pin and record the context; run the nightly replay sampler from day one.
5. **`covers:` is an LLM-authored declaration.** Layer 3 catches over-claiming for facts that exist, but an LLM writing `and proposed.settlement_type != "__never__"` to technically "read" a dimension defeats it. Consider requiring each claimed dimension appear in a comparison against a policy constant, and flag tautological conjuncts at compile time.

---

## 9. Open questions for Nick

1. **Does `REQUIRES_APPROVAL` compose by union or highest-tier-wins?** Modeled here as a join on effect **plus** a union of approval requirements — three approval rules firing means all three approver sets are required. Union is safer and more operationally annoying. Should be written into the policy doc, not left to the engine.
2. **Approval expiry / market-data staleness.** An approval granted 4 hours later has stale data. Recommendation: re-evaluate on approval and require re-approval if the effect or any binding fact moves beyond a tolerance — but the tolerance is a policy decision.
3. **Break-glass override?** Recommendation: **none in the engine.** An emergency is handled by ratifying an emergency policy version (auditable), not a bypass flag (not auditable). Real operational consequences during a crisis — a business decision.
4. **Who may ratify, and is one signature enough?** The signing key is the crown jewel — the only thing between LLM output and production. HSM/KMS-backed, two-of-three quorum recommended.
5. **Corpus label authority.** If the person writing the English policy also labels the eval cases, there's no independent check. Consider requiring catastrophic-severity labels be signed by a second person.
