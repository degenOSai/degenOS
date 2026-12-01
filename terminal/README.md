# degenOS terminal: public source extract

This folder is a runnable, read-only extract of the degenOS terminal and its wallet grader, published so reviewers
and judges can read the code and run it on their own machine. It needs Python 3.10+ and nothing else: no packages,
no API keys, no `.env`, and no key file.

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
| `web/terminal.html`, `web/static/` | The terminal front end, as shipped in the live product, with the extract's data-mode banner. `web/static/wallet-devnet.js` connects a Wallet Standard wallet on devnet only. |
| `web/grades.html` | A small wallet-grades page for the extract (own P&L next to copier expectancy, with the reason for every grade). |
| `grader/copier_expectancy.py` | The copier-expectancy grader v2. Paths are configurable and private side effects were removed; the grading math is unchanged. See [grader/README.md](grader/README.md). |
| `extract/fixtures.py` | A deterministic synthetic world: 8 fictional tokens, 22 fictional wallets, a generated price path and wallet tape. |
| `extract/grade_fixture.py` | Runs the real grader over the fixture tape when the server starts. |
| `server.py` | A standard-library HTTP server that serves the UI and the JSON API the UI reads. |
| `onchain/` | The devnet attestation program (Rust), the byte layout, the attest and deploy scripts, and the cached devnet signatures. |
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
| `fixture` (default) | `./terminal/run_preview.sh` | Synthetic, generated at start. Perps and event markets are synthetic too. | Real grader over the synthetic tape | None at startup (optional devnet attestation check, see below). A connected wallet may ask for one devnet balance read. |
| `free` | `DEGENOS_MODE=free ./terminal/run_preview.sh` | GeckoTerminal public API (trending Solana pools, OHLCV); mint/freeze authority from a public Solana RPC; buy-side quote previews from a keyless public quote API. Perps from Velocity's keyless market stats (mark, oracle, funding, open interest); if that host is down, a keyless perps `market-stats` read supplies mark and volume only. Event markets are a read-only devnet account read. | Fixture tape only (the live tape is private) | Free, keyless public endpoints |

Every page says which mode it is in. In fixture mode the banner reads "DEMO · FIXTURE DATA", the ticker says
"Fixture prices", the status footer says "Fixture data", and the chart's status dot is amber, never green. Green is
reserved for real, fresh data. When a free source fails, the UI shows "No data" instead of a number.

The free-mode endpoints can be pointed at mirrors with `DEGENOS_GT_BASE`, `DEGENOS_SOLANA_RPC` and
`DEGENOS_QUOTE_BASE`. None of them takes a key, and none should be given one.

### Tests

```bash
python3 -m unittest discover -s terminal/tests -t terminal
```

## On-chain: grade attestations on Solana devnet

Every fixture wallet's grade is attested on **Solana devnet** by a small native program in
[`onchain/program`](onchain/program/src/lib.rs). One account per graded wallet stores:

| Field | Meaning |
| --- | --- |
| `wallet_hash` | SHA-256 of `degenos-fixture-wallet:` + the fixture wallet id. The id itself never goes on chain. |
| `status` | probation, graded, copyable or demoted (same rule as the grades page) |
| `own_bps`, `copier_bps`, `copier_5m_bps` | the wallet's own median P&L and the copier's net expectancy (at the realistic delay and at the conservative delay floor), in basis points |
| `n`, `unique_tokens`, `grader_version`, `as_of` | sample size, token count, grader version and the tape's end time |

The account is a PDA with seeds `["grade", authority, wallet_hash]`: each attester has its own namespace and only
the authority that wrote an attestation can update it. The layout is documented in
[`onchain/layout.py`](onchain/layout.py), which the server and the tests share.

- **Program:** `FpDgmCTTCpdf7rXpnd1GKKq4esqiebC4ax5wJzZviVHA` on devnet,
  [explorer](https://explorer.solana.com/address/FpDgmCTTCpdf7rXpnd1GKKq4esqiebC4ax5wJzZviVHA?cluster=devnet)
- **Signatures:** cached in [`onchain/attestations.json`](onchain/), one per wallet. `/grades` links each grade to
  its devnet transaction and shows the program id and a Devnet badge.
- **Offline first:** the page always works from the cached signatures. Start the server with
  `DEGENOS_DEVNET_VERIFY=1` and it also reads the 22 accounts back from the public devnet RPC (`getMultipleAccounts`,
  read-only, cached 2 minutes) and marks each row ✓ when the on-chain bytes match the grade it computed itself.
- **Devnet only.** No mainnet RPC is accepted for wallet balances or attestations, and no real funds are involved.
  The browser never signs a transaction. A connected devnet wallet may sign an ownership message. The attestations
  are written from the command line by a throwaway devnet key.

Re-run the attestations (needs the Solana CLI, `pip install -r terminal/onchain/requirements-devnet.txt`, and a devnet
key funded from a devnet faucet; keep both key files outside the repo):

```bash
DEGENOS_DEVNET_KEYPAIR=~/.secrets/devnet-payer.json \
DEGENOS_PROGRAM_KEYPAIR=~/.secrets/devnet-program.json \
  ./terminal/onchain/deploy_devnet.sh          # build, deploy, then write all 22 attestations
cd terminal && python3 -m onchain.attest        # only re-write attestations whose on-chain data changed
```

Unchanged attestations are skipped, so re-running is cheap. Deploying the program costs about 0.8 devnet SOL
(mostly refundable rent); each attestation account holds 0.00175 devnet SOL of rent.

## Architecture

```
 browser (web/terminal.html + static/terminal-components.js + static/wallet-devnet.js)
    │   GET only, same origin, strict CSP
    │   Wallet Standard connect on devnet; ownership message only; no trade signature
    ▼
 server.py  (stdlib ThreadingHTTPServer, read-only: POST/PUT/DELETE → 405)
    ├── /cockpit/api/genesis, /terminal/ticker, /terminal/token/<mint>   token list + token detail
    ├── /cockpit/api/chart/<mint>[?tf&agg&limit], /chart/<mint>/markers   candles + tracked-wallet fills
    ├── /cockpit/api/trade/quote                                          quote preview (never a transaction)
    ├── /cockpit/api/devnet/balance?address=                              devnet getBalance only
    ├── /cockpit/api/markets/perps, /markets/events, /markets/quote       perps + event markets (preview only)
    ├── /cockpit/api/grades, /cockpit/api/wallet/<addr>                   copier grades + devnet tx per grade
    ├── /cockpit/api/onchain                                              devnet program, cached signatures, read-back
    └── /cockpit/api/status                                               mode, feed state, model
          │
          ├── fixture mode: extract/fixtures.py ──► grader/copier_expectancy.py (run once at start)
          └── free mode:    GeckoTerminal · public Solana RPC · keyless quote API
                            · Velocity market stats · devnet pm-AMM reads (cached, fail closed)
```

The original API paths match the live product, so the front end is the same code in both places. The markets routes were added in the hackathon window and exist in this extract.

## Safety and honesty rules this code keeps

- **No trading.** `window.DOSExecutionAdapter.enabled` is hard-wired to `false` and its `executeSwap` always rejects.
  The trade panel previews a quote and its button reads "Trading disabled · quotes only". A devnet wallet can
  connect, show its address and SOL balance, and sign an ownership message. It cannot sign or send a trade.
  A test fails if a transaction-signing call appears in the front end.
- **No invented data.** Missing values render as "No data" or "n/a". A chart without candles says so; a 1-second
  timeframe the source cannot serve is refused, not interpolated. Synthetic data is always labeled.
- **No green without data.** Green means real and fresh. Fixture mode never shows "live".
- **Fail-closed grading.** Positive wallet labels require probation, every quality gate, and a population trust
  gate (see [grader/README.md](grader/README.md)).
- **No secrets.** The extract has no keys, tokens or `.env` handling. Fixture wallet and token addresses are derived
  from labels with SHA-256 and start with `Demo`; they are not real accounts.

## What already existed vs. what was written for this extract

Already in the private product before this extract: the terminal front end (`web/terminal.html`, `web/static/*`),
the copier-expectancy grader v2 and its tests. Written for the extract: `server.py`, `extract/*`, `onchain/*`, `web/grades.html`,
the data-mode banner and fixture labels, the server tests, and this README.

The markets lane (`extract/markets.py`, the `/cockpit/api/markets/*` routes, and the rail that reads them) and the
devnet wallet control (`web/static/wallet-devnet.js`, `GET /cockpit/api/devnet/balance`) were added after this
extract, inside the 1–8 Dec 2026 hackathon window. [HACKATHON.md](../HACKATHON.md) keeps that window apart from
what was already here.

## Third-party code and data

- [TradingView Lightweight Charts](https://github.com/tradingview/lightweight-charts) 4.1.3, Apache License 2.0 (license header kept in the bundled file).
- Geist and Geist Mono fonts, SIL Open Font License 1.1 (`web/static/vendor/geist-OFL-LICENSE.txt`).
- Free mode reads the public GeckoTerminal API, a public Solana RPC endpoint and a keyless public quote API, under
  those services' own terms and rate limits.
- Wallet Standard, as implemented by the browser wallet the operator already has. No wallet SDK is vendored.

## Not financial advice

degenOS is a read-only terminal. It does not execute trades or hold assets. A devnet wallet connection shows an
address and a balance; it does not send a transaction. Grades and quotes are information, not advice. Fixture data
is synthetic and says nothing about any real token or wallet.
