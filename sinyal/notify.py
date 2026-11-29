"""ntfy.sh ile telefona bildirim. Konu (topic) NTFY_TOPIC gizli değişkeninden gelir."""
import os
import sys

import requests


def _err(e):
    """ntfy hata gövdesini kısa göster (ör. 429 günlük kota)."""
    r = getattr(e, "response", None)
    if r is not None:
        try:
            j = r.json()
            return f"HTTP {r.status_code}: {j.get('error')}"
        except Exception:
            return f"HTTP {r.status_code}"
    return str(e)


def send(server, topic, title, message, image_path=None, tags="chart_with_upwards_trend", priority=4, click=None):
    """Tek bildirim: grafik ek olarak PUT edilir, başlık ve metin URL parametresi olarak (UTF-8 güvenli).
    Ek gönderilemezse sadece metin gönderilir."""
    url = f"{server.rstrip('/')}/{topic}"
    auth = {}
    token = os.environ.get("NTFY_TOKEN", "").strip()
    if token:  # isteğe bağlı: ntfy.sh hesabı ile limitler paylaşılan GitHub IP'sine değil hesaba bağlanır
        auth = {"Authorization": f"Bearer {token}"}
    params = {"title": title, "message": message, "tags": tags, "priority": str(priority)}
    if click:
        params["click"] = click
    if image_path and os.path.exists(image_path):
        try:
            with open(image_path, "rb") as f:
                r = requests.put(url, params=params, data=f.read(),
                                 headers={"Filename": os.path.basename(image_path), **auth}, timeout=30)
            r.raise_for_status()
            return r.json()
        except Exception as e:
            print(f"[uyarı] ekli bildirim gönderilemedi ({_err(e)}); sadece metin gönderiliyor", file=sys.stderr)
    params.pop("message")
    r = requests.post(url, params=params, data=message.encode("utf-8"), headers=auth, timeout=30)
    r.raise_for_status()
    return r.json()
