#!/usr/bin/env python3
"""Copier-expectancy grader v2 (public extract).

Grades a wallet on whether COPYING it, after a realistic detection delay and after a $500 round-trip
haircut, would have made the copier money. It does not grade the wallet's own P&L. Pure Python,
offline, zero API calls: every price comes from OTHER wallets' fills already on the tape.

This file is extracted from the private degenOS tree with paths made configurable and the private
registry / paper-book side effects removed. The grading math is unchanged.

v2 fixes five defects found in an internal quant audit of v1 (see grader/README.md):
  1. Copy delay. Entry is the first OTHER-wallet fill at >= block_ts + max(+2m floor, measured
     median lag). A +5m conservative grade (copier_exp_5m) is computed alongside it. v1 entered
     at the wallet's own fill, which assumes zero delay.
  2. No look-ahead. Only fills at or before `as_of` are read. The forward mark comes only from
     OTHER wallets' fills inside [entry+6h +/- 90m]. The wallet's own buys AND sells are excluded,
     there is no fallback to fills after the window, and buys that have not matured
     (entry+6h+90m > as_of) are skipped.
  3. $500 round-trip impact haircut. Each return is netted for the measured $500 RT cost (a
     route quote) when it is known, else a conservative 10% fallback, plus a modeled platform fee
     (fee_config.py, 0.75%) + a fixed 0.0035 SOL priority fee + tip per side.
  4. Probation gate. A wallet leaves probation only with n >= 15 graded copies over >= 5 unique
     tokens in the rolling 30-day window. The trust gate is computed over cleared wallets only,
     and every positive use goes through eligible(), which requires trusted().
  5. Automatic demotion. demote_reason() flags a negative trailing-10 copy expectancy or a cold
     streak.

  python3 grader/copier_expectancy.py            # grade the tape in $DEGENOS_DATA_DIR (as of now)
  python3 grader/copier_expectancy.py line       # one-line summary
"""
import json, os, sys, time, statistics
sys.path.insert(0, os.path.dirname(__file__))

BOT = os.environ.get("DEGENOS_DATA_DIR") or os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "data")
REG = f"{BOT}/output/wallet_registry.json"
OUT = f"{BOT}/output/wallet_copier_expectancy.jsonl"
TRUST_OUT = f"{BOT}/output/wallet_ce_trust.json"
TAPE = f"{BOT}/output/wallet_tape.jsonl"
LAG_FILE = f"{BOT}/output/copy_lag.json"
RISK_CACHE = f"{BOT}/output/token_risk_cache.json"

GRADER_VERSION = "ce-v2-2026-11-25"
SEP_MARGIN = 0.05        # real must beat the shuffled-label null by this (sol_sm_grader doctrine)
TRUST_MIN_CLEARED = 10   # and enough independently-graded wallets to mean anything
HORIZON_H = 6            # copier hold horizon (≈ our swing/time-stop)
MIN_BUYS = 4             # min graded copies to emit a row at all (display); probation needs far more
TOL_MIN = 90             # forward mark window: entry + HORIZON_H ± TOL_MIN
DEAD_RET = -0.85         # kept for back-compat consumers; v2 never imputes it (see grader/README.md)

# defect 1 — copy delay
DELAY_FLOOR_S = 120              # +2m: fastest realistic detect→sign→land
DELAY_CONSERVATIVE_S = 300       # +5m: conservative grade (copier_exp_5m)
LAG_MIN_SAMPLES = 20             # measured lag only counts with this many receipts
ENTRY_TOL_S = 30 * 60            # a copier must find a fill within 30 min of the delay, else "uncopyable"
# defect 3 — $500 round-trip haircut
RT_SIZE_USD = 500
RT_FALLBACK_PCT = 10.0           # unknown RT → unknown-liquidity (<$50k) assumption, 5% each way
# Fees per side, ON TOP of the round trip. The measured RT (token_risk.rt_cost: Jupiter quote
# SOL→token→SOL, outAmount) already includes AMM pool/LP fees and price impact, so pool fees are NOT
# counted here (D3: no double count). What a Jupiter quote does not include, and this covers:
#  - platform fee: the rate the execution path actually sends as platformFeeBps
#    (grader/fee_config.py, 75 bps modeled default).
#    Not added again when the measured quote already carried platformFeeBps.
#  - priority fee + Jito tip: a FIXED 0.0035 SOL per side, converted at the SOL price,
#    so small copies are not undercharged by a percentage.
def _platform_fee_pct_src():
    """(platform fee %, "fee_config" | "fallback"); warns on stderr when falling back."""
    try:
        import fee_config
        return fee_config.platform_fee_pct()
    except Exception as e:
        print(f"[fee] WARNING: fee_config unavailable ({type(e).__name__}: {e}); using fallback 0.75%",
              file=sys.stderr)
        return 0.75, "fallback"


PLATFORM_FEE_PCT, FEE_SOURCE = _platform_fee_pct_src()
PLATFORM_FEE_LABEL = "modeled platform fee %g%%" % PLATFORM_FEE_PCT   # on rows and grade receipts
PRIORITY_TIP_SOL = 0.0035        # per side
SOL_USD_FALLBACK = 250.0         # no SOL price → assume a HIGH one, so the fixed SOL fee is not undercharged
SOL_PRICE_MAX_AGE_S = 6 * 3600   # cached price (token_risk_cache rt.sol_usd) older than this is ignored
FEE_PCT = PLATFORM_FEE_PCT + PRIORITY_TIP_SOL * SOL_USD_FALLBACK / RT_SIZE_USD * 100   # per side at $500, display only
RT_UNCOPYABLE_PCT = 50.0         # a measured RT above this = the copy cannot realistically be taken
MIN_RT_MEASURED_SHARE = 0.5      # eligible() needs >= 50% of graded copies on a measured RT (D3)
COVERAGE_THIN_SHARE = 0.25       # DEAD ruling: unmarked > 25% of copyable buys = "coverage too thin"
COVERAGE_THIN = "coverage too thin"
MAX_UNMARKED_SHARE = 0.20        # D2 fail-closed: unmarked buys / (graded + unmarked) must be <= 20%
STRESS_IMPUTE = -0.85            # D2 stress grade: unmarked buys imputed at -85%, median must stay > 0
# D1: until 20+ real receipts exist, the copy delay defaults to this measured-elsewhere prior
# (462 s). COPY_DELAY_MEDIAN_S env overrides it.
COPY_DELAY_DEFAULT_S = 462
# defect 4 — probation
PROBATION_MIN_N = 15
PROBATION_MIN_TOKENS = 5
WINDOW_DAYS = 30
SMART_WINDOW_S = 14 * 86400      # n_14d for wallet_tags' Smart rule
# eligible() thresholds (positive use)
ELIGIBLE_CE = 0.05
# defect 5 — demotion
DEMOTE_TRAIL_N = 10


def _price(f):
    t = f.get("tokens") or 0
    return ((f.get("sol") or 0) / t) if t else 0.0


# ── defect 1: delay ─────────────────────────────────────────────────────────────────────────────
def measured_lag_s(tape_path=None, lag_file=None, min_samples=LAG_MIN_SAMPLES, tail_bytes=8 * 1024 * 1024):
    """(median detection lag in seconds, source) or (None, "none").
    Order: COPY_DELAY_MEDIAN_S env (a measured number someone pinned) → copy_lag.json
    {median_s, n} → tape rows that carry a receipt time (recv_ts / ingested_ts) next to block ts →
    COPY_DELAY_DEFAULT_S (462 s prior, D1) until there are >= min_samples real receipts."""
    env = (os.environ.get("COPY_DELAY_MEDIAN_S") or "").strip()
    if env:
        try:
            return max(0, int(float(env))), "env"
        except ValueError:
            pass
    try:
        d = json.load(open(lag_file or LAG_FILE))
        if int(d.get("n") or 0) >= min_samples and d.get("median_s") is not None:
            return max(0, int(d["median_s"])), "copy_lag.json"
    except Exception:
        pass
    lags = []
    try:
        with open(tape_path or TAPE, "rb") as fh:
            fh.seek(0, os.SEEK_END); size = fh.tell(); fh.seek(max(0, size - tail_bytes))
            if size > tail_bytes:
                fh.readline()
            for raw in fh:
                try:
                    r = json.loads(raw)
                except ValueError:
                    continue
                rt = r.get("recv_ts") or r.get("ingested_ts")
                if rt and r.get("ts") and rt >= r["ts"]:
                    lags.append(rt - r["ts"])
    except OSError:
        pass
    if len(lags) >= min_samples:
        return int(statistics.median(lags)), "tape recv_ts"
    return COPY_DELAY_DEFAULT_S, "default prior (<%d receipts)" % min_samples


def delays(lag=None):
    """(primary delay, conservative delay) in seconds — floors never undercut the measured lag."""
    lag = lag or 0
    return max(DELAY_FLOOR_S, lag), max(DELAY_CONSERVATIVE_S, lag)


def copier_entry(mint_fills, addr, t_signal, as_of):
    """First OTHER-wallet fill on the mint at/after t_signal (= block ts + delay), within
    ENTRY_TOL_S and not after as_of → (price, ts) or None (uncopyable at our latency)."""
    hi = min(t_signal + ENTRY_TOL_S, as_of)
    for f in mint_fills:
        ts = f.get("ts") or 0
        if ts < t_signal:
            continue
        if ts > hi:
            break
        if f.get("addr") == addr:
            continue
        px = _price(f)
        if px > 0:
            return px, ts
    return None


# ── defect 2: no look-ahead ─────────────────────────────────────────────────────────────────────
def forward_mark(mint_fills, addr, entry_ts, as_of):
    """Strict mark at entry_ts + HORIZON_H. Returns (price, status) with status in
    ok | stale | unmarked | immature. Only OTHER wallets' fills, only ts <= as_of, never beyond
    target + TOL. 'stale' = no fill inside the window, so the last other-wallet price between entry
    and the window end is used (information available at the mark time, flagged low quality)."""
    target = entry_ts + HORIZON_H * 3600
    lo, hi = target - TOL_MIN * 60, target + TOL_MIN * 60
    if hi > as_of:
        return None, "immature"
    others = [f for f in mint_fills if f.get("addr") != addr and _price(f) > 0
              and entry_ts < (f.get("ts") or 0) <= hi]
    win = [f for f in others if (f.get("ts") or 0) >= lo]
    if win:
        pool = sorted(win, key=lambda f: abs((f.get("ts") or 0) - target))[:3]
        return statistics.median(_price(f) for f in pool), "ok"
    if others:
        return _price(max(others, key=lambda f: f.get("ts") or 0)), "stale"
    return None, "unmarked"


def _forward(fills_sorted, ts0, t_target, exclude_addr=None, as_of=None):
    """DEPRECATED v1 signature, kept only for entity_grade.py (which unpacks two values). Now routed
    through the strict forward_mark(): no far-future fallback, no own fills. Returns (price, dead);
    v2 never imputes a death, so dead is always False and an unmarked buy returns (None, False)."""
    px, _st = forward_mark(fills_sorted, exclude_addr, t_target - HORIZON_H * 3600,
                           int(as_of if as_of is not None else time.time()))
    return px, False


# ── defect 3: $500 round-trip haircut ───────────────────────────────────────────────────────────
def _rt_map(path=None):
    """{mint: rt_pct} from token_risk_cache; a quote that already carried platformFeeBps maps to
    {"rt": pct, "platform_fee_included": True} so the platform fee is not added twice."""
    try:
        d = json.load(open(path or RISK_CACHE))
    except Exception:
        return {}
    out = {}
    items = d.items() if isinstance(d, dict) else []
    for mint, row in items:
        q = (row or {}).get("rt") if isinstance(row, dict) else None
        if isinstance(q, dict) and q.get("status") == "ok" and q.get("rt_cost_pct") is not None:
            try:
                v = max(0.0, float(q["rt_cost_pct"]))
            except (TypeError, ValueError):
                continue
            fee_in = q.get("platform_fee_bps") or q.get("platformFeeBps")
            try:
                fee_in = int(fee_in or 0) > 0
            except (TypeError, ValueError):
                fee_in = False
            out[mint] = {"rt": v, "platform_fee_included": True} if fee_in else v
    return out


def _rt_parts(v):
    """rt_map value → (rt_pct or None, platform_fee_included)."""
    if isinstance(v, dict):
        return v.get("rt"), bool(v.get("platform_fee_included"))
    return v, False


def sol_usd_price(path=None, now=None):
    """(SOL/USD, source). order (Nov 25): the freshest cached RT-quote price (token_risk_cache
    rt.sol_usd, written with each live Jupiter quote) if <= 6h old → SOL_USD setting → $250.
    The cache goes first because a stale SOL_USD setting would undercharge the fixed SOL fee if SOL rises."""
    now = int(now if now is not None else time.time())
    best = None
    try:
        d = json.load(open(path or RISK_CACHE))
        for row in (d.values() if isinstance(d, dict) else []):
            q = row.get("rt") if isinstance(row, dict) else None
            if not isinstance(q, dict):
                continue
            try:
                v, ts = float(q.get("sol_usd") or 0), int(q.get("ts") or 0)
            except (TypeError, ValueError):
                continue
            if v > 0 and now - ts <= SOL_PRICE_MAX_AGE_S and (best is None or ts > best[1]):
                best = (v, ts)
    except Exception:
        pass
    if best:
        return best[0], "token_risk_cache"
    env = (os.environ.get("SOL_USD") or "").strip()
    if env:
        try:
            v = float(env)
            if v > 0:
                return v, "env"
        except ValueError:
            pass
    return SOL_USD_FALLBACK, "fallback"


def side_fee_pct(size_usd=RT_SIZE_USD, sol_usd=None, platform_fee_included=False):
    """Per-side cost on top of the RT: platform fee (unless the quote already carried it) plus the
    fixed priority+tip in SOL, as a % of the copy size."""
    sp = sol_usd if (sol_usd and sol_usd > 0) else SOL_USD_FALLBACK
    size = max(float(size_usd or 0), 1.0)
    pct = (0.0 if platform_fee_included else PLATFORM_FEE_PCT) + PRIORITY_TIP_SOL * sp / size * 100
    return min(pct, 100.0)


def net_return(gross, rt_pct=None, size_usd=RT_SIZE_USD, sol_usd=None, platform_fee_included=False):
    """Gross copier return → net of the round trip (measured or 10% fallback) and both sides' fees.
    The fallback RT never includes a platform fee, so it is always added there."""
    rt = RT_FALLBACK_PCT if rt_pct is None else rt_pct
    fee = side_fee_pct(size_usd, sol_usd, platform_fee_included and rt_pct is not None)
    return (1 + gross) * (1 - min(rt, 100.0) / 100) * (1 - fee / 100) ** 2 - 1


# ── grading ─────────────────────────────────────────────────────────────────────────────────────
class TapeSource:
    """Range reads over the JSONL tape (one fill per line: addr, mint, side, sol, tokens, ts).
    No newest-N truncation. The private build reads a SQLite index with the same interface."""
    def __init__(self, path=None):
        self.path = path or TAPE
        self._rows = None

    def _load(self):
        if self._rows is None:
            rows = []
            try:
                with open(self.path, encoding="utf-8") as fh:
                    for raw in fh:
                        try:
                            rows.append(json.loads(raw))
                        except ValueError:
                            continue
            except OSError:
                pass
            rows.sort(key=lambda f: f.get("ts") or 0)
            self._rows, self._by_addr, self._by_mint = rows, {}, {}
            for f in rows:
                self._by_addr.setdefault(f.get("addr"), []).append(f)
                self._by_mint.setdefault(f.get("mint"), []).append(f)

    def by_addr(self, addr, t0, t1):
        self._load()
        return [f for f in self._by_addr.get(addr, []) if t0 <= (f.get("ts") or 0) <= t1]

    def by_mint(self, mint, t0, t1):
        self._load()
        return [f for f in self._by_mint.get(mint, []) if t0 <= (f.get("ts") or 0) <= t1]


def wilson_interval(k, n, z=1.96):
    """95% Wilson score interval for k successes in n → (lo, hi); (0, 1) when n == 0."""
    if n <= 0:
        return 0.0, 1.0
    p = k / n
    den = 1 + z * z / n
    c = (p + z * z / (2 * n)) / den
    h = z * ((p * (1 - p) / n + z * z / (4 * n * n)) ** 0.5) / den
    return max(0.0, c - h), min(1.0, c + h)


FALLBACK_DEPENDENT = "fallback-dependent, not publishable"


def hit_rates(recs):
    """(Nov 25): every hit-rate two ways, with and without the 10%-fallback-RT trades. If the
    measured-only rate falls outside the Wilson interval of the all-trades rate, the result depends on
    fallback trades → not publishable, and eligible()/promotion fail closed."""
    n = len(recs)
    k = sum(1 for r in recs if r["net"] > 0)
    meas = [r for r in recs if r.get("rt_measured")]
    km = sum(1 for r in meas if r["net"] > 0)
    lo, hi = wilson_interval(k, n)
    wr = k / n if n else None
    wr_m = km / len(meas) if meas else None
    n_fb = n - len(meas)
    if n_fb == 0:
        dep = False
    elif wr_m is None:
        dep = True                                  # nothing measured to check against
    else:
        dep = not (lo <= wr_m <= hi)
    return {
        "copier_wr": round(wr, 2) if wr is not None else None,
        "copier_wr_ex_fallback": round(wr_m, 2) if wr_m is not None else None,
        "n_fallback_rt": n_fb,
        "copier_wr_wilson": [round(lo, 3), round(hi, 3)],
        "fallback_dependent": dep,
        "publishable": not dep,
        "publish_note": FALLBACK_DEPENDENT if dep else None,
    }


def grade_wallet(addr, buys, mint_fills_fn, as_of, lag=None, rt_map=None, sol_usd=None):
    """Grade one wallet from its buys (ts <= as_of). Returns (row_without_label, net_returns_desc)."""
    d1, d5 = delays(lag)
    rt_map = rt_map or {}
    recs = []
    c = {"uncopyable": 0, "unmarked": 0, "immature": 0, "lowq": 0, "rt_uncopyable": 0}
    holds = []
    for b in sorted(buys, key=lambda x: -(x.get("ts") or 0)):
        mint, ts0 = b.get("mint"), b.get("ts") or 0
        if not (mint and ts0) or ts0 > as_of:
            continue
        mf = mint_fills_fn(mint)
        e1 = copier_entry(mf, addr, ts0 + d1, as_of)
        if not e1:
            c["uncopyable"] += 1
            continue
        fp1, st1 = forward_mark(mf, addr, e1[1], as_of)
        if st1 == "immature":
            c["immature"] += 1
            continue
        if fp1 is None:
            c["unmarked"] += 1
            continue
        if st1 == "stale":
            c["lowq"] += 1
        rt, fee_in = _rt_parts(rt_map.get(mint))
        if rt is not None and rt > RT_UNCOPYABLE_PCT:     # D3: a >50% round trip cannot be copied
            c["uncopyable"] += 1
            c["rt_uncopyable"] += 1
            continue
        g1 = min(fp1 / e1[0] - 1, 10.0)
        r5 = None
        e5 = copier_entry(mf, addr, ts0 + d5, as_of)
        if e5:
            fp5, st5 = forward_mark(mf, addr, e5[1], as_of)
            if fp5 is not None:
                r5 = net_return(min(fp5 / e5[0] - 1, 10.0), rt, sol_usd=sol_usd, platform_fee_included=fee_in)
        recs.append({"ts": ts0, "mint": mint, "gross": g1, "net5": r5, "rt_measured": rt is not None,
                     "fee_modeled": not fee_in,
                     "net": net_return(g1, rt, sol_usd=sol_usd, platform_fee_included=fee_in)})
        sells = [f for f in mf if f.get("addr") == addr and f.get("side") == "sell" and ts0 < (f.get("ts") or 0) <= as_of]
        if sells:
            holds.append((min(s["ts"] for s in sells) - ts0) / 60)
    nets = [r["net"] for r in recs]
    if len(nets) < MIN_BUYS:
        return None, nets
    nets5 = [r["net5"] for r in recs if r["net5"] is not None]
    tokens = {r["mint"] for r in recs}
    trail = nets[:DEMOTE_TRAIL_N]
    cold = False
    if len(nets) >= 12:
        recent = statistics.median(nets[:8]); older = statistics.median(nets[8:])
        cold = recent <= 0 and recent < older - 0.1
    row = {
        "addr": addr, "grader_version": GRADER_VERSION, "ts": int(as_of),
        "copier_exp": round(statistics.median(nets), 4),
        "copier_exp_5m": round(statistics.median(nets5), 4) if nets5 else None,
        "copier_mean": round(statistics.mean(nets), 4),
        **hit_rates(recs),
        "gross_exp": round(statistics.median(r["gross"] for r in recs), 4),
        "n": len(nets), "n_14d": sum(1 for r in recs if as_of - r["ts"] <= SMART_WINDOW_S),
        "unique_tokens": len(tokens),
        "n_lowq_marks": c["lowq"], "n_unmarked": c["unmarked"], "n_uncopyable": c["uncopyable"],
        "n_rt_uncopyable": c["rt_uncopyable"],
        # D2: both shown on the row, both fail-closed gates in passes_probation()/eligible()
        "unmarked_share": round(c["unmarked"] / (len(nets) + c["unmarked"]), 3),
        "copier_exp_stress": round(statistics.median(nets + [STRESS_IMPUTE] * c["unmarked"]), 4),
        "coverage_note": COVERAGE_THIN if c["unmarked"] / (len(nets) + c["unmarked"]) > COVERAGE_THIN_SHARE else None,
        "n_immature": c["immature"],
        "delay_s": d1, "delay_cons_s": d5,
        "sol_usd": round(sol_usd, 2) if sol_usd else None,
        "fee_side_pct": round(side_fee_pct(RT_SIZE_USD, sol_usd), 3),
        "platform_fee_note": PLATFORM_FEE_LABEL if any(r["fee_modeled"] for r in recs) else None,
        "fee_source": FEE_SOURCE,
        "rt_measured_share": round(sum(1 for r in recs if r["mint"] in rt_map) / len(recs), 2),
        "dist_min": round(statistics.median(holds)) if holds else None,
        "cold": cold,
        "trail10": round(statistics.mean(trail), 4) if len(trail) >= DEMOTE_TRAIL_N else None,
    }
    row["probation_passed"] = passes_probation(row)
    row["demote_reason"] = demote_reason(row)
    return row, nets


def passes_probation(row):
    """n >= 15 over >= 5 tokens, plus the D2 fail-closed gates: unmarked share <= 20% and the stress
    grade (unmarked imputed at -85%) > 0. A row missing either number fails."""
    if not row or int(row.get("n") or 0) < PROBATION_MIN_N \
            or int(row.get("unique_tokens") or 0) < PROBATION_MIN_TOKENS:
        return False
    us, stress = row.get("unmarked_share"), row.get("copier_exp_stress")
    if us is None or stress is None:
        return False
    return us <= MAX_UNMARKED_SHARE and stress > 0


def demote_reason(row, fingerprint=None):
    """Why a graded wallet should lose its boost right now, or None."""
    if not row:
        return None
    if fingerprint and fingerprint.get("veto"):
        return "exit-fingerprint toxic"
    t = row.get("trail10")
    if t is not None and t < 0:
        return f"trailing-{DEMOTE_TRAIL_N} copy expectancy {t:+.1%}"
    if row.get("cold"):
        return "cold (recent copies decayed)"
    return None


def build(as_of=None, source=None, write=True, lag=None, rt_map=None, sol_usd=None):
    """Re-grade every wallet in the registry file as of `as_of` (default now). Only tape rows with
    ts <= as_of are ever read. Returns rows (best first)."""
    as_of = int(as_of if as_of is not None else time.time())
    src = source or TapeSource()
    try:
        reg = json.load(open(REG))
    except Exception:
        reg = {}
    targets = dict(reg)
    if lag is None:
        lag, lag_src = measured_lag_s()
    else:
        lag_src = "arg"
    rt_map = _rt_map() if rt_map is None else rt_map
    sol_px, sol_src = sol_usd_price(now=as_of) if sol_usd is None else (sol_usd, "arg")
    t0 = as_of - WINDOW_DAYS * 86400
    t_hi_mint = as_of                                      # strict: nothing after as_of
    mint_cache = {}

    def mint_fills(m):
        if m not in mint_cache:
            rows = [f for f in src.by_mint(m, t0, t_hi_mint) if (f.get("ts") or 0) <= as_of]
            mint_cache[m] = sorted(rows, key=lambda x: x.get("ts") or 0)
        return mint_cache[m]

    rows, cleared = [], {}
    for addr, v in targets.items():
        try:
            fills = [f for f in src.by_addr(addr, t0, as_of) if (f.get("ts") or 0) <= as_of]
        except Exception:
            continue
        buys = [f for f in fills if f.get("side") == "buy"]
        row, nets = grade_wallet(addr, buys, mint_fills, as_of, lag=lag, rt_map=rt_map, sol_usd=sol_px)
        if not row:
            continue
        row["label"] = (v or {}).get("label")
        row["lag_source"] = lag_src
        row["sol_usd_source"] = sol_src
        rows.append(row)
        if row["probation_passed"]:
            cleared[addr] = nets
    rows.sort(key=lambda x: -x["copier_exp"])
    if write:
        _write_trust(cleared)
        os.makedirs(os.path.dirname(OUT), exist_ok=True)
        tmp = OUT + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            fh.write("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows))
        os.replace(tmp, OUT)
        _CACHE.update(ts=0, data=None)
    return rows

def _write_trust(rets_by_wallet, n_iter=300, path=None):
    """Trust gate v2 (2026-07-25, WS-4 grader diagnosis). The v1 gate compared median-of-per-
    wallet-means to a pooled-mean null — a POPULATION-SHAPE metric (= corr(activity,expectancy))
    that reads MORE negative the truer the thesis is (winners are the high-n wallets). Not a
    skill test. This gate asks the product-shaped question: do the TOP-GRADED wallets (the ones
    you actually copy) beat what random selection would produce? Rigorous shuffled-LABEL
    permutation: reassign the pooled per-buy returns across wallets preserving each wallet's n,
    re-select the top decile, take its mean; repeat. Real must clear the 95th percentile of that
    null (empirical p<0.05) AND be positive, over >=TRUST_MIN_CLEARED wallets. Also publishes the
    top-decile expectancy with a bootstrap 90% CI — the CI-forward number for the public claim."""
    import random, time as _t
    cleared = {a: r for a, r in rets_by_wallet.items() if len(r) >= MIN_BUYS}
    trust = {"built_ts": int(_t.time()), "cleared": len(cleared),
             "gate": "top-decile-selection-permutation", "grader_version": GRADER_VERSION,
             "cleared_rule": f"n>={PROBATION_MIN_N} & unique_tokens>={PROBATION_MIN_TOKENS} (net of delay + $500 RT)"}
    if len(cleared) < max(10, TRUST_MIN_CLEARED):
        trust.update(trusted=False,
                     reason=f"only {len(cleared)} cleared wallets — too few to select a decile")
    else:
        addrs = list(cleared)
        means = {a: statistics.mean(cleared[a]) for a in addrs}
        sizes = [len(cleared[a]) for a in addrs]
        k = max(1, len(addrs) // 10)
        real_stat = statistics.mean(sorted(means.values(), reverse=True)[:k])
        pool = [x for a in addrs for x in cleared[a]]
        null = []
        for i in range(n_iter):
            rng = random.Random(3000 + i); q = pool[:]; rng.shuffle(q)
            wm, idx = [], 0
            for n in sizes:
                wm.append(statistics.mean(q[idx:idx + n])); idx += n
            null.append(statistics.mean(sorted(wm, reverse=True)[:k]))
        null.sort()
        p95 = null[int(0.95 * len(null))]
        emp_p = (sum(1 for x in null if x >= real_stat) + 1) / (n_iter + 1)
        nmean = statistics.mean(null); nsd = statistics.pstdev(null) or 1e-9
        z = (real_stat - nmean) / nsd
        # bootstrap 90% CI on the top-decile expectancy (resample the top-k wallets' pooled returns)
        top_addrs = sorted(addrs, key=lambda a: means[a], reverse=True)[:k]
        top_pool = [x for a in top_addrs for x in cleared[a]]
        boot = sorted(statistics.mean(random.Random(4000 + i).choice(top_pool)
                                      for _ in range(len(top_pool))) for i in range(500))
        ci_lo, ci_hi = boot[int(0.05 * len(boot))], boot[int(0.95 * len(boot))]
        # ROBUST central stat for the public claim: median of the top-decile wallet means is
        # not dominated by the capped-10x fat tail the way the mean is. Bootstrap its 90% CI
        # over the top-k wallet means (tight, defensible — this is the CI-forward number).
        top_means = sorted(means.values(), reverse=True)[:k]
        med_real = statistics.median(top_means)
        bmed = sorted(statistics.median([random.Random(5000 + i).choice(top_means)
                      for _ in range(len(top_means))]) for i in range(500))
        mci_lo, mci_hi = bmed[int(0.05 * len(bmed))], bmed[int(0.95 * len(bmed))]
        top_wr = statistics.median([sum(1 for x in cleared[a] if x > 0) / len(cleared[a])
                                    for a in top_addrs])
        ok = real_stat > p95 and real_stat > 0 and len(cleared) >= TRUST_MIN_CLEARED
        trust.update(trusted=bool(ok), top_decile_k=k,
                     top_decile_expectancy=round(real_stat, 4),          # mean (fat-tail-dominated)
                     top_decile_median_exp=round(med_real, 4),           # ROBUST — the public number
                     median_ci90_low=round(mci_lo, 4), median_ci90_high=round(mci_hi, 4),
                     top_decile_win_rate=round(top_wr, 3),
                     ci90_low=round(ci_lo, 4), ci90_high=round(ci_hi, 4),
                     null_95pct=round(p95, 4), null_mean=round(nmean, 4),
                     z=round(z, 2), empirical_p=round(emp_p, 4), n_perm=n_iter,
                     reason=(f"top-{k} graded wallets avg {real_stat:+.0%} copier-exp "
                             f"(90% CI {ci_lo:+.0%}..{ci_hi:+.0%}), beats the shuffled-label null "
                             f"95th pct {p95:+.0%} at z={z:+.1f}, p={emp_p:.3f}"
                             if ok else
                             f"top-{k} real {real_stat:+.1%} does not clear the null 95th pct {p95:+.1%}"))
    out = path or TRUST_OUT
    tmp = out + ".tmp"; json.dump(trust, open(tmp, "w"), indent=1); os.replace(tmp, out)
    return trust

def trusted():
    """Hard gate for POSITIVE grade claims (boosts / good-wallet selection / promotion / Smart).
    Only a trust file written by THIS grader version counts — the July v1 'trusted=TRUE' was
    zero-delay, zero-fee and in-sample (Oct 29 audit) and must never re-open the gate.
    Protective negatives (poison/cold/demotion vetoes) are NOT gated."""
    try:
        t = json.load(open(TRUST_OUT))
    except Exception:
        return False
    return bool(t.get("trusted")) and t.get("grader_version") == GRADER_VERSION

_CACHE = {"ts": 0, "data": None}
def load():
    now = time.time()
    if _CACHE["data"] is not None and now - _CACHE["ts"] < 300:
        return _CACHE["data"]
    out = {}
    try:
        for l in open(OUT, encoding="utf-8"):
            r = json.loads(l)
            if r.get("grader_version") == GRADER_VERSION:      # v1 rows (zero-delay) are ignored
                out[r["addr"]] = r
    except Exception:
        pass
    _CACHE.update(ts=now, data=out)
    return out

def quality_block(r):
    """D2/D3 fail-closed gates used by eligible() → reason or None."""
    us, stress = r.get("unmarked_share"), r.get("copier_exp_stress")
    if us is None or stress is None:
        return "unmarked share / stress grade missing"
    if us > COVERAGE_THIN_SHARE:                         # checked first so the note always shows
        return COVERAGE_THIN
    if us > MAX_UNMARKED_SHARE:
        return f"unmarked share {us:.0%} > {MAX_UNMARKED_SHARE:.0%}"
    if stress <= 0:
        return f"stress grade {stress:+.1%} (unmarked at {STRESS_IMPUTE:.0%})"
    rms = r.get("rt_measured_share")
    if rms is None or rms < MIN_RT_MEASURED_SHARE:
        return "measured round trip share below 50%"
    if r.get("fallback_dependent") is not False:        # missing = fail closed
        return FALLBACK_DEPENDENT
    return None


def eligible(addr, row=None):
    """The ONE positive-use gate: copyable-buy source, promotion, Smart tag.
    Requires a v2 row that passed probation (incl. unmarked share <= 20% and stress grade > 0), is not
    demoted/cold, clears +5% net at the primary delay AND is positive at the +5m conservative delay,
    rests on >= 50% measured round trips — and the population trust gate."""
    r = row if row is not None else load().get(addr)
    if not r or r.get("grader_version") != GRADER_VERSION:
        return False
    if not passes_probation(r) or r.get("cold") or demote_reason(r):
        return False
    ce, ce5 = r.get("copier_exp"), r.get("copier_exp_5m")
    if ce is None or ce < ELIGIBLE_CE or ce5 is None or ce5 <= 0:
        return False
    if quality_block(r):
        return False
    return trusted()


def multiplier(addr):
    """Grade multiplier from copier-expectancy. 0 = fade/veto (copying loses), 1.0 = neutral/unscored."""
    r = load().get(addr)
    if not r:
        return 1.0
    ce = r.get("copier_exp", 0)
    if r.get("cold") or ce <= -0.15 or demote_reason(r):
        return 0.0                      # protective veto — NOT gated (see trusted())
    if not eligible(addr, r):
        return 1.0                      # no positive tilt without probation + proven skill
    if ce >= 0.25 and (r.get("copier_wr") or 0) >= 0.4:
        return 1.5
    return 1.15

def cohort_stats(addrs):
    """(avg_ce, n_poison, n_graded) for a cohort — the gating twin of verdict_line.
    poison = cold or ce <= -15%, same rule verdict_line displays."""
    d = load()
    graded = [d[a] for a in addrs if a in d and d[a].get("copier_exp") is not None]
    if not graded:
        return None, 0, 0
    vals = [r["copier_exp"] for r in graded]
    # 2026-07-04: cold alone is NOT poison (inactivity ≠ negative expectancy) — the hard
    # gate counts only measured-negative members; verdict_line's display uses the same rule.
    pois = sum(1 for r in graded if (r.get("copier_exp") or 0) <= -0.15)
    return sum(vals) / len(vals), pois, len(graded)

def verdict_line(addrs):
    """One-line copier verdict for a cohort of wallet addrs — for inline alert stamping.
    Returns '' when no graded members. The whole thesis in one line: is this cohort one we've
    historically PROFITED copying, or a raw-leaderboard trap we lose money following?"""
    d = load()
    graded = [(a, d[a]) for a in addrs if a in d and d[a].get("copier_exp") is not None]
    if not graded:
        return ""
    vals = [r["copier_exp"] for _, r in graded]
    avg = sum(vals) / len(vals)
    pois = sum(1 for _, r in graded if r.get("cold") or (r.get("copier_exp") or 0) <= -0.15)
    pct = f"{avg * 100:+.0f}%"
    if avg <= -0.15 or pois >= (len(graded) + 1) // 2:
        return f"☠️ copier-exp {pct} · {pois}/{len(graded)} poison — historically a FADE"
    if avg >= 0.05:
        return f"✅ copier-exp {pct} — cohort we’ve profited copying"
    return f"➖ copier-exp {pct} — neutral copy history"


def line():
    d = load()
    if not d:
        return "🧬 Copier-expectancy: not built yet."
    rows = sorted(d.values(), key=lambda x: -x["copier_exp"])
    faded = sum(1 for r in rows if r.get("cold") or r.get("copier_exp", 0) <= -0.15)
    out = [f"🧬 <b>COPIER-EXPECTANCY</b> — {len(rows)} graded · {faded} faded (copying them loses):"]
    for r in rows[:6]:
        out.append(f"  {(r.get('label') or r['addr'][:6]):8} CE {r['copier_exp']*100:+.0f}% · {int(r['copier_wr']*100)}%WR" + (f" ({int(r['copier_wr_ex_fallback']*100)}% ex-fallback)" if r.get('copier_wr_ex_fallback') is not None else " (ex-fallback n/a)") + f" · n={r['n']}" + (" · ❄️ cold" if r.get("cold") else ""))
    return "\n".join(out)

if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "line":
        print(line().replace("<b>", "").replace("</b>", ""))
    else:
        t0 = time.time(); rows = build()
        lag, src = measured_lag_s()
        print(f"grader {GRADER_VERSION} · delay {delays(lag)[0]}s/+5m {delays(lag)[1]}s (lag source: {src}) · trusted={trusted()}")
        print(f"copier-expectancy: scored {len(rows)} wallets in {time.time()-t0:.0f}s")
        for r in rows[:8]:
            print(f"  {(r.get('label') or r['addr'][:8]):10} CE {r['copier_exp']*100:>+6.0f}%  WR {int(r['copier_wr']*100):>3}% (ex-fb {('%3d%%' % int(r['copier_wr_ex_fallback']*100)) if r.get('copier_wr_ex_fallback') is not None else ' n/a'})  n={r['n']:>3}{'  FALLBACK-DEPENDENT' if r.get('fallback_dependent') else ''}  dist {r.get('dist_min')}m{'  COLD' if r.get('cold') else ''}")
        if rows:
            print("  --- worst (fade/veto) ---")
            for r in sorted(rows, key=lambda x: x['copier_exp'])[:4]:
                print(f"  {(r.get('label') or r['addr'][:8]):10} CE {r['copier_exp']*100:>+6.0f}%  WR {int(r['copier_wr']*100):>3}%  n={r['n']:>3}")
