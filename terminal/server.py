#!/usr/bin/env python3
"""degenOS terminal: public extract server (Python 3.10+, standard library only).

Serves the read-only terminal UI and the small JSON API it reads, in one of two modes:

  DEGENOS_MODE=fixture (default)  Offline. Synthetic tokens, a synthetic wallet tape, and the real
                                  copier grader run over that tape. No network calls at startup, unless
                                  DEGENOS_DEVNET_VERIFY=1 (read-only devnet check of the grade attestations).
                                  A connected wallet may then ask for one devnet getBalance read.
  DEGENOS_MODE=free               Token list, pool stats and candles from GeckoTerminal's free public
                                  API, mint/freeze authority from a public Solana RPC, and quote previews
                                  from a keyless public quote endpoint. No API keys. Wallet grades stay
                                  on the fixture tape (the live product's tape is private).

There is no trading in this build: the quote endpoint only previews a route, and the browser-side
execution adapter is hard-wired off. A Wallet Standard session can connect on devnet, read a SOL
balance, and sign an ownership message. It cannot sign or send a trade. Perps and event markets
are read the same way: the server polls, caches, and the quote route only echoes a mark or a
YES/NO price. It never calls an order or transaction endpoint.

Each fixture wallet's grade is also attested on Solana DEVNET by a small program (terminal/onchain). The
server only serves the cached signatures and, when DEGENOS_DEVNET_VERIFY=1, reads the accounts back from the
public devnet RPC. It never signs or sends a transaction.

  python3 terminal/server.py --port 8794            # http://127.0.0.1:8794/terminal
"""
import argparse
import hashlib
import json
import math
import os
import re
import statistics
import sys
import threading
import time
import urllib.parse
import urllib.request
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "extract"))
sys.path.insert(0, os.path.join(HERE, "grader"))

import fixtures as FX          # noqa: E402
import grade_fixture           # noqa: E402
import markets as MK           # noqa: E402
from onchain import devnet as DEVNET, layout as ONCHAIN  # noqa: E402

WEB = os.path.join(HERE, "web")
MODEL = "extract-2026.12"
BUILD = (os.environ.get("DEGENOS_BUILD") or "").strip()[:40]
SOL_MINT = "So11111111111111111111111111111111111111112"
B58 = re.compile(r"^[1-9A-HJ-NP-Za-km-z]{32,44}$")
TF_SECONDS = {("minute", 1): 60, ("minute", 5): 300, ("minute", 15): 900, ("hour", 1): 3600,
              ("hour", 4): 14400, ("day", 1): 86400}

# Free, keyless public endpoints only. Each can be overridden (for example to a self-hosted mirror),
# but none of them needs, or should ever be given, an API key.
GT_BASE = os.environ.get("DEGENOS_GT_BASE", "https://api.geckoterminal.com/api/v2")
SOL_RPC = os.environ.get("DEGENOS_SOLANA_RPC", "https://api.mainnet-beta.solana.com")
QUOTE_BASE = os.environ.get("DEGENOS_QUOTE_BASE", "https://lite-api.jup.ag/swap/v1/quote")


# Symbols the public build never lists in free mode (stored as SHA-256 of the lower-cased alphanumerics so the
# list itself names nothing). Add more at runtime with DEGENOS_HIDE_SYMBOLS=SYM1,SYM2.
HIDDEN_SYMBOL_HASHES = {
    "87cdbc7693bc5d786b3bb2e495c2455c6bb903060ea270ac832dc534d47dae46",
    "024659196e879b0221a7ebcaf4c18a128893e207638534d28d38d4bf28cad77b",
}


def _norm_sym(s):
    return re.sub(r"[^a-z0-9]", "", str(s or "").lower())


def hidden_symbol(*names):
    extra = {_norm_sym(x) for x in (os.environ.get("DEGENOS_HIDE_SYMBOLS") or "").split(",") if x.strip()}
    for n in names:
        k = _norm_sym(n)
        if k and (k in extra or hashlib.sha256(k.encode()).hexdigest() in HIDDEN_SYMBOL_HASHES):
            return True
    return False


def log(*a):
    print(time.strftime("%Y-%m-%d %H:%M:%S"), *a, file=sys.stderr, flush=True)


# ── fixture world ────────────────────────────────────────────────────────────────────────────
class FixtureData:
    """The synthetic world, graded once, then served shifted so its last bar is 'now'."""

    def __init__(self):
        t0 = time.time()
        self.world = FX.World(FX.END_FIXED)
        self.grades, self.trust, self.CE = grade_fixture.grade_world(self.world)
        self.own = self.world.own_pnl()
        self.labels = {w["addr"]: w["label"] for w in self.world.wallets}
        self.served_at = int(time.time())
        self.offset = (self.served_at // 60 * 60) - self.world.end
        self.graded_at = self.served_at
        self.hash_of = {a: ONCHAIN.wallet_hash(a).hex() for a in self.grades}
        self.devnet = DEVNET.Devnet({self.hash_of[a]: ONCHAIN.grade_fields(a, r, self.own.get(a), self.CE.GRADER_VERSION,
                                                                           self.world.end)
                                     for a, r in self.grades.items()})
        log(f"fixture world ready: {len(self.world.fills)} fills, {len(self.grades)} graded wallets, "
            f"trust={self.trust.get('trusted')} in {time.time() - t0:.1f}s")

    def ts(self, t):
        return int(t + self.offset)

    def tags(self, addr):
        r = self.grades.get(addr)
        if not r:
            return ["Tracked"]
        if r.get("eligible"):
            return ["Smart", "CE %+.0f%%" % (r["copier_exp"] * 100)]
        if not r.get("probation_passed"):
            return ["Probation", "CE %+.0f%%" % (r["copier_exp"] * 100)]
        return ["Tracked", "CE %+.0f%%" % (r["copier_exp"] * 100)]

    def chg(self, mint, secs):
        w = self.world
        p1, p0 = w.price(mint, w.end), w.price(mint, w.end - secs)
        return round((p1 / p0 - 1) * 100, 2)

    def vol(self, mint, secs):
        lo = self.world.end - secs
        return round(sum(f["sol"] for f in self.world.fills if f["mint"] == mint and f["ts"] > lo) * FX.SOL_USD, 2)

    def txns(self, mint, secs):
        lo = self.world.end - secs
        b = s = 0
        for f in self.world.fills:
            if f["mint"] == mint and f["ts"] > lo:
                if f["side"] == "buy":
                    b += 1
                else:
                    s += 1
        return {"buys": b, "sells": s}

    def token_row(self, t):
        m, w = t["mint"], self.world
        px = w.price(m, w.end)
        spark = [[self.ts(w.end - k * 900), w.price(m, w.end - k * 900)] for k in range(12, -1, -1)]
        grade = t["safety"]
        flags = [{"id": "fixture", "label": "FIXTURE", "tier": "warn",
                  "detail": "Synthetic token from the offline demo world. Not market data."}]
        return {
            "chain": "solana", "mint": m, "symbol": t["symbol"], "name": t["name"], "price_usd": px,
            "liq_usd": t["liq_usd"], "mcap_usd": round(px * 1_000_000_000, 2),
            "chg_5m": self.chg(m, 300), "chg_1h": self.chg(m, 3600), "chg_6h": self.chg(m, 21600),
            "chg_24h": self.chg(m, 86400), "vol_5m": self.vol(m, 300), "vol_1h": self.vol(m, 3600),
            "vol_6h": self.vol(m, 21600), "vol_24h": self.vol(m, 86400),
            "txns": {"m5": self.txns(m, 300), "h1": self.txns(m, 3600), "h6": self.txns(m, 21600),
                     "h24": self.txns(m, 86400)},
            "age_min": round((w.end - w.start) / 60, 1), "grade": grade, "verdict": grade,
            "grade_model_version": "fixture", "checks_run": 10, "checks_total": 10, "missing": [],
            "flags": flags, "reasons": [f["detail"] for f in flags], "spark": spark,
            "rt_cost_pct": t["rt_cost_pct"], "trenches_stage": "migrated",
            "stage": {"id": "direct", "label": "Direct pool", "progress_pct": None},
            "socials": [], "websites": [], "image_url": None,
        }

    def genesis(self):
        if not hasattr(self, "_rows"):
            self._rows = [self.token_row(t) for t in self.world.tokens]     # the world is static: build once
        return {"tokens": self._rows, "updated": self.graded_at,
                "age_s": 0, "coverage_note": "Fixture world: synthetic tokens and wallets."}

    def ticker(self):
        items = [{k: r[k] for k in ("chain", "mint", "symbol", "price_usd", "chg_5m", "chg_1h", "grade", "liq_usd")}
                 for r in self.genesis()["tokens"]]
        return {"ok": True, "items": items, "updated": self.graded_at, "age_s": 0, "mode": "fixture"}

    def tracked_fills(self, mint, limit=250):
        fs = [f for f in self.world.fills if f["mint"] == mint and f["addr"] in self.labels]
        return fs[-limit:]

    def token(self, mint):
        t = self.world.by_mint.get(mint)
        if not t:
            return {"ok": False, "error": "unknown token in fixture world", "mint": mint}
        row = self.token_row(t)
        fills = self.tracked_fills(mint, 400)
        sm = {}
        for f in fills:
            a = f["addr"]
            r = sm.setdefault(a, {"addr": a, "wallet": self.labels[a], "tags": self.tags(a), "buy": 0.0, "sell": 0.0})
            r["buy" if f["side"] == "buy" else "sell"] += f["sol"]
        for r in sm.values():
            r["net"] = round(r["sell"] - r["buy"], 3)
            g = self.grades.get(r["addr"])
            r["pnl_pct"] = round(g["copier_exp"] * 100, 1) if g else None
            r["buy"], r["sell"] = round(r["buy"], 3), round(r["sell"], 3)
        smart = sorted(sm.values(), key=lambda r: -(r["pnl_pct"] if r["pnl_pct"] is not None else -999))
        trades = [{"addr": f["addr"], "wallet_label": self.labels[f["addr"]], "side": f["side"], "sol": f["sol"],
                   "ts": self.ts(f["ts"]), "tx": None} for f in reversed(fills[-30:])]
        holders = [{"address": FX.fake_addr("holder:%s:%d" % (t["symbol"], i)), "kind": "LP" if i == 0 else "Tracked",
                    "label": "Pool / LP" if i == 0 else None, "pct": round(18.0 / (i + 1) ** 0.9, 2)} for i in range(12)]
        top10 = round(sum(h["pct"] for h in holders[1:11]), 2)
        px = row["price_usd"]
        card = {"symbol": t["symbol"], "name": t["name"], "chain": "solana", "chain_tick": "SOL",
                "base_address": mint, "pair_address": t["pool"], "pair_label": "$%s/$SOL" % t["symbol"],
                "price_usd": px, "liq_usd": t["liq_usd"], "mcap_usd": row["mcap_usd"], "fdv_usd": row["mcap_usd"],
                "change24h": row["chg_24h"], "ch_h1": row["chg_1h"], "ch_h6": row["chg_6h"], "ch_m5": row["chg_5m"],
                "vol24": row["vol_24h"], "vol_h1": row["vol_1h"], "vol_h6": row["vol_6h"], "vol_m5": row["vol_5m"],
                "txns": row["txns"], "buys24": row["txns"]["h24"]["buys"], "sells24": row["txns"]["h24"]["sells"],
                "pair_age": "30d", "dex": "fixture pool",
                "pooled_base": "%.1fM %s" % (t["liq_usd"] / 2 / px / 1e6, t["symbol"]),
                "pooled_quote": "%.0f SOL" % (t["liq_usd"] / 2 / FX.SOL_USD), "socials": [], "websites": []}
        fg = dict(row)
        fg["rt"] = {"status": "ok", "rt_cost_pct": t["rt_cost_pct"], "size_usd": 500, "source": "fixture"}
        safe = t["safety"]
        return {
            "ok": True, "mint": mint, "card": card, "feed_grade": fg, "flags": row["flags"],
            "risk_cache": {"mint": "revoked", "freeze": "revoked" if safe != "AVOID" else "active",
                           "lp": {"status": "burned" if safe == "PASS" else "unlocked" if safe == "AVOID" else "locked"}},
            "concentration": {"available": True, "chain": "solana", "holders": holders, "top10_pct": top10,
                              "source": "fixture", "level": "fixture"},
            "smart_money": smart, "recent_trades": trades, "social_feed": [], "callouts": [], "lp_events": [],
            "large_lp_pull": False, "dev_history": None,
            "order_book": {"available": False, "note": "No data: no order book in the public extract"},
            "trollbox": {"enabled": False, "note": "Chat is not part of the public extract"},
            "stats": {"source": "fixture world", "as_of": self.graded_at,
                      "tiles": [{"k": "Market Cap", "v": row["mcap_usd"], "fmt": "usd"},
                                {"k": "Volume 24h", "v": row["vol_24h"], "fmt": "usd"}]},
            "updated": self.graded_at,
        }

    def chart(self, mint, tf, agg, limit):
        if mint not in self.world.by_mint:
            return {"ok": False, "error": "unknown token in fixture world", "mint": mint, "candles": []}
        bar = TF_SECONDS.get((tf, agg))
        if not bar:
            return {"ok": False, "error": "timeframe not in fixture world", "mint": mint, "candles": []}
        cs = self.world.candles(mint, bar, max(1, min(limit, 1000)))
        for c in cs:
            c["time"] = self.ts(c["time"])
        return {"ok": True, "mint": mint, "network": "solana", "candles": cs, "count": len(cs),
                "source": "fixture (synthetic)", "timeframe": "%s%d" % (tf, agg), "updated": self.graded_at,
                "pair": "%s / SOL" % self.world.by_mint[mint]["symbol"], "pool": self.world.by_mint[mint]["pool"]}

    def markers(self, mint, limit):
        fs = self.tracked_fills(mint, min(limit, 40))      # most recent 40 keep the labels readable
        mk = [{"ts": self.ts(f["ts"]), "side": f["side"], "sol": f["sol"], "addr": f["addr"],
               "wallet_label": self.labels[f["addr"]], "tags": self.tags(f["addr"]),
               "amount_usd": round(f["sol"] * FX.SOL_USD, 2)} for f in fs]
        return {"ok": True, "mint": mint, "markers": mk, "count": len(mk), "callers": [], "exit_fires": [],
                "lp_events": [], "lp_history_captured": False, "lp_history_note": "No LP history in the fixture world",
                "tracked_wallets": len({f["addr"] for f in fs}), "tracked_fills": len(fs),
                "registry_size": len(self.labels), "capped": False, "updated": self.graded_at,
                "fills_source": "fixture tape"}

    def quote(self, mint, side, size_usd, pct):
        t = self.world.by_mint.get(mint)
        if not t:
            return {"ok": False, "error": "No quote route (unknown token)"}
        px = self.world.price(mint, self.world.end)
        x = t["liq_usd"] / 2                                    # constant-product pool, USD each side
        usd = max(1.0, float(size_usd or 500))
        out_usd = x * usd / (x + usd)
        impact = (1 - out_usd / usd) * 100
        if side == "sell":
            raw = int(out_usd / FX.SOL_USD * 1e9)
        else:
            raw = int(out_usd / px * 1e6)
        return {"ok": True, "side": side, "size_usd": usd, "out_amount_raw": str(raw),
                "price_impact_pct": round(impact, 4), "slippage_bps": 300, "fee_bps": None,
                "source": "fixture constant-product pool", "quote_only": True}

    def wallet(self, addr):
        r = self.grades.get(addr)
        if not r:
            return {"ok": False, "error": "wallet not graded in the fixture world"}
        row = dict(r)
        row["label"] = self.labels.get(addr)
        row["own_pnl_median"] = self.own.get(addr)
        row["ts"] = self.ts(row["ts"])
        row["wallet_hash"] = self.hash_of.get(addr)
        row["devnet"] = self.devnet.row(self.hash_of.get(addr))
        return {"ok": True, "wallet": row, "trust": self.public_trust(), "onchain": self.devnet.summary(check=False)}

    def public_trust(self):
        keep = ("trusted", "cleared", "reason", "gate", "grader_version", "top_decile_k", "empirical_p",
                "null_95pct", "top_decile_expectancy", "cleared_rule")
        return {k: self.trust.get(k) for k in keep if k in self.trust}

    def grades_list(self):
        rows = []
        for a, r in sorted(self.grades.items(), key=lambda kv: -kv[1]["copier_exp"]):
            rows.append({"addr": a, "label": self.labels.get(a), "copier_exp": r["copier_exp"],
                         "copier_exp_5m": r.get("copier_exp_5m"), "gross_exp": r.get("gross_exp"),
                         "own_pnl_median": self.own.get(a), "copier_wr": r.get("copier_wr"),
                         "copier_wr_wilson": r.get("copier_wr_wilson"), "n": r["n"],
                         "unique_tokens": r.get("unique_tokens"), "probation_passed": r.get("probation_passed"),
                         "eligible": r.get("eligible"), "demote_reason": r.get("demote_reason"),
                         "quality_block": r.get("quality_block"), "cold": r.get("cold"),
                         "delay_s": r.get("delay_s"), "fee_side_pct": r.get("fee_side_pct"),
                         "devnet": self.devnet.row(self.hash_of[a])})
        return {"ok": True, "source": "fixture tape", "grader_version": self.CE.GRADER_VERSION,
                "as_of": self.graded_at, "trust": self.public_trust(), "wallets": rows,
                "onchain": self.devnet.summary(check=False)}


# ── free public data (no keys) ───────────────────────────────────────────────────────────────
class FreeData:
    TTL = 45

    def __init__(self, fixture):
        self.fx = fixture
        self.cache = {}
        self.lock = threading.Lock()
        self.last_ok = None
        self.pools = {}              # mint -> pool address

    def _get(self, url, ttl=None, body=None):
        key = url + (json.dumps(body) if body else "")
        now = time.time()
        with self.lock:
            hit = self.cache.get(key)
            if hit and now - hit[0] < (ttl or self.TTL):
                return hit[1]
        req = urllib.request.Request(url, headers={"accept": "application/json", "user-agent": "degenos-extract/1"},
                                     data=json.dumps(body).encode() if body else None)
        if body:
            req.add_header("content-type", "application/json")
        try:
            with urllib.request.urlopen(req, timeout=12) as r:
                d = json.loads(r.read().decode())
        except Exception as e:                      # fail closed: callers show "No data"
            log("upstream error", urllib.parse.urlsplit(url).netloc, type(e).__name__)
            if hit:
                return hit[1]
            return None
        with self.lock:
            self.cache[key] = (now, d)
            self.last_ok = now
        return d

    @staticmethod
    def _f(v):
        try:
            x = float(v)
            return x if math.isfinite(x) else None
        except (TypeError, ValueError):
            return None

    def _rows_from_pools(self, d):
        if not d or not isinstance(d.get("data"), list):
            return []
        inc = {x.get("id"): x.get("attributes", {}) for x in d.get("included", []) or []}
        out = []
        for p in d["data"]:
            a = p.get("attributes", {})
            rel = p.get("relationships", {})
            bid = (((rel.get("base_token") or {}).get("data")) or {}).get("id", "")
            mint = bid.split("_", 1)[-1] if bid else None
            if not mint or not B58.match(mint):
                continue
            bt = inc.get(bid, {})
            if hidden_symbol(bt.get("symbol"), bt.get("name"), (a.get("name") or "").split(" /")[0]):
                continue
            ch = a.get("price_change_percentage") or {}
            vol = a.get("volume_usd") or {}
            tx = a.get("transactions") or {}
            self.pools.setdefault(mint, a.get("address"))
            out.append({
                "chain": "solana", "mint": mint, "symbol": bt.get("symbol") or (a.get("name") or "").split(" /")[0],
                "name": bt.get("name"), "price_usd": self._f(a.get("base_token_price_usd")),
                "liq_usd": self._f(a.get("reserve_in_usd")), "mcap_usd": self._f(a.get("market_cap_usd") or a.get("fdv_usd")),
                "chg_5m": self._f(ch.get("m5")), "chg_1h": self._f(ch.get("h1")), "chg_6h": self._f(ch.get("h6")),
                "chg_24h": self._f(ch.get("h24")), "vol_5m": self._f(vol.get("m5")), "vol_1h": self._f(vol.get("h1")),
                "vol_6h": self._f(vol.get("h6")), "vol_24h": self._f(vol.get("h24")),
                "txns": {k: {"buys": (tx.get(k) or {}).get("buys"), "sells": (tx.get(k) or {}).get("sells")}
                         for k in ("m5", "h1", "h6", "h24")},
                "grade": "INCOMPLETE", "grade_model_version": MODEL + "-free", "checks_run": 0, "checks_total": 10,
                "flags": [{"id": "extract", "label": "PARTIAL GATES", "tier": "warn",
                           "detail": "The public extract runs only the free mint/freeze check. Other safety checks are not run."}],
                "image_url": bt.get("image_url") if str(bt.get("image_url") or "").startswith("https://") else None,
                "trenches_stage": "migrated", "socials": [], "websites": [], "spark": [],
                "pool": a.get("address"), "pool_name": a.get("name"), "pool_created_at": a.get("pool_created_at"),
            })
        return out

    def genesis(self):
        d = self._get(f"{GT_BASE}/networks/solana/trending_pools?include=base_token&page=1", ttl=60)
        rows = self._rows_from_pools(d)
        return {"tokens": rows, "updated": int(self.last_ok or 0) or None,
                "coverage_note": "Free public pool data. Safety grade: mint/freeze check only."}

    def ticker(self):
        g = self.genesis()["tokens"]
        return {"ok": bool(g), "items": [{k: r.get(k) for k in ("chain", "mint", "symbol", "price_usd", "chg_5m",
                                                                "chg_1h", "grade", "liq_usd")} for r in g[:12]],
                "updated": int(self.last_ok or 0) or None,
                "age_s": int(time.time() - self.last_ok) if self.last_ok else None}

    def _pool_for(self, mint):
        if mint in self.pools and self.pools[mint]:
            return self.pools[mint], None
        d = self._get(f"{GT_BASE}/networks/solana/tokens/{mint}/pools?include=base_token&page=1", ttl=120)
        rows = self._rows_from_pools(d)
        rows = [r for r in rows if r["mint"] == mint] or rows
        if not rows:
            return None, None
        best = max(rows, key=lambda r: r.get("liq_usd") or 0)
        self.pools[mint] = best["pool"]
        return best["pool"], best

    def _authorities(self, mint):
        d = self._get(SOL_RPC, ttl=600, body={"jsonrpc": "2.0", "id": 1, "method": "getAccountInfo",
                                               "params": [mint, {"encoding": "jsonParsed"}]})
        try:
            info = d["result"]["value"]["data"]["parsed"]["info"]
        except Exception:
            return None, None
        return ("active" if info.get("mintAuthority") else "revoked",
                "active" if info.get("freezeAuthority") else "revoked")

    def token(self, mint):
        if not B58.match(mint or ""):
            return {"ok": False, "error": "not a Solana mint"}
        row = next((r for r in self.genesis()["tokens"] if r["mint"] == mint), None)
        pool, prow = self._pool_for(mint)
        row = row or prow
        if not row:
            return {"ok": False, "error": "No data: no public pool found for this mint", "mint": mint}
        if hidden_symbol(row.get("symbol"), row.get("name")):
            return {"ok": False, "error": "No data", "mint": mint}
        ma, fa = self._authorities(mint)
        grade = "AVOID" if "active" in (ma, fa) else "INCOMPLETE"
        fg = dict(row, grade=grade, mint_auth=ma, freeze_auth=fa, checks_run=(1 if ma else 0))
        card = {"symbol": row["symbol"], "name": row.get("name"), "chain": "solana", "chain_tick": "SOL",
                "base_address": mint, "pair_address": row.get("pool"), "pair_label": row.get("pool_name"),
                "price_usd": row["price_usd"], "liq_usd": row["liq_usd"], "mcap_usd": row["mcap_usd"],
                "change24h": row["chg_24h"], "ch_h1": row["chg_1h"], "ch_h6": row["chg_6h"], "ch_m5": row["chg_5m"],
                "vol24": row["vol_24h"], "vol_h1": row["vol_1h"], "vol_h6": row["vol_6h"], "vol_m5": row["vol_5m"],
                "txns": row["txns"], "image_url": row.get("image_url"), "socials": [], "websites": []}
        return {"ok": True, "mint": mint, "card": card, "feed_grade": fg, "flags": row["flags"],
                "risk_cache": {"mint": ma, "freeze": fa}, "concentration": {"available": False},
                "smart_money": [], "recent_trades": [], "social_feed": [], "callouts": [], "lp_events": [],
                "large_lp_pull": False, "dev_history": None,
                "order_book": {"available": False, "note": "No data: no order book in the public extract"},
                "trollbox": {"enabled": False, "note": "Chat is not part of the public extract"},
                "stats": {"source": "public pool API", "as_of": int(self.last_ok or 0) or None,
                          "tiles": [{"k": "Market Cap", "v": row["mcap_usd"], "fmt": "usd"},
                                    {"k": "Volume 24h", "v": row["vol_24h"], "fmt": "usd"}]},
                "updated": int(time.time())}

    def chart(self, mint, tf, agg, limit):
        if tf not in ("minute", "hour", "day"):
            return {"ok": False, "error": "timeframe not available from the free source", "candles": []}
        pool, _ = self._pool_for(mint)
        if not pool:
            return {"ok": False, "error": "No data: no public pool for this mint", "candles": []}
        d = self._get(f"{GT_BASE}/networks/solana/pools/{pool}/ohlcv/{tf}?aggregate={agg}&limit={max(1, min(limit, 1000))}"
                      f"&currency=usd&token=base", ttl=60)
        try:
            lst = d["data"]["attributes"]["ohlcv_list"]
        except Exception:
            return {"ok": False, "error": "No data: candle source unavailable", "candles": []}
        cs = sorted(({"time": int(r[0]), "open": r[1], "high": r[2], "low": r[3], "close": r[4], "volume": r[5]}
                     for r in lst), key=lambda c: c["time"])
        return {"ok": bool(cs), "mint": mint, "network": "solana", "candles": cs, "count": len(cs),
                "source": "public pool API", "pool": pool, "updated": int(time.time())}

    def quote(self, mint, side, size_sol, pct):
        if not B58.match(mint or ""):
            return {"ok": False, "error": "No quote route"}
        if side != "buy":
            return {"ok": False, "error": "Sell preview needs a position; this build holds none"}
        lamports = int(max(0.01, min(float(size_sol or 1), 200)) * 1e9)
        url = (f"{QUOTE_BASE}?inputMint={SOL_MINT}&outputMint={mint}&amount={lamports}&slippageBps=300")
        d = self._get(url, ttl=20)
        if not d or not d.get("outAmount"):
            return {"ok": False, "error": "No quote route"}
        return {"ok": True, "side": "buy", "size_sol": lamports / 1e9, "out_amount_raw": d.get("outAmount"),
                "price_impact_pct": d.get("priceImpactPct"), "slippage_bps": 300, "fee_bps": None,
                "source": "public quote API (preview only)", "quote_only": True}

    def status(self):
        now = time.time()
        if not self.last_ok:
            return {"feed": "down", "age_s": None, "last_graded": None}
        age = int(now - self.last_ok)
        return {"feed": "live" if age < 75 else "stale", "age_s": age, "last_graded": int(self.last_ok)}


# ── HTTP ─────────────────────────────────────────────────────────────────────────────────────
class App:
    def __init__(self, mode):
        self.mode = mode
        self.fx = FixtureData()
        self.free = FreeData(self.fx) if mode == "free" else None
        self.src = self.free or self.fx
        self.markets = MK.MarketLanes(mode)

    def attach_perp(self, body):
        if not isinstance(body, dict) or not body.get("ok"):
            return body
        out = dict(body)
        card = out.get("card") or {}
        out["perp"] = self.markets.perp_strip(card.get("symbol"))
        return out

    def status(self):
        base = {"model": MODEL, "build": BUILD or None, "server_ts": int(time.time()), "mode": self.mode,
                "trading": False, "execution_adapter": "disabled", "markets": "quote-only",
                "wallet_cluster": "devnet",
                "onchain": "devnet" if self.fx.devnet.doc else None}
        if self.mode == "fixture":
            base.update(feed="fixture", age_s=int(time.time() - self.fx.graded_at), last_graded=self.fx.graded_at,
                        mode_note="DEMO · FIXTURE DATA: synthetic tokens and wallets, not market data · "
                                  "quotes only, trading disabled")
        else:
            base.update(self.free.status())
            base["mode_note"] = ("FREE PUBLIC DATA · token stats and candles from public APIs · wallet grades "
                                 "use the fixture tape · quotes only, trading disabled")
        return base


def page(name):
    with open(os.path.join(WEB, name), "rb") as fh:
        return fh.read()


CTYPES = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8",
          ".png": "image/png", ".woff2": "font/woff2", ".txt": "text/plain; charset=utf-8", ".json": "application/json"}
CSP = ("default-src 'self'; img-src 'self' https: data:; style-src 'self' 'unsafe-inline'; "
       "script-src 'self' 'unsafe-inline'; font-src 'self'; connect-src 'self'; frame-ancestors 'none'; "
       "base-uri 'none'; form-action 'none'")


def make_handler(app):
    class H(BaseHTTPRequestHandler):
        server_version = "degenos-extract"
        sys_version = ""

        def log_message(self, fmt, *a):
            if os.environ.get("DEGENOS_ACCESS_LOG"):
                log(self.address_string(), fmt % a)

        def _send(self, code, body, ctype="application/json", cache="no-store"):
            if isinstance(body, (dict, list)):
                body = json.dumps(body, separators=(",", ":")).encode()
            elif isinstance(body, str):
                body = body.encode()
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", cache)
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Content-Security-Policy", CSP)
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)

        def do_HEAD(self):
            self.do_GET()

        def do_POST(self):
            self._send(405, {"ok": False, "error": "read-only server"})

        do_PUT = do_DELETE = do_PATCH = do_POST

        def do_GET(self):
            u = urllib.parse.urlsplit(self.path)
            q = dict(urllib.parse.parse_qsl(u.query))
            p = u.path.rstrip("/") or "/"
            try:
                return self.route(p, q)
            except Exception as e:                  # never leak a traceback to the browser
                log("handler error", p, type(e).__name__, e)
                return self._send(500, {"ok": False, "error": "internal error"})

        def route(self, p, q):
            src = app.src
            if p in ("/", "/terminal"):
                return self._send(200, page("terminal.html"), CTYPES[".html"])
            if p == "/grades" or p.startswith("/cockpit/wallet/"):
                return self._send(200, page("grades.html"), CTYPES[".html"])
            if p == "/healthz":
                return self._send(200, {"ok": True, "mode": app.mode})
            if p.startswith("/cockpit/static/"):
                rel = os.path.normpath(p[len("/cockpit/static/"):])
                full = os.path.join(WEB, "static", rel)
                if rel.startswith("..") or not os.path.isfile(full):
                    return self._send(404, {"ok": False, "error": "not found"})
                with open(full, "rb") as fh:
                    return self._send(200, fh.read(), CTYPES.get(os.path.splitext(full)[1], "application/octet-stream"),
                                      cache="public, max-age=300")
            if p == "/cockpit/api/status":
                return self._send(200, app.status())
            if p == "/cockpit/api/genesis":
                return self._send(200, src.genesis())
            if p == "/cockpit/api/terminal/ticker":
                return self._send(200, src.ticker())
            if p == "/cockpit/api/terminal/references":
                return self._send(200, {"ok": True, "tokens": []})
            m = re.match(r"^/cockpit/api/terminal/token/([^/]+)$", p)
            if m:
                return self._send(200, app.attach_perp(src.token(urllib.parse.unquote(m.group(1)))))
            if p == "/cockpit/api/markets/perps":
                return self._send(200, app.markets.perps_view())
            if p == "/cockpit/api/markets/events":
                return self._send(200, app.markets.events_view())
            if p == "/cockpit/api/markets/quote":
                return self._send(200, app.markets.quote(q.get("kind", ""), q.get("id", "")))
            m = re.match(r"^/cockpit/api/chart/([^/]+)(/markers|/network)?$", p)
            if m:
                mint, sub = urllib.parse.unquote(m.group(1)), m.group(2)
                if sub == "/network":
                    return self._send(200, {"ok": True, "mint": mint, "network": "solana" if B58.match(mint) else None})
                if sub == "/markers":
                    if app.mode == "fixture":
                        return self._send(200, app.fx.markers(mint, int(q.get("limit") or 250)))
                    return self._send(200, {"ok": True, "mint": mint, "markers": [], "callers": [], "lp_events": [],
                                            "tracked_fills": 0, "tracked_wallets": 0, "fills_source": "none in free mode",
                                            "note": "No tracked-wallet tape in free mode"})
                return self._send(200, src.chart(mint, q.get("tf", "hour"), int(q.get("agg") or 1),
                                                 int(q.get("limit") or 300)))
            if p == "/cockpit/api/trade/quote":
                mint, side = q.get("mint", ""), q.get("side", "buy")
                if app.mode == "fixture":
                    return self._send(200, app.fx.quote(mint, side, q.get("size_usd"), q.get("pct")))
                return self._send(200, app.free.quote(mint, side, q.get("size_sol"), q.get("pct")))
            if p == "/cockpit/api/devnet/balance":
                # Cluster is fixed inside sol_balance. Query flags cannot retarget it.
                try:
                    return self._send(200, DEVNET.sol_balance(q.get("address") or ""))
                except ValueError:
                    return self._send(400, {"ok": False, "cluster": "devnet", "error": "bad address",
                                            "lamports": None, "sol": None, "quote_only": True, "trading": False})
            if p == "/cockpit/api/onchain":
                return self._send(200, app.fx.devnet.summary(check=True))
            if p == "/cockpit/api/grades":
                return self._send(200, app.fx.grades_list())
            m = re.match(r"^/cockpit/api/wallet/([^/]+)$", p)
            if m:
                return self._send(200, app.fx.wallet(urllib.parse.unquote(m.group(1))))
            return self._send(404, {"ok": False, "error": "not found"})

    return H


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--host", default=os.environ.get("DEGENOS_HOST", "127.0.0.1"))
    ap.add_argument("--port", type=int, default=int(os.environ.get("DEGENOS_PORT", "8794")))
    ap.add_argument("--mode", choices=("fixture", "free"), default=os.environ.get("DEGENOS_MODE", "fixture"))
    a = ap.parse_args(argv)
    app = App(a.mode)
    srv = ThreadingHTTPServer((a.host, a.port), make_handler(app))
    log(f"degenOS terminal extract on http://{a.host}:{a.port}/terminal (mode={a.mode}, trading disabled)")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
