"""Read-only Solana perps and prediction-market books for the public extract.

The HTTP server already had two data modes (fixture / free) and one rule for public
data: the server fetches, caches, and fails closed to "n/a". This module is that
same rule for two books the extract did not have:

  * Perps. Velocity's keyless Data API (``GET /stats/markets``) is the source for
    mark, oracle, funding, open interest and long/short skew. When that host is
    down, a keyless perps ``market-stats`` read supplies mark and volume only.
    Funding and open interest stay null. No order or transaction route is called.
  * Event markets. Devnet accounts of the pm-AMM program, decoded here and priced
    with the same identities as ``@pm-amm/sdk/math`` (``priceFromReserves`` and
    ``L_eff = L_0·√(T−t)``). The poll path is a batched account read, the same
    shape as the kit's ``fetchMarkets``. ``market_state`` is the per-account
    summary. Nothing in this file builds, signs or sends a transaction.

Fixture mode never touches the network. Numbers are synthetic and labeled fixture.
"""
import hashlib
import json
import math
import os
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

VELOCITY_MARKETS_URL = os.environ.get(
    "DEGENOS_VELOCITY_MARKETS", "https://data.velocity.exchange/stats/markets")
JUP_PERPS_BASE = os.environ.get("DEGENOS_JUP_PERPS_BASE", "https://perps-api.jup.ag/v1").rstrip("/")
PREDICT_RPC = os.environ.get("DEGENOS_PREDICT_RPC", "https://api.devnet.solana.com")
PREDICT_PROGRAM = "GV1FMGHRYBjQLaghE5fnGuYCuCcpdt3GD5xEX3TwN16y"
# Devnet mock-USDC. The same program id exists on mainnet with real USDC; this
# filter keeps the book on the hackathon collateral. Reads stay on the devnet RPC.
MUSDC_MINT = "3WQ8hCqTNwjrh8WzE2XyoZoUrd1miPcwWfMkmFPUMEWZ"
MARKET_LEN = 443
PERP_BASES = ("SOL", "BTC", "ETH", "HYPE", "ZEC")
# Public mints named by the perps market-stats enum. HYPE and ZEC are not in it.
JUP_MINTS = {
    "SOL": "So11111111111111111111111111111111111111112",
    "ETH": "7vfCXTUXx5WJV5JADk17DUJ4ksgau7utNKj4b963voxs",
    "BTC": "3NZ9JMVBmGAqocybic2c7LQCJScmgsAZ6vQqTDzcqmJh",
}
USER_AGENT = "degenos-extract/1"
_B58 = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"
MARKET_DISC = hashlib.sha256(b"account:Market").digest()[:8]


class RateLimited(Exception):
    """Upstream said 429. Callers must not retry inside the same refresh."""


class UpstreamError(Exception):
    """The read failed. Callers show n/a or a previous snapshot marked stale."""


class UnsafeRequest(UpstreamError):
    """A path or RPC method this process is not allowed to call."""


def b58encode(raw):
    n = int.from_bytes(raw, "big")
    out = ""
    while n:
        n, r = divmod(n, 58)
        out = _B58[r] + out
    pad = 0
    for b in raw:
        if b == 0:
            pad += 1
        else:
            break
    return ("1" * pad) + (out or "")


def b58decode(text):
    n = 0
    for ch in text:
        n = n * 58 + _B58.index(ch)
    raw = n.to_bytes((n.bit_length() + 7) // 8, "big") if n else b""
    pad = 0
    for ch in text:
        if ch == "1":
            pad += 1
        else:
            break
    return (b"\x00" * pad) + raw


def _f(v):
    if v is None or v is False or v == "":
        return None
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def _base_from_symbol(symbol):
    s = str(symbol or "").upper().strip()
    if s.endswith("-PERP"):
        s = s[:-5]
    return s


def assert_read_only(url, body=None):
    """Refuse anything except the two documented GETs and two account-read RPC methods.

    Transaction, order and swap routes are rejected even if a caller builds the URL.
    Mainnet hosts are rejected so a mis-set RPC cannot be written to, or read as if
    it were the devnet book.
    """
    parts = urllib.parse.urlsplit(url)
    if parts.scheme != "https" or not parts.netloc:
        raise UnsafeRequest("https only")
    host = parts.netloc.lower()
    path = parts.path or ""
    if "mainnet" in host or "mainnet" in path.lower():
        raise UnsafeRequest("mainnet is not used")
    lowered = path.lower()
    for bad in ("/order", "/orders", "/tx", "/swap", "transaction", "/trade"):
        if bad in lowered:
            raise UnsafeRequest("refusing a transaction route")
    if body is None:
        ok = (path.rstrip("/") == "/stats/markets"
              or path.rstrip("/").endswith("/market-stats"))
        if not ok:
            raise UnsafeRequest("refusing an unlisted read")
        return
    if not isinstance(body, dict):
        raise UnsafeRequest("rpc body must be an object")
    if body.get("method") not in ("getProgramAccounts", "getMultipleAccounts"):
        raise UnsafeRequest("refusing a non-read rpc method")
    params = body.get("params") or []
    blob = json.dumps(params).lower()
    if "mainnet" in blob or "sendtransaction" in blob:
        raise UnsafeRequest("refusing a mainnet or send rpc param")


def live_fetch(url, body=None, timeout=12, max_bytes=8_000_000):
    """One HTTPS read. A 429 becomes RateLimited and is not retried here."""
    assert_read_only(url, body)
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(
        url, data=data, headers={"accept": "application/json", "user-agent": USER_AGENT})
    if data is not None:
        req.add_header("content-type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as res:
            raw = res.read(max_bytes + 1)
            if len(raw) > max_bytes:
                raise UpstreamError("oversized response")
            parsed = json.loads(raw.decode())
    except urllib.error.HTTPError as exc:
        if exc.code == 429:
            raise RateLimited() from None
        raise UpstreamError("http %s" % exc.code) from None
    except urllib.error.URLError as exc:
        raise UpstreamError(type(exc.reason).__name__ if getattr(exc, "reason", None) else "url") from None
    except RateLimited:
        raise
    except UpstreamError:
        raise
    except Exception as exc:
        raise UpstreamError(type(exc).__name__) from None
    if isinstance(parsed, dict):
        err = parsed.get("error")
        code = err.get("code") if isinstance(err, dict) else None
        if code == 429 or (isinstance(err, dict) and "429" in str(err.get("message") or "")):
            raise RateLimited()
    return parsed


# ── perps ────────────────────────────────────────────────────────────────────
def normalize_velocity_market(raw):
    """One Velocity market object, docs shape or the live ``{markets: [...]}`` shape.

    Missing numbers stay None so the UI can print n/a. Zero is kept: a funding
    rate of 0 is real, a missing field is not.
    """
    if not isinstance(raw, dict):
        return None
    mt = str(raw.get("marketType") or "").lower()
    if mt == "spot":
        return None
    symbol = str(raw.get("symbol") or "").upper().strip()
    if mt != "perp" and not symbol.endswith("-PERP"):
        return None
    if not symbol:
        return None
    base = str(raw.get("baseAsset") or _base_from_symbol(symbol)).upper().strip()
    mark = _f(raw.get("markPrice"))
    if mark is None:
        mark = _f(raw.get("mark"))
    oracle = _f(raw.get("oraclePrice"))
    if oracle is None:
        oracle = _f(raw.get("oracle"))
    funding = raw.get("fundingRate")
    funding_long = funding_short = None
    if isinstance(funding, dict):
        funding_long = _f(funding.get("long"))
        funding_short = _f(funding.get("short"))
        funding_rate = funding_long
    else:
        funding_rate = _f(funding)
        funding_long = funding_rate
    oi = raw.get("openInterest")
    oi_long = oi_short = oi_total = None
    if isinstance(oi, dict):
        oi_long = _f(oi.get("long"))
        oi_short = _f(oi.get("short"))
        if oi_long is not None:
            oi_long = abs(oi_long)
        if oi_short is not None:
            oi_short = abs(oi_short)
        if oi_long is not None and oi_short is not None:
            oi_total = oi_long + oi_short
    else:
        oi_total = _f(oi)
    skew = None
    if oi_long is not None and oi_short is not None and (oi_long + oi_short) > 0:
        skew = oi_long / (oi_long + oi_short)
    volume = _f(raw.get("quoteVolume"))
    if volume is None:
        volume = _f(raw.get("volume24h"))
    if volume is None:
        volume = _f(raw.get("volume"))
    return {
        "id": symbol, "symbol": symbol, "base": base, "venue": "Velocity",
        "mark": mark, "oracle": oracle,
        "funding_rate": funding_rate, "funding_long": funding_long, "funding_short": funding_short,
        "open_interest": oi_total, "oi_long": oi_long, "oi_short": oi_short, "skew_long": skew,
        "volume": volume, "status": raw.get("status") or None, "quote_only": True,
    }


def normalize_jup_market(base, raw):
    """Fallback row: mark and volume only. Funding, oracle and open interest stay null."""
    if not isinstance(raw, dict):
        return None
    mark = _f(raw.get("price"))
    volume = _f(raw.get("volume"))
    if mark is None and volume is None:
        return None
    base = str(base or "").upper()
    return {
        "id": base + "-PERP", "symbol": base + "-PERP", "base": base, "venue": None,
        "mark": mark, "oracle": None,
        "funding_rate": None, "funding_long": None, "funding_short": None,
        "open_interest": None, "oi_long": None, "oi_short": None, "skew_long": None,
        "volume": volume, "status": None, "quote_only": True, "fallback": True,
    }


def _sort_perps(rows):
    order = {b: i for i, b in enumerate(PERP_BASES)}
    return sorted(rows, key=lambda r: (order.get(r["base"], 99), r["symbol"]))


def _velocity_list(payload):
    if isinstance(payload, list):
        return payload
    if isinstance(payload, dict) and isinstance(payload.get("markets"), list):
        return payload["markets"]
    return None


class PerpBook:
    """Velocity first, polled no faster than ``ttl`` seconds (default 25, inside 20–30).

    A failed refresh keeps the last good snapshot until ``stale_after`` and labels
    it stale. With no snapshot, or once that window passes, the book is n/a.
    """

    def __init__(self, fetch=None, now=None, ttl=25, stale_after=120):
        self.fetch = fetch or live_fetch
        self.now = now or time.time
        self.ttl = ttl
        self.stale_after = stale_after
        self.snap = None          # (ts, rows, meta)
        self.lock = threading.Lock()

    def _load_velocity(self):
        payload = self.fetch(VELOCITY_MARKETS_URL)
        raw_rows = _velocity_list(payload)
        if raw_rows is None:
            raise UpstreamError("unusable velocity payload")
        rows = []
        for raw in raw_rows:
            row = normalize_velocity_market(raw)
            if row:
                rows.append(row)
        return _sort_perps(rows), {"source": "velocity", "venue": "Velocity", "fallback": False}

    def _load_fallback(self):
        rows = []
        for base, mint in JUP_MINTS.items():
            url = "%s/market-stats?mint=%s" % (JUP_PERPS_BASE, urllib.parse.quote(mint))
            try:
                payload = self.fetch(url)
            except RateLimited:
                raise
            except UpstreamError:
                continue
            row = normalize_jup_market(base, payload)
            if row:
                rows.append(row)
        if not rows:
            raise UpstreamError("perps fallback empty")
        return _sort_perps(rows), {"source": "public-perps-fallback", "venue": None, "fallback": True}

    def _load(self):
        limited = False
        try:
            return self._load_velocity()
        except RateLimited:
            limited = True
        except UpstreamError:
            pass
        try:
            return self._load_fallback()
        except RateLimited:
            raise
        except UpstreamError:
            if limited:
                raise RateLimited()
            raise

    def view(self):
        now = self.now()
        with self.lock:
            snap = self.snap
        if snap and now - snap[0] < self.ttl:
            return _pack_perps(snap, now, "fresh" if snap[1] else "empty")
        try:
            rows, meta = self._load()
        except RateLimited:
            # One attempt already failed closed. Do not retry, and do not keep
            # the previous print as if the venue had answered.
            return self._after_failure(now, "rate_limited", drop=True)
        except UpstreamError:
            return self._after_failure(now, "unavailable", drop=False)
        snap = (now, rows, meta)
        with self.lock:
            self.snap = snap
        feed = "empty" if not rows else "fresh"
        return _pack_perps(snap, now, feed)

    def _after_failure(self, now, reason, drop):
        with self.lock:
            snap = None if drop else self.snap
            if drop:
                self.snap = None
        if snap and now - snap[0] < self.stale_after:
            packed = _pack_perps(snap, now, "stale")
            packed["reason"] = reason
            return packed
        return _down_perps(reason)


def _pack_perps(snap, now, feed):
    ts, rows, meta = snap
    return {
        "ok": True, "feed": feed, "venue": meta["venue"], "source": meta["source"],
        "fallback": meta["fallback"], "age_s": max(0, int(now - ts)), "updated": int(ts),
        "markets": rows, "quote_only": True, "error": None,
    }


def _down_perps(reason):
    return {
        "ok": False, "feed": "down", "venue": "Velocity", "source": "unavailable",
        "fallback": False, "age_s": None, "updated": None, "markets": [],
        "quote_only": True, "error": "n/a", "reason": reason,
    }


# ── pm-AMM math (port of @pm-amm/sdk/math, display only) ─────────────────────
def phi(z):
    return math.exp((-z * z) / 2) / math.sqrt(2 * math.pi)


def capital_phi(z):
    """Standard normal CDF, Abramowitz & Stegun, as in ``@pm-amm/sdk/math``."""
    if z < -8:
        return 0.0
    if z > 8:
        return 1.0
    a1, a2, a3 = 0.254829592, -0.284496736, 1.421413741
    a4, a5, p = -1.453152027, 1.061405429, 0.3275911
    sign = -1.0 if z < 0 else 1.0
    x = abs(z) / math.sqrt(2)
    t = 1 / (1 + p * x)
    erf = 1 - (((((a5 * t + a4) * t + a3) * t + a2) * t + a1) * t * math.exp(-x * x))
    return 0.5 * (1 + sign * erf)


def price_from_reserves(x, y, l_eff):
    """``P = Φ((y − x) / L_eff)``. None when liquidity has expired (``L_eff`` ≤ 0)."""
    if l_eff is None or l_eff <= 0:
        return None
    p = capital_phi((y - x) / l_eff)
    if not math.isfinite(p):
        return None
    return min(1.0, max(0.0, p))


def market_state(x, y, l_zero, end_ts, now):
    """The kit's per-market summary: implied YES/NO, liquidity, time left.

    ``L_eff = L_0·√(T−t)`` matches ``Market::l_effective``. Liquidity is the
    larger virtual reserve in USDC (6 decimals). The program calibrates that
    reserve to the collateral deposit, so it is the pool's cash, not a guess.
    """
    remaining = int(end_ts - now)
    liq = None
    if x is not None and y is not None:
        liq = max(x, y) / 1_000_000
    if remaining <= 0 or not l_zero or l_zero <= 0:
        return {"yes": None, "no": None, "liquidity_usdc": liq, "remaining_s": max(0, remaining)}
    yes = price_from_reserves(x, y, l_zero * math.sqrt(remaining))
    return {
        "yes": yes, "no": None if yes is None else (1 - yes),
        "liquidity_usdc": liq, "remaining_s": remaining,
    }


def i80f48(raw):
    if raw >= 1 << 127:
        raw -= 1 << 128
    return raw / float(1 << 48)


def decode_market(data, now):
    """Decode one 443-byte Market account. Returns None if it is not a market."""
    if not isinstance(data, (bytes, bytearray)) or len(data) < MARKET_LEN:
        return None
    if data[:8] != MARKET_DISC:
        return None
    end_ts = int.from_bytes(data[184:192], "little", signed=True)
    l0 = i80f48(int.from_bytes(data[192:208], "little", signed=False))
    x = i80f48(int.from_bytes(data[208:224], "little", signed=False))
    y = i80f48(int.from_bytes(data[224:240], "little", signed=False))
    resolved = data[312] != 0
    name = data[315:379].split(b"\x00", 1)[0].decode("utf-8", "replace").strip()
    collateral = b58encode(bytes(data[48:80]))
    state = market_state(x, y, l0, end_ts, now)
    return {
        "question": name, "resolved": resolved, "collateral": collateral,
        "end_ts": end_ts, **state,
    }


def _event_row(pubkey, decoded):
    if not decoded or not decoded.get("question"):
        return None
    if decoded["resolved"] or decoded["remaining_s"] <= 0:
        return None
    if decoded["collateral"] != MUSDC_MINT:
        return None
    return {
        "id": pubkey, "question": decoded["question"],
        "yes": decoded["yes"], "no": decoded["no"],
        "liquidity_usdc": decoded["liquidity_usdc"],
        "end_ts": decoded["end_ts"], "remaining_s": decoded["remaining_s"],
        "resolved": False, "quote_only": True,
    }


def _b64_data(account):
    import base64
    data = (account or {}).get("data")
    if isinstance(data, list) and data:
        return base64.b64decode(data[0])
    if isinstance(data, str):
        return base64.b64decode(data)
    return b""


class EventBook:
    """Devnet pm-AMM book. Discover at most every 120s, then poll the open set.

    The poll uses ``getMultipleAccounts`` (``fetch_markets``). A 429 drops the
    snapshot and returns n/a: no retry, and no stale prices presented as current.
    Other failures may keep a snapshot younger than ``stale_after``, labeled stale.
    """

    def __init__(self, fetch=None, now=None, ttl=20, stale_after=120, discover_every=120, limit=40):
        self.fetch = fetch or (lambda url, body=None: live_fetch(url, body, timeout=20))
        self.now = now or time.time
        self.ttl = ttl
        self.stale_after = stale_after
        self.discover_every = discover_every
        self.limit = limit
        self.snap = None
        self.pubkeys = []
        self.discovered_at = 0
        self.lock = threading.Lock()

    def fetch_markets(self, pubkeys):
        """Batched account read. Never an instruction, never ``send``."""
        out = []
        for i in range(0, len(pubkeys), 100):
            chunk = pubkeys[i:i + 100]
            payload = self.fetch(PREDICT_RPC, {
                "jsonrpc": "2.0", "id": 1, "method": "getMultipleAccounts",
                "params": [chunk, {"encoding": "base64"}],
            })
            values = ((payload or {}).get("result") or {}).get("value")
            if not isinstance(values, list):
                raise UpstreamError("unusable account batch")
            now = int(self.now())
            for pk, acc in zip(chunk, values):
                if not acc:
                    continue
                row = _event_row(pk, decode_market(_b64_data(acc), now))
                if row:
                    out.append(row)
        return out

    def discover_markets(self):
        """One program scan of the current account size, then the same row filter."""
        payload = self.fetch(PREDICT_RPC, {
            "jsonrpc": "2.0", "id": 1, "method": "getProgramAccounts",
            "params": [PREDICT_PROGRAM, {
                "encoding": "base64",
                "filters": [
                    {"memcmp": {"offset": 0, "bytes": b58encode(MARKET_DISC)}},
                    {"memcmp": {"offset": 48, "bytes": MUSDC_MINT}},
                    {"dataSize": MARKET_LEN},
                ],
            }],
        })
        found = (payload or {}).get("result")
        if not isinstance(found, list):
            raise UpstreamError("unusable program scan")
        now = int(self.now())
        rows = []
        for item in found:
            if not isinstance(item, dict):
                continue
            row = _event_row(item.get("pubkey") or "", decode_market(_b64_data(item.get("account")), now))
            if row:
                rows.append(row)
        rows.sort(key=lambda r: (r["remaining_s"], r["question"]))
        omitted = max(0, len(rows) - self.limit)
        rows = rows[:self.limit]
        return rows, omitted

    def _load(self):
        now = self.now()
        with self.lock:
            keys = list(self.pubkeys)
            discovered = self.discovered_at
        if not keys or now - discovered >= self.discover_every:
            rows, omitted = self.discover_markets()
            with self.lock:
                self.pubkeys = [r["id"] for r in rows]
                self.discovered_at = now
            return rows, omitted
        rows = self.fetch_markets(keys)
        rows.sort(key=lambda r: (r["remaining_s"], r["question"]))
        return rows, 0

    def view(self):
        now = self.now()
        with self.lock:
            snap = self.snap
        if snap and now - snap[0] < self.ttl:
            return _pack_events(snap, now, "fresh" if snap[1] else "empty")
        try:
            rows, omitted = self._load()
        except RateLimited:
            with self.lock:
                self.snap = None
            return _down_events("rate_limited")
        except UpstreamError:
            with self.lock:
                snap = self.snap
            if snap and now - snap[0] < self.stale_after:
                packed = _pack_events(snap, now, "stale")
                packed["reason"] = "unavailable"
                return packed
            return _down_events("unavailable")
        snap = (now, rows, omitted)
        with self.lock:
            self.snap = snap
        return _pack_events(snap, now, "empty" if not rows else "fresh")


def _pack_events(snap, now, feed):
    ts, rows, omitted = snap
    return {
        "ok": True, "feed": feed, "source": "pm-amm", "cluster": "devnet",
        "program": PREDICT_PROGRAM, "age_s": max(0, int(now - ts)), "updated": int(ts),
        "markets": rows, "omitted": omitted, "quote_only": True, "error": None,
    }


def _down_events(reason):
    return {
        "ok": False, "feed": "down", "source": "unavailable", "cluster": "devnet",
        "program": PREDICT_PROGRAM, "age_s": None, "updated": None, "markets": [],
        "omitted": 0, "quote_only": True, "error": "n/a", "reason": reason,
    }


# ── fixtures (offline demo; not market data) ─────────────────────────────────
_FIXTURE_PERPS = (
    ("SOL", 100.0, 100.25, 0.00010, 0.00008, 1200.0, 800.0, 4_500_000.0),
    ("BTC", 50_000.0, 50_040.0, -0.00005, -0.00004, 30.0, 28.0, 12_000_000.0),
    ("ETH", 3_000.0, 3_001.5, 0.00002, 0.00002, 400.0, 410.0, 6_000_000.0),
    ("HYPE", 20.0, 20.05, None, None, 5_000.0, 5_000.0, 800_000.0),
    ("ZEC", 40.0, 40.10, 0.0003, 0.0002, None, None, 100_000.0),
)


def fixture_perps(booted, now):
    rows = []
    for base, mark, oracle, fl, fs, lo, sh, vol in _FIXTURE_PERPS:
        oi = skew = None
        if lo is not None and sh is not None:
            oi = lo + sh
            skew = lo / oi if oi else None
        rows.append({
            "id": base + "-PERP", "symbol": base + "-PERP", "base": base, "venue": "Velocity",
            "mark": mark, "oracle": oracle,
            "funding_rate": fl, "funding_long": fl, "funding_short": fs,
            "open_interest": oi, "oi_long": lo, "oi_short": sh, "skew_long": skew,
            "volume": vol, "status": "fixture", "quote_only": True,
        })
    return {
        "ok": True, "feed": "fixture", "venue": "Velocity", "source": "fixture",
        "fallback": False, "age_s": max(0, int(now - booted)), "updated": int(booted),
        "markets": rows, "quote_only": True, "error": None,
    }


def fixture_events(booted, now):
    # Remaining time is measured from the process start so a row counts down and
    # never looks like a live clock that was just fetched.
    specs = (
        ("fx-evt-sol", "Will SOL be above $200 at expiry?", 0.46, 250_000.0, 6 * 3600),
        ("fx-evt-btc", "Will BTC be above $100,000 at expiry?", 0.31, 180_000.0, 30 * 3600),
        ("fx-evt-eth", "Will ETH be above $5,000 at expiry?", 0.22, None, 3 * 3600),
    )
    rows = []
    for eid, question, yes, liq, life in specs:
        end = int(booted) + life
        remaining = end - int(now)
        rows.append({
            "id": eid, "question": question,
            "yes": yes if remaining > 0 else None,
            "no": (1 - yes) if remaining > 0 else None,
            "liquidity_usdc": liq, "end_ts": end, "remaining_s": max(0, remaining),
            "resolved": False, "quote_only": True,
        })
    return {
        "ok": True, "feed": "fixture", "source": "fixture", "cluster": "devnet",
        "program": PREDICT_PROGRAM, "age_s": max(0, int(now - booted)), "updated": int(booted),
        "markets": rows, "omitted": 0, "quote_only": True, "error": None,
    }


def _quote(book, kind, ident):
    snap = book if isinstance(book, dict) else book
    base = {
        "ok": False, "quote_only": True, "kind": kind, "id": ident, "error": "n/a",
        "feed": snap.get("feed"), "source": snap.get("source"), "age_s": snap.get("age_s"),
        "venue": snap.get("venue"),
    }
    if not snap.get("ok"):
        return base
    row = next((m for m in snap.get("markets") or [] if m.get("id") == ident), None)
    if not row:
        return base
    out = dict(row)
    out.update(ok=True, quote_only=True, kind=kind, error=None,
               feed=snap.get("feed"), source=snap.get("source"), age_s=snap.get("age_s"))
    for banned in ("swapTransaction", "transaction", "serializedTx", "signature", "secretKey"):
        out.pop(banned, None)
    return out


class MarketLanes:
    """Fixture books or the live books, selected by the same mode flag as the server."""

    def __init__(self, mode, fetch=None, now=None):
        self.mode = mode
        self.now = now or time.time
        self.booted = self.now()
        self.perps = PerpBook(fetch=fetch, now=self.now) if mode == "free" else None
        self.events = EventBook(fetch=fetch, now=self.now) if mode == "free" else None

    def perps_view(self):
        if self.mode != "free":
            return fixture_perps(self.booted, self.now())
        return self.perps.view()

    def events_view(self):
        if self.mode != "free":
            return fixture_events(self.booted, self.now())
        return self.events.view()

    def quote(self, kind, ident):
        kind = kind if kind in ("perp", "event") else ""
        book = self.perps_view() if kind == "perp" else self.events_view() if kind == "event" else {
            "ok": False, "feed": "down", "source": "unavailable", "age_s": None, "markets": []}
        return _quote(book, kind or "perp", ident or "")

    def perp_strip(self, symbol):
        base = _base_from_symbol(symbol)
        if base not in PERP_BASES:
            return None
        snap = self.perps_view()
        row = next((m for m in snap.get("markets") or [] if m.get("base") == base), None)
        strip = {
            "base": base, "venue": None if snap.get("fallback") else "Velocity", "available": bool(row),
            "mark": None, "oracle": None, "funding_rate": None,
            "open_interest": None, "skew_long": None, "volume": None,
            "feed": snap.get("feed"), "source": snap.get("source"),
            "age_s": snap.get("age_s"), "fallback": bool(snap.get("fallback")),
            "quote_only": True,
        }
        if row:
            for k in ("mark", "oracle", "funding_rate", "open_interest", "skew_long", "volume", "symbol", "id"):
                strip[k] = row.get(k)
            if snap.get("fallback"):
                strip["funding_rate"] = None
                strip["open_interest"] = None
                strip["skew_long"] = None
                strip["oracle"] = None
        return strip
