"""Kurulum tespiti. Sadece LİMİT emir sinyalleri üretir.

1) Kırılım / geri test (5m, 15m): en az 2 kez test edilmiş bölge, yüksek hacimle kapanışla kırılmış;
   giriş kırılan bölgenin kenarına limit.
2) Destek/direnç tepkisi (15m, 1h): en az 2 kez test edilmiş, hâlâ korunan en yakın bölge;
   giriş bölgenin kenarına limit.
"""
from datetime import datetime

from .indicators import enrich, zones
from .sizing import net_rr, round_price


def _levels(side, zs, entry, price, a, closed, cfg):
    """Hedef seviyeleri (sıradaki yapı seviyeleri), girişten uzaklaşan sırayla."""
    sep = cfg["target_min_separation_atr"] * a
    if side == "LONG":
        base = max(entry, price) + 0.3 * a
        lv = sorted({z["lo"] for z in zs if z["lo"] > base})
        ext = float(closed.h.iloc[-200:].max())
        if ext > base and (not lv or ext > lv[-1] + 0.1 * a):
            lv.append(ext)
    else:
        base = min(entry, price) - 0.3 * a
        lv = sorted({z["hi"] for z in zs if z["hi"] < base}, reverse=True)
        ext = float(closed.l.iloc[-200:].min())
        if ext < base and (not lv or ext < lv[-1] - 0.1 * a):
            lv.append(ext)
    out = []
    for x in lv:
        if not out or abs(x - out[-1]) >= sep:
            out.append(x)
    return out


def finalize(side, entry, sl_raw, levels, a, cfg, tick=None):
    """Stop kuralları, fiyat yuvarlama, TP1/TP2 seçimi ve ücret sonrası R:R kontrolü."""
    fee = cfg["fee_rate"]
    dmin = max(cfg["min_stop_atr"] * a, cfg["min_stop_pct"] / 100 * entry)
    if side == "LONG":
        sl = min(sl_raw, entry - dmin)
        e = round_price(entry, tick, "nearest")
        sl = round_price(sl, tick, "down")
        lv = [round_price(x, tick, "down") for x in levels]
        if e - sl < dmin:
            sl = round_price(e - dmin, tick, "down")
    else:
        sl = max(sl_raw, entry + dmin)
        e = round_price(entry, tick, "nearest")
        sl = round_price(sl, tick, "up")
        lv = [round_price(x, tick, "up") for x in levels]
        if sl - e < dmin:
            sl = round_price(e + dmin, tick, "up")
    if sl <= 0 or abs(e - sl) / e * 100 > cfg["max_stop_pct"]:
        return None
    # TP1: ilk iki yapı seviyesinden ücret sonrası R:R >= min olan ilki. TP2: ondan sonraki yapı seviyesi.
    for i in range(min(2, len(lv))):
        if net_rr(e, sl, lv[i], fee) >= cfg["min_rr_tp1"] and i + 1 < len(lv):
            tp1, tp2 = lv[i], lv[i + 1]
            return dict(entry=e, sl=sl, tp1=tp1, tp2=tp2,
                        rr1=round(net_rr(e, sl, tp1, fee), 2), rr2=round(net_rr(e, sl, tp2, fee), 2))
    return None


def breakout_setups(sym, raw, tf, price, cfg, tick=None, tz=None):
    df = enrich(raw)
    closed = df.iloc[:-1]
    if len(closed) < 120:
        return []
    a = float(closed.atr.iloc[-1])
    if not a or a != a:
        return []
    n = len(closed)
    zs = zones(closed.iloc[:-1], a, 3, cfg["min_touches"])
    out = []
    for z in zs:
        for side in ("LONG", "SHORT"):
            def beyond(c):
                return c > z["hi"] if side == "LONG" else c < z["lo"]
            bi = None
            for k in range(1, cfg["breakout_lookback_candles"] + 1):
                i = n - k
                if i < 1:
                    break
                if beyond(closed.c.iloc[i]) and not beyond(closed.c.iloc[i - 1]):
                    bi = i
                    break
            if bi is None or z["last_ix"] > bi:
                continue
            if not all(beyond(c) for c in closed.c.iloc[bi:]) or not beyond(price):
                continue
            va = closed.vavg.iloc[bi]
            vr = float(closed.v.iloc[bi] / va) if va and va > 0 else 0.0
            if vr < cfg["breakout_volume_mult"]:
                continue
            edge = z["hi"] if side == "LONG" else z["lo"]
            if bi >= n - 2:
                kind = "Taze kırılım, geri teste limit"
            else:
                last3 = closed.iloc[-3:]
                touched = (last3.l <= edge + 0.25 * a).any() if side == "LONG" else (last3.h >= edge - 0.25 * a).any()
                if not touched:
                    continue
                kind = "Kırılım sonrası geri test"
            dist = abs(price - edge)
            if dist > cfg["max_entry_distance_atr"] * a:
                continue
            sl_raw = z["lo"] - cfg["stop_buffer_atr"] * a if side == "LONG" else z["hi"] + cfg["stop_buffer_atr"] * a
            lv = _levels(side, zs, edge, price, a, closed, cfg)
            f = finalize(side, edge, sl_raw, lv, a, cfg, tick)
            if not f:
                continue
            bt = closed.t.iloc[bi] / 1000
            score = (min(f["rr1"], 4) + min(z["touches"], 6) * 0.3 + min(vr, 5) * 0.3 - dist / a * 0.4 + 0.5
                     + (0.2 if tf == "15m" else 0))
            out.append(dict(symbol=sym, tf=tf, side=side, setup="breakout", setup_tr=kind, zone=[z["lo"], z["hi"]],
                            touches=z["touches"], price=price, atr=a, rsi=round(float(closed.rsi.iloc[-1]), 1),
                            dist_atr=round(dist / a, 2), vol_mult=round(vr, 2),
                            breakout_time=datetime.fromtimestamp(bt, tz).strftime("%H:%M") if tz else None,
                            score=round(score, 3), _df=df, _bi=bi, **f))
    return out


def sr_setups(sym, raw, tf, price, cfg, tick=None, tz=None):
    df = enrich(raw)
    closed = df.iloc[:-1]
    if len(closed) < 120:
        return []
    a = float(closed.atr.iloc[-1])
    if not a or a != a:
        return []
    zs = zones(closed, a, 4, cfg["min_touches"])
    hold = closed.iloc[-cfg["sr_hold_candles"]:]
    out = []
    for side in ("LONG", "SHORT"):
        if side == "LONG":
            cand = [z for z in zs if z["hi"] < price]
            if not cand:
                continue
            z = max(cand, key=lambda x: x["hi"])            # en yakın destek
            if (hold.c < z["lo"]).any():                       # destek altında kapanış olduysa bölge bozulmuş
                continue
            edge = z["hi"]
            sl_raw = z["lo"] - cfg["stop_buffer_atr"] * a
            kind = "Destek tepkisi (destekten alım)"
        else:
            cand = [z for z in zs if z["lo"] > price]
            if not cand:
                continue
            z = min(cand, key=lambda x: x["lo"])            # en yakın direnç
            if (hold.c > z["hi"]).any():
                continue
            edge = z["lo"]
            sl_raw = z["hi"] + cfg["stop_buffer_atr"] * a
            kind = "Direnç tepkisi (dirençten satış)"
        dist = abs(price - edge)
        if dist > cfg["max_entry_distance_atr"] * a:
            continue
        lv = _levels(side, zs, edge, price, a, closed, cfg)
        f = finalize(side, edge, sl_raw, lv, a, cfg, tick)
        if not f:
            continue
        score = min(f["rr1"], 4) + min(z["touches"], 6) * 0.3 - dist / a * 0.4 + (0.2 if tf == "1h" else 0)
        out.append(dict(symbol=sym, tf=tf, side=side, setup="sr", setup_tr=kind, zone=[z["lo"], z["hi"]],
                        touches=z["touches"], price=price, atr=a, rsi=round(float(closed.rsi.iloc[-1]), 1),
                        dist_atr=round(dist / a, 2), vol_mult=None, breakout_time=None,
                        score=round(score, 3), _df=df, _bi=None, **f))
    return out


def passes_filters(s, coin_trend, btc_eth, cfg):
    """Trend, RSI ve BTC/ETH filtresi. Geçmezse sebebi döner, geçerse None."""
    side = s["side"]
    if side == "LONG" and coin_trend != "UP":
        return f"15m trend {coin_trend} (LONG için UP gerekli)"
    if side == "SHORT" and coin_trend != "DOWN":
        return f"15m trend {coin_trend} (SHORT için DOWN gerekli)"
    if side == "LONG" and s["rsi"] > cfg["rsi_long_max"]:
        return f"RSI {s['rsi']} > {cfg['rsi_long_max']}"
    if side == "SHORT" and s["rsi"] < cfg["rsi_short_min"]:
        return f"RSI {s['rsi']} < {cfg['rsi_short_min']}"
    if btc_eth and cfg["btc_eth_filter"]["enabled"]:
        b, e = btc_eth["BTCUSDT"], btc_eth["ETHUSDT"]
        if side == "LONG" and b["below"] and e["below"] and b["new_low"] and e["new_low"]:
            return "BTC ve ETH 15m EMA50 altında, yeni dip yapıyor"
        if side == "SHORT" and (not b["below"]) and (not e["below"]) and b["new_high"] and e["new_high"]:
            return "BTC ve ETH 15m EMA50 üstünde, yeni zirve yapıyor"
    return None
