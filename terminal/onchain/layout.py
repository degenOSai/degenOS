"""Byte layout of the devnet grade attestation (stdlib only, shared by the server, the attest script and tests).

Mirrors program/src/lib.rs. One attestation per graded wallet:

  payload (73 bytes, little endian)
    wallet_hash   32  sha256("degenos-fixture-wallet:" + fixture wallet id); the id itself never goes on chain
    status         1  0 probation, 1 graded, 2 copyable, 3 demoted
    own_bps        4  i32, the wallet's own median P&L in basis points
    copier_bps     4  i32, copier net expectancy at the realistic copy delay, basis points
    copier_5m_bps  4  i32, copier net expectancy at the conservative delay floor (NA_BPS when unknown)
    n              2  u16, graded copies
    unique_tokens  2  u16
    grader_version 16 ascii, zero padded
    as_of          8  i64, unix seconds of the graded tape's end

  account (123 bytes) = "DOSGRADE" | layout u8 | bump u8 | authority 32 | payload 73 | slot u64
"""
import base64
import hashlib
import struct

DISCRIMINATOR = b"DOSGRADE"
LAYOUT_VERSION = 1
PAYLOAD_LEN = 73
ACCOUNT_LEN = 123
NA_BPS = -2 ** 31
STATUS = ("probation", "graded", "copyable", "demoted")
HASH_DOMAIN = b"degenos-fixture-wallet:"
_PAY = struct.Struct("<32sBiiiHH16sq")
assert _PAY.size == PAYLOAD_LEN

DEVNET_RPC = "https://api.devnet.solana.com"
EXPLORER = "https://explorer.solana.com"


def wallet_hash(wallet_id):
    return hashlib.sha256(HASH_DOMAIN + wallet_id.encode()).digest()


def status_code(row):
    """Same order as the /grades page: copyable, demoted, probation, else graded."""
    if row.get("eligible"):
        return 2
    if row.get("demote_reason"):
        return 3
    if not row.get("probation_passed"):
        return 0
    return 1


def bps(x):
    if x is None:
        return NA_BPS
    v = int(round(float(x) * 10000))
    return max(-2 ** 31 + 1, min(2 ** 31 - 1, v))


def grade_fields(wallet_id, row, own_pnl, grader_version, as_of):
    return {
        "wallet_hash": wallet_hash(wallet_id).hex(),
        "status": STATUS[status_code(row)],
        "own_bps": bps(own_pnl),
        "copier_bps": bps(row.get("copier_exp")),
        "copier_5m_bps": bps(row.get("copier_exp_5m")),
        "n": max(0, min(65535, int(row.get("n") or 0))),
        "unique_tokens": max(0, min(65535, int(row.get("unique_tokens") or 0))),
        "grader_version": str(grader_version),
        "as_of": int(as_of),
    }


def encode_payload(f):
    gv = f["grader_version"].encode("ascii")
    if len(gv) > 16:
        raise ValueError("grader_version longer than 16 bytes")
    return _PAY.pack(bytes.fromhex(f["wallet_hash"]), STATUS.index(f["status"]), f["own_bps"], f["copier_bps"],
                     f["copier_5m_bps"], f["n"], f["unique_tokens"], gv.ljust(16, b"\0"), f["as_of"])


def decode_payload(b):
    h, st, own, cop, cop5, n, ut, gv, as_of = _PAY.unpack(bytes(b))
    if st >= len(STATUS):
        raise ValueError("bad status byte")
    return {"wallet_hash": h.hex(), "status": STATUS[st], "own_bps": own, "copier_bps": cop, "copier_5m_bps": cop5,
            "n": n, "unique_tokens": ut, "grader_version": gv.rstrip(b"\0").decode("ascii"), "as_of": as_of}


def decode_account(data):
    """Decode raw account bytes (or the base64 string from getAccountInfo). Returns None if it is not ours."""
    if isinstance(data, str):
        data = base64.b64decode(data)
    if len(data) != ACCOUNT_LEN or data[:8] != DISCRIMINATOR or data[8] != LAYOUT_VERSION:
        return None
    out = decode_payload(data[42:42 + PAYLOAD_LEN])
    out["slot"] = struct.unpack("<Q", data[42 + PAYLOAD_LEN:])[0]
    out["authority_raw"] = data[10:42].hex()
    return out


def explorer_tx(sig):
    return "%s/tx/%s?cluster=devnet" % (EXPLORER, sig)


def explorer_addr(addr):
    return "%s/address/%s?cluster=devnet" % (EXPLORER, addr)
