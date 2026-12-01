#!/usr/bin/env python3
"""Perps and event-market clients: empty, stale, error, and the read-only guard.

No network. The live transport is not opened; a fake fetch stands in for it.
"""
import os
import struct
import sys
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(ROOT, "extract"))

import markets as MK  # noqa: E402


class Clock:
    def __init__(self, t=1_700_000_000):
        self.t = float(t)

    def __call__(self):
        return self.t


def _velocity_payload():
    return {"success": True, "markets": [
        {"symbol": "USDC", "marketType": "spot", "oraclePrice": "1"},
        {"symbol": "SOL-PERP", "marketType": "perp", "baseAsset": "SOL", "status": "active",
         "oraclePrice": "73.20", "markPrice": "73.22",
         "fundingRate": {"long": "-0.00125", "short": "0.00125"},
         "openInterest": {"long": "1900", "short": "-1860"},
         "quoteVolume": "8080.2"},
        {"symbol": "BTC-PERP", "marketType": "perp", "baseAsset": "BTC",
         "oraclePrice": "100", "markPrice": "101", "fundingRate": 0.0, "openInterest": 12.5},
    ]}


class Normalize(unittest.TestCase):
    def test_velocity_live_shape_and_docs_shape(self):
        row = MK.normalize_velocity_market(_velocity_payload()["markets"][1])
        self.assertEqual(row["base"], "SOL")
        self.assertEqual(row["venue"], "Velocity")
        self.assertAlmostEqual(row["mark"], 73.22)
        self.assertAlmostEqual(row["oracle"], 73.20)
        self.assertAlmostEqual(row["funding_rate"], -0.00125)
        self.assertAlmostEqual(row["open_interest"], 3760)
        self.assertAlmostEqual(row["skew_long"], 1900 / 3760)
        self.assertTrue(row["quote_only"])
        # The published docs example is a flat object. Missing mark stays null, not zero.
        docs = MK.normalize_velocity_market({
            "marketIndex": 0, "symbol": "SOL-PERP", "marketType": "perp",
            "oraclePrice": 123.456, "openInterest": 12000000.0, "fundingRate": 0.00012,
            "status": "active"})
        self.assertIsNone(docs["mark"])
        self.assertAlmostEqual(docs["oracle"], 123.456)
        self.assertAlmostEqual(docs["funding_rate"], 0.00012)
        self.assertIsNone(docs["skew_long"])
        self.assertIsNone(MK.normalize_velocity_market(_velocity_payload()["markets"][0]))

    def test_missing_fields_are_null_not_zero(self):
        row = MK.normalize_velocity_market({"symbol": "SOL-PERP", "marketType": "perp"})
        for k in ("mark", "oracle", "funding_rate", "open_interest", "skew_long", "volume"):
            self.assertIsNone(row[k], k)

    def test_fallback_is_mark_and_volume_only(self):
        row = MK.normalize_jup_market("SOL", {
            "price": "73.23", "priceChange24H": "1", "volume": "100.5"})
        self.assertAlmostEqual(row["mark"], 73.23)
        self.assertAlmostEqual(row["volume"], 100.5)
        for k in ("oracle", "funding_rate", "open_interest", "skew_long"):
            self.assertIsNone(row[k], k)
        self.assertIsNone(row["venue"])
        self.assertTrue(row["fallback"])
        self.assertTrue(row["quote_only"])

    def test_price_from_reserves_matches_sdk_identity(self):
        self.assertAlmostEqual(MK.capital_phi(0), 0.5, places=6)
        self.assertAlmostEqual(MK.price_from_reserves(1_000_000, 1_000_000, 50_000), 0.5, places=6)
        self.assertIsNone(MK.price_from_reserves(1, 2, 0))
        state = MK.market_state(2_000_000, 2_000_000, 1_000, 1_000_000, 1_000_000 - 3600)
        self.assertAlmostEqual(state["yes"], 0.5, places=5)
        self.assertAlmostEqual(state["no"], 0.5, places=5)
        self.assertAlmostEqual(state["liquidity_usdc"], 2.0, places=6)
        self.assertGreater(state["remaining_s"], 0)
        expired = MK.market_state(2_000_000, 2_000_000, 1_000, 100, 200)
        self.assertIsNone(expired["yes"])
        self.assertEqual(expired["remaining_s"], 0)


def _account(name, x, y, l0, end_ts, collateral=MK.MUSDC_MINT, resolved=0):
    buf = bytearray(MK.MARKET_LEN)
    buf[:8] = MK.MARKET_DISC
    mint = MK.b58decode(collateral)
    if len(mint) < 32:
        mint = (b"\x00" * (32 - len(mint))) + mint
    buf[48:80] = mint[-32:]
    struct.pack_into("<q", buf, 176, end_ts - 3600)
    struct.pack_into("<q", buf, 184, end_ts)

    def put(off, val):
        raw = int(round(val * (1 << 48)))
        buf[off:off + 16] = raw.to_bytes(16, "little", signed=False)

    put(192, l0)
    put(208, x)
    put(224, y)
    buf[312] = resolved
    raw_name = name.encode()[:64]
    buf[315:315 + len(raw_name)] = raw_name
    return bytes(buf)


class Decode(unittest.TestCase):
    def test_round_trip_open_market(self):
        now = 1_700_000_000
        raw = _account("Will SOL be above $200 at expiry?", 2_000_000, 2_000_000, 5_000, now + 3600)
        decoded = MK.decode_market(raw, now)
        self.assertEqual(decoded["question"], "Will SOL be above $200 at expiry?")
        self.assertEqual(decoded["collateral"], MK.MUSDC_MINT)
        self.assertAlmostEqual(decoded["yes"], 0.5, places=5)
        self.assertAlmostEqual(decoded["liquidity_usdc"], 2.0, places=5)
        self.assertFalse(decoded["resolved"])
        self.assertIsNone(MK.decode_market(b"\x00" * 10, now))
        self.assertIsNone(MK.decode_market(b"\x00" * MK.MARKET_LEN, now))


class FakeFetch:
    def __init__(self, routes, fail=None):
        self.routes = routes
        self.fail = fail
        self.calls = []

    def __call__(self, url, body=None):
        self.calls.append((url, None if body is None else body.get("method")))
        if self.fail:
            raise self.fail
        if body is not None:
            return self.routes.get(body.get("method"))
        for key, value in self.routes.items():
            if key in url:
                return value
        raise MK.UpstreamError("no route")


class PerpClient(unittest.TestCase):
    def book(self, routes, fail=None):
        clock = Clock()
        fetch = FakeFetch(routes, fail)
        book = MK.PerpBook(fetch=fetch, now=clock, ttl=25, stale_after=120)
        return book, clock, fetch

    def test_uses_velocity_and_does_not_call_the_fallback(self):
        book, _, fetch = self.book({"/stats/markets": _velocity_payload()})
        view = book.view()
        self.assertEqual(view["feed"], "fresh")
        self.assertEqual(view["source"], "velocity")
        self.assertEqual(view["venue"], "Velocity")
        self.assertFalse(view["fallback"])
        self.assertEqual([r["base"] for r in view["markets"]], ["SOL", "BTC"])
        self.assertEqual(fetch.calls, [(MK.VELOCITY_MARKETS_URL, None)])
        self.assertNotIn("live", str(view["feed"]))

    def test_empty(self):
        book, _, fetch = self.book({"/stats/markets": {"success": True, "markets": []}})
        view = book.view()
        self.assertTrue(view["ok"])
        self.assertEqual(view["feed"], "empty")
        self.assertEqual(view["markets"], [])
        self.assertEqual(len(fetch.calls), 1)

    def test_fallback_when_velocity_is_down(self):
        def fetch(url, body=None):
            fetch.calls.append(url)
            if "velocity" in url:
                raise MK.UpstreamError("down")
            if url.endswith(MK.JUP_MINTS["SOL"]):
                return {"price": "70", "volume": "5"}
            raise MK.UpstreamError("missing")
        fetch.calls = []
        book = MK.PerpBook(fetch=fetch, now=Clock(), ttl=25)
        view = book.view()
        self.assertTrue(view["ok"])
        self.assertTrue(view["fallback"])
        self.assertEqual(view["source"], "public-perps-fallback")
        self.assertIsNone(view["venue"])
        self.assertEqual(len(view["markets"]), 1)
        row = view["markets"][0]
        self.assertEqual(row["base"], "SOL")
        self.assertAlmostEqual(row["mark"], 70)
        self.assertIsNone(row["funding_rate"])
        self.assertIsNone(row["open_interest"])
        self.assertIsNone(row["oracle"])
        self.assertTrue(any("market-stats" in u for u in fetch.calls))
        self.assertFalse(any("/order" in u or "transaction" in u for u in fetch.calls))

    def test_error_is_na_when_nothing_was_ever_read(self):
        book, _, _ = self.book({}, fail=MK.UpstreamError("down"))
        view = book.view()
        self.assertFalse(view["ok"])
        self.assertEqual(view["feed"], "down")
        self.assertEqual(view["error"], "n/a")
        self.assertEqual(view["markets"], [])

    def test_stale_keeps_the_last_good_read(self):
        book, clock, fetch = self.book({"/stats/markets": _velocity_payload()})
        first = book.view()
        self.assertEqual(first["feed"], "fresh")
        clock.t += 90
        fetch.fail = MK.UpstreamError("blip")
        second = book.view()
        self.assertEqual(second["feed"], "stale")
        self.assertGreaterEqual(second["age_s"], 90)
        self.assertEqual(second["markets"][0]["mark"], first["markets"][0]["mark"])

    def test_rate_limit_fails_closed_without_a_retry(self):
        book, clock, fetch = self.book({"/stats/markets": _velocity_payload()})
        book.view()
        clock.t += 90
        fetch.fail = MK.RateLimited()
        fetch.calls.clear()
        view = book.view()
        self.assertFalse(view["ok"])
        self.assertEqual(view["feed"], "down")
        self.assertEqual(view["error"], "n/a")
        self.assertEqual(view["markets"], [])
        self.assertEqual(view["reason"], "rate_limited")
        # Velocity once, then one fallback attempt. No second try of either.
        self.assertEqual(len(fetch.calls), 2)


class EventClient(unittest.TestCase):
    def _program(self, now):
        raw = _account("Will ETH be above $5,000 at expiry?", 1_000_000, 3_000_000, 8_000, now + 7200)
        import base64
        return {"result": [{"pubkey": "DemoMarket111", "account": {"data": [base64.b64encode(raw).decode(), "base64"]}}]}

    def test_discover_and_price(self):
        clock = Clock()
        payload = self._program(int(clock.t))
        fetch = FakeFetch({"getProgramAccounts": payload})
        book = MK.EventBook(fetch=fetch, now=clock, ttl=20)
        view = book.view()
        self.assertTrue(view["ok"])
        self.assertEqual(view["feed"], "fresh")
        self.assertEqual(view["source"], "pm-amm")
        self.assertEqual(view["cluster"], "devnet")
        self.assertEqual(len(view["markets"]), 1)
        row = view["markets"][0]
        self.assertEqual(row["question"], "Will ETH be above $5,000 at expiry?")
        self.assertGreater(row["yes"], 0.5)          # more NO reserve → YES richer
        self.assertAlmostEqual(row["yes"] + row["no"], 1, places=6)
        self.assertGreater(row["liquidity_usdc"], 0)
        self.assertGreater(row["remaining_s"], 0)
        self.assertTrue(row["quote_only"])
        self.assertEqual(fetch.calls[0][1], "getProgramAccounts")

    def test_poll_uses_batched_read_not_another_scan(self):
        clock = Clock()
        payload = self._program(int(clock.t))
        raw = payload["result"][0]
        batch = {"result": {"value": [raw["account"]]}}
        fetch = FakeFetch({"getProgramAccounts": payload, "getMultipleAccounts": batch})
        book = MK.EventBook(fetch=fetch, now=clock, ttl=20, discover_every=120)
        book.view()
        clock.t += 25
        book.view()
        methods = [c[1] for c in fetch.calls]
        self.assertEqual(methods, ["getProgramAccounts", "getMultipleAccounts"])

    def test_empty(self):
        fetch = FakeFetch({"getProgramAccounts": {"result": []}})
        book = MK.EventBook(fetch=fetch, now=Clock(), ttl=20)
        view = book.view()
        self.assertTrue(view["ok"])
        self.assertEqual(view["feed"], "empty")
        self.assertEqual(view["markets"], [])

    def test_error_without_a_snapshot_is_na(self):
        fetch = FakeFetch({}, fail=MK.UpstreamError("rpc"))
        book = MK.EventBook(fetch=fetch, now=Clock(), ttl=20)
        view = book.view()
        self.assertFalse(view["ok"])
        self.assertEqual(view["error"], "n/a")
        self.assertEqual(view["markets"], [])

    def test_stale_after_a_blip(self):
        clock = Clock()
        fetch = FakeFetch({"getProgramAccounts": self._program(int(clock.t))})
        book = MK.EventBook(fetch=fetch, now=clock, ttl=20, stale_after=120)
        first = book.view()
        clock.t += 40
        fetch.fail = MK.UpstreamError("timeout")
        second = book.view()
        self.assertEqual(second["feed"], "stale")
        self.assertEqual(second["markets"][0]["question"], first["markets"][0]["question"])

    def test_429_fails_closed_and_does_not_retry(self):
        clock = Clock()
        fetch = FakeFetch({"getProgramAccounts": self._program(int(clock.t))})
        book = MK.EventBook(fetch=fetch, now=clock, ttl=20)
        book.view()
        clock.t += 30
        fetch.fail = MK.RateLimited()
        fetch.calls.clear()
        view = book.view()
        self.assertFalse(view["ok"])
        self.assertEqual(view["feed"], "down")
        self.assertEqual(view["reason"], "rate_limited")
        self.assertEqual(view["markets"], [])
        self.assertEqual(view["error"], "n/a")
        self.assertEqual(len(fetch.calls), 1)
        # The dropped snapshot must not come back on the next read either.
        self.assertFalse(book.view()["ok"])


class ReadOnlyGuard(unittest.TestCase):
    def test_allows_the_two_gets_and_the_two_account_reads(self):
        MK.assert_read_only("https://data.velocity.exchange/stats/markets")
        MK.assert_read_only("https://perps-api.jup.ag/v1/market-stats?mint=So11111111111111111111111111111111111111112")
        MK.assert_read_only("https://api.devnet.solana.com", {"method": "getProgramAccounts", "params": []})
        MK.assert_read_only("https://api.devnet.solana.com", {"method": "getMultipleAccounts", "params": []})

    def test_refuses_orders_sends_and_mainnet(self):
        for url in (
            "https://perps-api.jup.ag/v1/orders/limit",
            "https://perps-api.jup.ag/v1/tx",
            "http://data.velocity.exchange/stats/markets",
            "https://api.mainnet-beta.solana.com",
        ):
            with self.assertRaises(MK.UnsafeRequest):
                MK.assert_read_only(url)
        with self.assertRaises(MK.UnsafeRequest):
            MK.assert_read_only("https://api.devnet.solana.com", {"method": "sendTransaction", "params": []})


class FixtureLanes(unittest.TestCase):
    def test_fixture_mode_is_offline_and_labeled(self):
        clock = Clock()
        lanes = MK.MarketLanes("fixture", now=clock)
        perps = lanes.perps_view()
        events = lanes.events_view()
        self.assertEqual(perps["feed"], "fixture")
        self.assertEqual(events["feed"], "fixture")
        self.assertEqual(perps["venue"], "Velocity")
        self.assertGreaterEqual(len(perps["markets"]), 5)
        self.assertTrue(all(m["quote_only"] for m in perps["markets"]))
        self.assertTrue(all(m["quote_only"] for m in events["markets"]))
        zec = next(m for m in perps["markets"] if m["base"] == "ZEC")
        self.assertIsNone(zec["skew_long"])
        self.assertIsNotNone(zec["mark"])
        thin = next(m for m in events["markets"] if m["liquidity_usdc"] is None)
        self.assertIsNotNone(thin["yes"])
        quote = lanes.quote("perp", "SOL-PERP")
        self.assertTrue(quote["ok"])
        self.assertTrue(quote["quote_only"])
        self.assertEqual(quote["mark"], 100.0)
        for banned in ("swapTransaction", "transaction", "serializedTx", "signature", "secretKey"):
            self.assertNotIn(banned, quote)
        missing = lanes.quote("event", "nope")
        self.assertFalse(missing["ok"])
        self.assertEqual(missing["error"], "n/a")
        self.assertIsNone(lanes.perp_strip("ALPHA"))
        strip = lanes.perp_strip("SOL")
        self.assertEqual(strip["base"], "SOL")
        self.assertEqual(strip["feed"], "fixture")
        self.assertEqual(strip["mark"], 100.0)
        self.assertNotIn("live", (perps["feed"], events["feed"], strip["feed"]))


if __name__ == "__main__":
    unittest.main()
