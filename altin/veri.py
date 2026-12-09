"""Fiyat verisi: anahtarsız, gerçek zamanlı XAU perpetual mumları (OKX -> Bitget -> Bybit -> Binance sırasıyla)
+ Swissquote kamuya açık spot XAU/USD fiyatı ile XM'e (spot) çevirme.

Perpetual fiyatı spottan birkaç $ farklı olabilir; bu yüzden her turda
    ofset = perp son fiyat - XM tahmini         (XM tahmini = Swissquote orta fiyat - 1.5)
hesaplanır ve tüm mumlar bu ofset kadar kaydırılır. Bildirimdeki tüm fiyatlar XM/spot cinsindendir."""
import statistics
import time

import pandas as pd
import requests

UA = {"User-Agent": "Mozilla/5.0 (altin-sinyal-botu)"}
XM_FARK = 1.5          # XM ~= Swissquote orta fiyat - 1.5 (kullanıcının XM hesabında ölçüldü)
SQ_URL = "https://forex-data-feed.swissquote.com/public-quotes/bboquotes/instrument/XAU/USD"


class PiyasaKapali(Exception):
    pass


def _get(url, params=None, timeout=15):
    r = requests.get(url, params=params, headers=UA, timeout=timeout)
    r.raise_for_status()
    return r.json()


def _df(rows):
    """rows: (ms, o, h, l, c, kapandı_mı) listesi -> UTC indeksli DataFrame (eski -> yeni)."""
    df = pd.DataFrame(rows, columns=["t", "o", "h", "l", "c", "closed"])
    df["t"] = pd.to_datetime(df["t"].astype("int64"), unit="ms", utc=True)
    df = df.drop_duplicates("t").sort_values("t").set_index("t")
    for k in "ohlc":
        df[k] = df[k].astype(float)
    df["closed"] = df["closed"].astype(bool)
    return df


# --- kaynaklar --------------------------------------------------------------
def okx(bar):
    b = {"1m": "1m", "15m": "15m", "1h": "1H", "4h": "4H"}[bar]
    j = _get("https://www.okx.com/api/v5/market/candles", {"instId": "XAU-USDT-SWAP", "bar": b, "limit": "300"})
    return _df([(x[0], x[1], x[2], x[3], x[4], x[8] == "1") for x in j["data"]])


def bitget(bar):
    b = {"1m": "1m", "15m": "15m", "1h": "1H", "4h": "4H"}[bar]
    j = _get("https://api.bitget.com/api/v2/mix/market/candles",
             {"symbol": "XAUUSDT", "productType": "USDT-FUTURES", "granularity": b, "limit": "300"})
    rows = [(x[0], x[1], x[2], x[3], x[4], True) for x in j["data"]]
    df = _df(rows)
    # son mum oluşmakta olan mum sayılır (zamanı hâlâ içinde)
    _isaretle_son_mum(df, bar)
    return df


def bybit(bar):
    b = {"1m": "1", "15m": "15", "1h": "60", "4h": "240"}[bar]
    j = _get("https://api.bybit.com/v5/market/kline",
             {"category": "linear", "symbol": "XAUUSDT", "interval": b, "limit": "300"})
    df = _df([(x[0], x[1], x[2], x[3], x[4], True) for x in j["result"]["list"]])
    _isaretle_son_mum(df, bar)
    return df


def binance(bar):
    j = _get("https://fapi.binance.com/fapi/v1/klines", {"symbol": "XAUUSDT", "interval": bar, "limit": "300"})
    df = _df([(x[0], x[1], x[2], x[3], x[4], True) for x in j])
    _isaretle_son_mum(df, bar)
    return df


_SN = {"1m": 60, "15m": 900, "1h": 3600, "4h": 14400}


def _isaretle_son_mum(df, bar):
    """Mumun bitiş zamanı henüz gelmediyse 'closed' = False."""
    now = pd.Timestamp.now(tz="UTC")
    df["closed"] = [(t + pd.Timedelta(seconds=_SN[bar])) <= now for t in df.index]


KAYNAKLAR = [("OKX", okx), ("Bitget", bitget), ("Bybit", bybit), ("Binance", binance)]


def mumlari_al(log=print, tercih=None):
    """Tek kaynaktan 4 zaman dilimi. Başarısız olursa sıradaki kaynağa geçer. -> (ad, {bar: df})"""
    sira = list(KAYNAKLAR)
    if tercih:
        sira.sort(key=lambda x: x[0] != tercih)
    son = None
    for ad, fn in sira:
        try:
            out = {bar: fn(bar) for bar in ("1m", "15m", "1h", "4h")}
            if all(len(v) >= 60 for v in out.values()):
                return ad, out
            son = f"{ad}: yetersiz mum"
        except Exception as e:  # noqa
            son = f"{ad}: {type(e).__name__}: {str(e)[:100]}"
        log(f"[veri] {son}")
    raise RuntimeError(f"hiçbir veri kaynağı çalışmadı ({son})")


def yalniz_1m(ad, log=print):
    fn = dict(KAYNAKLAR)[ad]
    return fn("1m")


def xm_spot():
    """Swissquote canlı XAU/USD orta fiyatı - 1.5 = XM tahmini. -> (xm_tahmin, sq_orta)"""
    j = _get(SQ_URL, timeout=10)
    mids = []
    ts = max((e.get("ts", 0) for e in j), default=0) / 1000
    if ts and time.time() - ts > 120:
        raise PiyasaKapali(f"Swissquote fiyatı {int(time.time() - ts)} sn bayat (piyasa kapalı?)")
    for e in j:
        for p in e.get("spreadProfilePrices", []):
            b, a = p.get("bid"), p.get("ask")
            if b and a and a >= b:
                mids.append((b + a) / 2)
    if not mids:
        raise RuntimeError("Swissquote fiyatı boş")
    mid = statistics.median(mids)
    return mid - XM_FARK, mid


def ofset_hesapla(perp_son, deneme=3):
    xm, mid = None, None
    for i in range(deneme):
        try:
            xm, mid = xm_spot()
            break
        except PiyasaKapali:
            raise
        except Exception as e:  # noqa
            if i == deneme - 1:
                raise
            time.sleep(2)
    return perp_son - xm, xm, mid


def kaydir(dfs, ofset):
    out = {}
    for k, df in dfs.items():
        d = df.copy()
        for c in "ohlc":
            d[c] = d[c] - ofset
        out[k] = d
    return out
