"""The audit ledger: append-only, hash-chained, content-addressed.

Milestone M6. What it claims: every decision the gate ever made can be
reconstructed byte-identically, from the ledger alone, under the policy that was
actually in force at the time — with no dependency on any external mutable
system.

Three properties carry that claim, and all three are v1:

1. **Hash chain.** Each record commits to its predecessor, so a record cannot be
   altered or removed without breaking every record after it. Backed by an
   insert-only Postgres grant (`UPDATE`/`DELETE` revoked at the DB level), so
   append-only is enforced by the database rather than by application code.
2. **Full inlining, never references.** The compiled policy AST, the proposal,
   the exposures, and the fact bundle are stored by content, not by pointer to
   somewhere they might have moved. Notably `policy_bundle_blob` holds the
   entire AST and **never a git ref** — see `schema.py`.
3. **Pinned determinism.** The `decimal.Context` in force is recorded in
   `code_provenance`, alongside engine and fact-builder versions, because
   rounding drift across Python and library versions is the likeliest cause of
   a failed replay a year out.

`replay(mode="strict")` is the executable form of the claim; `mode=
"counterfactual"` is what the shadow-replay diff in the eval harness runs on.

Explicitly **not v1** — documented design intent only, see the scope note in
`store.py`: external chain-head anchoring, HSM/KMS signing quorums, and a
nightly replay sampler over a long history.
"""
