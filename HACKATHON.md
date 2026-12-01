# Hackathon record

Solana Foundation hackathon, Perps and Prediction Markets. The scored window is 1–8 Dec 2026.
This file separates what was already in the repository from what was built inside that window.

## Before 1 Dec 2026

Present on `main` at `02344af` (pull request #4), before the window opened:

- The read-only terminal: chart, token list, quote-only trade panel, safety grade, wallet grades page.
- The copier-expectancy grader and its tests.
- The Solana **devnet** grade-attestation program, its byte layout, and the cached signatures.
- Fixture mode and free public-data mode (pool stats, candles, a public Solana account read, a keyless spot quote).
- The execution adapter hard-disabled. No wallet connection, no orders, no mainnet writes.

## Built 1–8 Dec 2026

The markets lane, and only the markets lane, is the work from this window:

- **Solana perps.** A server-side client for Velocity's keyless `GET /stats/markets`. The terminal shows mark, oracle, funding rate, open interest, and long/short skew when the payload includes both sides. The server caches for 25 seconds, shows the age of the snapshot, and fails closed to n/a.
- **Fallback.** If Velocity does not answer, a keyless `GET /v1/market-stats` on `perps-api.jup.ag` fills mark and volume only. Funding, oracle, and open interest stay n/a. The client refuses order, swap, and transaction paths.
- **Event markets.** A read-only list from the pm-AMM program `GV1FMGHRYBjQLaghE5fnGuYCuCcpdt3GD5xEX3TwN16y` on the public devnet RPC, filtered to the devnet mock-USDC collateral. Each row shows the question, the implied YES and NO price, liquidity, and time remaining. Discovery is one program-account read of the current 443-byte layout; the poll is a batched account read (the kit's `fetchMarkets` shape) at 20 seconds. `market_state` uses the published curve identities. A 429 is not retried and returns n/a.
- **Terminal.** The left rail gains a Markets lane with Perps and Events tabs. Choosing a row previews that mark, or that YES/NO pair, in the existing quote rail. The button stays "Trading disabled · quotes only". A token whose symbol is SOL, BTC, ETH, HYPE, or ZEC gets a compact perp strip.
- **Fixture mode.** Both tabs have synthetic rows so the offline demo runs with no network. Free mode is the same `DEGENOS_MODE=free` switch as the rest of the extract.
- **Devnet wallet connect.** The header connects and disconnects a Wallet Standard wallet, shows the truncated address and a devnet SOL balance, and can ask the wallet to sign "verify you own this wallet". The cluster is hard-coded to devnet. A wallet that reports mainnet as its active chain, or that does not report devnet, is refused. If it lists both and names no active chain, the page stays on devnet and says so. The address opens the existing grade page and is shown on the devnet pm-AMM events view. No wallet installed leaves the button in place. No key is stored, and the trade panel does not change.

## How it is wired

The extract already fetched public data inside `server.py`, cached it, and rendered "n/a" on failure. The markets books follow that pattern instead of adding a second stack.

- `terminal/server.py` already served `/cockpit/api/trade/quote` as a preview with no transaction fields. `/cockpit/api/markets/quote` is the same idea for a mark or a YES/NO price.
- Fixture mode was already the default and already labeled. The new rows live behind that switch.
- The left rail and the quote panel were already the terminal's list and preview. The lane is a second view of the rail; the preview replaces the spot ticket in the same panel and keeps the disabled button.
- `terminal/extract/markets.py` is the markets module. The server file had no venue client, and the pm-AMM account decode plus the two upstreams do not belong in the HTTP router. The TypeScript SDK is not imported: its `send.*` helpers build transactions, and this process is Python with no packages. The math it does use (`priceFromReserves`, the normal CDF, `L_eff = L_0·√(T−t)`) is reimplemented from the published SDK math and called only from `market_state`.
- Wallet connect is `terminal/web/static/wallet-devnet.js`. It uses the browser's Wallet Standard registry. `GET /cockpit/api/devnet/balance` calls `getBalance` on `https://api.devnet.solana.com` only. The trade panel and `DOSExecutionAdapter` are unchanged.

## Open-source components

- This repository, MIT. See [LICENSE](LICENSE).
- [TradingView Lightweight Charts](https://github.com/tradingview/lightweight-charts) 4.1.3, Apache License 2.0.
- Geist and Geist Mono, SIL Open Font License 1.1 (`terminal/web/static/vendor/geist-OFL-LICENSE.txt`).
- pm-AMM, program id above. The curve identities are the published ones from `@pm-amm/sdk/math`. The hackathon kit is at <https://predict-pm-amm.dev/hackathon.md>.
- Velocity's public Data API at `https://data.velocity.exchange/stats/markets`, and the keyless perps market-stats read, used as remote data under those services' own terms. No API key is sent.
- Wallet Standard, as implemented by the browser wallet the operator already has. No wallet SDK is vendored, and no wallet name is hard-coded.

## What this build does not do

No orders, no trade or swap transactions, and no request for a transaction signature. No mainnet writes. Wallet reads are devnet only. No key storage, and no private wallet list. `trading` stays false. `DOSExecutionAdapter.enabled` stays false. The only browser signature is the devnet ownership message.
