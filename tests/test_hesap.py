import json
import os
import unittest
from zoneinfo import ZoneInfo

import pandas as pd

from sinyal import hesap, takip
from sinyal.message import add_sizing, build_reminder

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CFG = json.load(open(os.path.join(ROOT, "config.json"), encoding="utf-8"))
TZ = ZoneInfo("Europe/Istanbul")
NOW = 1_796_000_000  # sabit "şimdi" (sn)
GOOD = """{
  "_nasil": "açıklama",
  "bakiye": 4874.90,
  "acik_islemler": [{"coin": "PENGUUSDT", "yon": "LONG"}, {"coin": "FILUSDT", "yon": "LONG"}],
  "guncelleme": "2026-11-29 22:25"
}"""


def fresh_text(bakiye=4874.90, acik="[]"):
    from datetime import datetime
    g = datetime.fromtimestamp(NOW, TZ).strftime("%Y-%m-%d %H:%M")
    return f'{{"bakiye": {bakiye}, "acik_islemler": {acik}, "guncelleme": "{g}"}}'


class RiskTiers(unittest.TestCase):
    def r(self, b, floor=4850):
        return hesap.risk_for(b, floor, CFG)[0]

    def test_tiers(self):
        t = CFG["risk_kademeleri"]
        self.assertEqual(hesap.tier_risk(4874.9, t), 5)
        self.assertEqual(hesap.tier_risk(4949.99, t), 5)
        self.assertEqual(hesap.tier_risk(4950, t), 10)
        self.assertEqual(hesap.tier_risk(5099.99, t), 10)
        self.assertEqual(hesap.tier_risk(5100, t), 15)
        self.assertEqual(hesap.tier_risk(5300, t), 20)
        self.assertEqual(hesap.tier_risk(9000, t), 20)

    def test_floor_cap(self):
        self.assertEqual(self.r(4874.90), 5)          # tampon 24.9*0.25=6.2 > 5
        self.assertEqual(self.r(4860), 2.5)           # tampon 10*0.25
        self.assertEqual(self.r(4851), 2)             # en az 2
        self.assertEqual(self.r(4950), 10)            # tampon 25 > 10
        self.assertEqual(self.r(5100), 15)
        self.assertEqual(self.r(5300), 20)
        self.assertIsNone(self.r(4850))               # taban: sinyal yok
        self.assertIsNone(self.r(4800))

    def test_slots_and_leverage(self):
        acik = [{"coin": "PENGUUSDT", "yon": "LONG"}, {"coin": "FILUSDT", "yon": "LONG"}]
        self.assertEqual(hesap.free_slots(acik, CFG), 0)
        self.assertEqual(hesap.free_slots(acik[:1], CFG), 1)
        self.assertEqual(hesap.free_slots([], CFG), 2)
        self.assertTrue(hesap.is_open_coin("FILUSDT", acik))
        self.assertTrue(hesap.is_open_coin("1000PEPEUSDT", [{"coin": "PEPE", "yon": ""}]))
        self.assertFalse(hesap.is_open_coin("NEARUSDT", acik))
        self.assertAlmostEqual(hesap.max_notional(4874.9, CFG), 5 * 4874.9 / 2)
        # çok dar stop -> pozisyon kaldıraç sınırına küçültülür
        s = dict(symbol="BTCUSDT", entry=60000.0, sl=59990.0, tp1=60100, tp2=60200)
        add_sizing(s, CFG, risk=20, max_notional=hesap.max_notional(4874.9, CFG))
        self.assertTrue(s["leverage_capped"])
        self.assertLessEqual(s["notional_usd"], 5 * 4874.9 / 2 + 1e-6)
        self.assertLess(s["risk_total_usd"], 20)
        s2 = dict(symbol="LINKUSDT", entry=9.253, sl=9.218, tp1=9.348, tp2=9.397)
        add_sizing(s2, CFG, risk=10, max_notional=hesap.max_notional(4874.9, CFG))
        self.assertFalse(s2["leverage_capped"])
        self.assertLessEqual(s2["risk_total_usd"], 10 + 1e-9)
        self.assertGreater(s2["risk_total_usd"], 9.5)


class HesapParsing(unittest.TestCase):
    def test_good(self):
        d, err = hesap.parse_hesap(GOOD, TZ)
        self.assertIsNone(err)
        self.assertEqual(d["bakiye"], 4874.9)
        self.assertEqual([t["coin"] for t in d["acik_islemler"]], ["PENGUUSDT", "FILUSDT"])
        self.assertIsNotNone(d["guncelleme_ts"])

    def test_repo_file_is_valid(self):
        with open(os.path.join(ROOT, "hesap.json"), encoding="utf-8") as f:
            d, err = hesap.parse_hesap(f.read(), TZ)
        self.assertIsNone(err)
        self.assertEqual(len(d["acik_islemler"]), 2)

    def test_lenient(self):
        t = '{\n "bakiye": "4.874,90",\n "acik_islemler": [{"coin": "pengu", "yon": "long"},],\n}'
        d, err = hesap.parse_hesap(t, TZ)
        self.assertIsNone(err)
        self.assertEqual(d["bakiye"], 4874.9)
        self.assertEqual(d["acik_islemler"], [{"coin": "PENGUUSDT", "yon": "LONG"}])
        d, err = hesap.parse_hesap('{“bakiye”: 5000, “acik_islemler”: []}', TZ)  # akıllı tırnak
        self.assertIsNone(err)
        self.assertEqual(d["bakiye"], 5000)

    def test_broken(self):
        t = '{\n  "bakiye": 4874.90\n  "acik_islemler": []\n}'
        d, err = hesap.parse_hesap(t, TZ)
        self.assertIsNone(d)
        self.assertIn("2. satır", err)
        self.assertIn("virgül", err)
        self.assertIsNotNone(hesap.parse_hesap('{"bakiye": "çok"}', TZ)[1])
        self.assertIsNotNone(hesap.parse_hesap('{"acik_islemler": []}', TZ)[1])
        self.assertIsNotNone(hesap.parse_hesap('{"bakiye": 5000, "acik_islemler": "FIL"}', TZ)[1])
        self.assertIsNotNone(hesap.parse_hesap('[1,2]', TZ)[1])

    def test_broken_falls_back_and_warns_once_per_6h(self):
        state = {}
        a, notes = hesap.resolve(fresh_text(4990, '[{"coin":"FIL"}]'), state, CFG, TZ, NOW)
        self.assertEqual((a["bakiye"], a["risk"], a["bos_slot"]), (4990, 10, 1))
        self.assertEqual(notes, [])
        a, notes = hesap.resolve('{"bakiye": 50', state, CFG, TZ, NOW + 60)
        self.assertEqual(len(notes), 1)
        self.assertIn("hesap.json bozuk, şu satırı düzelt", notes[0][1])
        self.assertEqual(a["bakiye"], 4990)              # son doğru bilgi
        self.assertEqual(a["bos_slot"], 1)
        a, notes = hesap.resolve('{"bakiye": 50', state, CFG, TZ, NOW + 3 * 3600)
        self.assertEqual(notes, [])                     # 6 saat dolmadı
        a, notes = hesap.resolve('{"bakiye": 50', state, CFG, TZ, NOW + 7 * 3600)
        self.assertEqual(len(notes), 1)
        # hiç doğru bilgi yoksa config varsayılanı
        a, notes = hesap.resolve(None, {}, CFG, TZ, NOW)
        self.assertEqual(a["bakiye"], CFG["hesap"]["varsayilan_bakiye"])
        self.assertEqual(len(notes), 1)

    def test_floor_warning_once(self):
        state = {}
        a, notes = hesap.resolve(fresh_text(4850), state, CFG, TZ, NOW)
        self.assertIsNone(a["risk"])
        self.assertEqual(len(notes), 1)
        a, notes = hesap.resolve(fresh_text(4840), state, CFG, TZ, NOW + 900)
        self.assertEqual(notes, [])
        a, notes = hesap.resolve(fresh_text(4900), state, CFG, TZ, NOW + 1800)
        self.assertEqual(a["risk"], 5)
        self.assertFalse(state["uyari"].get("taban_bildirildi"))

    def test_stale_warning(self):
        a, _ = hesap.resolve(GOOD, {}, CFG, TZ, NOW + 10 * 86400)
        self.assertIn("⚠️ Bakiyeni güncelle (son: 2026-11-29 22:25)", a["bayat_uyari"])
        a, _ = hesap.resolve(fresh_text(), {}, CFG, TZ, NOW + 3600)
        self.assertIsNone(a["bayat_uyari"])

    def test_target_reached_resets_to_funded(self):
        state = {"sinyaller": [{"id": "x", "symbol": "NEARUSDT", "durum": "aktif", "ts": NOW}]}
        a, notes = hesap.resolve(fresh_text(5460, '[{"coin":"FIL"}]'), state, CFG, TZ, NOW)
        self.assertEqual(len(notes), 1)
        self.assertIn("🎉 Hedef $5,450 geçildi, fonlu hesap: bakiye $5,000'e sıfırlandı", notes[0][1])
        self.assertEqual(state["faz"], "fonlu")
        self.assertEqual((a["bakiye"], a["acik_islemler"], a["bos_slot"]), (5000.0, [], 2))
        self.assertEqual(a["taban"], CFG["hesap"]["taban_fonlu"])
        self.assertEqual(a["risk"], hesap.risk_for(5000, CFG["hesap"]["taban_fonlu"], CFG)[0])
        self.assertEqual(state["sinyaller"][0]["durum"], "bitti")
        # aynı dosya tekrar okununca yeni bildirim yok, sıfırlama geçerli kalır
        a, notes = hesap.resolve(fresh_text(5460, '[{"coin":"FIL"}]'), state, CFG, TZ, NOW + 900)
        self.assertEqual(notes, [])
        self.assertEqual(a["bakiye"], 5000.0)
        # Osman hesap.json'u değiştirince elle girilen bakiye geçerli, faz fonlu kalır
        a, notes = hesap.resolve(fresh_text(5032.5, '[]'), state, CFG, TZ, NOW + 1800)
        self.assertEqual((a["bakiye"], a["faz"]), (5032.5, "fonlu"))
        self.assertNotIn("sifirlama", state)
        # fonlu fazda hedef tekrar tetiklenmez
        a, notes = hesap.resolve(fresh_text(5600, '[]'), state, CFG, TZ, NOW + 2700)
        self.assertEqual((a["bakiye"], notes), (5600, []))


def candles(rows, start_ms, tf_ms=300_000):
    """rows: [(h, l, c)] -> 5m mumlar (t = açılış ms)."""
    return pd.DataFrame([dict(t=start_ms + i * tf_ms, o=c, h=h, l=l, c=c, v=1.0) for i, (h, l, c) in enumerate(rows)])


class Reminders(unittest.TestCase):
    SIG = dict(symbol="NEARUSDT", side="LONG", tf="15m", setup="sr", setup_tr="Destek tepkisi", entry=2.00, sl=1.95,
               tp1=2.10, tp2=2.15, rr1=1.8, rr2=2.7, atr=0.02, tick=0.001, step=0.1, touches=2, zone=[1.99, 2.0])

    def setup_state(self):
        state = {}
        takip.record(state, dict(self.SIG), "29.11.2026 20:00", NOW)
        return state, state["sinyaller"][0]

    def test_evaluate_outcomes(self):
        s0 = NOW * 1000
        r = dict(self.SIG, ts=NOW)
        tf = 300_000
        self.assertEqual(takip.evaluate(r, candles([(2.03, 2.01, 2.02)] * 5, s0), tf, s0 + 10 * tf), "bekliyor")
        self.assertEqual(takip.evaluate(r, candles([(2.03, 2.01, 2.02), (2.11, 2.02, 2.1)], s0), tf, s0 + 10 * tf), "kacti_tp1")
        self.assertEqual(takip.evaluate(r, candles([(2.03, 1.99, 2.0), (2.11, 2.0, 2.1)], s0), tf, s0 + 10 * tf), "tp1")
        self.assertEqual(takip.evaluate(r, candles([(2.03, 1.99, 2.0), (2.0, 1.94, 1.95)], s0), tf, s0 + 10 * tf), "sl")
        self.assertEqual(takip.evaluate(r, candles([(2.01, 1.94, 1.95)], s0), tf, s0 + 10 * tf), "sl")
        self.assertEqual(takip.evaluate(r, candles([(2.03, 1.99, 2.0)], s0), tf, s0 + 10 * tf), "doldu")
        # sinyalden önce kapanmış mumlar sayılmaz
        self.assertEqual(takip.evaluate(r, candles([(2.2, 1.9, 2.0), (2.03, 2.01, 2.02)], s0 - tf), tf, s0 + 10 * tf), "bekliyor")
        self.assertEqual(takip.evaluate(r, candles([(2.03, 2.01, 2.02)] * 5, s0), tf, s0 + 10 * tf, s0 + 2 * tf), "dolmadi")
        short = dict(r, side="SHORT", entry=2.0, sl=2.05, tp1=1.9)
        self.assertEqual(takip.evaluate(short, candles([(2.01, 1.98, 1.99), (2.0, 1.89, 1.9)], s0), tf, s0 + 10 * tf), "tp1")
        self.assertEqual(takip.evaluate(short, candles([(1.99, 1.97, 1.98)], s0), tf, s0 + 10 * tf), "bekliyor")

    def test_reminder_timing_and_validity(self):
        state, r = self.setup_state()
        no_open = lambda sym: False  # noqa: E731
        self.assertEqual(takip.reminder_candidates(state, no_open, NOW + 30 * 60, CFG), [])   # 60 dk dolmadı
        self.assertEqual(takip.reminder_candidates(state, no_open, NOW + 61 * 60, CFG), [r])
        # hâlâ geçerli: giriş dokunulmadı, fiyat 1,5 ATR içinde (2,02 - 2,00 = 1 ATR)
        df = candles([(2.03, 2.01, 2.02)] * 12, NOW * 1000)
        go, price = takip.check_reminder(r, df, NOW + 61 * 60, CFG)
        self.assertTrue(go)
        self.assertEqual(price, 2.02)
        s = dict(symbol=r["symbol"], entry=r["entry"], sl=r["sl"], tp1=r["tp1"], tp2=r["tp2"])
        add_sizing(s, CFG, r["step"], risk=10, max_notional=hesap.max_notional(4990, CFG))
        title, body = build_reminder(r, s, price, "29.11.2026 21:01", {"bakiye": 4990, "risk": 10, "bos_slot": 1, "max_slot": 2})
        self.assertTrue(title.startswith("⏰ Kaçırdıysan hâlâ geçerli: NEAR LONG"))
        self.assertIn("Stop: 1,950", body)
        self.assertLessEqual(s["risk_total_usd"], 10 + 1e-9)
        # çok uzak (3 ATR): şimdilik gönderilmez ama aktif kalır
        df_far = candles([(2.07, 2.05, 2.06)] * 12, NOW * 1000)
        go, _ = takip.check_reminder(r, df_far, NOW + 61 * 60, CFG)
        self.assertFalse(go)
        self.assertEqual(r["durum"], "aktif")

    def test_no_reminder_after_tp1_or_fill(self):
        for rows, res in (([(2.03, 2.01, 2.02), (2.11, 2.05, 2.1)], "kacti_tp1"),
                          ([(2.03, 1.99, 2.0), (2.0, 1.94, 1.95)], "sl"),
                          ([(2.03, 1.99, 2.01)], "doldu")):
            state, r = self.setup_state()
            go, _ = takip.check_reminder(r, candles(rows, NOW * 1000), NOW + 61 * 60, CFG)
            self.assertFalse(go)
            self.assertEqual((r["durum"], r["sonuc"]), ("bitti", res))

    def test_taken_and_expired(self):
        state, r = self.setup_state()
        self.assertEqual(takip.reminder_candidates(state, lambda sym: sym == "NEARUSDT", NOW + 61 * 60, CFG), [])
        self.assertEqual(r["durum"], "alindi")
        state, r = self.setup_state()
        self.assertEqual(takip.reminder_candidates(state, lambda sym: False, NOW + 13 * 3600, CFG), [])
        self.assertEqual((r["durum"], r["sonuc"]), ("bitti", "suresi_doldu"))
        # hatırlatılmış sinyal tekrar aday olmaz
        state, r = self.setup_state()
        r["durum"] = "hatirlatildi"
        self.assertEqual(takip.reminder_candidates(state, lambda sym: False, NOW + 2 * 3600, CFG), [])


if __name__ == "__main__":
    unittest.main()
