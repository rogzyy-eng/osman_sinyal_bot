"""Kullanım:
  python -m altin                 # ~13 dk boyunca her dakika kontrol, sinyal varsa ntfy ile gönder
  python -m altin --tek-tur       # tek kontrol
  python -m altin --kuru          # bildirim gönderme, sadece yazdır
  python -m altin --test-notify   # tek test bildirimi gönder ve çık
Sadece sinyal gönderir; hiçbir aracı kuruma giriş yapmaz / işlem açmaz."""
import argparse
import json
import os
import statistics
import sys
import time
from collections import deque
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import pandas as pd

from . import bildir, grafik, strateji, veri

KLASOR = os.path.dirname(os.path.abspath(__file__))
STATE = os.path.join(KLASOR, "state.json")
CHART_DIR = os.path.join(os.path.dirname(KLASOR), "charts")
IST = ZoneInfo("Europe/Istanbul")


def log(*a):
    print(datetime.now(IST).strftime("%H:%M:%S"), *a, flush=True)


def state_oku():
    try:
        with open(STATE, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {"sinyaller": []}


def state_yaz(st):
    st["sinyaller"] = st.get("sinyaller", [])[-50:]
    with open(STATE, "w", encoding="utf-8") as f:
        json.dump(st, f, ensure_ascii=False, indent=1)


def tekrar_mi(st, sig, simdi_ts):
    """Aynı kurulumu tekrar gönderme."""
    for k in reversed(st.get("sinyaller", [])):
        gecen = (simdi_ts - k["ts"]) / 60
        if k.get("mum") == str(sig.mum_zamani):
            return "aynı mum"
        if gecen < 20:
            return f"son sinyalden {gecen:.0f} dk geçti (bekleme 20 dk)"
        if gecen < 90 and k["yon"] == sig.yon and abs(k["giris"] - sig.giris) < 4.0:
            return "aynı kurulum (aynı yön, benzer fiyat)"
    return None


def tur(kaynak, ofset_gecmis):
    """Veriyi al, XM cinsine çevir, değerlendir. -> (sinyal, mesaj, kaynak, d15, simdi)"""
    ad, dfs = veri.mumlari_al(log, tercih=kaynak)
    perp_son = float(dfs["1m"]["c"].iloc[-1])
    ofset, xm, mid = veri.ofset_hesapla(perp_son)
    if abs(ofset) > 25:
        return None, f"ofset anormal ({ofset:.1f}), veri güvenilmez", ad, None, None
    ofset_gecmis.append(ofset)
    of = statistics.median(ofset_gecmis)
    dfs = veri.kaydir(dfs, of)
    simdi = perp_son - of
    c1 = dfs["1m"][dfs["1m"]["closed"]]
    yas = (pd.Timestamp.now(tz="UTC") - c1.index[-1]).total_seconds() / 60
    if yas > 4:
        raise veri.PiyasaKapali(f"son kapanan 1 dk mum {yas:.0f} dk önce (piyasa kapalı?)")
    sig, msg = strateji.degerlendir(dfs["1m"], dfs["15m"], dfs["1h"], dfs["4h"], simdi)
    log(f"[{ad}] XM~{simdi:.2f} (perp {perp_son:.2f}, SQ orta {mid:.2f}, ofset {of:+.2f}) -> {msg}")
    return sig, msg, ad, dfs["15m"], simdi


def sinyal_gonder(sig, d15, kaynak, kuru, st):
    saat = datetime.now(IST).strftime("%H:%M")
    png = os.path.join(CHART_DIR, f"altin_{datetime.now(IST).strftime('%Y%m%d_%H%M')}_{sig.yon}.png")
    try:
        grafik.ciz(d15, sig, png)
    except Exception as e:  # noqa
        log(f"[uyarı] grafik çizilemedi: {e}")
        png = None
    baslik = f"ALTIN {sig.yon}"
    govde = bildir.metin(sig, saat, kaynak)
    log("SİNYAL:\n" + baslik + "\n" + govde)
    if kuru:
        log("[kuru çalıştırma] bildirim gönderilmedi")
        return True
    topic = os.environ.get("NTFY_TOPIC", "").strip()
    if not topic:
        log("[HATA] NTFY_TOPIC yok")
        return False
    etiket = "chart_with_upwards_trend,moneybag" if sig.yon == "LONG" else "chart_with_downwards_trend,moneybag"
    try:
        bildir.gonder(topic, baslik, govde, png, etiket, 5)
    except Exception as e:  # noqa
        log(f"[HATA] bildirim gönderilemedi: {bildir._hata(e)}")
        return False
    st.setdefault("sinyaller", []).append({
        "ts": time.time(), "zaman": datetime.now(IST).isoformat(timespec="seconds"), "yon": sig.yon,
        "giris": sig.giris, "stop": sig.stop, "hedef": sig.hedef, "risk": sig.risk, "rr": sig.rr,
        "mum": str(sig.mum_zamani), "sebep": sig.sebep})
    state_yaz(st)
    return True


def test_bildirimi(kuru):
    """Tek test bildirimi + gerçek veri/ofset kontrolü (örnek grafikli)."""
    ad, dfs = veri.mumlari_al(log)
    perp = float(dfs["1m"]["c"].iloc[-1])
    try:
        ofset, xm, mid = veri.ofset_hesapla(perp)
        fiyat_s = f"XM spot tahmini şu an: {xm:.2f} (veri kaynağı: {ad}, ofset {ofset:+.2f})"
        d = veri.kaydir(dfs, ofset)
        simdi = xm
    except veri.PiyasaKapali as e:
        fiyat_s = f"Piyasa şu an kapalı görünüyor ({e}); açılınca sinyaller gelir."
        d, simdi = dfs, perp
    log(fiyat_s)
    sig = strateji.Sinyal("LONG", round(simdi + 0.3, 2), round(simdi - 2.7, 2), round(simdi + 9.3, 2), 3.0, 9.0, 3.0,
                          "ÖRNEK", (round(simdi - 2.0, 2), round(simdi + 0.5, 2)), pd.Timestamp.now(tz="UTC"), "-")
    png = os.path.join(CHART_DIR, "altin_test.png")
    grafik.ciz(d["15m"], sig, png, onek="ÖRNEK GRAFİK - ")
    govde = ("Altın sinyal botu kuruldu, test bildirimi.\n"
             "Her 15 dakikada (hafta içi) altın için kurulum aranır; uygun kurulum olursa ALTIN LONG / ALTIN SHORT "
             "başlığıyla giriş, stop, hedef, risk ve grafik gelir.\n"
             f"{fiyat_s}\n"
             "(Ekteki grafik sadece ÖRNEKTİR, gerçek sinyal değildir.)\n"
             "Yatırım tavsiyesi değildir.")
    if kuru:
        log(govde)
        return 0
    topic = os.environ.get("NTFY_TOPIC", "").strip()
    if not topic:
        log("[HATA] NTFY_TOPIC yok")
        return 1
    bildir.gonder(topic, "ALTIN BOTU KURULDU (test)", govde, png, "white_check_mark,test_tube", 3)
    log("test bildirimi gönderildi")
    return 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tek-tur", action="store_true")
    ap.add_argument("--kuru", action="store_true")
    ap.add_argument("--test-notify", action="store_true")
    ap.add_argument("--sure", type=float, default=13.0, help="döngü süresi (dk)")
    a = ap.parse_args()
    if a.test_notify:
        return test_bildirimi(a.kuru)

    st = state_oku()
    bitis = time.time() + a.sure * 60
    kaynak, gecmis, hatalar = None, deque(maxlen=5), 0
    while True:
        try:
            sig, msg, kaynak, d15, simdi = tur(kaynak, gecmis)
            hatalar = 0
            if sig:
                sebep = tekrar_mi(st, sig, time.time())
                if sebep:
                    log(f"[atla] tekrar: {sebep}")
                else:
                    sinyal_gonder(sig, d15, kaynak, a.kuru, st)
        except veri.PiyasaKapali as e:
            log(f"[bilgi] {e}; çıkılıyor")
            return 0
        except Exception as e:  # noqa
            hatalar += 1
            log(f"[hata] {type(e).__name__}: {str(e)[:200]}")
            if hatalar >= 3 or a.tek_tur:
                return 1
        if a.tek_tur or time.time() > bitis - 20:
            return 0
        # bir sonraki dakikanın 6. saniyesine kadar bekle (yeni 1 dk mum kapanır)
        n = time.time()
        time.sleep(max(5, 60 - (n % 60) + 6))


if __name__ == "__main__":
    sys.exit(main())
