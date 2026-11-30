# Copier-expectancy grader (v2)

`copier_expectancy.py` answers one question about a wallet: **if you had copied its buys, after a realistic delay
and after real trading costs, would you have made money?** It does not rank wallets by their own profit. A wallet
that buys right before its own pump and sells into it can show a large profit and still be a losing wallet to copy.

The grader is pure Python and offline. Every price it uses comes from *other* wallets' fills on the same tape, so it
never needs an API call and cannot peek at its own wallet's exits.

## How one buy is graded

1. **Copy delay.** The copier enters at the first *other-wallet* fill at or after `buy_ts + delay`. The delay is the
   larger of a 2-minute floor and the measured median detection lag (462 s prior until 20 real receipts exist,
   `COPY_DELAY_MEDIAN_S` overrides). A +5-minute conservative grade is computed alongside. No fill within 30 minutes
   means the buy was **uncopyable** at that latency.
2. **No look-ahead.** Only fills at or before `as_of` are read. The exit mark is the median of other wallets' fills
   within ±90 minutes of `entry + 6h`. The graded wallet's own buys and sells never set the mark. Buys that have not
   matured yet are skipped, not guessed.
3. **Costs.** Each return is netted for a measured $500 round-trip cost (a route quote) when one exists, else a
   conservative 10% fallback, plus a modeled 0.75% platform fee and a fixed 0.0035 SOL priority fee per side.
   A measured round trip above 50% counts as uncopyable.

## How a wallet is graded

- `copier_exp`: median net copier return over its graded buys (also `copier_exp_5m`, `gross_exp`, win rate with a
  95% Wilson interval, measured-only win rate).
- **Probation:** at least 15 graded copies over at least 5 tokens in a rolling 30 days, unmarked share at most 20%,
  and a stress grade (unmarked buys imputed at −85%) above zero.
- **Fallback dependence:** if the win rate on measured-cost trades alone falls outside the Wilson interval of the
  all-trades rate, the result depends on fallback costs and is marked not publishable.
- **Demotion:** a negative trailing-10 copy expectancy or a cold streak removes positive use.
- **Population trust gate:** positive labels are only allowed when the top decile of cleared wallets beats a
  shuffled-label permutation null (p < 0.05). If the gate fails, nobody is labeled copyable.
- `eligible()` is the single gate for any positive use, and it fails closed on every missing number.

## Audit history

v1 entered at the wallet's own fill (zero delay), read fills after the grading time, ignored trading costs, had no
probation and no demotion. An internal audit listed those five defects; v2 fixes each one, and
`tests/test_copier_grader.py` has one test class per defect plus the review follow-ups.

## Run it

```bash
python3 -m unittest terminal.tests.test_copier_grader      # from the repo root
DEGENOS_DATA_DIR=/path/to/dir python3 terminal/grader/copier_expectancy.py
```

`DEGENOS_DATA_DIR/output/` holds `wallet_tape.jsonl` (one fill per line: `addr, mint, side, sol, tokens, ts`),
`wallet_registry.json` (`{addr: {label}}`) and an optional `token_risk_cache.json` with measured round trips. The
terminal server builds these from the fixture world automatically (see `extract/grade_fixture.py`).
