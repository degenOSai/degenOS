#!/usr/bin/env python3
"""Devnet attestation tests: byte layout, devnet-only guards, the cached signatures, and the read-back check.
Offline: the RPC is faked, nothing here touches a network."""
import base64
import json
import os
import re
import struct
import sys
import tempfile
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, ROOT)

import server as S  # noqa: E402
from onchain import attest as A, devnet as D, layout as L  # noqa: E402

B58 = re.compile(r"^[1-9A-HJ-NP-Za-km-z]{32,88}$")
CACHE = os.path.join(ROOT, "onchain", "attestations.json")


def account_bytes(fields, authority=b"\x07" * 32, slot=123):
    return (L.DISCRIMINATOR + bytes([L.LAYOUT_VERSION, 255]) + authority + L.encode_payload(fields)
            + struct.pack("<Q", slot))


class Layout(unittest.TestCase):
    F = {"wallet_hash": L.wallet_hash("DemoTest").hex(), "status": "copyable", "own_bps": 4440, "copier_bps": -2065,
         "copier_5m_bps": L.NA_BPS, "n": 26, "unique_tokens": 8, "grader_version": "ce-v2-2026-11-25",
         "as_of": 1796050800}

    def test_roundtrip(self):
        p = L.encode_payload(self.F)
        self.assertEqual(len(p), L.PAYLOAD_LEN)
        self.assertEqual(L.decode_payload(p), self.F)

    def test_account_decode(self):
        raw = account_bytes(self.F)
        self.assertEqual(len(raw), L.ACCOUNT_LEN)
        got = L.decode_account(base64.b64encode(raw).decode())
        self.assertEqual({k: got[k] for k in self.F}, self.F)
        self.assertEqual(got["slot"], 123)
        self.assertIsNone(L.decode_account(b"NOTGRADE" + raw[8:]))
        self.assertIsNone(L.decode_account(raw[:-1]))

    def test_bps_and_status(self):
        self.assertEqual(L.bps(0.1234), 1234)
        self.assertEqual(L.bps(None), L.NA_BPS)
        self.assertEqual(L.bps(1e9), 2 ** 31 - 1)
        self.assertEqual(L.status_code({"eligible": True}), 2)
        self.assertEqual(L.status_code({"demote_reason": "x", "probation_passed": True}), 3)
        self.assertEqual(L.status_code({"probation_passed": False}), 0)
        self.assertEqual(L.status_code({"probation_passed": True}), 1)
        with self.assertRaises(ValueError):
            L.encode_payload(dict(self.F, grader_version="x" * 17))

    def test_wallet_id_is_hashed(self):
        h = L.wallet_hash("DemoAbc")
        self.assertEqual(len(h), 32)
        self.assertNotIn(b"DemoAbc", L.encode_payload(dict(self.F, wallet_hash=h.hex())))

    def test_matches_the_rust_program(self):
        with open(os.path.join(ROOT, "onchain", "program", "src", "lib.rs")) as fh:
            rs = fh.read()
        self.assertIn('b"DOSGRADE"', rs)
        self.assertIn('SEED: &[u8] = b"grade"', rs)
        self.assertRegex(rs, r"PAYLOAD_LEN: usize = 32 \+ 1 \+ 4 \+ 4 \+ 4 \+ 2 \+ 2 \+ 16 \+ 8;")
        self.assertRegex(rs, r"ACCOUNT_LEN: usize = 8 \+ 1 \+ 1 \+ 32 \+ PAYLOAD_LEN \+ 8;")
        self.assertEqual(8 + 1 + 1 + 32 + L.PAYLOAD_LEN + 8, L.ACCOUNT_LEN)


class DevnetOnly(unittest.TestCase):
    def test_rpc_guards(self):
        for bad in ("https://api.mainnet-beta.solana.com", "https://example.com", "https://mainnet.helius-rpc.com"):
            with self.assertRaises(ValueError):
                D.devnet_rpc_url(bad)
            with self.assertRaises(SystemExit):
                A.check_rpc(bad)
        self.assertEqual(A.check_rpc("https://api.devnet.solana.com"), "devnet")
        self.assertEqual(A.check_rpc("http://127.0.0.1:8899"), "localnet")
        self.assertEqual(D.devnet_rpc_url(L.DEVNET_RPC), L.DEVNET_RPC)

    def test_no_mainnet_and_no_signing_in_served_code(self):
        sign = re.compile(r"sendTransaction|signTransaction|Keypair|solders|secret", re.IGNORECASE)
        for rel in ("server.py", "onchain/devnet.py", "onchain/layout.py", "web/grades.html"):
            with open(os.path.join(ROOT, rel)) as fh:
                src = fh.read()
            self.assertIsNone(sign.search(src), rel)
        for rel in ("onchain/devnet.py", "onchain/layout.py", "onchain/attest.py", "web/grades.html"):
            with open(os.path.join(ROOT, rel)) as fh:
                src = fh.read()
            self.assertNotRegex(src.replace('"mainnet" in', ""), r"mainnet-beta|cluster=mainnet", rel)

    def test_explorer_links_are_devnet(self):
        self.assertTrue(L.explorer_tx("abc").endswith("?cluster=devnet"))
        self.assertTrue(L.explorer_addr("abc").endswith("?cluster=devnet"))


class WithFixture(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fx = S.App("fixture").fx
        cls.expected = cls.fx.devnet.expected

    def fake_doc(self, path):
        atts = [dict(f, label="w", pda="Pda%040d" % i, signature="Sig%080d" % i, slot=i)
                for i, f in enumerate(self.expected.values())]
        with open(path, "w") as fh:
            json.dump({"cluster": "devnet", "program_id": "Prog1111111111111111111111111111", "authority": "Auth1111",
                       "grader_version": "ce-v2-2026-11-25", "attestations": atts}, fh)
        return atts

    def test_offline_by_default_and_served_from_cache(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "a.json")
            self.fake_doc(p)

            def boom(*a, **k):
                raise AssertionError("network used while verify is off")
            dv = D.Devnet(self.expected, path=p, verify=False, post=boom)
            s = dv.summary()
            self.assertTrue(s["deployed"])
            self.assertEqual(s["count"], 22)
            self.assertEqual(s["cached_match"], 22)
            self.assertEqual(s["source"], "cached signatures")
            r = dv.row(next(iter(self.expected)))
            self.assertTrue(r["tx_url"].endswith("?cluster=devnet"))
            self.assertTrue(r["matches_grade"])

    def test_read_back_match_tamper_and_outage(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "a.json")
            atts = self.fake_doc(p)
            by_pda = {a["pda"]: a for a in atts}
            tampered = atts[3]["pda"]

            def post(url, method, params):
                self.assertEqual(method, "getMultipleAccounts")
                self.assertIn("devnet", url)
                vals = []
                for k in params[0]:
                    f = {x: by_pda[k][x] for x in self.expected[by_pda[k]["wallet_hash"]]}
                    if k == tampered:
                        f["copier_bps"] += 1
                    vals.append({"owner": "Prog1111111111111111111111111111",
                                 "data": [base64.b64encode(account_bytes(f)).decode(), "base64"]})
                return {"value": vals}
            dv = D.Devnet(self.expected, path=p, verify=True, post=post)
            s = dv.summary()
            self.assertEqual(s["onchain_match"], 21)
            self.assertFalse(s["verified"][tampered])
            self.assertEqual(s["source"], "read back from devnet")

            def down(*a, **k):
                raise OSError("offline")
            dv2 = D.Devnet(self.expected, path=p, verify=True, post=down)
            s2 = dv2.summary()
            self.assertIn("verify_error", s2)
            self.assertEqual(s2["count"], 22)

    def test_no_cache_means_not_deployed(self):
        dv = D.Devnet(self.expected, path="/nonexistent/a.json", verify=True)
        self.assertFalse(dv.summary()["deployed"])
        self.assertIsNone(dv.row("00" * 32))

    @unittest.skipUnless(os.path.exists(CACHE), "no devnet attestations committed yet")
    def test_committed_attestations_match_the_fixture_grades(self):
        with open(CACHE) as fh:
            doc = json.load(fh)
        self.assertEqual(doc["cluster"], "devnet")
        self.assertRegex(doc["program_id"], B58)
        atts = doc["attestations"]
        self.assertEqual(len(atts), 22)
        self.assertEqual(len({a["signature"] for a in atts}), 22)
        self.assertEqual(len({a["pda"] for a in atts}), 22)
        self.assertEqual({a["wallet_hash"] for a in atts}, set(self.expected))
        for a in atts:
            self.assertRegex(a["signature"], B58)
            self.assertRegex(a["pda"], B58)
            self.assertRegex(a["label"], r"^wallet-\d\d$")
            for k, v in self.expected[a["wallet_hash"]].items():
                self.assertEqual(a[k], v, (a["label"], k))
        self.assertEqual(self.fx.devnet.summary(check=False)["cached_match"], 22)


if __name__ == "__main__":
    unittest.main()
