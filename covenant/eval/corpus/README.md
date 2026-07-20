# The visible corpus

This directory holds the **visible split** of the labeled eval corpus — the ~75% used
for iteration. The other ~25% lives in `../holdout/`, is sealed, and is where the
reported numbers come from. If you are looking for the score, it is not computed here.

Every file in this directory is a serialized `EvalCase` (see `../case.py`). The
directory is versioned in git and hash-committed: `corpus_hash` is one of the three
hashes a ratifier signs, alongside `policy_bundle_hash` and `harness_report_hash`.

---

## The one rule that matters

> **LLM-generated cases enter the corpus only after a human relabels them.**

An LLM writing both the policy and its own grading key is the central failure mode of
this entire product. It does not produce a low score — it produces a *perfect* one.
The bundle and the tests come from the same reading of the English policy, so a
misreading is encoded identically in both, and the corpus certifies the bug. There is
no metric that detects this from the inside, because every metric is computed against
the mirror.

So the corpus tracks two different things separately:

- **`provenance`** — where the *scenario* came from.
- **`label_author`** — who wrote the *answer key*. Always a person. Required for every
  case whose `severity` is not `nuisance`.

A case that arrived as `llm_generated` is not corpus-eligible. A human reads it,
decides the expected effect and reason code themselves, and calls `relabel()`, which
rewrites provenance to `human_authored`. The LLM authored the scenario; the human
authored the label; the label is the part being trusted. The loader **refuses**
ineligible cases rather than warning about them — a corpus that quietly drops cases is
a corpus whose reported score covers a set nobody chose.

---

## Target composition

| Provenance | Target | What it is for |
|---|---|---|
| `historical_ledger` | ~40% | Mined from real decisions in the audit ledger, then human-relabeled. Inputs nobody invented — the closest thing to a held-out distribution. |
| `human_authored` | ~25% | Boundary cases. `T`, `T±ε`, missing facts, the pair that trips two rules at once. The expensive ones, and the ones that actually kill mutants. |
| `metamorphic` | ~20% | Counterexamples found by the Hypothesis properties, minimized and frozen (see `counterexample_to_case`). A property failure must become a permanent case or it recurs. |
| `adversarial_selfplay` | ~15% | Generated specifically to break the incumbent, then human-relabeled. |
| `llm_generated` | 0% | Never eligible unrelabeled. See above. |

The composition is **reported, not gated**. It is a health check: a corpus that is 90%
metamorphic is large, cheap, and blind to exactly the misreadings that matter, and the
composition table is what makes that visible before someone celebrates the case count.

---

## Severity, and what it controls

| Severity | Meaning | Effect on the harness |
|---|---|---|
| `catastrophic` | A false-allow here is a solvency, regulatory, or fraud event. | In the hard gate. **100%** of mutants of any rule this case implicates must be killed. |
| `material` | A real economic loss or a written-up policy breach. | In the hard gate. |
| `nuisance` | Annoying, recoverable. | Not in the hard gate. Still counted in over-block — which is where nuisance cases do most of their work. |

`label_author` is **required** for `catastrophic` and `material`. This is the
accountability record: if a catastrophic case is mislabeled, this field names who to
ask. Design §9.5 raises the open question of whether catastrophic labels should require
a second signature; until the owner settles it, treat a single named author as the
floor, not the ideal.

---

## Writing a good case

A case is a complete, replayable input set — proposal, exposures, the content-addressed
market snapshot, counterparty state — plus a label. It must be evaluable in a year with
no live system. If it needs a running service, it measures drift, not policy.

Things worth writing, roughly in order of value:

1. **Exact-threshold cases.** The value precisely at `T`. Almost nobody writes these,
   and `<` vs `<=` is the most common LLM policy-translation error. `mutate`'s
   `perturb_threshold` operator will keep surviving until these exist.
2. **Missing-fact cases.** A required fact absent. Should block, in both directions,
   with no explicit null check anywhere in the policy — that is Kleene `UNKNOWN` doing
   its job, and this is the case that proves it.
3. **Two rules firing at once.** Verifies the join, and pins which reason code the human
   should see.
4. **Legitimate trades.** The corpus skews toward BLOCK naturally, and over-block is the
   primary score. A corpus with no ALLOW-labeled cases cannot measure the number that
   matters.

Pin `expected_reason_code` whenever you can defend it. Right outcome via the wrong rule
is a latent bug and it shows the human the wrong explanation, which is the product's
actual output. An unpinned case is excluded from reason-code precision rather than
counted as a pass — so declining to pin costs coverage, it does not buy a free point.

Write `notes`. Say what the case guards. A case whose purpose nobody remembers gets
"fixed" the next time it fails.

---

## Maintenance

- **Never edit a case to make a run pass.** If a case is genuinely wrong, relabel it
  with a named author and a note saying why. Editing the answer key to match the
  implementation is back-fitting, and it is the same failure as the LLM grading itself,
  just slower.
- A surviving mutant from `mutate` is a corpus gap with a ready-made repro. That report
  is the best available to-do list for this directory.
- Cases are content-hashed, so a duplicate cannot inflate the corpus size.
