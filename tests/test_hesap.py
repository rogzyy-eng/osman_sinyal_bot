import copy
import json
import os
import unittest
from zoneinfo import ZoneInfo

import pandas as pd

from sinyal import hesap, takip
from sinyal.message import add_sizing, build_entry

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
        self.assertEqual(hesap.tier_risk(4999.99, t), 5)
        self.assertEqual(hesap.tier_risk(5000, t), 15)
        self.assertEqual(hesap.tier_risk(5249.99, t), 15)
        self.assertEqual(hesap.tier_risk(5250, t), 30)
        self.assertEqual(hesap.tier_risk(9000, t), 30)

    def test_floor_cap(self):
        self.assertEqual(self.r(4874.90), 5)          # tampon 24.9*0.25=6.2 > 5
        self.assertEqual(self.r(4860), 2.5)           # tampon 10*0.25
        self.assertEqual(self.r(4851), 2)             # en az 2
        self.assertEqual(self.r(4990), 5)             # tampon 35 > 5
        self.assertEqual(self.r(5000), 15)            # tampon 37,5 > 15
        self.assertEqual(self.r(5250), 30)            # tampon 100 > 30
        self.assertEqual(self.r(4940), 5)             # tampon 22,5 > 5
        self.assertIsNone(self.r(4850))               # taban: sinyal yok
        self.assertIsNone(self.r(4800))

    def test_funded_cap_uses_funded_floor(self):
        cfg = copy.deepcopy(CFG)
        cfg["hesap"]["taban_fonlu"] = 4990
        state = {"faz": "fonlu"}
        a, _ = hesap.resolve(fresh_text(5000), state, cfg, TZ, NOW)
        self.assertEqual((a["taban"], a["risk"]), (4990, 2.5))     # (5000-4990)*0,25
        a, _ = hesap.resolve(fresh_text(5000), {}, cfg, TZ, NOW)   # değerlendirme fazında 4850 tabanı
        self.assertEqual((a["taban"], a["risk"]), (4850, 15))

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
        self.assertEqual(d["acik_islemler"], [])
        # depodaki state.json: PENGU ve FIL limitleri hesap.json okununca unutulmamalı
        with open(os.path.join(ROOT, "state.json"), encoding="utf-8") as f:
            state = json.load(f)
        with open(os.path.join(ROOT, "hesap.json"), encoding="utf-8") as f:
            text = f.read()
        seeded = [r for r in state.get("sinyaller", []) if r.get("setup") == "elle"]
        if seeded:
            hesap.resolve(text, state, CFG, TZ, max(r["ts"] for r in seeded) + 60)
            for r in seeded:
                self.assertGreater(r["ts"], d["guncelleme_ts"])
                self.assertNotEqual(r["durum"], "unutuldu")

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
        self.assertEqual((a["bakiye"], a["risk"], a["bos_slot"]), (4990, 5, 1))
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
        self.assertIsNone(a["bayat_uyari"])                    # varsayılan: kapalı (0)
        cfg = copy.deepcopy(CFG)
        cfg["hesap"]["guncelleme_uyari_gun"] = 3
        a, _ = hesap.resolve(GOOD, {}, cfg, TZ, NOW + 10 * 86400)
        self.assertIn("⚠️ Bakiyeni güncelle (son: 2026-11-29 22:25)", a["bayat_uyari"])
        a, _ = hesap.resolve(fresh_text(), {}, cfg, TZ, NOW + 3600)
        self.assertIsNone(a["bayat_uyari"])

    def test_target_reached_resets_to_funded(self):
        state = {"sinyaller": [{"id": "x", "symbol": "NEARUSDT", "durum": "izleniyor", "ts": NOW}]}
        a, notes = hesap.resolve(fresh_text(5460, '[{"coin":"FIL"}]'), state, CFG, TZ, NOW)
        self.assertEqual(len(notes), 1)
        self.assertIn("🎉 Hedef $5,450 geçildi, fonlu hesap: bakiye $5,000'e sıfırlandı", notes[0][1])
        self.assertEqual(state["faz"], "fonlu")
        self.assertEqual((a["bakiye"], a["acik_islemler"], a["bos_slot"]), (5000.0, [], 2))
        self.assertEqual(a["taban"], CFG["hesap"]["taban_fonlu"])
        self.assertEqual(a["risk"], hesap.risk_for(5000, CFG["hesap"]["taban_fonlu"], CFG)[0])
        self.assertEqual(state["sinyaller"][0]["durum"], "unutuldu")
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


SIG = dict(symbol="NEARUSDT", side="LONG", tf="15m", setup="sr", setup_tr="Destek tepkisi", entry=2.00, sl=1.95,
           tp1=2.10, tp2=2.15, rr1=1.8, rr2=2.7, atr=0.02, tick=0.001, step=0.1, touches=2, zone=[1.99, 2.0])


class Watching(unittest.TestCase):
    def rec(self, **kw):
        state = {}
        takip.record_watch(state, dict(SIG, **kw), "29.11.2026 20:00", NOW)
        return state, state["sinyaller"][0]

    def test_record_silent_watch(self):
        state, r = self.rec()
        self.assertEqual(r["durum"], "izleniyor")
        takip.record_watch(state, dict(SIG), "x", NOW + 60)       # aynı coin+yön -> eski yenilendi
        self.assertEqual([x["durum"] for x in state["sinyaller"]], ["yenilendi", "izleniyor"])

    def test_tolerance(self):
        _, r = self.rec()
        self.assertAlmostEqual(takip.tolerance(r, CFG), max(0.15 * 0.02, 0.001 * 2.0))   # 0,003

    def test_watch_status_long(self):
        _, r = self.rec()
        self.assertEqual(takip.watch_status(r, 2.02, CFG), "bekle")      # henüz gelmedi
        self.assertEqual(takip.watch_status(r, 2.003, CFG), "gir")       # tolerans içinde
        self.assertEqual(takip.watch_status(r, 1.995, CFG), "gir")       # biraz geçti ama 0,5 ATR içinde
        self.assertEqual(takip.watch_status(r, 1.989, CFG), "kacirildi") # 0,5 ATR'den fazla geçti
        self.assertEqual(takip.watch_status(r, 1.94, CFG), "kacirildi")  # stop
        self.assertEqual(takip.watch_status(r, 2.10, CFG), "kacti_tp1")

    def test_watch_status_short(self):
        _, r = self.rec(side="SHORT", sl=2.05, tp1=1.90, tp2=1.85)
        self.assertEqual(takip.watch_status(r, 1.98, CFG), "bekle")
        self.assertEqual(takip.watch_status(r, 1.998, CFG), "gir")
        self.assertEqual(takip.watch_status(r, 2.011, CFG), "kacirildi")
        self.assertEqual(takip.watch_status(r, 1.90, CFG), "kacti_tp1")

    def test_gap_between_runs(self):
        _, r = self.rec()
        s0, tf = NOW * 1000, 300_000
        self.assertIsNone(takip.watch_gap_status(r, candles([(2.03, 2.01, 2.02)] * 5, s0), s0, tf, CFG))
        self.assertEqual(takip.watch_gap_status(r, candles([(2.03, 2.01, 2.02), (2.02, 1.98, 1.99)], s0), s0, tf, CFG), "kacirildi")
        self.assertEqual(takip.watch_gap_status(r, candles([(2.03, 2.01, 2.02), (2.11, 2.02, 2.1)], s0), s0, tf, CFG), "kacti_tp1")
        # dokunup geri dönmek (0,5 ATR geçmeden) kaçırma sayılmaz, izleme sürer
        self.assertIsNone(takip.watch_gap_status(r, candles([(2.03, 1.995, 2.02)], s0), s0, tf, CFG))
        # izlemeden önce kapanmış mumlar sayılmaz
        self.assertIsNone(takip.watch_gap_status(r, candles([(2.2, 1.9, 2.0), (2.03, 2.01, 2.02)], s0 - tf), s0, tf, CFG))

    def test_market_plan_rr_and_size(self):
        _, r = self.rec()
        p = takip.market_plan(r, 2.001, 10, hesap.max_notional(4990, CFG), CFG)
        f = 0.0005
        self.assertTrue(p["ok"])
        self.assertAlmostEqual(p["rr1"], ((2.10 - 2.001) - (2.001 + 2.10) * f) / ((2.001 - 1.95) + (2.001 + 1.95) * f))
        self.assertLessEqual(p["risk_total_usd"], 10 + 1e-9)
        self.assertGreater(p["risk_total_usd"], 9.5)
        # fiyat yukarıda kalırsa R:R 1,5'in altına düşer -> gönderilmez
        r2 = dict(r, tp1=2.08)
        self.assertFalse(takip.market_plan(r2, 2.003, 10, None, CFG)["ok"])
        # kaldıraç sınırı
        p3 = takip.market_plan(dict(r, sl=2.0, tp1=2.10), 2.0005, 20, hesap.max_notional(4874.9, CFG), CFG)
        self.assertTrue(p3["leverage_capped"])
        self.assertLessEqual(p3["notional_usd"], 5 * 4874.9 / 2 + 1e-6)

    def test_entry_message(self):
        from datetime import datetime
        _, r = self.rec()
        p = takip.market_plan(r, 2.001, 10, None, CFG)
        acct = {"bakiye": 4990, "risk": 10, "bos_slot": 1, "max_slot": 2}
        title, body = build_entry(r, p, datetime(2026, 11, 29, 21, 5, 7, tzinfo=TZ), acct)
        self.assertEqual(title, "🟢 ŞİMDİ GİR (piyasa): NEAR LONG")
        self.assertIn("Fiyat şu an 2,001", body)
        self.assertIn("21:05:07", body)
        self.assertIn("Fiyat bu seviyeden uzaklaştıysa girme.", body)
        self.assertIn("Stop: 1,950", body)
        self.assertIn("TÜM pozisyonu burada kapat", body)
        self.assertIn("2,150 (sadece bilgi", body)
        self.assertNotIn("TP2", body)


class VirtualPositions(unittest.TestCase):
    def entered_state(self, bakiye=4990):
        state = {}
        a, _ = hesap.resolve(fresh_text(bakiye), state, CFG, TZ, NOW)
        takip.record_watch(state, dict(SIG), "x", NOW + 60)
        r = state["sinyaller"][0]
        plan = takip.market_plan(r, 2.0, a["risk"], a["max_notional"], CFG)
        takip.mark_entered(r, plan, NOW + 120, "y", state["defter"]["anahtar"])
        hesap.refresh(a, state, CFG, NOW + 120)
        return state, r, a, plan

    def test_entered_counts_as_slot_and_closes(self):
        state, r, a, plan = self.entered_state()
        self.assertEqual(a["bos_slot"], 1)
        self.assertTrue(hesap.busy_coin("NEARUSDT", a, state))
        self.assertIsNone(takip.position_status(r, 2.05))
        self.assertEqual(takip.position_status(r, 2.10), "tp1")
        k = takip.close_position(state, r, "tp1", NOW + 600, "z")
        self.assertAlmostEqual(k, round(plan["tp1_net_usd"], 2), places=2)
        hesap.refresh(a, state, CFG, NOW + 600)
        self.assertEqual(a["bos_slot"], 2)
        self.assertAlmostEqual(a["bakiye"], 4990 + k, places=2)
        self.assertEqual(a["tahmini_kar"], k)

    def test_stop_loss_pnl_is_risk(self):
        state, r, a, plan = self.entered_state()
        k = takip.close_position(state, r, "sl", NOW + 600, "z")
        self.assertAlmostEqual(-k, plan["risk_total_usd"], places=1)
        self.assertLessEqual(-k, a["risk"] + 0.01)

    def test_position_gap(self):
        state, r, a, plan = self.entered_state()
        s0 = (NOW + 120) * 1000
        self.assertEqual(takip.position_gap_status(r, candles([(2.02, 1.99, 2.0), (2.0, 1.94, 1.95)], s0), s0, 300_000), "sl")
        self.assertEqual(takip.position_gap_status(r, candles([(2.11, 1.94, 2.0)], s0), s0, 300_000), "sl")  # temkinli
        self.assertEqual(takip.position_gap_status(r, candles([(2.11, 1.99, 2.1)], s0), s0, 300_000), "tp1")

    def test_manual_hesap_edit_overrides_ledger(self):
        state, r, a, plan = self.entered_state()
        takip.close_position(state, r, "tp1", NOW + 600, "z")
        # Osman hesap.json'u güncelledi (bakiye 5010): defter sıfırlanır, onun bakiyesi geçerli
        a2, _ = hesap.resolve(fresh_text(5010), state, CFG, TZ, NOW + 900)
        self.assertEqual((a2["bakiye"], a2["tahmini_kar"]), (5010, 0))

    def test_manual_edit_forgets_older_virtual_positions(self):
        state, r, a, plan = self.entered_state()
        from datetime import datetime
        g = datetime.fromtimestamp(NOW + 3600, TZ).strftime("%Y-%m-%d %H:%M")
        a2, _ = hesap.resolve(f'{{"bakiye": 4990, "acik_islemler": [], "guncelleme": "{g}"}}', state, CFG, TZ, NOW + 3600)
        self.assertEqual(r["durum"], "unutuldu")
        self.assertEqual(a2["bos_slot"], 2)

    def test_simulated_target_resets_to_funded(self):
        state, r, a, plan = self.entered_state(bakiye=5440)
        state["defter"]["kar"] = 0.0
        takip.close_position(state, r, "tp1", NOW + 600, "z")     # ~+$37 -> 5.450 üstü
        notes = hesap.refresh(a, state, CFG, NOW + 600)
        self.assertEqual(len(notes), 1)
        self.assertIn("fonlu hesap: bakiye $5,000'e sıfırlandı", notes[0][1])
        self.assertEqual((a["bakiye"], a["faz"], a["bos_slot"]), (5000.0, "fonlu", 2))


class SeededLimits(unittest.TestCase):
    """PENGU / FIL: önceden verilmiş limit emirler state.json'da 'limit' olarak takip edilir."""
    PLACED = NOW

    def seed(self):
        return dict(id="PENGUUSDT|LONG|x", symbol="PENGUUSDT", side="LONG", tf="15m", setup="elle",
                    setup_tr="Önceden verilmiş limit emir", entry=0.004364, sl=0.00433847, tp1=0.004448, tp2=None,
                    atr=None, ts=self.PLACED, at="29.11.2026 21:11", durum="limit", sonuc=None,
                    son_kontrol=self.PLACED, miktar=170000.0, ucret=0.0004)

    def test_limit_gap(self):
        r, s0, tf = self.seed(), self.PLACED * 1000, 300_000
        exp = s0 + 12 * 3600 * 1000
        self.assertEqual(takip.limit_gap(r, candles([(0.00440, 0.00437, 0.00438)] * 3, s0), s0, tf, exp), (None, None))
        res, fill = takip.limit_gap(r, candles([(0.00440, 0.00437, 0.00438), (0.00438, 0.004360, 0.00437),
                                                (0.00445, 0.00437, 0.00444)], s0), s0, tf, exp)
        self.assertEqual((res, fill), ("tp1", s0 + tf))
        self.assertEqual(takip.limit_gap(r, candles([(0.00438, 0.00435, 0.00436)], s0), s0, tf, exp), ("doldu", s0))
        # dolum mumunda stop da var -> stop (temkinli)
        self.assertEqual(takip.limit_gap(r, candles([(0.00438, 0.00433, 0.00434)], s0), s0, tf, exp)[0], "sl")
        # dolum mumunda TP1 sayılmaz, sonraki mumda stop
        self.assertEqual(takip.limit_gap(r, candles([(0.00446, 0.00436, 0.00440), (0.00440, 0.00433, 0.00434)], s0),
                                         s0, tf, exp)[0], "sl")
        # dolmadan TP1'e gitti -> iptal_tp1 (kapalıysa beklemeye devam)
        up = candles([(0.00440, 0.00437, 0.00438), (0.00446, 0.00440, 0.00445)], s0)
        self.assertEqual(takip.limit_gap(r, up, s0, tf, exp), ("iptal_tp1", None))
        self.assertEqual(takip.limit_gap(r, up, s0, tf, exp, tp1_cancel=False), (None, None))
        self.assertTrue(takip.limit_tp1_before_fill(r, 0.004448))
        # 12 saatte dolmadı -> iptal
        self.assertEqual(takip.limit_gap(r, candles([(0.00440, 0.00437, 0.00438)] * 3, s0), s0, tf, s0 + 2 * tf)[0], "iptal")

    def test_limit_counts_as_slot_and_survives_hesap_update_before_placement(self):
        from datetime import datetime
        state = {"defter": {"anahtar": "eski", "kar": 0.0}, "sinyaller": [self.seed(), dict(self.seed(), symbol="FILUSDT",
                 entry=0.5173, sl=0.515, tp1=0.5224, miktar=1840.0, ts=self.PLACED + 1740, id="FIL")]}
        g = datetime.fromtimestamp(self.PLACED - 60, TZ).strftime("%Y-%m-%d %H:%M")   # yerleştirmeden hemen önce
        a, _ = hesap.resolve(f'{{"bakiye": 4874.90, "acik_islemler": [], "guncelleme": "{g}"}}', state, CFG, TZ,
                             self.PLACED + 6000)
        self.assertEqual([r["durum"] for r in state["sinyaller"]], ["limit", "limit"])
        self.assertEqual(a["bos_slot"], 0)
        self.assertTrue(hesap.busy_coin("PENGUUSDT", a, state))
        self.assertEqual(state["sinyaller"][0]["defter"], state["defter"]["anahtar"])
        # guncelleme yerleştirmeden SONRA olsaydı unutulurlardı
        state2 = {"defter": {"anahtar": "eski", "kar": 0.0}, "sinyaller": [self.seed()]}
        g2 = datetime.fromtimestamp(self.PLACED + 600, TZ).strftime("%Y-%m-%d %H:%M")
        hesap.resolve(f'{{"bakiye": 4874.90, "acik_islemler": [], "guncelleme": "{g2}"}}', state2, CFG, TZ, self.PLACED + 6000)
        self.assertEqual(state2["sinyaller"][0]["durum"], "unutuldu")

    def test_fill_and_close_updates_balance_with_maker_fee(self):
        from datetime import datetime
        state = {"sinyaller": [self.seed()]}
        g = datetime.fromtimestamp(self.PLACED - 60, TZ).strftime("%Y-%m-%d %H:%M")
        a, _ = hesap.resolve(f'{{"bakiye": 4874.90, "acik_islemler": [], "guncelleme": "{g}"}}', state, CFG, TZ, self.PLACED + 60)
        r = state["sinyaller"][0]
        self.assertTrue(takip.limit_touched(r, 0.004364))
        self.assertFalse(takip.limit_touched(r, 0.004365))
        takip.mark_filled(r, self.PLACED + 300, "x", state["defter"]["anahtar"], 0.0004)
        k = takip.close_position(state, r, "tp1", self.PLACED + 900, "y")
        expect = 170000 * ((0.004448 - 0.004364) - (0.004364 + 0.004448) * 0.0004)
        self.assertAlmostEqual(k, round(expect, 2), places=2)
        hesap.refresh(a, state, CFG, self.PLACED + 900)
        self.assertAlmostEqual(a["bakiye"], round(4874.90 + k, 2), places=2)
        self.assertEqual(a["bos_slot"], 2)
        r2 = self.seed()
        takip.mark_filled(r2, self.PLACED, "x", None, 0.0004)
        sl = 170000 * ((0.00433847 - 0.004364) - (0.004364 + 0.00433847) * 0.0004)
        self.assertAlmostEqual(takip.pnl(r2, "sl"), sl, places=6)


if __name__ == "__main__":
    unittest.main()
