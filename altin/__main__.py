"""Kullanım:
  python -m altin                 # ~5s45dk boyunca her dakika kontrol, sinyal varsa ntfy ile gönder
                                  # (süre dolunca iş akışı kendini yeniden başlatır; hafta sonu durur)
  python -m altin --tek-tur       # tek kontrol
  python -m altin --kuru          # bildirim gönderme, sadece yazdır
  python -m altin --test-notify   # tek test bildirimi gönder ve çık
Sadece sinyal gönderir; hiçbir aracı kuruma giriş yapmaz / işlem açmaz."""
import argparse
import json
import os
import statistics
import subprocess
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


YOKSAY_HAFTA_SONU = False   # sadece hata ayıklama (zincir testi)


def hafta_sonu_kapali(now=None):
    """Altın haftalık kapanış: Cuma ~22:00 UTC -> Pazar 22:00 UTC. (Cuma 21:45'ten itibaren kapalı say.)"""
    if YOKSAY_HAFTA_SONU:
        return False
    now = now or datetime.now(timezone.utc)
    dk = now.hour * 60 + now.minute
    wd = now.weekday()
    return (wd == 4 and dk >= 21 * 60 + 45) or wd == 5 or (wd == 6 and dk < 22 * 60)


def cikti_yaz(anahtar, deger):
    yol = os.environ.get("GITHUB_OUTPUT")
    if yol:
        with open(yol, "a", encoding="utf-8") as f:
            f.write(f"{anahtar}={deger}\n")


def state_commit():
    """Actions içinde state.json'u hemen depoya geri yaz (uzun çalışmada sinyal kaydı kaybolmasın)."""
    if os.environ.get("GITHUB_ACTIONS") != "true":
        return
    try:
        def git(*a, kontrol=True):
            return subprocess.run(["git", *a], cwd=os.path.dirname(KLASOR), check=kontrol,
                                  capture_output=True, text=True, timeout=60)
        if git("diff", "--quiet", "--", "altin/state.json", kontrol=False).returncode == 0:
            return
        git("config", "user.name", "github-actions[bot]")
        git("config", "user.email", "41898282+github-actions[bot]@users.noreply.github.com")
        git("add", "altin/state.json")
        git("commit", "-m", "Altın sinyal kaydı güncellendi [skip ci]")
        for _ in range(3):
            if git("pull", "--rebase", "--autostash", kontrol=False).returncode == 0 and \
                    git("push", kontrol=False).returncode == 0:
                log("[state] altin/state.json depoya yazıldı")
                return
            time.sleep(5)
        log("[uyarı] state.json gönderilemedi (iş sonunda tekrar denenecek)")
    except Exception as e:  # noqa
        log(f"[uyarı] state commit hatası: {str(e)[:150]}")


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
    state_commit()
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
    ap.add_argument("--sure", type=float, default=345.0, help="döngü süresi (dk); varsayılan 5s45dk")
    ap.add_argument("--hafta-sonu-yoksay", action="store_true", help="sadece hata ayıklama")
    a = ap.parse_args()
    global YOKSAY_HAFTA_SONU
    YOKSAY_HAFTA_SONU = a.hafta_sonu_yoksay
    if a.test_notify:
        return test_bildirimi(a.kuru)

    st = state_oku()
    bitis = time.time() + a.sure * 60
    kaynak, gecmis, hatalar = None, deque(maxlen=5), 0
    kapali_sayac = 0
    cikti_yaz("yeniden", "false")
    while True:
        if hafta_sonu_kapali() and not a.tek_tur:
            log("[bilgi] hafta sonu kapanışı; çıkılıyor (pazar 22:00 UTC'den sonra cron yeniden başlatır)")
            return 0
        try:
            sig, msg, kaynak, d15, simdi = tur(kaynak, gecmis)
            hatalar = kapali_sayac = 0
            if sig:
                sebep = tekrar_mi(st, sig, time.time())
                if sebep:
                    log(f"[atla] tekrar: {sebep}")
                else:
                    sinyal_gonder(sig, d15, kaynak, a.kuru, st)
        except veri.PiyasaKapali as e:
            kapali_sayac += 1
            if kapali_sayac == 1 or kapali_sayac % 15 == 0:
                log(f"[bilgi] {e}; günlük ara / kapalı, bekleniyor")
            if a.tek_tur:
                return 0
        except Exception as e:  # noqa
            hatalar += 1
            log(f"[hata] {type(e).__name__}: {str(e)[:200]}")
            if a.tek_tur:
                return 1
            if hatalar >= 20:       # ~20 dk üst üste hata: çık, cron yedek başlatıcı yeniden dener
                log("[HATA] üst üste 20 hata; çıkılıyor")
                return 1
        if a.tek_tur:
            return 0
        if time.time() > bitis - 15:
            if hafta_sonu_kapali():
                log("[bilgi] süre doldu, hafta sonu: yeniden başlatma yok")
            else:
                log("[bilgi] süre doldu; yeni tur başlatılacak")
                cikti_yaz("yeniden", "true")
            return 0
        # bir sonraki dakikanın 6. saniyesine kadar bekle (yeni 1 dk mum kapanır)
        n = time.time()
        time.sleep(max(5, 60 - (n % 60) + 6))


if __name__ == "__main__":
    sys.exit(main())
