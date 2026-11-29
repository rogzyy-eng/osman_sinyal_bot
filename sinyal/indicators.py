"""Göstergeler ve destek/direnç bölgeleri (signals/scanner.py'den uyarlandı)."""
import numpy as np
import pandas as pd


def ema(s, n):
    return s.ewm(span=n, adjust=False).mean()


def atr(df, n=14):
    pc = df.c.shift(1)
    tr = pd.concat([df.h - df.l, (df.h - pc).abs(), (df.l - pc).abs()], axis=1).max(axis=1)
    return tr.ewm(alpha=1 / n, adjust=False).mean()


def rsi(s, n=14):
    d = s.diff()
    up = d.clip(lower=0).ewm(alpha=1 / n, adjust=False).mean()
    dn = (-d.clip(upper=0)).ewm(alpha=1 / n, adjust=False).mean()
    return 100 - 100 / (1 + up / dn.replace(0, np.nan))


def enrich(df):
    df = df.copy()
    df["e20"] = ema(df.c, 20)
    df["e50"] = ema(df.c, 50)
    df["atr"] = atr(df)
    df["rsi"] = rsi(df.c)
    df["vavg"] = df.v.shift(1).rolling(20).mean()
    return df


def zones(df, a, w=3, min_touches=2):
    """Salınım tepe/diplerini (fraktal pencere w) bölgelere kümeler. touches = bölgedeki pivot sayısı."""
    h, l, n = df.h.values, df.l.values, len(df)
    piv = []
    for i in range(w, n - w):
        if h[i] == h[i - w:i + w + 1].max():
            piv.append((h[i], i))
        if l[i] == l[i - w:i + w + 1].min():
            piv.append((l[i], i))
    piv.sort()
    tol = 0.6 * a
    cl = []
    for p, i in piv:
        if cl and p - cl[-1]["ps"][0] <= 1.0 * a and p - np.mean(cl[-1]["ps"]) <= tol:
            cl[-1]["ps"].append(p)
            cl[-1]["ix"].append(i)
        else:
            cl.append({"ps": [p], "ix": [i]})
    out = []
    for c in cl:
        lo, hi = min(c["ps"]), max(c["ps"])
        if hi - lo < 0.2 * a:
            m = (hi + lo) / 2
            lo, hi = m - 0.1 * a, m + 0.1 * a
        out.append({"lo": float(lo), "hi": float(hi), "touches": len(c["ps"]), "last_ix": max(c["ix"])})
    return [z for z in out if z["touches"] >= min_touches]


def trend_state(df_closed):
    """15m trend: fiyat EMA20 ve EMA50'nin üstündeyse UP, ikisinin de altındaysa DOWN, arada ise MIXED."""
    c = df_closed.iloc[-1]
    if c.c > c.e20 and c.c > c.e50:
        return "UP"
    if c.c < c.e20 and c.c < c.e50:
        return "DOWN"
    return "MIXED"


def market_state(df_closed, ema_n=50, recent=3, lookback=20):
    """BTC/ETH durumu: EMA50 altında/üstünde mi, son mumlarda yeni dip/zirve yapıyor mu."""
    e = ema(df_closed.c, ema_n)
    close = float(df_closed.c.iloc[-1])
    rec = df_closed.iloc[-recent:]
    prev = df_closed.iloc[-(recent + lookback):-recent]
    return dict(close=close, ema=float(e.iloc[-1]), below=close < float(e.iloc[-1]),
                new_low=bool(rec.l.min() < prev.l.min()), new_high=bool(rec.h.max() > prev.h.max()))
