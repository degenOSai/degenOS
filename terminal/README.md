# degenOS terminal: public source extract

This folder is a runnable, read-only extract of the degenOS terminal and its wallet grader, published so reviewers
and judges can read the code and run it on their own machine. It needs Python 3.10+ and nothing else: no packages,
no API keys, no `.env`, no wallet.

![Terminal at 1440 px, fixture data](docs/terminal-1440.png)

## What it is

degenOS is a Solana-first trading terminal that **grades wallets on whether copying them would have made you money**,
not on how much the wallet itself made. It shows a token's chart with tracked-wallet buy and sell markers, a Safety
Grade, the wallets trading the token with their copier grade, and a **quote-only** trade panel.

The idea in one picture: a wallet that buys just before its own short spike and sells into it shows a big profit.
A copier, who sees the buy a few minutes later, buys the top. The grader puts those two numbers side by side.

![Wallet grades at 1440 px: own P&L next to copier expectancy](docs/grades-1440.png)

## What is in this extract

| Path | What it is |
| --- | --- |
| `web/terminal.html`, `web/static/` | The terminal front end, as shipped in the live product, with two changes: links to pages that are not part of the extract were removed, and a data-mode banner was added. |
| `web/grades.html` | A small wallet-grades page for the extract (own P&L next to copier expectancy, with the reason for every grade). |
| `grader/copier_expectancy.py` | The copier-expectancy grader v2. Paths are configurable and private side effects were removed; the grading math is unchanged. See [grader/README.md](grader/README.md). |
| `extract/fixtures.py` | A deterministic synthetic world: 8 fictional tokens, 22 fictional wallets, a generated price path and wallet tape. |
| `extract/grade_fixture.py` | Runs the real grader over the fixture tape when the server starts. |
| `server.py` | A standard-library HTTP server that serves the UI and the JSON API the UI reads. |
| `tests/` | The grader's test suite (one class per audit defect) and server smoke tests, including "no trading surface" checks. |
| `run_preview.sh` | Starts the server on a preview port. |

Not included: the private data pipeline (live wallet tape, wallet discovery, safety-check collectors), any other
product surface, and anything that holds a key. The live product reads the same API shapes from that private pipeline.

## Run it locally

```bash
git clone https://github.com/degenOSai/degenOS.git
cd degenOS
./terminal/run_preview.sh            # fixture mode, http://127.0.0.1:8794/terminal
```

The first start grades the fixture tape, which takes about 15 seconds; the URL is printed when it is ready.
Then open:

- `http://127.0.0.1:8794/terminal`: the terminal
- `http://127.0.0.1:8794/grades`: every fixture wallet with its grade and the reason for it

### Data modes

| Mode | Start with | Token list, prices, candles | Wallet grades | Network |
| --- | --- | --- | --- | --- |
| `fixture` (default) | `./terminal/run_preview.sh` | Synthetic, generated at start | Real grader over the synthetic tape | None |
| `free` | `DEGENOS_MODE=free ./terminal/run_preview.sh` | GeckoTerminal public API (trending Solana pools, OHLCV); mint/freeze authority from a public Solana RPC; buy-side quote previews from a keyless public quote API | Fixture tape only (the live tape is private) | Free, keyless public endpoints |

Every page says which mode it is in. In fixture mode the banner reads "DEMO · FIXTURE DATA", the ticker says
"Fixture prices", the status footer says "Fixture data", and the chart's status dot is amber, never green. Green is
reserved for real, fresh data. When a free source fails, the UI shows "No data" instead of a number.

The free-mode endpoints can be pointed at mirrors with `DEGENOS_GT_BASE`, `DEGENOS_SOLANA_RPC` and
`DEGENOS_QUOTE_BASE`. None of them takes a key, and none should be given one.

### Tests

```bash
python3 -m unittest discover -s terminal/tests -t terminal
```

## Architecture

```
 browser (web/terminal.html + static/terminal-components.js)
    │   GET only, same origin, strict CSP; no wallet, no signing
    ▼
 server.py  (stdlib ThreadingHTTPServer, read-only: POST/PUT/DELETE → 405)
    ├── /cockpit/api/genesis, /terminal/ticker, /terminal/token/<mint>   token list + token detail
    ├── /cockpit/api/chart/<mint>[?tf&agg&limit], /chart/<mint>/markers   candles + tracked-wallet fills
    ├── /cockpit/api/trade/quote                                          quote preview (never a transaction)
    ├── /cockpit/api/grades, /cockpit/api/wallet/<addr>                   copier grades
    └── /cockpit/api/status                                               mode, feed state, model
          │
          ├── fixture mode: extract/fixtures.py ──► grader/copier_expectancy.py (run once at start)
          └── free mode:    GeckoTerminal · public Solana RPC · keyless quote API (cached 20–600 s, fail closed)
```

The API paths match the live product, so the front end is the same code in both places.

## Safety and honesty rules this code keeps

- **No trading.** `window.DOSExecutionAdapter.enabled` is hard-wired to `false` and its `executeSwap` always rejects.
  The trade panel previews a quote and its button reads "Trading disabled · quotes only". There is no wallet
  connection and no transaction is ever built. A test fails if signing or wallet-adapter code appears.
- **No invented data.** Missing values render as "No data" or "n/a". A chart without candles says so; a 1-second
  timeframe the source cannot serve is refused, not interpolated. Synthetic data is always labeled.
- **No green without data.** Green means real and fresh. Fixture mode never shows "live".
- **Fail-closed grading.** Positive wallet labels require probation, every quality gate, and a population trust
  gate (see [grader/README.md](grader/README.md)).
- **No secrets.** The extract has no keys, tokens or `.env` handling. Fixture wallet and token addresses are derived
  from labels with SHA-256 and start with `Demo`; they are not real accounts.

## What already existed vs. what was written for this extract

Already in the private product before this extract: the terminal front end (`web/terminal.html`, `web/static/*`),
the copier-expectancy grader v2 and its tests. Written for the extract: `server.py`, `extract/*`, `web/grades.html`,
the data-mode banner and fixture labels, the server tests, and this README.

## Third-party code and data

- [TradingView Lightweight Charts](https://github.com/tradingview/lightweight-charts) 4.1.3, Apache License 2.0 (license header kept in the bundled file).
- Geist and Geist Mono fonts, SIL Open Font License 1.1 (`web/static/vendor/geist-OFL-LICENSE.txt`).
- Free mode reads the public GeckoTerminal API, a public Solana RPC endpoint and a keyless public quote API, under
  those services' own terms and rate limits.

## Not financial advice

degenOS is a read-only terminal. It does not execute trades, hold assets, or connect a wallet. Grades and quotes are
information, not advice. Fixture data is synthetic and says nothing about any real token or wallet.
