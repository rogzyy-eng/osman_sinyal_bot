import json
import os
import unittest
from datetime import datetime
from zoneinfo import ZoneInfo

from sinyal import sizing
from sinyal.__main__ import in_quiet_hours
from sinyal.message import add_sizing, tr_num
from sinyal.setups import finalize, passes_filters
from sinyal import state as st

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CFG = json.load(open(os.path.join(ROOT, "config.json"), encoding="utf-8"))
FEE = 0.0004


class SizingMath(unittest.TestCase):
    def test_size_formula(self):
        # size = 5 / (|e-sl| + (e+sl)*0.0004)
        self.assertAlmostEqual(sizing.position_size(100, 99, 5, FEE), 5 / (1 + 199 * FEE), places=10)

    def test_loss_at_stop_is_exactly_risk(self):
        for e, sl in [(100, 99), (9.253, 9.218), (0.004364, 0.0043385), (60243.1, 59957.7), (2.5, 2.6)]:
            size = sizing.position_size(e, sl, 5, FEE)
            self.assertAlmostEqual(sizing.loss_at_stop(size, e, sl, FEE), 5.0, places=9)

    def test_tp_net_formula(self):
        size = sizing.position_size(100, 99, 5, FEE)
        self.assertAlmostEqual(sizing.tp_net(size, 100, 103, FEE), size * (3 - 203 * FEE), places=10)
        # short tarafı: mutlak fark
        size_s = sizing.position_size(100, 101, 5, FEE)
        self.assertAlmostEqual(sizing.tp_net(size_s, 100, 97, FEE), size_s * (3 - 197 * FEE), places=10)

    def test_link_example_from_chat(self):
        # LINK: giriş 9,253 stop 9,218 TP1 9,348 TP2 9,397 -> ~117 LINK, TP1 ~+10,2$, TP2 ~+16,0$
        size = sizing.position_size(9.253, 9.218, 5, FEE)
        self.assertEqual(int(size), 117)
        self.assertAlmostEqual(sizing.tp_net(117, 9.253, 9.348, FEE), 10.25, delta=0.1)
        self.assertAlmostEqual(sizing.tp_net(117, 9.253, 9.397, FEE), 16.0, delta=0.1)

    def test_net_rr_matches_pnl_ratio(self):
        e, sl, tp = 0.5173, 0.5150, 0.5224
        size = sizing.position_size(e, sl, 5, FEE)
        self.assertAlmostEqual(sizing.net_rr(e, sl, tp, FEE), sizing.tp_net(size, e, tp, FEE) / 5, places=9)

    def test_rounded_qty_never_exceeds_risk(self):
        for sym, e, sl in [("PENGUUSDT", 0.004364, 0.0043385), ("1000PEPEUSDT", 0.003517, 0.003490),
                           ("BTCUSDT", 60243.1, 59957.7), ("XLMUSDT", 0.1235, 0.12278)]:
            s = dict(symbol=sym, entry=e, sl=sl, tp1=e * 1.01, tp2=e * 1.02)
            add_sizing(s, CFG)
            self.assertLessEqual(s["risk_total_usd"], 5.0 + 1e-9)
            self.assertGreater(s["risk_total_usd"], 4.5)

    def test_1000_contract_converted_to_coins(self):
        s = dict(symbol="1000PEPEUSDT", entry=0.003517, sl=0.003490, tp1=0.0036, tp2=0.0037)
        add_sizing(s, CFG)
        self.assertEqual(s["base"], "PEPE")
        self.assertAlmostEqual(s["qty_coins"], s["size_exchange"] * 1000, delta=1e-6)


class Rules(unittest.TestCase):
    def test_min_stop_and_min_rr(self):
        a = 1.0  # ATR
        # bölge stopu çok yakın: en az 0,7 ATR ve %0,3 uygulanmalı
        f = finalize("LONG", 100.0, 99.9, [103.0, 105.0], a, CFG, 0.01)
        self.assertIsNotNone(f)
        self.assertLessEqual(f["sl"], 100.0 - 0.7)
        self.assertGreaterEqual(f["rr1"], CFG["min_rr_tp1"])
        # TP1 R:R < 1,5 olan yakın seviye atlanır, TP2 bir sonraki yapı seviyesi
        f2 = finalize("LONG", 100.0, 99.0, [100.8, 102.5, 104.0], a, CFG, 0.01)
        self.assertEqual((f2["tp1"], f2["tp2"]), (102.5, 104.0))
        # hiçbiri yetmiyorsa sinyal yok
        self.assertIsNone(finalize("LONG", 100.0, 99.0, [100.5, 100.9], a, CFG, 0.01))
        # short
        f3 = finalize("SHORT", 100.0, 100.1, [97.0, 95.0], a, CFG, 0.01)
        self.assertGreaterEqual(f3["sl"], 100.7)

    def test_filters(self):
        up = dict(below=False, new_low=False, new_high=True)
        dn = dict(below=True, new_low=True, new_high=False)
        long_ = dict(side="LONG", rsi=60)
        short = dict(side="SHORT", rsi=40)
        self.assertIsNone(passes_filters(long_, "UP", {"BTCUSDT": up, "ETHUSDT": up}, CFG))
        self.assertIsNotNone(passes_filters(long_, "DOWN", {"BTCUSDT": up, "ETHUSDT": up}, CFG))
        self.assertIsNotNone(passes_filters(dict(side="LONG", rsi=76), "UP", None, CFG))
        self.assertIsNotNone(passes_filters(dict(side="SHORT", rsi=24), "DOWN", None, CFG))
        # long sadece ikisi de EMA50 altında + yeni dipteyse engellenir
        self.assertIsNotNone(passes_filters(long_, "UP", {"BTCUSDT": dn, "ETHUSDT": dn}, CFG))
        self.assertIsNone(passes_filters(long_, "UP", {"BTCUSDT": dn, "ETHUSDT": up}, CFG))
        # short sadece ikisi de EMA50 üstünde + yeni zirvedeyse engellenir
        self.assertIsNotNone(passes_filters(short, "DOWN", {"BTCUSDT": up, "ETHUSDT": up}, CFG))
        self.assertIsNone(passes_filters(short, "DOWN", {"BTCUSDT": up, "ETHUSDT": dn}, CFG))

    def test_quiet_hours(self):
        tz = ZoneInfo("Europe/Istanbul")
        q = CFG["quiet_hours"]
        self.assertTrue(in_quiet_hours(datetime(2026, 11, 30, 3, 30, tzinfo=tz), q))
        self.assertTrue(in_quiet_hours(datetime(2026, 11, 30, 8, 59, tzinfo=tz), q))
        self.assertFalse(in_quiet_hours(datetime(2026, 11, 30, 9, 0, tzinfo=tz), q))
        self.assertFalse(in_quiet_hours(datetime(2026, 11, 30, 3, 29, tzinfo=tz), q))

    def test_dedupe(self):
        state = {"sent": {}}
        s = dict(symbol="XLMUSDT", side="LONG", tf="15m", setup="breakout", entry=1, sl=0.9, tp1=1.2, tp2=1.3)
        st.mark(state, s, "x", now=1_000_000)
        self.assertTrue(st.recently_sent(state, s, 6, now=1_000_000 + 5 * 3600))
        self.assertFalse(st.recently_sent(state, s, 6, now=1_000_000 + 7 * 3600))
        self.assertFalse(st.recently_sent(state, dict(s, side="SHORT"), 6, now=1_000_000 + 3600))

    def test_turkish_numbers(self):
        self.assertEqual(tr_num(60243.1, 1), "60.243,1")
        self.assertEqual(tr_num(0.1235, 5), "0,12350")


if __name__ == "__main__":
    unittest.main()
