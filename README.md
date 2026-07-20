# Covenant

**An FX hedging control plane.** Exposures computed from real bank file formats,
treasury policy as executable and testable code, every proposal gated default-deny,
and an append-only ledger that can answer *"prove why we hedged that way in Q3"* a year later.

> Status: **M0 — domain immersion.** No application code yet by design.

## Why this shape

Incumbents automate the hedge, but their policy is configuration buried in a UI —
untestable, unversioned, unprovable to an auditor. AI entrants generate recommendations
with no verification layer. Covenant separates the two: a generator proposes, an
independent policy engine gates, and nothing reaches a human unchecked.

The system is deliberately surgical about what it will and will not assert. It will not
tell you a forecast is highly probable. It will tell you whether your own documented
evidence supports the assertion, and flag when your forecast accuracy history contradicts it.

## Docs

| | |
|---|---|
| [`docs/plan.md`](docs/plan.md) | The build plan — milestones, verification, risks |
| [`docs/domain-spec.md`](docs/domain-spec.md) | FX correctness spec: exposure, pricing, hedge accounting, the credibility checklist |
| [`docs/policy-engine-design.md`](docs/policy-engine-design.md) | Policy DSL, default-deny gate, audit ledger, eval harness |

## Scope (v1)

FX **forwards** only. Not in v1, deliberately: net investment hedging, options,
and structured products. The extension seam is designed so new instruments are
**blocked by default** until a ratified policy change enables them.
