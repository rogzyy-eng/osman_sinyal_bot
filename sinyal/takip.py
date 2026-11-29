"""Gönderilen sinyallerin takibi: kaçırılan ama hâlâ geçerli sinyal hatırlatması (⏰) ve günlük özet.

Her sinyal state.json'da "sinyaller" listesinde tutulur. Durumlar:
  aktif        : gönderildi, takip ediliyor
  alindi       : Osman hesap.json'da açık işlem olarak yazdı
  hatirlatildi : ⏰ hatırlatma gönderildi (bir daha gönderilmez)
  bitti        : limit doldu / TP1'e kaçtı / süresi doldu (hatırlatma yok)
"""
import time

TF_MS = {"1m": 60_000, "5m": 300_000, "15m": 900_000, "30m": 1_800_000, "1h": 3_600_000, "4h": 14_400_000}

KEEP = ("symbol", "side", "tf", "setup", "setup_tr", "entry", "sl", "tp1", "tp2", "rr1", "rr2", "atr", "tick",
        "step", "touches", "zone")


def record(state, s, at_str, now_ts=None):
    now_ts = int(now_ts or time.time())
    for old in state.get("sinyaller", []):   # aynı coin+yön için eski sinyal yerini yenisine bırakır
        if old["symbol"] == s["symbol"] and old["side"] == s["side"] and old["durum"] == "aktif":
            old["durum"], old["sonuc"] = "bitti", "yenilendi"
    rec = {k: s.get(k) for k in KEEP}
    rec.update(id=f"{s['symbol']}|{s['side']}|{now_ts}", ts=now_ts, at=at_str, durum="aktif", sonuc=None)
    state.setdefault("sinyaller", []).append(rec)
    return rec


def prune(state, keep_hours=72, now_ts=None):
    now_ts = now_ts or time.time()
    state["sinyaller"] = [r for r in state.get("sinyaller", []) if r.get("ts", 0) > now_ts - keep_hours * 3600]


def evaluate(sig, df, tf_ms, until_ms, fill_deadline_ms=None):
    """Sinyal zamanından sonraki mumlara bakar. Döner:
      'bekliyor'  : giriş dokunulmadı, TP1'e de gidilmedi (hâlâ geçerli olabilir)
      'kacti_tp1' : giriş dolmadan fiyat TP1'e gitti
      'dolmadi'   : süre içinde giriş hiç dolmadı
      'doldu'     : giriş doldu, henüz TP1/stop yok
      'tp1' / 'sl': giriş doldu, sonra TP1 / stop (aynı mumda stop+giriş = stop, temkinli)
    """
    start = sig["ts"] * 1000
    long_ = sig["side"] == "LONG"
    e, sl, tp1 = sig["entry"], sig["sl"], sig["tp1"]
    filled = False
    for t, h, l in zip(df.t.values, df.h.values, df.l.values):
        if t + tf_ms <= start:      # sinyalden önce kapanmış mum
            continue
        if t >= until_ms:
            break
        if not filled:
            if fill_deadline_ms and t >= fill_deadline_ms:
                return "dolmadi"
            touched = l <= e if long_ else h >= e
            if not touched:
                if (h >= tp1) if long_ else (l <= tp1):
                    return "kacti_tp1"
                continue
            filled = True
            if (l <= sl) if long_ else (h >= sl):
                return "sl"
            continue
        if (l <= sl) if long_ else (h >= sl):
            return "sl"
        if (h >= tp1) if long_ else (l <= tp1):
            return "tp1"
    return "doldu" if filled else "bekliyor"


def reminder_candidates(state, acik_coin_check, now_ts, cfg):
    """Hatırlatma için fiyat kontrolü gereken sinyaller; süresi dolanları ve alınanları işaretler."""
    tc = cfg["takip"]
    out = []
    for r in state.get("sinyaller", []):
        if r["durum"] != "aktif":
            continue
        age = now_ts - r["ts"]
        if acik_coin_check(r["symbol"]):
            r["durum"] = "alindi"
            continue
        if age > tc["gecerlilik_saat"] * 3600:
            r["durum"] = "bitti"
            r["sonuc"] = r.get("sonuc") or "suresi_doldu"
            continue
        if age >= tc["hatirlatma_dakika"] * 60:
            out.append(r)
    return out


def check_reminder(r, df, now_ts, cfg):
    """(gönder_mi, son_fiyat). Gönderilmeyecekse sinyalin durumunu günceller."""
    tc = cfg["takip"]
    tf_ms = TF_MS["5m"]
    res = evaluate(r, df, tf_ms, now_ts * 1000 + tf_ms)
    price = float(df.c.values[-1])
    if res != "bekliyor":
        r["durum"], r["sonuc"] = "bitti", res
        return False, price
    if abs(price - r["entry"]) > tc["max_uzaklik_atr"] * float(r["atr"] or 0):
        return False, price       # şimdilik çok uzak; sonra yaklaşırsa hatırlatılabilir
    return True, price


def outcome_counts(results):
    c = {"tp1": 0, "sl": 0, "dolmadi": 0, "kacti_tp1": 0, "doldu": 0, "bekliyor": 0, "veri_yok": 0}
    for x in results:
        c[x] = c.get(x, 0) + 1
    return c


SONUC_TR = {"tp1": "✅ TP1", "sl": "❌ Stop", "dolmadi": "⏸ Dolmadı", "kacti_tp1": "⏸ Dolmadan TP1'e kaçtı",
            "doldu": "⏳ Doldu, sonuç yok", "bekliyor": "⏳ Bekliyor", "veri_yok": "❔ Veri yok"}
