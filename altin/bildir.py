"""ntfy.sh bildirimi (Türkçe). Konu NTFY_TOPIC gizli değişkeninden (mevcut bot ile aynı)."""
import os
import sys

import requests


def _hata(e):
    r = getattr(e, "response", None)
    if r is not None:
        return f"HTTP {r.status_code}"
    return str(e)[:120]


def gonder(topic, baslik, mesaj, png=None, etiket="chart_with_upwards_trend", oncelik=4, sunucu=None):
    sunucu = (sunucu or os.environ.get("NTFY_SERVER", "") or "https://ntfy.sh").rstrip("/")
    url = f"{sunucu}/{topic}"
    auth = {}
    tok = os.environ.get("NTFY_TOKEN", "").strip()
    if tok:
        auth = {"Authorization": f"Bearer {tok}"}
    params = {"title": baslik, "message": mesaj, "tags": etiket, "priority": str(oncelik)}
    if png and os.path.exists(png):
        try:
            with open(png, "rb") as f:
                r = requests.put(url, params=params, data=f.read(),
                                 headers={"Filename": os.path.basename(png), **auth}, timeout=30)
            r.raise_for_status()
            return True
        except Exception as e:  # noqa
            print(f"[uyarı] ekli bildirim gönderilemedi ({_hata(e)}); sadece metin gidiyor", file=sys.stderr)
    params.pop("message")
    r = requests.post(url, params=params, data=mesaj.encode("utf-8"), headers=auth, timeout=30)
    r.raise_for_status()
    return True


def metin(sig, saat_ist, kaynak):
    yon_tr = "LONG (AL)" if sig.yon == "LONG" else "SHORT (SAT)"
    return (
        f"{yon_tr} - XM altın, şimdi piyasa fiyatından\n"
        f"Giriş: {sig.giris:.2f}\n"
        f"Stop: {sig.stop:.2f}\n"
        f"Hedef (TP): {sig.hedef:.2f}\n"
        f"Risk: ${sig.risk:.2f} (0.01 lotta) | Kazanç: ${sig.kazanc:.2f} | R:R 1:{sig.rr:.1f}\n"
        f"Neden: {sig.sebep}\n"
        f"Fiyatlar XM/spot cinsinden (spread ~0.55 dahil). Giriş fiyattan ~$2'den fazla uzaklaştıysa girme. "
        f"Saat {saat_ist} (İstanbul).\n"
        f"Yatırım tavsiyesi değildir."
    )
