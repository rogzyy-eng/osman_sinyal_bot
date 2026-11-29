"""Herkese açık piyasa verisi (sadece okuma). Hiçbir API anahtarı, hesap ya da emir yok.

Sıra: Binance USDT-M Futures -> Bybit v5 linear -> OKX SWAP -> Binance Spot (data-api.binance.vision).
GitHub sunucuları Binance tarafından sık sık 451/403 ile engellenir; o zaman otomatik bir sonrakine geçilir.

İç sembol adı her zaman Binance Futures adıdır (ör. 1000PEPEUSDT) ve fiyatlar Binance birimindedir.
"""
from __future__ import annotations

import os
import time
from collections import Counter

import pandas as pd
import requests

SESSION = requests.Session()
SESSION.headers["User-Agent"] = "osman-sinyal-bot/1.0 (public market data only)"

TF_MIN = {"5m": 5, "15m": 15, "1h": 60}


class Blocked(Exception):
    """Kaynak bu IP'yi engelledi (HTTP 403/451) ya da kullanılamıyor."""


def http_get(url, params=None, tries=3):
    last = None
    for i in range(tries):
        try:
            r = SESSION.get(url, params=params, timeout=15)
            if r.status_code in (403, 451):
                raise Blocked(f"HTTP {r.status_code} {url}")
            r.raise_for_status()
            return r.json()
        except Blocked:
            raise
        except Exception as e:  # ağ hatası / 5xx / 429
            last = e
            time.sleep(1 + 2 * i)
    raise last


def split_symbol(sym: str):
    """'1000PEPEUSDT' -> ('PEPE', 1000); 'LINKUSDT' -> ('LINK', 1)."""
    s = sym.upper()
    core = s[:-4] if s.endswith("USDT") else s
    if core.startswith("1000") and not core.startswith("10000"):
        return core[4:], 1000
    return core, 1


def _df(rows, newest_first=False, scale=1.0):
    df = pd.DataFrame(rows, columns=["t", "o", "h", "l", "c", "v"]).astype(float)
    if newest_first:
        df = df.iloc[::-1].reset_index(drop=True)
    if scale != 1:
        for k in "ohlc":
            df[k] = df[k] * scale
    return df.sort_values("t").reset_index(drop=True)


class Binance:
    key = "binance"
    name = "Binance USDT-M Futures (fapi.binance.com)"
    U = "https://fapi.binance.com"

    def universe(self, wanted):
        info = http_get(self.U + "/fapi/v1/exchangeInfo")
        meta = {}
        for s in info["symbols"]:
            if s.get("contractType") != "PERPETUAL" or s.get("status") != "TRADING":
                continue
            f = {x["filterType"]: x for x in s.get("filters", [])}
            meta[s["symbol"]] = (float(f.get("PRICE_FILTER", {}).get("tickSize", 0) or 0) or None,
                                 float(f.get("LOT_SIZE", {}).get("stepSize", 0) or 0) or None)
        out = {}
        for t in http_get(self.U + "/fapi/v1/ticker/24hr"):
            sym = t["symbol"]
            if sym in wanted and sym in meta:
                out[sym] = dict(price=float(t["lastPrice"]), vol_usd=float(t["quoteVolume"]),
                                tick=meta[sym][0], step=meta[sym][1])
        return out

    def klines(self, sym, tf, n):
        k = http_get(self.U + "/fapi/v1/klines", {"symbol": sym, "interval": tf, "limit": n})
        return _df([r[:6] for r in k])

    def prices(self, wanted):
        return {t["symbol"]: float(t["price"]) for t in http_get(self.U + "/fapi/v1/ticker/price") if t["symbol"] in wanted}


class Bybit:
    key = "bybit"
    name = "Bybit v5 linear (api.bybit.com)"
    U = "https://api.bybit.com"
    IV = {"5m": "5", "15m": "15", "1h": "60"}
    SPECIAL = {"1000SHIBUSDT": "SHIB1000USDT"}

    def ex(self, sym):
        return self.SPECIAL.get(sym, sym)

    def universe(self, wanted):
        meta, cursor = {}, ""
        for _ in range(5):
            r = http_get(self.U + "/v5/market/instruments-info",
                         {"category": "linear", "limit": 1000, **({"cursor": cursor} if cursor else {})})["result"]
            for s in r["list"]:
                meta[s["symbol"]] = (float(s["priceFilter"]["tickSize"]), float(s["lotSizeFilter"]["qtyStep"]))
            cursor = r.get("nextPageCursor") or ""
            if not cursor:
                break
        tick = {t["symbol"]: t for t in http_get(self.U + "/v5/market/tickers", {"category": "linear"})["result"]["list"]}
        out = {}
        for sym in wanted:
            e = self.ex(sym)
            if e in tick:
                t = tick[e]
                tk, st = meta.get(e, (None, None))
                out[sym] = dict(price=float(t["lastPrice"]), vol_usd=float(t["turnover24h"]), tick=tk, step=st)
        return out

    def klines(self, sym, tf, n):
        k = http_get(self.U + "/v5/market/kline",
                     {"category": "linear", "symbol": self.ex(sym), "interval": self.IV[tf], "limit": min(n, 1000)})
        return _df([r[:6] for r in k["result"]["list"]], newest_first=True)

    def prices(self, wanted):
        tk = {t["symbol"]: t for t in http_get(self.U + "/v5/market/tickers", {"category": "linear"})["result"]["list"]}
        return {sym: float(tk[self.ex(sym)]["lastPrice"]) for sym in wanted if self.ex(sym) in tk}


class OKX:
    key = "okx"
    name = "OKX SWAP (www.okx.com)"
    U = "https://www.okx.com"
    BAR = {"5m": "5m", "15m": "15m", "1h": "1H"}

    def ex(self, sym):
        base, mult = split_symbol(sym)
        return f"{base}-USDT-SWAP", mult

    def universe(self, wanted):
        tk = {t["instId"]: t for t in http_get(self.U + "/api/v5/market/tickers", {"instType": "SWAP"})["data"]}
        ins = {i["instId"]: i for i in http_get(self.U + "/api/v5/public/instruments", {"instType": "SWAP"})["data"]}
        out = {}
        for sym in wanted:
            iid, mult = self.ex(sym)
            if iid in tk:
                t = tk[iid]
                last = float(t["last"])
                out[sym] = dict(price=last * mult, vol_usd=float(t["volCcy24h"]) * last,
                                tick=float(ins[iid]["tickSz"]) * mult if iid in ins else None, step=None)
        return out

    def klines(self, sym, tf, n):
        iid, mult = self.ex(sym)
        k = http_get(self.U + "/api/v5/market/candles", {"instId": iid, "bar": self.BAR[tf], "limit": min(n, 300)})["data"]
        return _df([r[:5] + [r[6]] for r in k], newest_first=True, scale=mult)

    def prices(self, wanted):
        tk = {t["instId"]: t for t in http_get(self.U + "/api/v5/market/tickers", {"instType": "SWAP"})["data"]}
        out = {}
        for sym in wanted:
            iid, mult = self.ex(sym)
            if iid in tk:
                out[sym] = float(tk[iid]["last"]) * mult
        return out


class BinanceSpot:
    """Son çare: Binance Spot verisi (data-api.binance.vision coğrafi engelsizdir). Fiyatlar vadeliye çok yakındır."""
    key = "binance_spot"
    name = "Binance Spot (data-api.binance.vision) [son çare, spot verisi]"
    U = "https://data-api.binance.vision"

    def ex(self, sym):
        base, mult = split_symbol(sym)
        return f"{base}USDT", mult

    def universe(self, wanted):
        tk = {t["symbol"]: t for t in http_get(self.U + "/api/v3/ticker/24hr")}
        out = {}
        for sym in wanted:
            s, mult = self.ex(sym)
            if s in tk:
                t = tk[s]
                out[sym] = dict(price=float(t["lastPrice"]) * mult, vol_usd=float(t["quoteVolume"]), tick=None, step=None)
        return out

    def klines(self, sym, tf, n):
        s, mult = self.ex(sym)
        k = http_get(self.U + "/api/v3/klines", {"symbol": s, "interval": tf, "limit": min(n, 1000)})
        return _df([r[:6] for r in k], scale=mult)

    def prices(self, wanted):
        tk = {t["symbol"]: float(t["price"]) for t in http_get(self.U + "/api/v3/ticker/price")}
        out = {}
        for sym in wanted:
            s, mult = self.ex(sym)
            if s in tk:
                out[sym] = tk[s] * mult
        return out


SOURCES = {c.key: c for c in (Binance, Bybit, OKX, BinanceSpot)}


class Market:
    """Kaynak seçer, engellenirse sıradakine geçer, hangi kaynağın veri verdiğini sayar."""

    def __init__(self, order, log=print):
        self.order = [SOURCES[k]() for k in order]
        self.log = log
        self.primary = None
        self.served = Counter()
        self.errors = []

    @staticmethod
    def _simulated_block(src):
        # Test için: SINYAL_SIMULATE_BLOCK=binance  -> Binance 451 vermiş gibi davranır
        if src.key in [x.strip() for x in os.environ.get("SINYAL_SIMULATE_BLOCK", "").split(",") if x.strip()]:
            raise Blocked(f"HTTP 451 (simülasyon) {src.key}")

    def universe(self, wanted):
        for src in self.order:
            try:
                self._simulated_block(src)
                u = src.universe(wanted)
                if not u:
                    raise Blocked("boş evren")
                self.primary = src
                self.log(f"[veri] evren kaynağı: {src.name} ({len(u)} sembol)")
                return u
            except Exception as e:
                self.errors.append(f"{src.key}: {e}")
                self.log(f"[uyarı] {src.name} kullanılamadı: {e}")
        raise RuntimeError("Hiçbir veri kaynağına ulaşılamadı: " + "; ".join(self.errors))

    def klines(self, sym, tf, n):
        start = self.order.index(self.primary) if self.primary in self.order else 0
        last = None
        for src in self.order[start:]:
            try:
                self._simulated_block(src)
                df = src.klines(sym, tf, n)
                if len(df) < 60:
                    raise ValueError(f"az mum ({len(df)})")
                self.served[src.key] += 1
                return df
            except Exception as e:
                last = e
                if isinstance(e, Blocked) and src is self.primary:
                    self.log(f"[uyarı] {src.key} kline engellendi, sıradaki kaynağa geçiliyor: {e}")
        raise RuntimeError(f"{sym} {tf} verisi alınamadı: {last}")

    def prices(self, wanted):
        """Hafif fiyat sorgusu (tek istek, tüm semboller). Eksik kalan semboller sıradaki kaynaktan."""
        wanted = set(wanted)
        out = {}
        start = self.order.index(self.primary) if self.primary in self.order else 0
        blocked = self.__dict__.setdefault("_price_blocked", set())
        for src in self.order[start:]:
            if not wanted - set(out):
                break
            if src.key in blocked:
                continue
            try:
                self._simulated_block(src)
                got = src.prices(wanted - set(out))
                out.update(got)
            except Exception as e:
                if isinstance(e, Blocked):
                    blocked.add(src.key)   # engelli kaynağı bu işte bir daha deneme
                self.log(f"[uyarı] {src.key} fiyat alınamadı: {e}")
        return out
