"""Deterministic fixture world for the public extract.

Everything here is synthetic: fictional tokens, fictional wallets, a generated price path and a
generated wallet tape. It exists so judges can run the terminal and the copier grader offline,
with no keys and no network. Nothing in this file is market data, and the UI says so.

The tape is built so the grader has something real to separate:
  * "steady" wallets buy before slow 6h drifts up: copyable, they survive the copy delay;
  * "front-runner" wallets buy right before a 60-second spike that fades in minutes: their own
    P&L looks great, but a copier who lands ~8 minutes later buys the top;
  * "fader" wallets buy before drifts down;
  * "thin" wallets have too few trades to leave probation;
  * "decaying" wallets were good a month ago and are losing now (cold / demotion).
"""
import hashlib
import math
import random

B58 = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"
SOL_USD = 180.0                  # fixed fixture SOL price (USD)
DAYS = 30
STEP = 60                        # price path resolution, seconds
BG_EVERY = 240                   # background fill cadence per token, seconds
END_FIXED = 1796050800           # the fixture world is built once at this fixed end time, then shifted to "now" when served

TOKENS = [  # symbol, name, start price USD, liquidity USD, safety fixture
    ("ALPHA", "Fixture Alpha", 0.0042, 182_000, "PASS"),
    ("BRAVO", "Fixture Bravo", 0.00071, 96_000, "PASS"),
    ("CHARLIE", "Fixture Charlie", 0.018, 240_000, "WATCH"),
    ("DELTA", "Fixture Delta", 0.00019, 41_000, "WATCH"),
    ("ECHO", "Fixture Echo", 0.0009, 63_000, "PASS"),
    ("FOXTROT", "Fixture Foxtrot", 0.0031, 128_000, "AVOID"),
    ("GOLF", "Fixture Golf", 0.00055, 27_000, "WATCH"),
    ("HOTEL", "Fixture Hotel", 0.012, 310_000, "PASS"),
]

# kind, count, (strength lo, hi), trades
WALLET_PLAN = [
    ("steady", 12, (0.06, 0.95), (18, 26)),
    ("frontrun", 3, (0.25, 0.40), (18, 22)),
    ("fader", 3, (0.15, 0.30), (16, 20)),
    ("thin", 2, (0.20, 0.30), (6, 9)),
    ("decaying", 2, (0.30, 0.40), (20, 24)),
]


def fake_addr(seed, prefix="Demo"):
    """A base58 string that looks like a Solana address but is derived from a label. Not a real key."""
    h = hashlib.sha256(seed.encode()).digest()
    n = int.from_bytes(h, "big")
    out = ""
    while len(out) < 40:
        n, r = divmod(n, 58)
        out += B58[r]
        if n == 0:
            n = int.from_bytes(hashlib.sha256(out.encode()).digest(), "big")
    return prefix + out[:40]


class World:
    def __init__(self, end_ts, seed=20261201):
        self.end = int(end_ts) // STEP * STEP
        self.start = self.end - DAYS * 86400
        self.n = (self.end - self.start) // STEP + 1
        rng = random.Random(seed)
        self.tokens = []
        for i, (sym, name, px, liq, grade) in enumerate(TOKENS):
            self.tokens.append({"symbol": sym, "name": name, "mint": fake_addr("mint:" + sym),
                                "pool": fake_addr("pool:" + sym, "Pool"), "px0": px,
                                "liq_usd": float(liq), "safety": grade, "idx": i,
                                "rt_cost_pct": round(2.0 + 6.0 * rng.random() * (60_000 / max(liq, 30_000)), 2)})
        self.by_mint = {t["mint"]: t for t in self.tokens}
        self.wallets = []
        k = 0
        for kind, count, (lo, hi), (tlo, thi) in WALLET_PLAN:
            for j in range(count):
                k += 1
                self.wallets.append({"addr": fake_addr("wallet:%02d" % k), "label": "wallet-%02d" % k,
                                     "kind": kind, "strength": lo + (hi - lo) * (j / max(1, count - 1)),
                                     "trades": rng.randint(tlo, thi)})
        self.bg_wallets = [fake_addr("bg:%02d" % i) for i in range(30)]
        self._build(rng)

    # ── price path ──────────────────────────────────────────────────────────────────────────
    def _build(self, rng):
        n = self.n
        effects = {t["mint"]: [0.0] * n for t in self.tokens}       # additive log-price effects
        self.events = []
        for w in self.wallets:
            for i in range(w["trades"]):
                tok = self.tokens[(i + rng.randint(0, 7)) % len(self.tokens)]
                # spread over the window, leave 8h at the end so most buys mature
                t0 = self.start + 3600 + int(rng.random() * (DAYS * 86400 - 9 * 3600))
                t0 = t0 // STEP * STEP
                kind, s = w["kind"], w["strength"]
                if kind == "decaying":
                    kind = "steady" if t0 < self.end - 16 * 86400 else "fader"
                win = rng.random() > (max(0.08, 0.3 - 0.25 * s) if kind == "steady" else 0.5)
                amp = s * (0.6 + 0.8 * rng.random())
                hold = int((2 + 6 * rng.random()) * 3600)
                if kind == "frontrun":
                    hold = int((90 + 120 * rng.random()))     # sells into its own spike
                self.events.append({"addr": w["addr"], "mint": tok["mint"], "ts": t0, "kind": kind,
                                    "amp": amp if (win or kind == "frontrun") else -0.5 * amp, "hold": hold})
                self._apply(effects[tok["mint"]], t0, kind, amp if (win or kind == "frontrun") else -0.5 * amp)
        self.path = {}
        for t in self.tokens:
            r = random.Random(int(hashlib.sha256(t["symbol"].encode()).hexdigest()[:8], 16))
            lp, out, eff = math.log(t["px0"]), [], effects[t["mint"]]
            for i in range(n):
                lp += r.gauss(0, 0.0011) - 0.0000004
                out.append(math.exp(lp + eff[i]))
            self.path[t["mint"]] = out
        self._tape(rng)

    def _apply(self, eff, t0, kind, amp):
        i0 = (t0 - self.start) // STEP
        n = len(eff)
        if kind == "steady" or kind == "fader":
            sgn = 1 if kind == "steady" else -1
            a = sgn * math.log1p(amp)
            for k in range(0, 18 * 60):                        # 18h shape: 15m quiet, 6h ramp, slow fade
                i = i0 + k
                if i >= n:
                    break
                m = k * STEP
                if m < 900:
                    f = 0.0
                elif m < 6.5 * 3600:
                    f = (m - 900) / (6.5 * 3600 - 900)
                else:
                    f = max(0.0, 1 - (m - 6.5 * 3600) / (11.5 * 3600))
                eff[i] += a * f
        elif kind == "frontrun":
            spike, drift = math.log(1 + amp), -math.log(1 + amp * 0.5)
            for k in range(0, 8 * 60):
                i = i0 + k
                if i >= n:
                    break
                m = k * STEP
                if m < 60:
                    f = 0.0                                   # the wallet's own buy lands before the spike
                elif m <= 120:
                    f = spike
                elif m <= 360:
                    f = spike * (1 - (m - 120) / 240)
                else:
                    f = drift * min(1.0, (m - 360) / (6 * 3600)) * (1 if m < 7 * 3600 else max(0, 1 - (m - 7 * 3600) / 3600))
                eff[i] += f

    def price(self, mint, ts):
        i = int((ts - self.start) // STEP)
        p = self.path[mint]
        return p[max(0, min(len(p) - 1, i))]

    # ── tape ────────────────────────────────────────────────────────────────────────────────
    def _tape(self, rng):
        fills = []
        for t in self.tokens:
            m = t["mint"]
            for ts in range(self.start, self.end + 1, BG_EVERY):
                ts2 = ts + rng.randint(0, BG_EVERY - 1)
                if ts2 > self.end:
                    continue
                px_sol = self.price(m, ts2) / SOL_USD
                sol = round(0.2 + 2.8 * rng.random(), 3)
                fills.append({"addr": rng.choice(self.bg_wallets), "wallet": "", "mint": m,
                              "side": "buy" if rng.random() < 0.5 else "sell", "sol": sol,
                              "tokens": sol / px_sol, "ts": ts2})
        lab = {w["addr"]: w["label"] for w in self.wallets}
        for e in self.events:
            m, t0 = e["mint"], e["ts"]
            sol = round(1 + 9 * rng.random(), 2)
            px = self.price(m, t0) / SOL_USD
            fills.append({"addr": e["addr"], "wallet": lab[e["addr"]], "mint": m, "side": "buy",
                          "sol": sol, "tokens": sol / px, "ts": t0})
            ts_s = t0 + e["hold"]
            if ts_s <= self.end:
                px_s = self.price(m, ts_s) / SOL_USD
                tok = sol / px
                fills.append({"addr": e["addr"], "wallet": lab[e["addr"]], "mint": m, "side": "sell",
                              "sol": round(tok * px_s, 3), "tokens": tok, "ts": ts_s})
        fills.sort(key=lambda f: f["ts"])
        self.fills = fills
        self.tracked = set(lab)

    def own_pnl(self):
        """{addr: median own round-trip return} from each tracked wallet's own buy -> sell pairs.
        This is the number most wallet trackers rank by. The grader deliberately ignores it."""
        import statistics
        out = {}
        for e in self.events:
            if e["ts"] + e["hold"] > self.end:
                continue
            p0, p1 = self.price(e["mint"], e["ts"]), self.price(e["mint"], e["ts"] + e["hold"])
            out.setdefault(e["addr"], []).append(p1 / p0 - 1)
        return {a: round(statistics.median(v), 4) for a, v in out.items() if v}

    def risk_cache(self):
        return {t["mint"]: {"rt": {"status": "ok", "rt_cost_pct": t["rt_cost_pct"], "sol_usd": SOL_USD,
                                   "ts": self.end, "source": "fixture"}} for t in self.tokens}

    def registry(self):
        return {w["addr"]: {"label": w["label"]} for w in self.wallets}

    # ── candles ─────────────────────────────────────────────────────────────────────────────
    def candles(self, mint, bar_s, limit):
        p = self.path[mint]
        end_bucket = self.end // bar_s * bar_s
        first = max(self.start // bar_s * bar_s + bar_s, end_bucket - (limit - 1) * bar_s)
        vol = {}
        for f in self.fills:
            if f["mint"] == mint and f["ts"] >= first:
                b = f["ts"] // bar_s * bar_s
                vol[b] = vol.get(b, 0.0) + f["sol"] * SOL_USD
        out = []
        for b in range(first, end_bucket + 1, bar_s):
            i0 = max(0, (b - self.start) // STEP)
            i1 = min(len(p), (b + bar_s - self.start) // STEP)
            seg = p[i0:i1] or [p[min(len(p) - 1, i0)]]
            out.append({"time": b, "open": seg[0], "high": max(seg), "low": min(seg), "close": seg[-1],
                        "volume": round(vol.get(b, 0.0), 2)})
        return out
