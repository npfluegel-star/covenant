# Milestone briefs

Each `M*.md` is an **executable brief**: self-contained enough that a fresh session handed only that
one file plus the repo can execute the milestone cold. Every brief has the same seven sections —
Goal, Prerequisites, Files, Spec, Acceptance checks, Exit gate, Landmines.

> ## ⚠️ M0 is a hard gate
> **No FX pricing or hedge-accounting logic anywhere in the repo until the owner confirms M0 passed.**
> M0 produces no application code. Its exit gate is answering `docs/domain-spec.md` §5 Tier 1 cold,
> without notes. M1–M9 all inherit it for domain logic. See [`M0.md`](M0.md).

| | Milestone | Weeks | Exit gate | Status |
|---|---|---|---|---|
| **[M0](M0.md)** | **Domain immersion + spec freeze** | 1 | §5 Tier 1 answered cold, without notes | ☐ |
| [M1](M1.md) | Ingest + normalize | 2 | A real-shaped camt.053 becomes correct normalized records against hand-checked fixtures | ☐ |
| [M2](M2.md) | Exposure engine | 2–3 | Multi-entity fixture group produces hand-verifiable net exposure; the EUR/GBP residual is caught, not netted to zero | ☐ |
| [M3](M3.md) | Market data + forward pricing | 3–4 | EUR/USD and USD/JPY match M0's hand-computed values to the correct pip convention; `forward_spread >= spot_spread` holds | ☐ |
| **[M4](M4.md)** | **Policy engine + default-deny gate** — *the core* | 4–5 | Eval corpus shows **zero false-allows** and fail-closed behavior on malformed and novel input; `NullInstrument` blocks by default | ☐ |
| [M5](M5.md) | Hedge accounting as policy | 5–6 | Eligibility and a prospective/retrospective effectiveness test run as policy checks with correct outcomes on fixtures, under both frameworks | ☐ |
| [M6](M6.md) | Audit ledger | 6 | A decision from weeks earlier replays byte-identically under the policy version then in force | ☐ |
| [M7](M7.md) | LLM layer | 6–7 | *"Never hedge more than 80% of forecast exposure beyond 6 months"* compiles to a working rule that survives the harness; an unsigned bundle is refused at load | ☐ |
| [M8](M8.md) | Web surface + demo — *budget two weeks* | 7–8 | Full story runs live, cold start, under 10 minutes | ☐ |
| [M9](M9.md) | Release + the SE proof | 8 | Repo public; one recorded demo the owner would send to a hiring manager | ☐ |

## Dependency order

```
M0 ──┬─► M1 ──► M2 ──┐
     │                ├─► M4 ──┬─► M5 ──┐
     └─────► M3 ──────┘        │        ├─► M8 ──► M9
                               └─► M6 ──┴─► M7 ──┘
```

- **M0 gates everything.** M1's format plumbing may be scaffolded in parallel as long as it does no FX
  math and makes no classification.
- **M3 and M2 are independent** of each other and can run concurrently.
- **M4's DSL, gate and coverage solver are domain-free** and can be built alongside M2/M3 — deliberate,
  because M4 is the largest milestone.
- **M7 needs M6.** Without a ledger the shadow-replay diff is empty, and the diff is what actually
  catches a misread English policy.

## If scope must be cut

Milestones are independently stoppable. Cut **M7's narrator** and **M1's Modern Treasury adapter**
first. **M4 is irreducible** — it is what makes this repo different from a hedging demo. M9's recorded
mock discovery call is non-negotiable: it is the only artifact that addresses the gap the project
exists to close.
