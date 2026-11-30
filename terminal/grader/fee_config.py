#!/usr/bin/env python3
"""Modeled platform fee for the copier grader (public extract, read-only).

The grader nets every copied trade for the platform fee a real execution path would charge. In this
extract there is no execution path at all: the fee is a modeled constant (75 bps by default), which can
be overridden with an optional JSON file at $DEGENOS_DATA_DIR/fee_config.json ({"fee_bps": 75}).
Nothing here holds or reads an account, a key, or a wallet.
"""
import json
import os
import sys

DATA_DIR = os.environ.get("DEGENOS_DATA_DIR") or os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "data")
PATH = os.path.join(DATA_DIR, "fee_config.json")
DEFAULT_FEE_BPS = 75
FALLBACK_PCT = 0.75


def platform_fee_pct():
    """-> (pct, source). source is "fee_config" for the documented default or a readable file, and
    "fallback" (with a stderr warning) when a file exists but is unreadable or out of range, so a
    broken config never hides behind a number that happens to match."""
    try:
        if os.path.exists(PATH):
            with open(PATH, encoding="utf-8") as fh:
                bps = float(json.load(fh).get("fee_bps", DEFAULT_FEE_BPS))
        else:
            bps = float(DEFAULT_FEE_BPS)
        if not (0 <= bps <= 1000):
            raise ValueError(f"fee_bps out of range: {bps}")
        return bps / 100.0, "fee_config"
    except Exception as e:
        print(f"[fee_config] WARNING: could not read fee config ({type(e).__name__}: {e}); "
              f"using fallback {FALLBACK_PCT}%", file=sys.stderr)
        return FALLBACK_PCT, "fallback"


if __name__ == "__main__":
    print(platform_fee_pct())
