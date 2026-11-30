"""Read-only view of the devnet grade attestations for the server (stdlib only, never signs anything).

The cached signatures in attestations.json are always served, so /grades works offline. With
DEGENOS_DEVNET_VERIFY=1 the server also reads the attestation accounts back from the public devnet RPC
(getMultipleAccounts, read-only) and reports which ones match the grades it computed itself.
"""
import json
import os
import threading
import time
import urllib.parse
import urllib.request

from . import layout as L

CACHE = os.environ.get("DEGENOS_ATTESTATIONS") or os.path.join(os.path.dirname(os.path.abspath(__file__)), "attestations.json")
TTL = 120


def devnet_rpc_url(url):
    host = (urllib.parse.urlsplit(url).hostname or "").lower()
    if "mainnet" in url.lower() or not (host in ("127.0.0.1", "localhost") or "devnet" in host):
        raise ValueError("devnet or localhost RPC only")
    return url


def _post(url, method, params, timeout=6):
    body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}).encode()
    req = urllib.request.Request(url, body, {"Content-Type": "application/json", "User-Agent": "degenos-extract/1"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        out = json.loads(r.read())
    if "error" in out:
        raise RuntimeError(out["error"].get("message", "rpc error"))
    return out["result"]


class Devnet:
    def __init__(self, expected, path=CACHE, verify=None, rpc=None, post=_post):
        """expected: {wallet_hash_hex: fields} recomputed from the fixture grades at startup."""
        self.expected = expected
        self.verify_on = (os.environ.get("DEGENOS_DEVNET_VERIFY") == "1") if verify is None else verify
        self.rpc = devnet_rpc_url(rpc or os.environ.get("DEGENOS_DEVNET_RPC") or L.DEVNET_RPC)
        self.post = post
        self.doc, self.by_hash = None, {}
        if os.path.exists(path):
            with open(path) as fh:
                doc = json.load(fh)
            if doc.get("cluster") == "devnet":
                self.doc = doc
                self.by_hash = {a["wallet_hash"]: a for a in doc.get("attestations", [])}
        self.fields = [k for k in ("wallet_hash", "status", "own_bps", "copier_bps", "copier_5m_bps", "n",
                                   "unique_tokens", "grader_version", "as_of")]
        self.lock = threading.Lock()
        self.checked = None      # {"at":..., "onchain": {hash: True/False/None}, "error":...}

    def cached_matches(self, h):
        a, e = self.by_hash.get(h), self.expected.get(h)
        return bool(a and e and all(a.get(k) == e.get(k) for k in self.fields))

    def row(self, h):
        a = self.by_hash.get(h)
        if not a:
            return None
        r = {"signature": a["signature"], "tx_url": L.explorer_tx(a["signature"]), "pda": a["pda"],
             "pda_url": L.explorer_addr(a["pda"]), "slot": a.get("slot"), "status": a["status"],
             "matches_grade": self.cached_matches(h)}
        ck = self.checked
        if ck and ck.get("onchain"):
            r["onchain_verified"] = ck["onchain"].get(h)
        return r

    def verify(self, force=False):
        if not (self.verify_on and self.doc):
            return self.checked
        with self.lock:
            if self.checked and not force and time.time() - self.checked["at"] < TTL:
                return self.checked
            res = {"at": int(time.time()), "onchain": {}, "error": None}
            try:
                items = list(self.by_hash.items())
                vals = []
                for i in range(0, len(items), 100):
                    keys = [a["pda"] for _h, a in items[i:i + 100]]
                    vals += self.post(self.rpc, "getMultipleAccounts",
                                      [keys, {"encoding": "base64", "commitment": "confirmed"}])["value"]
                for (h, a), v in zip(items, vals):
                    got = L.decode_account(v["data"][0]) if v and v.get("owner") == self.doc["program_id"] else None
                    exp = self.expected.get(h)
                    res["onchain"][h] = bool(got and exp and all(got[k] == exp[k] for k in self.fields))
            except Exception as e:  # devnet down or offline: keep serving the cached signatures
                res = {"at": int(time.time()), "onchain": {}, "error": "devnet RPC unreachable (%s)" % type(e).__name__}
            self.checked = res
            return res

    def summary(self, check=True):
        if not self.doc:
            return {"ok": True, "deployed": False, "cluster": "devnet",
                    "note": "No devnet attestations cached in this build yet."}
        ck = self.verify() if check else self.checked
        d = self.doc
        hashes = list(self.by_hash)
        out = {"ok": True, "deployed": True, "cluster": "devnet", "program_id": d["program_id"],
               "program_url": L.explorer_addr(d["program_id"]), "authority": d.get("authority"),
               "authority_url": L.explorer_addr(d["authority"]) if d.get("authority") else None,
               "grader_version": d.get("grader_version"), "written_at": d.get("written_at"), "count": len(hashes),
               "cached_match": sum(1 for h in hashes if self.cached_matches(h)),
               "verify_enabled": self.verify_on, "rpc": self.rpc if self.verify_on else None,
               "source": "cached signatures"}
        if ck:
            out["checked_at"] = ck["at"]
            if ck.get("error"):
                out["verify_error"] = ck["error"]
            else:
                out["onchain_match"] = sum(1 for v in ck["onchain"].values() if v)
                out["verified"] = {self.by_hash[h]["pda"]: bool(v) for h, v in ck["onchain"].items()}
                out["source"] = "read back from devnet"
        return out
