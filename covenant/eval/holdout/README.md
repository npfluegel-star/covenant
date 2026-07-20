# The sealed holdout

**~25% of the corpus. CI-only. Never shown to the LLM compiler.**

Every number that goes in a ratification report — the over-block rate, the reason-code
precision, the gate verdict — is computed **here**, on cases the compiler has never
seen. The visible split in `../corpus/` is for iteration. It is not a score.

---

## Why a holdout at all

The compiler in `covenant/compiler/` is an LLM turning English into a `PolicyBundle`.
The obvious loop is: compile, run the harness, feed the failures back, recompile. That
loop works, and after enough turns of it the bundle is fitted to the corpus rather than
to the policy. The score climbs; the policy does not improve. This is not a
hypothetical failure mode of LLM compilation — it is the *expected* one, because
optimizing against a visible objective is exactly what the loop does well.

A sealed holdout is the only mechanism that keeps the reported number meaning what it
says. Every other anti-gaming mechanism in §6.C — mutation testing, metamorphic
properties, shadow replay — measures something structural. The holdout is the one that
measures generalization, and it works only for as long as it stays sealed. It is a
single-use resource in the limit: every leak spends some of it, permanently, and there
is no way to un-leak.

---

## The rules

1. **The compiler never sees these cases.** Not in a prompt, not in a retrieved context,
   not summarized, not as an error message quoting a failing case, not "just the one
   that's failing". A failing holdout case is reported as *a count and a case id* to the
   human, never as content to the model.
2. **CI-only.** `load_corpus(split="holdout")` asserts it is running in CI. Local runs
   report visible-split numbers and label them as such.
3. **Hash-committed.** The holdout's `corpus_hash` is committed and checked. A silent
   edit to a holdout case — including a "fix" that makes a candidate pass — is a
   detectable event, and it should be one.
4. **Reported scores come from here.** `harness.run()` defaults `split="holdout"` for
   this reason. A caller iterating passes `split="visible"` explicitly and thereby
   states, at the call site, that the resulting number is not reportable.
5. **Do not tune against it.** If you find yourself running the holdout repeatedly while
   editing a bundle, the seal is already gone — you are doing gradient descent through a
   human. Iterate on the visible split; touch the holdout once, at ratification.

---

## Composition

The holdout mirrors the visible split's provenance and severity mix — the same ~40 /
25 / 20 / 15 targets — so a holdout score is comparable to a visible score rather than
being a harder or easier set by construction.

The split is by **case content hash**, not by date and not at random per run. A stable,
deterministic assignment means a case cannot drift between splits when the corpus is
regenerated, and it means nobody can reroll the split until the number looks better.

Severity distribution matters more than raw balance: the hard gate only bites on
`catastrophic` and `material` cases, so a holdout that landed mostly `nuisance` would
report a passing gate that proved very little. `CorpusComposition` prints the holdout's
severity mix in every report for exactly this reason.

---

## When the holdout fails

A holdout failure is not a bug in the holdout. The reflex to check whether the case is
"actually right" is the first step of spending the seal, and it is almost always wrong —
the case had a named human author who labeled it before this candidate existed.

The correct response is to fix the **bundle**, using the visible split and the shadow
diff to understand why, and then re-run the holdout once. If, after genuinely
investigating, the label is wrong, relabel it with a named author and a written note —
and accept that the case is now burned for this candidate and should be replaced.

---

## Growing it

The holdout should grow as the corpus grows, keeping roughly its 25% share, and new
holdout cases should come disproportionately from `historical_ledger` provenance —
inputs nobody invented are the best test of a policy nobody has fitted to them yet.
