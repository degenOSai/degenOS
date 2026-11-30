#!/usr/bin/env python3
"""Write (or re-write) one devnet grade attestation per fixture wallet and refresh attestations.json.

    python3 -m onchain.attest                      # from terminal/, devnet, keypair from $DEGENOS_DEVNET_KEYPAIR
    python3 -m onchain.attest --rpc http://127.0.0.1:8899 --out /tmp/local.json   # local test validator

Needs `pip install -r onchain/requirements-devnet.txt` (solders, for signing). The server itself never signs and
never needs it. Refuses any RPC that is not devnet or localhost: this demo never touches mainnet.
"""
import argparse
import base64
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

from onchain import layout as L  # noqa: E402

CACHE = os.path.join(HERE, "attestations.json")
SYSTEM_PROGRAM = "11111111111111111111111111111111"


def check_rpc(url):
    host = (urllib.parse.urlsplit(url).hostname or "").lower()
    if "mainnet" in url.lower() or not (host in ("127.0.0.1", "localhost") or "devnet" in host):
        raise SystemExit("refusing RPC %r: devnet or localhost only" % url)
    return "devnet" if "devnet" in host else "localnet"


def rpc(url, method, params):
    body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}).encode()
    req = urllib.request.Request(url, body, {"Content-Type": "application/json", "User-Agent": "degenos-attest/1"})
    for attempt in range(5):
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                out = json.loads(r.read())
            if "error" in out:
                raise RuntimeError("%s: %s" % (method, out["error"].get("message")))
            return out["result"]
        except urllib.error.HTTPError as e:
            if e.code in (429, 502, 503) and attempt < 4:
                time.sleep(2 + attempt * 2)
                continue
            raise
        except (urllib.error.URLError, ConnectionError, TimeoutError):
            if attempt < 4 and method != "sendTransaction":   # never blind-resend a transaction
                time.sleep(2 + attempt * 2)
                continue
            raise


def fixture_grades():
    from extract import fixtures as FX, grade_fixture
    world = FX.World(FX.END_FIXED)
    grades, _trust, CE = grade_fixture.grade_world(world)
    own = world.own_pnl()
    labels = {w["addr"]: w["label"] for w in world.wallets}
    rows = [(labels[a], a, r, own.get(a)) for a, r in grades.items()]
    return sorted(rows), CE.GRADER_VERSION, world.end


def main(argv=None):
    from solders.hash import Hash
    from solders.instruction import AccountMeta, Instruction
    from solders.keypair import Keypair
    from solders.message import Message
    from solders.pubkey import Pubkey
    from solders.transaction import Transaction

    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--rpc", default=os.environ.get("DEGENOS_DEVNET_RPC", L.DEVNET_RPC))
    ap.add_argument("--keypair", default=os.environ.get("DEGENOS_DEVNET_KEYPAIR",
                                                        os.path.expanduser("~/.secrets/degenos-devnet-deployer.json")))
    ap.add_argument("--program-id", default=None, help="defaults to the program id in attestations.json")
    ap.add_argument("--out", default=CACHE)
    ap.add_argument("--force", action="store_true", help="re-send even when the on-chain account already matches")
    a = ap.parse_args(argv)

    cluster = check_rpc(a.rpc)
    old = {}
    if os.path.exists(a.out):
        with open(a.out) as fh:
            old = json.load(fh)
    pid = a.program_id or old.get("program_id")
    if not pid:
        raise SystemExit("no --program-id and none in %s" % a.out)
    program = Pubkey.from_string(pid)
    with open(a.keypair) as fh:
        payer = Keypair.from_bytes(bytes(json.load(fh)))   # never printed
    prev = {x["wallet_hash"]: x for x in old.get("attestations", [])} if old.get("program_id") == pid else {}

    rows, gv, as_of = fixture_grades()
    out = []
    for label, addr, row, own in rows:
        f = L.grade_fields(addr, row, own, gv, as_of)
        payload = L.encode_payload(f)
        pda, _bump = Pubkey.find_program_address([b"grade", bytes(payer.pubkey()), bytes.fromhex(f["wallet_hash"])],
                                                 program)
        acct = rpc(a.rpc, "getAccountInfo", [str(pda), {"encoding": "base64", "commitment": "confirmed"}])["value"]
        onchain = L.decode_account(acct["data"][0]) if acct else None
        p = prev.get(f["wallet_hash"])
        same = onchain is not None and {k: onchain[k] for k in f} == f
        if same and p and not a.force:
            sig, slot = p["signature"], p["slot"]
            print("%s  unchanged  %s" % (label, sig[:16]))
        else:
            ix = Instruction(program, b"\x00" + payload, [AccountMeta(payer.pubkey(), True, True),
                                                           AccountMeta(pda, False, True),
                                                           AccountMeta(Pubkey.from_string(SYSTEM_PROGRAM), False, False)])
            bh = rpc(a.rpc, "getLatestBlockhash", [{"commitment": "confirmed"}])["value"]["blockhash"]
            tx = Transaction([payer], Message([ix], payer.pubkey()), Hash.from_string(bh))
            sig = rpc(a.rpc, "sendTransaction", [base64.b64encode(bytes(tx)).decode(),
                                                 {"encoding": "base64", "preflightCommitment": "confirmed"}])
            slot = None
            for _ in range(60):
                st = rpc(a.rpc, "getSignatureStatuses", [[sig]])["value"][0]
                if st and st.get("err"):
                    raise SystemExit("%s failed: %s" % (label, st["err"]))
                if st and st.get("confirmationStatus") in ("confirmed", "finalized"):
                    slot = st["slot"]
                    break
                time.sleep(1)
            if slot is None:
                raise SystemExit("%s not confirmed: %s" % (label, sig))
            print("%s  attested   %s" % (label, sig[:16]))
        out.append(dict(f, label=label, pda=str(pda), signature=sig, slot=slot))

    doc = {"cluster": cluster, "program_id": pid, "authority": str(payer.pubkey()), "grader_version": gv,
           "as_of": as_of, "written_at": int(time.time()), "count": len(out),
           "note": "Devnet only. wallet_hash = sha256('degenos-fixture-wallet:' + fixture wallet id); "
                   "bps fields are basis points, -2147483648 means n/a.",
           "attestations": out}
    with open(a.out, "w") as fh:
        json.dump(doc, fh, indent=1)
        fh.write("\n")
    print("wrote %d attestations to %s" % (len(out), a.out))


if __name__ == "__main__":
    main()
