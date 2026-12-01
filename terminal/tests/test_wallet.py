#!/usr/bin/env python3
"""Devnet wallet balance and the front-end connect guard. Offline: the RPC is faked."""
import inspect
import os
import re
import sys
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "extract"))

import markets as MK  # noqa: E402
from onchain import devnet as D, layout as L  # noqa: E402

SOL_MINT = "So11111111111111111111111111111111111111112"
WEB = os.path.join(ROOT, "web")


def read(rel):
    with open(os.path.join(WEB, rel), encoding="utf-8") as fh:
        return fh.read()


class BalanceRead(unittest.TestCase):
    def test_address_must_be_32_bytes(self):
        self.assertEqual(len(D.b58decode(SOL_MINT)), 32)
        self.assertEqual(D.require_pubkey(SOL_MINT), SOL_MINT)
        self.assertEqual(D.b58decode("1" * 32), b"\x00" * 32)
        raw = os.urandom(32)
        self.assertEqual(D.b58decode(MK.b58encode(raw)), raw)
        for bad in ("", "0OIl", "short", "not a key", SOL_MINT + "a"):
            with self.assertRaises(ValueError):
                D.require_pubkey(bad)

    def test_balance_calls_get_balance_on_the_hard_coded_devnet_host(self):
        self.assertEqual(D.WALLET_RPC, "https://api.devnet.solana.com")
        self.assertEqual(D.WALLET_RPC, L.DEVNET_RPC)
        self.assertEqual(list(inspect.signature(D.sol_balance).parameters), ["address", "post"])
        seen = {}

        def post(url, method, params, timeout=6):
            seen["url"] = url
            seen["method"] = method
            seen["params"] = params
            return {"value": 42}

        out = D.sol_balance("  " + SOL_MINT + "  ", post=post)
        self.assertEqual(seen["method"], "getBalance")
        self.assertEqual(seen["url"], D.WALLET_RPC)
        self.assertNotIn("mainnet", seen["url"])
        self.assertEqual(seen["params"][0], SOL_MINT)
        self.assertEqual(out["lamports"], 42)
        self.assertAlmostEqual(out["sol"], 42 / 1_000_000_000)
        self.assertEqual(out["cluster"], "devnet")
        self.assertTrue(out["quote_only"])
        self.assertFalse(out["trading"])
        self.assertNotIn("signature", out)

    def test_transport_failure_is_na_and_does_not_raise(self):
        def post(url, method, params, timeout=6):
            raise RuntimeError("offline")

        out = D.sol_balance(SOL_MINT, post=post)
        self.assertFalse(out["ok"])
        self.assertEqual(out["cluster"], "devnet")
        self.assertIsNone(out["sol"])
        self.assertIsNone(out["lamports"])
        self.assertEqual(out["error"], "n/a")
        self.assertFalse(out["trading"])

    def test_bad_address_never_calls_the_rpc(self):
        def post(*_a, **_k):
            raise AssertionError("rpc should not be called")

        with self.assertRaises(ValueError):
            D.sol_balance("mainnet", post=post)

    def test_negative_lamports_are_na(self):
        out = D.sol_balance(SOL_MINT, post=lambda *_a, **_k: {"value": -1})
        self.assertFalse(out["ok"])
        self.assertIsNone(out["sol"])


class WalletFrontEnd(unittest.TestCase):
    def test_wallet_script_is_devnet_connect_and_message_only(self):
        js = read("static/wallet-devnet.js")
        self.assertIn("var DEVNET_CHAIN = 'solana:devnet';", js)
        self.assertIn("'solana:mainnet'", js)
        self.assertIn("'solana:mainnet-beta'", js)
        self.assertIn("verify you own this wallet", js)
        self.assertIn("solana:signMessage", js)
        self.assertIn("/cockpit/api/devnet/balance?address=", js)
        self.assertIn("The wallet reported mainnet, so it was not connected.", js)
        self.assertIn("The wallet did not report devnet, so it was not connected.", js)
        self.assertIn("The wallet also reported mainnet.", js)
        self.assertNotIn("https://", js)
        self.assertNotIn("http://", js)
        self.assertNotIn("localStorage", js)
        self.assertNotIn("sessionStorage", js)
        self.assertNotIn("indexedDB", js)
        for name in ("Phantom", "Solflare", "Backpack", "privateKey", "secretKey"):
            self.assertNotIn(name, js)
        self.assertNotIn("enabled: true", js)
        self.assertNotIn("DOSExecutionAdapter", js)
        signed = set(re.findall(r"\.sign[A-Za-z]+", js))
        # signMessage is the request. signature is the bytes the wallet returned.
        self.assertEqual(signed, {".signMessage", ".signature"})

    def test_pages_mount_the_control_and_keep_quotes_disabled(self):
        for rel in ("terminal.html", "grades.html"):
            html = read(rel)
            self.assertIn('id="dosWalletConnect"', html)
            self.assertIn("/cockpit/static/wallet-devnet.js", html)
        trade = read("static/terminal-components.js")
        self.assertIn("Trading disabled · quotes only", trade)
        self.assertRegex(trade, r"DOSExecutionAdapter\s*=\s*\{\s*enabled:\s*false")
        self.assertIn("devnet pm-AMM read", trade)

    def test_server_balance_route_does_not_take_a_cluster(self):
        with open(os.path.join(ROOT, "server.py"), encoding="utf-8") as fh:
            src = fh.read()
        self.assertIn('DEVNET.sol_balance(q.get("address") or "")', src)
        self.assertNotIn("sol_balance(", src.replace('DEVNET.sol_balance(q.get("address") or "")', ""))


if __name__ == "__main__":
    unittest.main()
