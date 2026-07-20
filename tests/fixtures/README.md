# Fixtures

Hand-verified inputs and expected outputs. This directory is the test suite's source of
truth for *numbers*; the tests read values from here and never compute them.

---

## The rule

> **Numeric fixtures are hand-verified during M0, BEFORE any pricing code exists, so
> tests cannot be back-fitted to the implementation.**

This is not a style preference. If the expected value is produced by the same code the
test is checking, the test proves only that the code is self-consistent — a forward that
is five pips off passes forever. Writing the number down first, by hand, from the domain
spec, is the only thing that makes an M3 test capable of failing for the right reason.

Practically, that means:

- A fixture's expected values are committed **before** the module that produces them.
- No test file computes an FX number. A test loads a fixture, calls the implementation,
  and compares. Arithmetic in a test is a back-fit waiting to happen.
- If the implementation disagrees with a fixture, the default assumption is that the
  **implementation** is wrong. Changing a fixture to make a test pass requires re-deriving
  it by hand and saying so in the commit message.
- Provenance travels with the fixture: which spec section it came from, who verified it,
  and when.

---

## The first two fixtures to land

Both come from `docs/domain-spec.md` §2.6–2.7 and are the M3 exit gate.

### 1. EUR/USD 6M — §2.6

Trade Mon 15 Jan, spot 17 Jan, 6M value 17 Jul, **d = 182**.
`S = 1.08500`, `r_USD = 5.00%` ACT/360, `r_EUR = 3.25%` ACT/360 — **both legs ACT/360**.

| | |
|---|---|
| Forward | **≈ 1.09444** (1.09444410 before per-pair rounding) |
| Points | **+94.44 pips** |
| Pip size | **0.0001** |
| Sign check | USD pays more than EUR → USD worth less forward → more USD per EUR → **F > S** |

### 2. USD/JPY 1Y — §2.7 (the conventions trap)

`S = 150.00` JPY per USD, **d = 365**, `r_USD = 5.00%` ACT/360, `r_JPY = 0.25%` ACT/360.

| | |
|---|---|
| Forward | **≈ 143.1246** |
| Points | **−687.5 points** |
| **Pip size** | **0.01** — JPY pips are hundredths, not ten-thousandths |
| **Precision** | **2 dp** (3 with a fractional pip) |
| Pair direction | **USDJPY**, never JPYUSD |
| Sign check | USD rates ≫ JPY rates → forward **below** spot → large **negative** points |

Three ways this fixture catches a wrong implementation, and each corresponds to a check a
Treasurer runs in the room:

1. **Sign.** `+687` means the reciprocal was inverted.
2. **Pip size.** `−687.5`, not `−6.88` (0.0001 pip assumed) and not `−68,754` (raw
   difference unscaled).
3. **Decimals.** Printing `143.12460` reveals there is no per-pair precision model at all.

**Day-count sensitivity, worth encoding as its own fixture:** ACT/365 on the JPY leg gives
`F = 143.1195` — a **5 point** difference. It is small only because JPY rates are low; at
5% the same mistake is worth ~35 points. Keying day count on `(currency, curve_type)` is
what this fixture defends.

---

## Layout

```
fixtures/
  pricing/      # hand-verified forwards, points, MTM — M0-authored, M3-consumed
  ingest/       # real-STRUCTURE bank files with synthetic CONTENT (camt.053, MT940, BAI2, ERP CSV)
  exposure/     # multi-entity groups, incl. the EUR/GBP residual cross-exposure case
  policy/       # bundles and proposals for gate tests
```

Ingest fixtures follow the same discipline in a different currency: the *structure* must
be real (namespaces, nesting, continuation records, credit/debit indicators, implied
decimals) because a parser that only survives a toy schema proves nothing. The *content*
is synthetic — no real bank data enters this repo.

Keep every fixture small enough to read. A fixture nobody can check by eye has quietly
stopped being hand-verified.
