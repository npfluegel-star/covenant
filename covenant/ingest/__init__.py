"""Ingest: bank and ERP files in, canonical records out.

This is the connectivity layer (milestone M1). Its job is narrow and it must
stay narrow: turn the wire formats a corporate treasury actually receives —
camt.053 XML, MT940 telex-era tag blocks, BAI2 flat files, ERP AR/AP CSV
extracts — into the small set of canonical records defined in
`covenant.ingest.normalize`, and nothing else.

Three boundaries hold this package honest:

* **No FX math.** Ingest never computes a rate, a forward point, a day count,
  or an MTM. It carries currency codes and `Decimal` amounts through unchanged.
  Anything that needs a market view belongs in `covenant.market` or
  `covenant.exposure`, downstream of here. (See the M0 gate in CLAUDE.md.)
* **No interpretation.** Whether a receivable is an *exposure* depends on the
  owning entity's functional currency, which ingest does not know. Ingest
  reports what the file said; the exposure engine decides what it means.
* **Structure is real, content is synthetic.** Every parser targets the actual
  published structure of its format. Fixtures contain invented counterparties
  and amounts. This is deliberate: the credibility test for the connectivity
  layer is that a treasurer recognises the file shape, not the numbers in it.

Layout::

    ingest/
      normalize.py          canonical records + the normalization entry point
      formats/              one module per wire format, each a StatementParser
      adapters/             where bytes come from (filesystem, one sandbox API)

The `formats` / `adapters` split is the pluggability seam: an adapter answers
*where did these bytes come from*, a format answers *what do these bytes mean*.
`normalize.py` depends on neither concretely — it takes a `StatementParser`.
"""
