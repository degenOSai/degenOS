#!/usr/bin/env python3
"""Smoke tests for the public extract server in fixture mode (offline, no keys, no network)."""
import json
import os
import re
import sys
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, ROOT)

import server as S  # noqa: E402


class FixtureServer(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = S.App("fixture")
        cls.srv = ThreadingHTTPServer(("127.0.0.1", 0), S.make_handler(cls.app))
        cls.base = "http://127.0.0.1:%d" % cls.srv.server_address[1]
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()

    def get(self, path):
        with urllib.request.urlopen(self.base + path, timeout=10) as r:
            body = r.read()
            return r.status, r.headers, body

    def j(self, path):
        return json.loads(self.get(path)[2])

    def test_pages_and_static(self):
        for p in ("/terminal", "/grades", "/cockpit/static/terminal-components.js",
                  "/cockpit/static/vendor/lightweight-charts-4.1.3.standalone.production.js"):
            self.assertEqual(self.get(p)[0], 200, p)

    def test_status_says_fixture_and_never_live(self):
        st = self.j("/cockpit/api/status")
        self.assertEqual(st["mode"], "fixture")
        self.assertEqual(st["feed"], "fixture")
        self.assertFalse(st["trading"])
        self.assertEqual(st["wallet_cluster"], "devnet")
        self.assertEqual(st["execution_adapter"], "disabled")
        self.assertIn("FIXTURE", st["mode_note"])

    def test_token_list_chart_markers_and_detail(self):
        toks = self.j("/cockpit/api/genesis")["tokens"]
        self.assertGreaterEqual(len(toks), 6)
        m = toks[0]["mint"]
        ch = self.j("/cockpit/api/chart/%s?tf=hour&agg=1&limit=300" % m)
        self.assertTrue(ch["ok"])
        self.assertGreaterEqual(len(ch["candles"]), 24)
        self.assertIn("fixture", ch["source"])
        c = ch["candles"][-1]
        self.assertLessEqual(c["low"], min(c["open"], c["close"]))
        self.assertGreaterEqual(c["high"], max(c["open"], c["close"]))
        mk = self.j("/cockpit/api/chart/%s/markers?limit=250" % m)
        self.assertTrue(mk["ok"])
        d = self.j("/cockpit/api/terminal/token/%s" % m)
        self.assertTrue(d["ok"])
        self.assertTrue(d["smart_money"])
        self.assertIn("feed_grade", d)

    def test_one_second_bars_are_not_invented(self):
        m = self.j("/cockpit/api/genesis")["tokens"][0]["mint"]
        self.assertFalse(self.j("/cockpit/api/chart/%s?tf=second&agg=1&limit=300" % m)["ok"])

    def test_quote_is_preview_only(self):
        m = self.j("/cockpit/api/genesis")["tokens"][0]["mint"]
        q = self.j("/cockpit/api/trade/quote?mint=%s&side=buy&size_usd=500" % m)
        self.assertTrue(q["ok"])
        self.assertTrue(q["quote_only"])
        for k in ("swapTransaction", "transaction", "tx", "signature"):
            self.assertNotIn(k, q)

    def test_grader_separates_frontrunners_from_copyable_wallets(self):
        g = self.j("/cockpit/api/grades")
        rows = g["wallets"]
        self.assertTrue(g["trust"]["trusted"])
        eligible = [r for r in rows if r["eligible"]]
        self.assertTrue(eligible)
        self.assertTrue(all(r["copier_exp"] >= 0.05 for r in eligible))
        # wallets whose own P&L looks great but who lose money for a copier
        traps = [r for r in rows if (r["own_pnl_median"] or 0) > 0.15 and r["copier_exp"] < 0]
        self.assertGreaterEqual(len(traps), 2)
        self.assertTrue(all(not r["eligible"] for r in traps))

    def test_read_only(self):
        req = urllib.request.Request(self.base + "/cockpit/api/trade/quote", data=b"{}", method="POST")
        with self.assertRaises(urllib.error.HTTPError) as cm:
            urllib.request.urlopen(req, timeout=5)
        self.assertEqual(cm.exception.code, 405)

    def test_markets_lane_is_fixture_and_quote_only(self):
        st = self.j("/cockpit/api/status")
        self.assertEqual(st["markets"], "quote-only")
        self.assertFalse(st["trading"])
        self.assertEqual(st["execution_adapter"], "disabled")
        perps = self.j("/cockpit/api/markets/perps")
        events = self.j("/cockpit/api/markets/events")
        self.assertEqual(perps["feed"], "fixture")
        self.assertEqual(perps["venue"], "Velocity")
        self.assertGreaterEqual(len(perps["markets"]), 5)
        self.assertEqual(events["feed"], "fixture")
        self.assertGreaterEqual(len(events["markets"]), 1)
        self.assertTrue(all(m["quote_only"] for m in perps["markets"] + events["markets"]))
        self.assertNotIn("live", json.dumps(perps).lower())
        self.assertNotIn("live", json.dumps(events).lower())
        q = self.j("/cockpit/api/markets/quote?kind=perp&id=SOL-PERP")
        self.assertTrue(q["ok"] and q["quote_only"])
        self.assertEqual(q["mark"], 100.0)
        for k in ("swapTransaction", "transaction", "serializedTx", "signature", "secretKey"):
            self.assertNotIn(k, q)
        missing = self.j("/cockpit/api/markets/quote?kind=event&id=missing")
        self.assertFalse(missing["ok"])
        self.assertEqual(missing["error"], "n/a")
        mint = self.j("/cockpit/api/genesis")["tokens"][0]["mint"]
        detail = self.j("/cockpit/api/terminal/token/%s" % mint)
        self.assertIn("perp", detail)
        self.assertIsNone(detail["perp"])

    def test_devnet_balance_is_a_devnet_read_and_ignores_cluster(self):
        seen = {}

        def fake_post(url, method, params, timeout=6):
            seen["url"] = url
            seen["method"] = method
            seen["params"] = params
            return {"value": 2_500_000_000}

        orig = S.DEVNET._post
        S.DEVNET._post = fake_post
        try:
            body = self.j("/cockpit/api/devnet/balance?address=%s&cluster=mainnet"
                           "&rpc=https://api.mainnet-beta.solana.com" % S.SOL_MINT)
        finally:
            S.DEVNET._post = orig
        self.assertEqual(seen["method"], "getBalance")
        self.assertEqual(seen["url"], "https://api.devnet.solana.com")
        self.assertEqual(seen["params"][0], S.SOL_MINT)
        self.assertNotIn("mainnet", seen["url"])
        self.assertEqual(body["cluster"], "devnet")
        self.assertEqual(body["lamports"], 2_500_000_000)
        self.assertEqual(body["sol"], 2.5)
        self.assertTrue(body["quote_only"])
        self.assertFalse(body["trading"])
        self.assertTrue(body["grade_path"].endswith(S.SOL_MINT))
        self.assertIn("lane=markets", body["events_path"])
        self.assertIn("viewer=" + S.SOL_MINT, body["events_path"])
        for k in ("swapTransaction", "transaction", "serializedTx", "signature", "secretKey"):
            self.assertNotIn(k, body)
        self.assertNotIn("mainnet", json.dumps(body))

    def test_devnet_balance_failure_is_na_and_bad_address_is_refused(self):
        def boom(url, method, params, timeout=6):
            raise RuntimeError("offline")

        orig = S.DEVNET._post
        S.DEVNET._post = boom
        try:
            body = self.j("/cockpit/api/devnet/balance?address=11111111111111111111111111111111")
        finally:
            S.DEVNET._post = orig
        self.assertFalse(body["ok"])
        self.assertEqual(body["cluster"], "devnet")
        self.assertIsNone(body["sol"])
        self.assertEqual(body["error"], "n/a")
        self.assertFalse(body["trading"])
        req = urllib.request.Request(self.base + "/cockpit/api/devnet/balance?address=not-a-key&cluster=mainnet")
        with self.assertRaises(urllib.error.HTTPError) as cm:
            urllib.request.urlopen(req, timeout=5)
        self.assertEqual(cm.exception.code, 400)
        err = json.loads(cm.exception.read())
        self.assertEqual(err["cluster"], "devnet")
        self.assertEqual(err["error"], "bad address")
        self.assertNotIn("mainnet", json.dumps(err))

    def test_terminal_page_offers_devnet_wallet_connect(self):
        html = self.get("/terminal")[2].decode()
        self.assertIn('id="dosWalletConnect"', html)
        self.assertIn("/cockpit/static/wallet-devnet.js", html)
        self.assertIn("Quotes only", html)
        js = self.get("/cockpit/static/wallet-devnet.js")[2].decode()
        self.assertIn("solana:devnet", js)
        self.assertNotIn("signTransaction", js)

    def test_static_path_traversal_is_refused(self):
        with self.assertRaises(urllib.error.HTTPError) as cm:
            urllib.request.urlopen(self.base + "/cockpit/static/..%2f..%2fserver.py", timeout=5)
        self.assertEqual(cm.exception.code, 404)


class NoTradingSurface(unittest.TestCase):
    """The shipped front end can connect a devnet wallet. It still cannot sign or send a trade."""

    def read(self, rel):
        with open(os.path.join(ROOT, "web", rel), encoding="utf-8") as fh:
            return fh.read()

    def test_execution_adapter_is_hard_disabled(self):
        js = self.read("static/terminal-components.js")
        self.assertRegex(js, r"DOSExecutionAdapter\s*=\s*\{\s*enabled:\s*false")
        self.assertIn("Trading disabled: quote-only preview mode", js)
        self.assertIn("Trading disabled · quotes only", js)

    def test_no_trade_signing_code(self):
        bad = re.compile(r"signTransaction|signAllTransactions|signAndSendTransaction|sendTransaction|"
                         r"sendRawTransaction|window\.solana|window\.phantom|wallet-adapter|requestAccounts|"
                         r"eth_sendTransaction|swapTransaction",
                         re.IGNORECASE)
        for rel in ("terminal.html", "grades.html", "static/terminal-components.js", "static/hud-chrome.js",
                    "static/wallet-devnet.js"):
            self.assertIsNone(bad.search(self.read(rel)), rel)


if __name__ == "__main__":
    unittest.main()
