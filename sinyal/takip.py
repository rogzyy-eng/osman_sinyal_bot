"""Kurulum takibi: bulunan kurulum SESSİZCE 'izleniyor' olarak kaydedilir. Fiyat giriş seviyesine
gelince TEK bir '🟢 ŞİMDİ GİR (piyasa)' bildirimi gönderilir ve işlem sanal olarak 'girildi' sayılır.

state.json -> "sinyaller" listesindeki durumlar:
  izleniyor  : fiyatın giriş seviyesine gelmesi bekleniyor (en fazla 12 saat)
  limit      : verilmiş bekleyen limit emir (slot sayılır); fiyat girişe dokununca 'girildi', 12 saatte dolmazsa 'iptal'
  girildi    : ŞİMDİ GİR gönderildi; bot o fiyattan girdiğini varsayar (sanal açık işlem, slot sayılır)
  kapandi    : sanal işlem TP1'de ya da stopta kapandı (sonuc: tp1 / sl, kar: tahmini $)
  kacirildi  : fiyat girişi 0,5 ATR'den fazla geçti ya da stopa gitti (bildirim yok)
  kacti_tp1  : fiyat girişe gelmeden TP1'e gitti (bildirim yok)
  suresi_doldu / yenilendi / unutuldu
"""
import time

from .sizing import display_qty, net_rr
from .data import split_symbol

TF_MS = {"1m": 60_000, "5m": 300_000, "15m": 900_000, "30m": 1_800_000, "1h": 3_600_000, "4h": 14_400_000}

KEEP = ("symbol", "side", "tf", "setup", "setup_tr", "entry", "sl", "tp1", "tp2", "rr1", "rr2", "atr", "tick",
        "step", "touches", "zone", "breakout_time", "vol_mult")


def _f(x):
    return float(x) if x is not None else None


def record_watch(state, s, at_str, now_ts=None):
    """Kurulumu sessizce izlemeye al."""
    now_ts = int(now_ts or time.time())
    for old in state.get("sinyaller", []):   # aynı coin+yön için eski izleme yerini yenisine bırakır
        if old["symbol"] == s["symbol"] and old["side"] == s["side"] and old["durum"] == "izleniyor":
            old["durum"], old["sonuc"] = "yenilendi", "yenilendi"
    rec = {k: s.get(k) for k in KEEP}
    for k in ("entry", "sl", "tp1", "tp2", "atr"):
        rec[k] = _f(rec[k])
    rec.update(id=f"{s['symbol']}|{s['side']}|{now_ts}", ts=now_ts, at=at_str, durum="izleniyor", sonuc=None,
               son_kontrol=now_ts)
    state.setdefault("sinyaller", []).append(rec)
    return rec


def prune(state, keep_hours=72, now_ts=None):
    now_ts = now_ts or time.time()
    state["sinyaller"] = [r for r in state.get("sinyaller", [])
                          if r.get("ts", 0) > now_ts - keep_hours * 3600
                          or (r.get("durum") == "girildi" and r.get("ts", 0) > now_ts - 7 * 86400)]


def watching(state):
    return [r for r in state.get("sinyaller", []) if r.get("durum") == "izleniyor"]


def entered(state):
    return [r for r in state.get("sinyaller", []) if r.get("durum") == "girildi"]


def limits(state):
    return [r for r in state.get("sinyaller", []) if r.get("durum") == "limit"]


# ---------------------------------------------------------------- bekleyen limit emir
def limit_touched(pos, price):
    return price <= pos["entry"] if pos["side"] == "LONG" else price >= pos["entry"]


def limit_tp1_before_fill(pos, price):
    return price >= pos["tp1"] if pos["side"] == "LONG" else price <= pos["tp1"]


def limit_gap(pos, df, since_ms, tf_ms, expire_ms, tp1_cancel=True):
    """Bekleyen limit için mumlar: (sonuç, dolum_ms).
    sonuç: None | 'iptal' (12 saat) | 'iptal_tp1' (dolmadan TP1'e gitti) | 'doldu' | 'tp1' | 'sl'.
    Dolum mumunda stop da varsa 'sl' (temkinli); dolum mumunda TP1 sayılmaz (sıra bilinmez)."""
    long_ = pos["side"] == "LONG"
    e, sl, tp1 = pos["entry"], pos["sl"], pos["tp1"]
    fill_t = None
    for t, h, l in zip(df.t.values, df.h.values, df.l.values):
        t = int(t)
        if t + tf_ms <= since_ms:
            continue
        if fill_t is None:
            if t >= expire_ms:
                return "iptal", None
            if (l <= e) if long_ else (h >= e):
                fill_t = max(t, since_ms)
                if (l <= sl) if long_ else (h >= sl):
                    return "sl", fill_t
            elif tp1_cancel and ((h >= tp1) if long_ else (l <= tp1)):
                return "iptal_tp1", None
            continue
        if (l <= sl) if long_ else (h >= sl):
            return "sl", fill_t
        if (h >= tp1) if long_ else (l <= tp1):
            return "tp1", fill_t
    return ("doldu", fill_t) if fill_t is not None else (None, None)


def mark_filled(pos, fill_ts, at_str, defter_key, fee):
    pos.update(durum="girildi", giris=float(pos["entry"]), giris_ts=int(fill_ts), giris_at=at_str,
               ucret=fee, defter=defter_key)


# ---------------------------------------------------------------- izlenen kurulum
def tolerance(sig, cfg):
    tc = cfg["takip"]
    return max(tc["tolerans_atr"] * sig["atr"], tc["tolerans_yuzde"] / 100 * sig["entry"])


def watch_status(sig, price, cfg):
    """Anlık fiyata göre: 'gir' | 'bekle' | 'kacirildi' | 'kacti_tp1'."""
    tc = cfg["takip"]
    e, sl, tp1, a = sig["entry"], sig["sl"], sig["tp1"], sig["atr"]
    tol, past = tolerance(sig, cfg), tc["kacirma_atr"] * a
    if sig["side"] == "LONG":
        if price >= tp1:
            return "kacti_tp1"
        if price <= sl or price <= e - past:
            return "kacirildi"
        return "gir" if price <= e + tol else "bekle"
    if price <= tp1:
        return "kacti_tp1"
    if price >= sl or price >= e + past:
        return "kacirildi"
    return "gir" if price >= e - tol else "bekle"


def watch_gap_status(sig, df, since_ms, tf_ms, cfg):
    """İki kontrol arasındaki mumlar: fiyat girişi çok geçti mi / girişe gelmeden TP1'e gitti mi? Yoksa None."""
    tc = cfg["takip"]
    e, sl, tp1, a = sig["entry"], sig["sl"], sig["tp1"], sig["atr"]
    past = tc["kacirma_atr"] * a
    long_ = sig["side"] == "LONG"
    for t, h, l in zip(df.t.values, df.h.values, df.l.values):
        if t + tf_ms <= since_ms:
            continue
        if long_:
            if l <= sl or l <= e - past:
                return "kacirildi"
            if h >= tp1:
                return "kacti_tp1"
        else:
            if h >= sl or h >= e + past:
                return "kacirildi"
            if l <= tp1:
                return "kacti_tp1"
    return None


def market_plan(sig, price, risk, max_notional, cfg):
    """Piyasa fiyatından giriş planı (taker ücreti her iki tarafta). ok=False ise R:R yetmiyor."""
    fee = cfg["takip"]["taker_ucret"]
    base, mult = split_symbol(sig["symbol"])
    per_unit = abs(price - sig["sl"]) + (price + sig["sl"]) * fee
    raw = risk / per_unit
    capped = False
    if max_notional and raw * price > max_notional:
        raw, capped = max_notional / price, True
    coins = display_qty(raw, mult)
    size = coins / mult
    rr1, rr2 = net_rr(price, sig["sl"], sig["tp1"], fee), net_rr(price, sig["sl"], sig["tp2"], fee)
    return dict(symbol=sig["symbol"], base=base, mult=mult, price=price, size_exchange=size, qty_coins=coins,
                notional_usd=size * price, risk_total_usd=size * per_unit, leverage_capped=capped,
                tp1_net_usd=size * (abs(sig["tp1"] - price) - (price + sig["tp1"]) * fee),
                tp2_net_usd=size * (abs(sig["tp2"] - price) - (price + sig["tp2"]) * fee),
                rr1=rr1, rr2=rr2, fee=fee, ok=rr1 >= cfg["min_rr_tp1"] and coins > 0)


def mark_entered(sig, plan, now_ts, at_str, defter_key):
    sig.update(durum="girildi", giris=float(plan["price"]), giris_ts=int(now_ts), giris_at=at_str,
               miktar=float(plan["size_exchange"]), risk_usd=round(float(plan["risk_total_usd"]), 2),
               ucret=plan["fee"], defter=defter_key)


# ---------------------------------------------------------------- sanal açık işlem
def position_status(pos, price):
    if pos["side"] == "LONG":
        return "sl" if price <= pos["sl"] else ("tp1" if price >= pos["tp1"] else None)
    return "sl" if price >= pos["sl"] else ("tp1" if price <= pos["tp1"] else None)


def position_gap_status(pos, df, since_ms, tf_ms):
    long_ = pos["side"] == "LONG"
    for t, h, l in zip(df.t.values, df.h.values, df.l.values):
        if t + tf_ms <= since_ms:
            continue
        hit_sl = l <= pos["sl"] if long_ else h >= pos["sl"]
        hit_tp = h >= pos["tp1"] if long_ else l <= pos["tp1"]
        if hit_sl:
            return "sl"     # aynı mumda ikisi de varsa temkinli: stop
        if hit_tp:
            return "tp1"
    return None


def pnl(pos, result):
    e, q, f = pos["giris"], pos["miktar"], pos.get("ucret", 0.0005)
    x = pos["sl"] if result == "sl" else pos["tp1"]
    move = (x - e) if pos["side"] == "LONG" else (e - x)
    return q * (move - (e + x) * f)


def close_position(state, pos, result, now_ts, at_str):
    """Sanal işlemi kapat, tahmini kârı deftere yaz (defter anahtarı aynıysa)."""
    k = round(pnl(pos, result), 2)
    pos.update(durum="kapandi", sonuc=result, kar=k, kapanis_ts=int(now_ts), kapanis_at=at_str)
    d = state.get("defter")
    if d and d.get("anahtar") == pos.get("defter"):
        d["kar"] = round(float(d.get("kar", 0.0)) + k, 2)
    return k


SONUC_TR = {"tp1": "✅ TP1", "sl": "❌ Stop", "girildi": "⏳ Açık", "limit": "⏳ Limit bekliyor",
            "iptal": "⌛ Limit dolmadı (iptal)", "iptal_tp1": "⌛ Limit dolmadan TP1'e gitti (iptal)", "kacirildi": "⏩ Kaçtı",
            "kacti_tp1": "⏩ Girişe gelmeden TP1", "suresi_doldu": "⌛ Girişe gelmedi", "izleniyor": "👀 İzleniyor",
            "unutuldu": "🗑 Unutuldu", "yenilendi": "🔁 Yenilendi"}


def outcome(r):
    if r["durum"] in ("kapandi", "iptal"):
        return r["sonuc"] or r["durum"]
    if r["durum"] in ("kacirildi", "kacti_tp1", "suresi_doldu", "girildi", "izleniyor", "unutuldu", "yenilendi",
                      "limit", "iptal"):
        return r["durum"]
    return r.get("sonuc") or r["durum"]
