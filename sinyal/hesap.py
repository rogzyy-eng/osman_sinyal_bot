"""Hesap bilgisi (hesap.json), risk kademeleri, slotlar ve hedef/fonlu hesap geçişi.

hesap.json'u Osman telefondan GitHub'da düzenler. Dosya bozuksa program çökmez:
son doğru bilgiler (state.json) ya da config.json varsayılanları kullanılır ve en fazla
6 saatte bir uyarı bildirimi gönderilir.
"""
import hashlib
import json
import re
import time
from datetime import datetime

from .data import split_symbol

FAZ_DEGERLENDIRME = "degerlendirme"
FAZ_FONLU = "fonlu"


# ---------------------------------------------------------------- okuma
def _clean_text(text):
    """Telefon klavyesinin “akıllı tırnak”larını ve sondaki fazla virgülleri tolere et."""
    t = text.lstrip("\ufeff")
    t = t.replace("\u201c", '"').replace("\u201d", '"').replace("\u201e", '"').replace("\u2033", '"')
    t = t.replace("\u2018", "'").replace("\u2019", "'")
    t = re.sub(r",(\s*[}\]])", r"\1", t)
    return t


def _num(x):
    """4874.9 · "4874,90" · "4.874,90" · "$4,874.90" -> float. Olmazsa ValueError."""
    if isinstance(x, bool):
        raise ValueError
    if isinstance(x, (int, float)):
        return float(x)
    s = str(x).strip().replace("$", "").replace(" ", "")
    if "," in s and "." in s:
        s = s.replace(".", "").replace(",", ".") if s.rfind(",") > s.rfind(".") else s.replace(",", "")
    elif "," in s:
        s = s.replace(",", ".")
    return float(s)


def norm_coin(c):
    s = str(c).strip().upper().replace("/", "").replace("-", "").replace(" ", "")
    if s.endswith(".P"):
        s = s[:-2]
    if not s.endswith("USDT"):
        s += "USDT"
    return s


def coin_base(sym):
    return split_symbol(norm_coin(sym))[0]


def norm_side(y):
    s = str(y or "").strip().upper()
    if s in ("LONG", "L", "AL", "ALIŞ", "ALIS", "UZUN", "BUY"):
        return "LONG"
    if s in ("SHORT", "S", "SAT", "SATIŞ", "SATIS", "KISA", "SELL"):
        return "SHORT"
    return ""


def parse_time(s, tz):
    if not s:
        return None
    s = str(s).strip()
    for fmt in ("%Y-%m-%d %H:%M", "%Y-%m-%d", "%d.%m.%Y %H:%M", "%d.%m.%Y", "%d/%m/%Y %H:%M", "%d/%m/%Y",
                "%Y-%m-%dT%H:%M", "%Y-%m-%d %H:%M:%S"):
        try:
            return datetime.strptime(s, fmt).replace(tzinfo=tz)
        except ValueError:
            pass
    return None


def parse_hesap(text, tz):
    """(veri, hata) döner. veri = {bakiye, acik_islemler:[{coin,yon}], guncelleme} ; hata = Türkçe kısa açıklama."""
    raw = None
    try:
        raw = json.loads(_clean_text(text))
    except json.JSONDecodeError as e:
        lines = text.splitlines()
        ln = min(max(e.lineno, 1), max(len(lines), 1))
        bad = lines[ln - 1].strip() if lines else ""
        # Hata genelde bir önceki satırın sonundaki eksik virgüldür
        prev = lines[ln - 2].strip() if ln >= 2 else ""
        hint = f"{ln}. satır: {bad}"
        if prev and not prev.endswith((",", "{", "[")) and bad.startswith('"'):
            hint = f"{ln - 1}. satırın sonunda virgül eksik olabilir: {prev}"
        return None, hint
    if not isinstance(raw, dict):
        return None, "dosya { ile başlayıp } ile bitmeli"
    if "bakiye" not in raw:
        return None, '"bakiye" satırı yok'
    try:
        bakiye = _num(raw["bakiye"])
    except (ValueError, TypeError):
        return None, f'"bakiye" bir sayı olmalı (şu an: {raw["bakiye"]!r}), örnek: "bakiye": 4874.90'
    if not (0 < bakiye < 10_000_000):
        return None, f'"bakiye" mantıklı değil: {bakiye}'
    acik = raw.get("acik_islemler", [])
    if acik is None:
        acik = []
    if not isinstance(acik, list):
        return None, '"acik_islemler" köşeli parantez [ ] içinde liste olmalı, boşsa []'
    trades = []
    for i, t in enumerate(acik, 1):
        if isinstance(t, str):
            t = {"coin": t}
        if not isinstance(t, dict) or not str(t.get("coin", "")).strip():
            return None, f'"acik_islemler" içindeki {i}. işlemde "coin" yok'
        trades.append({"coin": norm_coin(t["coin"]), "yon": norm_side(t.get("yon"))})
    gun = raw.get("guncelleme")
    return {"bakiye": round(bakiye, 2), "acik_islemler": trades,
            "guncelleme": str(gun).strip() if gun else None,
            "guncelleme_ts": (parse_time(gun, tz).timestamp() if parse_time(gun, tz) else None)}, None


def data_hash(d):
    core = {"bakiye": d.get("bakiye"), "acik": d.get("acik_islemler"), "g": d.get("guncelleme")}
    return hashlib.sha1(json.dumps(core, sort_keys=True).encode()).hexdigest()[:12]


# ---------------------------------------------------------------- risk
def floor_for(phase, hc):
    return hc["taban_fonlu"] if phase == FAZ_FONLU else hc["taban_degerlendirme"]


def tier_risk(bakiye, tiers):
    """Kademe: bakiye_en_az değeri bakiyeye eşit ya da küçük olan en yüksek kademe."""
    best = None
    for t in sorted(tiers, key=lambda t: t["bakiye_en_az"]):
        if bakiye >= t["bakiye_en_az"]:
            best = float(t["risk"])
    return best if best is not None else float(sorted(tiers, key=lambda t: t["bakiye_en_az"])[0]["risk"])


def risk_for(bakiye, floor, cfg):
    """İşlem başı risk ($, ücretler dahil). Taban altı/eşitse None.
    risk = min(kademe, (bakiye - taban) * tampon_orani), en az min_risk."""
    hc = cfg["hesap"]
    if bakiye <= floor:
        return None, "taban"
    tier = tier_risk(bakiye, cfg["risk_kademeleri"])
    cap = (bakiye - floor) * hc["tampon_orani"]
    risk = max(hc["min_risk"], min(tier, cap))
    return round(risk, 2), ("kademe" if risk >= tier else "tampon")


def max_notional(bakiye, cfg):
    """Kaldıraç sınırı: toplam pozisyon <= kaldirac x bakiye; sinyal başına bunun 1/max_slot'u."""
    hc = cfg["hesap"]
    return hc["kaldirac"] * bakiye / hc["max_slot"]


def free_slots(acik, cfg):
    return max(0, cfg["hesap"]["max_slot"] - len(acik))


def is_open_coin(sym, acik):
    b = coin_base(sym)
    return any(coin_base(t["coin"]) == b for t in acik)


# ---------------------------------------------------------------- ana çözümleme
def resolve(text, state, cfg, tz, now_ts=None):
    """hesap.json metni (ya da None) + state -> (hesap, bildirimler).
    bildirimler = [(başlık, metin, etiket)] ; state yerinde güncellenir."""
    now_ts = now_ts or time.time()
    hc = cfg["hesap"]
    warn = state.setdefault("uyari", {})
    notes = []

    data, err = (None, "hesap.json dosyası bulunamadı") if text is None else parse_hesap(text, tz)
    source = "hesap.json"
    if err:
        good = state.get("hesap_son_iyi")
        if good:
            data, source = dict(good), "son doğru bilgi"
        else:
            data = {"bakiye": float(hc["varsayilan_bakiye"]), "acik_islemler": [], "guncelleme": None,
                    "guncelleme_ts": None}
            source = "config.json varsayılanı"
        if now_ts - warn.get("hesap_bozuk_ts", 0) >= hc["bozuk_uyari_saat"] * 3600:
            warn["hesap_bozuk_ts"] = int(now_ts)
            notes.append(("⚠️ hesap.json bozuk",
                          f"hesap.json bozuk, şu satırı düzelt: {err}\n\n"
                          f"Düzelene kadar {source} kullanılıyor: bakiye ${data['bakiye']:.2f}, "
                          f"{len(data['acik_islemler'])} açık işlem.\n"
                          "GitHub > osman_sinyal_bot > hesap.json > kalem ✏️ > düzelt > Commit changes.",
                          "warning"))
    else:
        state["hesap_son_iyi"] = data
        warn.pop("hesap_bozuk_ts", None)

    phase = state.get("faz", FAZ_DEGERLENDIRME)
    h = data_hash(data)
    reset = state.get("sifirlama")

    # Hedef geçildi -> fonlu hesap, bakiye fonlu_baslangic'a sıfırlanır
    if phase == FAZ_DEGERLENDIRME and data["bakiye"] >= hc["hedef"]:
        phase = FAZ_FONLU
        state["faz"] = FAZ_FONLU
        reset = state["sifirlama"] = {"hash": h, "ts": int(now_ts), "eski_bakiye": data["bakiye"],
                                      "bakiye": float(hc["fonlu_baslangic"])}
        for r in state.get("sinyaller", []):   # eski hesabın bekleyen sinyalleri unutulur
            if r.get("durum") == "aktif":
                r["durum"], r["sonuc"] = "bitti", "fonlu_sifirlama"
        notes.append(("🎉 Hedef geçildi!",
                      f"🎉 Hedef ${hc['hedef']:,.0f} geçildi, fonlu hesap: bakiye "
                      f"${hc['fonlu_baslangic']:,.0f}'e sıfırlandı.\n\n"
                      f"Bot artık bakiyeyi ${hc['fonlu_baslangic']:,.0f} kabul ediyor, açık işlem listesini "
                      f"sıfırladı ve aynı risk kademeleriyle devam ediyor (taban ${hc['taban_fonlu']:,.0f}).\n"
                      "Fonlu hesap açılınca hesap.json'daki bakiyeyi ve açık işlemleri güncelle.",
                      "tada"))

    if phase == FAZ_FONLU and reset and reset.get("hash") == h:
        # Osman hesap.json'u değiştirene kadar sıfırlanmış değerler geçerli
        bakiye, acik, source = float(reset["bakiye"]), [], "fonlu hesap sıfırlaması"
    else:
        bakiye, acik = data["bakiye"], data["acik_islemler"]
        if reset and reset.get("hash") != h:
            state.pop("sifirlama", None)   # elle girilen bakiye artık geçerli

    floor = floor_for(phase, hc)
    risk, why = risk_for(bakiye, floor, cfg)
    if risk is None:
        if not warn.get("taban_bildirildi"):
            warn["taban_bildirildi"] = True
            notes.append(("🛑 Bakiye taban seviyesinde",
                          f"Bakiye ${bakiye:.2f}, taban ${floor:,.0f}. Bakiye tabanın üstüne çıkana kadar "
                          "yeni sinyal gönderilmeyecek. Bakiye yanlışsa hesap.json'u düzelt.",
                          "no_entry"))
    else:
        warn.pop("taban_bildirildi", None)

    stale = None
    if source != "fonlu hesap sıfırlaması":
        g_ts = data.get("guncelleme_ts")
        if not g_ts or now_ts - g_ts > hc["guncelleme_uyari_gun"] * 86400:
            stale = f"⚠️ Bakiyeni güncelle (son: {data.get('guncelleme') or 'yok'})"

    acct = dict(bakiye=bakiye, acik_islemler=acik, faz=phase, taban=floor, risk=risk, risk_neden=why,
                bos_slot=free_slots(acik, cfg), max_slot=hc["max_slot"], max_notional=max_notional(bakiye, cfg),
                guncelleme=data.get("guncelleme"), kaynak=source, bayat_uyari=stale, hata=err)
    return acct, notes
