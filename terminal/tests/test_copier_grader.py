#!/usr/bin/env python3
"""Copier grader v2 — one test class per audit defect (see grader/README.md).
Synthetic, scrubbed fills only (fake addresses); no network, no keys, nothing written outside tmp."""
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(ROOT, "grader"))

import copier_expectancy as CE

H6 = 6 * 3600
AS_OF = 1_800_000_000
LEAD, COPY, OTHER = "LeadWallet1111", "CopyWallet2222", "OtherWallet333"


def fill(addr, mint, ts, px, side="buy", sol=1.0):
    return {"addr": addr, "wallet": addr[:4], "mint": mint, "side": side, "ts": int(ts),
            "sol": sol, "tokens": sol / px}


class ListSource:
    """In-memory tape with the same range API as copier_expectancy.TapeSource. Records the
    largest t1 it was ever asked for, so tests can prove nothing after as_of is requested."""
    def __init__(self, fills):
        self.fills = list(fills)
        self.max_t1 = 0

    def by_addr(self, addr, t0, t1):
        self.max_t1 = max(self.max_t1, t1)
        return sorted([f for f in self.fills if f["addr"] == addr and t0 <= f["ts"] <= t1], key=lambda f: f["ts"])

    def by_mint(self, mint, t0, t1):
        self.max_t1 = max(self.max_t1, t1)
        return sorted([f for f in self.fills if f["mint"] == mint and t0 <= f["ts"] <= t1], key=lambda f: f["ts"])


def copy_trade(mint, t0, entry_px=1.0, exit_px=1.5, lead_px=0.5, entry_after=130):
    """Leader buys at lead_px; another wallet trades at entry_px `entry_after`s later; the token
    trades at exit_px around entry+6h."""
    return [fill(LEAD, mint, t0, lead_px),
            fill(OTHER, mint, t0 + entry_after, entry_px),
            fill(OTHER, mint, t0 + entry_after + 180, entry_px),          # what a +5m copier gets
            fill(OTHER, mint, t0 + entry_after + H6 + 60, exit_px, side="sell")]


def wallet_history(n, n_tokens, exit_px=1.5, start=AS_OF - 20 * 86400, step=3600 * 8):
    out = []
    for i in range(n):
        out += copy_trade(f"Mint{i % n_tokens:03d}", start + i * step, exit_px=exit_px)
    return out


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        d = self.tmp.name
        self.patches = [
            mock.patch.object(CE, "REG", os.path.join(d, "reg.json")),
            mock.patch.object(CE, "BOT", d),
            mock.patch.object(CE, "OUT", os.path.join(d, "ce.jsonl")),
            mock.patch.object(CE, "TRUST_OUT", os.path.join(d, "trust.json")),
            mock.patch.object(CE, "TAPE", os.path.join(d, "tape.jsonl")),
            mock.patch.object(CE, "LAG_FILE", os.path.join(d, "copy_lag.json")),
            mock.patch.object(CE, "RISK_CACHE", os.path.join(d, "risk.json")),
            mock.patch.dict(os.environ, {"COPY_DELAY_MEDIAN_S": "", "DEGENOS_SMART_LABEL": ""}),
        ]
        for p in self.patches:
            p.start()
        CE._CACHE.update(ts=0, data=None)
        json.dump({LEAD: {"label": "lead"}}, open(CE.REG, "w"))

    def tearDown(self):
        for p in reversed(self.patches):
            p.stop()
        CE._CACHE.update(ts=0, data=None)
        self.tmp.cleanup()

    def grade(self, fills, as_of=AS_OF, lag=0, rt_map=None):
        src = ListSource(fills)
        rows = CE.build(as_of=as_of, source=src, write=False, lag=lag, rt_map=rt_map or {})
        return {r["addr"]: r for r in rows}, src

    def write_trust(self, trusted=True, version=CE.GRADER_VERSION):
        json.dump({"trusted": trusted, "grader_version": version}, open(CE.TRUST_OUT, "w"))


# ── Defect 1: copy delay ────────────────────────────────────────────────────────────────────────
class TestDefect1CopyDelay(Base):
    def test_entry_is_not_the_leaders_own_fill(self):
        mf = [fill(LEAD, "M", 1000, 1.0), fill(OTHER, "M", 1060, 1.0), fill(OTHER, "M", 1150, 2.0)]
        self.assertEqual(CE.copier_entry(mf, LEAD, 1000 + 120, AS_OF), (2.0, 1150))

    def test_floor_is_2m_and_5m_and_never_below_measured_lag(self):
        self.assertEqual(CE.delays(None), (120, 300))
        self.assertEqual(CE.delays(60), (120, 300))
        self.assertEqual(CE.delays(462), (462, 462))   # 7.7m measured median beats both floors

    def test_zero_delay_alpha_disappears(self):
        # leader buys at 0.5; first copyable fill (>= +2m) is already 1.0; 6h later 1.0 → gross 0
        fills = []
        for i in range(16):
            fills += copy_trade(f"Mint{i % 5:03d}", AS_OF - 20 * 86400 + i * 28800, exit_px=1.0, lead_px=0.5)
        rows, _ = self.grade(fills)
        r = rows[LEAD]
        self.assertAlmostEqual(r["gross_exp"], 0.0, places=6)   # v1 would have reported +100%
        self.assertEqual(r["delay_s"], 120)
        self.assertEqual(r["delay_cons_s"], 300)

    def test_uncopyable_when_no_fill_within_tolerance(self):
        mf = [fill(LEAD, "M", 1000, 1.0), fill(OTHER, "M", 1000 + 120 + CE.ENTRY_TOL_S + 5, 1.0)]
        self.assertIsNone(CE.copier_entry(mf, LEAD, 1120, AS_OF))

    def test_measured_lag_from_env_file_and_tape_receipts(self):
        with mock.patch.dict(os.environ, {"COPY_DELAY_MEDIAN_S": "462"}):
            self.assertEqual(CE.measured_lag_s(), (462, "env"))
        json.dump({"median_s": 400, "n": 50}, open(CE.LAG_FILE, "w"))
        self.assertEqual(CE.measured_lag_s(), (400, "copy_lag.json"))
        os.remove(CE.LAG_FILE)
        with open(CE.TAPE, "w") as fh:
            for i in range(25):
                fh.write(json.dumps({"ts": 1000 + i, "recv_ts": 1000 + i + 300 + i}) + "\n")
        self.assertEqual(CE.measured_lag_s(), (312, "tape recv_ts"))

    def test_too_few_lag_samples_falls_back_to_floor(self):
        with open(CE.TAPE, "w") as fh:
            for i in range(5):
                fh.write(json.dumps({"ts": 1000, "recv_ts": 2000}) + "\n")
        self.assertEqual(CE.measured_lag_s(), (462, "default prior (<20 receipts)"))

    def test_conservative_5m_grade_is_reported(self):
        fills = []
        for i in range(16):
            t0 = AS_OF - 20 * 86400 + i * 28800
            m = f"Mint{i % 5:03d}"
            fills += [fill(LEAD, m, t0, 1.0), fill(OTHER, m, t0 + 130, 1.0),
                      fill(OTHER, m, t0 + 310, 1.4), fill(OTHER, m, t0 + 130 + H6, 1.4),
                      fill(OTHER, m, t0 + 310 + H6, 1.4)]
        r = self.grade(fills)[0][LEAD]
        self.assertGreater(r["copier_exp"], r["copier_exp_5m"])
        self.assertLess(r["copier_exp_5m"], 0)        # +5m entry at 1.4 → flat gross, negative net


# ── Defect 2: look-ahead ────────────────────────────────────────────────────────────────────────
class TestDefect2NoLookahead(Base):
    def test_no_fallback_to_far_future_fills(self):
        mf = [fill(OTHER, "M", 1000, 1.0), fill(OTHER, "M", 1000 + H6 + 5 * 3600, 50.0)]
        self.assertEqual(CE.forward_mark(mf, LEAD, 1000, AS_OF), (None, "unmarked"))

    def test_own_sells_and_buys_never_set_the_mark(self):
        mf = [fill(LEAD, "M", 1000 + H6, 9.0, side="sell"), fill(LEAD, "M", 1000 + H6 + 10, 9.0),
              fill(OTHER, "M", 1000 + H6 + 20, 1.2)]
        px, st = CE.forward_mark(mf, LEAD, 1000, AS_OF)
        self.assertEqual((round(px, 6), st), (1.2, "ok"))

    def test_immature_buys_are_skipped_not_marked(self):
        entry = AS_OF - H6                              # window end = entry + 6h + 90m > as_of
        mf = [fill(OTHER, "M", entry + 10, 1.0), fill(OTHER, "M", AS_OF - 5, 3.0)]
        self.assertEqual(CE.forward_mark(mf, LEAD, entry, AS_OF), (None, "immature"))

    def test_stale_mark_uses_only_information_before_the_mark_time(self):
        mf = [fill(OTHER, "M", 1000 + 3600, 0.7), fill(OTHER, "M", 1000 + H6 + 3 * 3600, 5.0)]
        px, st = CE.forward_mark(mf, LEAD, 1000, AS_OF)
        self.assertEqual((round(px, 6), st), (0.7, "stale"))

    def test_lookahead_regression_future_pump_does_not_change_grades(self):
        """THE regression test: grading as of T must be identical whether or not the tape already
        holds fills after T. v1 failed this (future fallback + newest-5000 cap + no maturity)."""
        base = wallet_history(16, 5, exit_px=1.1)
        rows_a, src_a = self.grade(base)
        future = []
        for i in range(5):
            m = f"Mint{i:03d}"
            future += [fill(OTHER, m, AS_OF + 60 * (k + 1), 40.0) for k in range(50)]
            future += [fill(LEAD, m, AS_OF + 30, 40.0, side="sell")]
        rows_b, src_b = self.grade(base + future)
        strip = lambda r: {k: v for k, v in r.items() if k != "lag_source"}
        self.assertEqual(strip(rows_a[LEAD]), strip(rows_b[LEAD]))
        self.assertLessEqual(src_b.max_t1, AS_OF)       # the source was never asked past as_of

    def test_build_uses_fixed_window_not_newest_n(self):
        old = copy_trade("MintOld", AS_OF - 40 * 86400, exit_px=10.0)   # outside 30d window
        rows, _ = self.grade(wallet_history(16, 5, exit_px=1.1) + old)
        self.assertEqual(rows[LEAD]["n"], 16)


# ── Defect 3: $500 round-trip haircut ───────────────────────────────────────────────────────────
class TestDefect3RoundTripHaircut(Base):
    def test_net_return_math(self):
        f = (CE.PLATFORM_FEE_PCT + 0.0035 * 100 / 500 * 100) / 100       # SOL $100, $500 copy
        self.assertAlmostEqual(CE.net_return(0.0, 4.0, sol_usd=100), 0.96 * (1 - f) ** 2 - 1, places=9)
        self.assertAlmostEqual(CE.net_return(0.0, sol_usd=100), 0.90 * (1 - f) ** 2 - 1, places=9)
        self.assertLess(CE.net_return(0.05), 0)           # +5% gross does not survive the trip

    def test_measured_rt_from_token_risk_cache(self):
        json.dump({"MintA": {"rt": {"status": "ok", "rt_cost_pct": 3.5}},
                   "MintB": {"rt": {"status": "no_sell_route", "rt_cost_pct": None}}},
                  open(CE.RISK_CACHE, "w"))
        self.assertEqual(CE._rt_map(), {"MintA": 3.5})

    def test_grade_is_net_and_gross_is_kept_for_transparency(self):
        rows, _ = self.grade(wallet_history(16, 5, exit_px=1.5), rt_map={f"Mint{i:03d}": 2.0 for i in range(5)})
        r = rows[LEAD]
        self.assertAlmostEqual(r["gross_exp"], 0.5, places=6)
        self.assertAlmostEqual(r["copier_exp"], round(CE.net_return(0.5, 2.0), 4), places=4)
        self.assertEqual(r["rt_measured_share"], 1.0)


# ── Defect 4: probation gate + trusted() enforced ───────────────────────────────────────────────
class TestDefect4ProbationAndTrust(Base):
    def test_probation_needs_15_trades_and_5_tokens(self):
        self.assertFalse(self.grade(wallet_history(14, 5))[0][LEAD]["probation_passed"])
        self.assertFalse(self.grade(wallet_history(15, 4))[0][LEAD]["probation_passed"])
        r = self.grade(wallet_history(15, 5))[0][LEAD]
        self.assertTrue(r["probation_passed"])
        self.assertEqual((r["n"], r["unique_tokens"]), (15, 5))

    def test_v1_trust_file_never_opens_the_gate(self):
        self.write_trust(True, version=None)
        self.assertFalse(CE.trusted())
        self.write_trust(True)
        self.assertTrue(CE.trusted())

    def test_eligible_requires_probation_and_trust(self):
        rtm = {f"Mint{i:03d}": 2.0 for i in range(5)}
        good = self.grade(wallet_history(16, 5, exit_px=1.5), rt_map=rtm)[0][LEAD]
        thin = self.grade(wallet_history(8, 2, exit_px=1.5), rt_map=rtm)[0][LEAD]
        self.write_trust(False)
        self.assertFalse(CE.eligible(LEAD, good))
        self.write_trust(True)
        self.assertTrue(CE.eligible(LEAD, good))
        self.assertFalse(CE.eligible(LEAD, thin))

    def test_trust_is_computed_over_cleared_wallets_only(self):
        CE._write_trust({f"W{i}": [0.1] * 15 for i in range(3)}, n_iter=20)
        t = json.load(open(CE.TRUST_OUT))
        self.assertFalse(t["trusted"])
        self.assertEqual(t["grader_version"], CE.GRADER_VERSION)
        self.assertIn("n>=15", t["cleared_rule"])

    def test_v1_rows_are_ignored_by_load_and_multiplier(self):
        with open(CE.OUT, "w") as fh:
            fh.write(json.dumps({"addr": LEAD, "copier_exp": 0.9, "copier_wr": 0.9, "n": 4}) + "\n")
        self.write_trust(True)
        self.assertEqual(CE.load(), {})
        self.assertEqual(CE.multiplier(LEAD), 1.0)

class TestDefect5Demotion(Base):
    def _decaying(self):
        good = wallet_history(10, 5, exit_px=1.6, start=AS_OF - 25 * 86400)
        bad = []
        for i in range(10):
            bad += copy_trade(f"Mint{i % 5:03d}", AS_OF - 10 * 86400 + i * 28800, exit_px=0.6)
        return good + bad

    def test_trailing_10_negative_flags_demotion(self):
        r = self.grade(self._decaying())[0][LEAD]
        self.assertIsNotNone(r["trail10"])
        self.assertLess(r["trail10"], 0)
        self.assertIn("trailing-10", r["demote_reason"])
        self.assertFalse(CE.eligible(LEAD, r))

    def test_fingerprint_toxicity_and_cold_demote(self):
        self.assertEqual(CE.demote_reason({"trail10": 0.2}, {"veto": True}), "exit-fingerprint toxic")
        self.assertIn("cold", CE.demote_reason({"cold": True}))
        self.assertIsNone(CE.demote_reason({"trail10": 0.2}))

    def test_demoted_wallet_is_vetoed_by_multiplier(self):
        bad = self.grade(self._decaying())[0][LEAD]
        with open(CE.OUT, "w") as fh:
            fh.write(json.dumps(bad) + "\n")
        self.write_trust(True)
        self.assertEqual(CE.multiplier(LEAD), 0.0)


class TestJsonlTapeRangeReads(unittest.TestCase):
    def test_between_reads_are_bounded_and_uncapped(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "tape.jsonl")
            fills = [fill(LEAD, "MintA", AS_OF - i * 60, 1.0) for i in range(5000)]
            with open(path, "w") as fh:
                fh.write("".join(json.dumps(f) + "\n" for f in fills))
            src = CE.TapeSource(path)
            rows = src.by_addr(LEAD, AS_OF - 3000 * 60, AS_OF - 1000 * 60)
            self.assertEqual(len(rows), 2001)                       # no newest-N cap
            self.assertTrue(all(AS_OF - 3000 * 60 <= r["ts"] <= AS_OF - 1000 * 60 for r in rows))
            self.assertEqual(len(src.by_mint("MintA", AS_OF + 1, AS_OF + 10**6)), 0)


# ── Review follow-ups: D1–D3 ─────────────────────────────────────────────────
def unmarked_trade(mint, t0):
    """Leader buys, a copier can enter, but nobody trades the token near +6h → unmarked."""
    return [fill(LEAD, mint, t0, 0.5), fill(OTHER, mint, t0 + 130, 1.0)]


class TestReviewD1DelayDefault(Base):
    def test_default_is_462s_until_20_receipts(self):
        self.assertEqual(CE.COPY_DELAY_DEFAULT_S, 462)
        self.assertEqual(CE.measured_lag_s()[0], 462)
        self.assertEqual(CE.delays(462), (462, 462))

    def test_env_overrides_default(self):
        with mock.patch.dict(os.environ, {"COPY_DELAY_MEDIAN_S": "300"}):
            self.assertEqual(CE.measured_lag_s(), (300, "env"))

    def test_20_real_receipts_replace_the_default(self):
        with open(CE.TAPE, "w") as fh:
            for i in range(20):
                fh.write(json.dumps({"ts": 1000, "recv_ts": 1200}) + "\n")
        self.assertEqual(CE.measured_lag_s(), (200, "tape recv_ts"))

    def test_both_delay_grades_still_required(self):
        rtm = {f"Mint{i:03d}": 2.0 for i in range(5)}
        r = self.grade(wallet_history(16, 5, exit_px=1.5), rt_map=rtm)[0][LEAD]
        self.write_trust(True)
        self.assertTrue(CE.eligible(LEAD, r))
        self.assertFalse(CE.eligible(LEAD, {**r, "copier_exp_5m": 0.0}))
        self.assertFalse(CE.eligible(LEAD, {**r, "copier_exp": 0.04}))


class TestReviewD2UnmarkedGates(Base):
    def history(self, n_marked, n_unmarked):
        out = wallet_history(n_marked, 5, exit_px=1.5)
        for j in range(n_unmarked):
            out += unmarked_trade(f"UMint{j:03d}", AS_OF - 25 * 86400 + j * 3600 * 9 + 1800)
        return out

    def test_row_shows_unmarked_share_and_stress_grade(self):
        r = self.grade(self.history(16, 2))[0][LEAD]
        self.assertEqual(r["n_unmarked"], 2)
        self.assertAlmostEqual(r["unmarked_share"], round(2 / 18, 3))
        self.assertIn("copier_exp_stress", r)
        self.assertGreater(r["copier_exp_stress"], 0)
        self.assertTrue(r["probation_passed"])

    def test_unmarked_share_over_20pct_fails_probation_and_eligible(self):
        rtm = {f"Mint{i:03d}": 2.0 for i in range(5)}
        r = self.grade(self.history(16, 5), rt_map=rtm)[0][LEAD]   # 5/21 = 23.8%
        self.assertGreater(r["unmarked_share"], 0.20)
        self.assertFalse(r["probation_passed"])
        self.write_trust(True)
        self.assertFalse(CE.eligible(LEAD, r))

    def test_stress_grade_must_stay_positive(self):
        row = {"n": 20, "unique_tokens": 6, "unmarked_share": 0.15, "copier_exp_stress": -0.01}
        self.assertFalse(CE.passes_probation(row))
        self.assertTrue(CE.passes_probation({**row, "copier_exp_stress": 0.02}))

    def test_missing_numbers_fail_closed(self):
        row = {"n": 20, "unique_tokens": 6}
        self.assertFalse(CE.passes_probation(row))
        self.assertFalse(CE.passes_probation({**row, "unmarked_share": 0.0}))
        self.assertFalse(CE.passes_probation({**row, "copier_exp_stress": 0.1}))


class TestReviewD3RoundTrip(Base):
    def test_eligible_needs_half_measured_round_trips(self):
        self.write_trust(True)
        half = {f"Mint{i:03d}": 2.0 for i in range(2)}            # 2 of 5 mints measured → < 50%
        r = self.grade(wallet_history(16, 5, exit_px=1.5), rt_map=half)[0][LEAD]
        self.assertLess(r["rt_measured_share"], 0.5)
        self.assertFalse(CE.eligible(LEAD, r))
        self.assertFalse(CE.eligible(LEAD, {**r, "rt_measured_share": None}))

    def test_measured_rt_over_50pct_is_uncopyable(self):
        rtm = {"Mint000": 60.0, **{f"Mint{i:03d}": 2.0 for i in range(1, 5)}}
        r = self.grade(wallet_history(20, 5, exit_px=1.5), rt_map=rtm)[0][LEAD]
        self.assertEqual(r["n_rt_uncopyable"], 4)
        self.assertEqual(r["n"], 16)
        self.assertEqual(r["rt_measured_share"], 1.0)

    def test_fee_excludes_pool_fees_already_in_the_jupiter_quote(self):
        src = open(CE.__file__).read()
        self.assertIn("already includes AMM pool/LP fees", src)

class TestReviewFeeModel(Base):
    def test_priority_tip_is_fixed_sol_per_side(self):
        self.assertEqual(CE.PRIORITY_TIP_SOL, 0.0035)
        base = CE.side_fee_pct(500, 70.42, platform_fee_included=True)
        self.assertAlmostEqual(base, 0.0035 * 70.42 / 500 * 100, places=9)       # ≈ 0.049%

    def test_small_copy_sizes_pay_more_percent(self):
        p500 = CE.side_fee_pct(500, 100, platform_fee_included=True)
        p50 = CE.side_fee_pct(50, 100, platform_fee_included=True)
        p10 = CE.side_fee_pct(10, 100, platform_fee_included=True)
        self.assertAlmostEqual(p50, 10 * p500, places=9)
        self.assertAlmostEqual(p10, 3.5, places=9)                               # $0.35 on a $10 copy
        self.assertLess(CE.net_return(0.0, 2.0, size_usd=10, sol_usd=100),
                        CE.net_return(0.0, 2.0, size_usd=500, sol_usd=100))
        self.assertLessEqual(CE.side_fee_pct(0.01, 1000), 100.0)                # capped, never > 100%

    def test_sol_price_cache_then_env_then_fallback(self):
        """Order: fresh cached RT-quote price (<= 6h) → SOL_USD setting → $250."""
        now = AS_OF
        self.assertEqual(CE.sol_usd_price(now=now), (CE.SOL_USD_FALLBACK, "fallback"))
        self.assertEqual(CE.SOL_USD_FALLBACK, 250.0)
        with mock.patch.dict(os.environ, {"SOL_USD": "80"}):
            self.assertEqual(CE.sol_usd_price(now=now), (80.0, "env"))          # no fresh cache → setting
        json.dump({"A": {"rt": {"status": "ok", "rt_cost_pct": 2, "sol_usd": 70.42, "ts": now - 600}},
                   "B": {"rt": {"status": "ok", "rt_cost_pct": 2, "sol_usd": 65.0, "ts": now - 7200}},
                   "C": {"rt": {"status": "ok", "rt_cost_pct": 2, "sol_usd": 10.0, "ts": now - 86400}}},
                  open(CE.RISK_CACHE, "w"))
        self.assertEqual(CE.sol_usd_price(now=now), (70.42, "token_risk_cache"))   # freshest wins
        with mock.patch.dict(os.environ, {"SOL_USD": "80"}):
            self.assertEqual(CE.sol_usd_price(now=now), (70.42, "token_risk_cache"))   # cache beats setting
        json.dump({"C": {"rt": {"status": "ok", "rt_cost_pct": 2, "sol_usd": 10.0, "ts": now - 6 * 3600 - 1}}},
                  open(CE.RISK_CACHE, "w"))
        with mock.patch.dict(os.environ, {"SOL_USD": "80"}):
            self.assertEqual(CE.sol_usd_price(now=now), (80.0, "env"))          # >6h cache ignored

    def test_platform_fee_not_added_twice_when_quote_carries_it(self):
        json.dump({"MintA": {"rt": {"status": "ok", "rt_cost_pct": 3.0, "platform_fee_bps": 75}},
                   "MintB": {"rt": {"status": "ok", "rt_cost_pct": 3.0}}}, open(CE.RISK_CACHE, "w"))
        m = CE._rt_map()
        self.assertEqual(m["MintA"], {"rt": 3.0, "platform_fee_included": True})
        self.assertEqual(m["MintB"], 3.0)
        with_fee = CE.net_return(0.2, 3.0, sol_usd=100, platform_fee_included=True)
        without = CE.net_return(0.2, 3.0, sol_usd=100, platform_fee_included=False)
        tip = 0.0035 * 100 / 500
        self.assertAlmostEqual(with_fee, 1.2 * 0.97 * (1 - tip) ** 2 - 1, places=9)
        self.assertAlmostEqual(without, 1.2 * 0.97 * (1 - tip - CE.PLATFORM_FEE_PCT / 100) ** 2 - 1, places=9)

    def test_fallback_path_always_adds_platform_fee(self):
        a = CE.net_return(0.2, None, sol_usd=100, platform_fee_included=True)
        b = CE.net_return(0.2, None, sol_usd=100, platform_fee_included=False)
        self.assertEqual(a, b)

    def test_platform_fee_comes_from_fee_config(self):
        import fee_config
        self.assertAlmostEqual(CE.PLATFORM_FEE_PCT, fee_config.DEFAULT_FEE_BPS / 100)
        self.assertEqual(fee_config.DEFAULT_FEE_BPS, 75)

    def test_graded_rows_carry_price_and_fee(self):
        rtm = {f"Mint{i:03d}": 2.0 for i in range(5)}
        rows = CE.build(as_of=AS_OF, source=ListSource(wallet_history(16, 5)), write=False, lag=0,
                        rt_map=rtm, sol_usd=70.0)
        r = {x["addr"]: x for x in rows}[LEAD]
        self.assertEqual(r["sol_usd"], 70.0)
        self.assertEqual(r["sol_usd_source"], "arg")
        self.assertAlmostEqual(r["fee_side_pct"], round(CE.side_fee_pct(500, 70.0), 3))


# ── Fee-model rulings ─────────────────────────────────────────────────
class TestReviewRulingsFeeLabelAndPaper(Base):
    def test_rows_label_the_modeled_platform_fee(self):
        self.assertEqual(CE.PLATFORM_FEE_LABEL, "modeled platform fee 0.75%")
        rtm = {f"Mint{i:03d}": 2.0 for i in range(5)}
        r = self.grade(wallet_history(16, 5), rt_map=rtm)[0][LEAD]
        self.assertEqual(r["platform_fee_note"], "modeled platform fee 0.75%")
        incl = {f"Mint{i:03d}": {"rt": 2.0, "platform_fee_included": True} for i in range(5)}
        r2 = self.grade(wallet_history(16, 5), rt_map=incl)[0][LEAD]
        self.assertIsNone(r2["platform_fee_note"])
        self.assertGreater(r2["copier_exp"], r["copier_exp"])                   # fee not charged twice

class TestReviewFallbackDependence(Base):
    def recs(self, meas_wins, meas_n, fb_wins, fb_n):
        out = [{"net": 0.1 if i < meas_wins else -0.1, "rt_measured": True} for i in range(meas_n)]
        out += [{"net": 0.1 if i < fb_wins else -0.1, "rt_measured": False} for i in range(fb_n)]
        return out

    def test_wilson_interval(self):
        lo, hi = CE.wilson_interval(10, 20)
        self.assertAlmostEqual(lo, 0.299, places=3)
        self.assertAlmostEqual(hi, 0.701, places=3)
        self.assertEqual(CE.wilson_interval(0, 0), (0.0, 1.0))

    def test_hit_rate_reported_two_ways(self):
        h = CE.hit_rates(self.recs(6, 10, 3, 5))
        self.assertEqual(h["copier_wr"], 0.6)
        self.assertEqual(h["copier_wr_ex_fallback"], 0.6)
        self.assertEqual(h["n_fallback_rt"], 5)
        self.assertFalse(h["fallback_dependent"])
        self.assertTrue(h["publishable"])

    def test_divergence_beyond_wilson_is_not_publishable(self):
        h = CE.hit_rates(self.recs(2, 10, 15, 15))          # all 72% vs measured 20%
        self.assertTrue(h["fallback_dependent"])
        self.assertEqual(h["publish_note"], "fallback-dependent, not publishable")
        self.assertFalse(h["publishable"])
        self.assertTrue(CE.hit_rates(self.recs(0, 0, 5, 10))["fallback_dependent"])   # nothing measured
        self.assertFalse(CE.hit_rates(self.recs(5, 10, 0, 0))["fallback_dependent"])  # no fallback trades

    def test_graded_row_flags_fallback_dependence(self):
        """Measured mints lose, fallback mints win → the grade only looks good because of fallback trades."""
        fills = []
        for i in range(20):
            win = i % 4 != 0                                  # Mint000 (measured) loses, others win
            fills += copy_trade(f"Mint{i % 4:03d}", AS_OF - 20 * 86400 + i * 28800,
                                exit_px=1.5 if win else 0.5)
        r = self.grade(fills, rt_map={"Mint000": 2.0, "Mint001": 2.0})[0][LEAD]
        self.assertEqual(r["n_fallback_rt"], 10)
        self.assertIsNotNone(r["copier_wr_ex_fallback"])
        self.assertIn("copier_wr_wilson", r)
        self.assertTrue(r["fallback_dependent"])

# ── Final fixes ───────────────────────────────────────────────────────────────
class TestReviewFinalFixes(Base):
    def test_graded_row_shows_coverage_note(self):
        fills = wallet_history(16, 5, exit_px=1.5)
        for j in range(7):                                       # 7 / 23 = 30% unmarked
            fills += [fill(LEAD, f"UMint{j:03d}", AS_OF - 25 * 86400 + j * 3600 * 9 + 1800, 0.5),
                      fill(OTHER, f"UMint{j:03d}", AS_OF - 25 * 86400 + j * 3600 * 9 + 1930, 1.0)]
        r = self.grade(fills, rt_map={f"Mint{i:03d}": 2.0 for i in range(5)})[0][LEAD]
        self.assertGreater(r["unmarked_share"], 0.25)
        self.assertEqual(r["coverage_note"], "coverage too thin")
        self.assertFalse(r["probation_passed"])
        self.write_trust(True)
        self.assertFalse(CE.eligible(LEAD, r))
        self.assertEqual(CE.quality_block(r), "coverage too thin")


if __name__ == "__main__":
    unittest.main()
