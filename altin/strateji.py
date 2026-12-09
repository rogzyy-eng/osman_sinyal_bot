"""Kurallar (XM altın tarzı). Tüm fiyatlar XM/spot cinsinden.

- Ana grafik 15 dk; giriş onayı 1 dk dönüş mumu (pin bar / yutan mum) BÖLGE İÇİNDE kapanmış olmalı.
- 1s/4s sadece yön ve önemli seviyeler için. Long ve short serbest; üst zaman dilimi uyumu şart değil.
- Bölge: destek/direnç retesti, kırılım retesti, trend yönünde geri çekilme (EMA20/50) veya devam.
  Range ortasından sinyal yok. Güçlü düşüş/yükseliş önüne limit sinyali yok: sadece mum kapandıktan sonra.
- Giriş: güncel fiyata en fazla ~$2 uzakta. Stop yapının ötesinde, risk <= $4 (0.01 lot = $1 / $1 hareket).
- R:R en az 1:3 (spread dahil). Uymuyorsa sinyal yok."""
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

SPREAD = 0.55
MAX_RISK = 4.0
MIN_RISK = 3.0
MIN_RR = 3.0
ENTRY_TOL = 2.0
ZONE_HW = 1.2          # seviye bölgesi yarı genişliği
STOP_BUF = 1.5         # yapının ötesine tampon (spread dahil)
MIN_SKOR = 8.0
EMA_BOLGE = 1.0
MIN_KALIP_ARALIK = 0.8
MAX_VOL_15M = 30.0     # son 15 dk mumların ortalama aralığı bundan büyükse (haber çılgınlığı) sinyal yok


@dataclass
class Seviye:
    fiyat: float
    skor: float
    kaynak: str


@dataclass
class Sinyal:
    yon: str                     # "LONG" | "SHORT"
    giris: float
    stop: float
    hedef: float
    risk: float
    kazanc: float
    rr: float
    sebep: str
    bolge: tuple
    mum_zamani: pd.Timestamp
    mum: str
    detay: dict = field(default_factory=dict)


# --- seviyeler ------------------------------------------------------------------
def _pivotlar(df, k, agirlik, etiket):
    h, l = df["h"].values, df["l"].values
    out = []
    for i in range(k, len(df) - k):
        if h[i] >= h[i - k:i + k + 1].max():
            out.append((h[i], agirlik, etiket))
        if l[i] <= l[i - k:i + k + 1].min():
            out.append((l[i], agirlik, etiket))
    return out


def seviyeleri_bul(d15, d1h, d4h, simdi):
    ham = []
    ham += _pivotlar(d15.iloc[-288:], 3, 1.0, "15d")        # son ~3 gün
    ham += _pivotlar(d1h.iloc[-240:], 3, 2.0, "1s")         # son ~10 gün
    ham += _pivotlar(d4h.iloc[-120:], 2, 3.0, "4s")         # son ~20 gün
    # dünkü / bugünkü gün yüksek-düşük (UTC günü)
    g = d15.copy()
    g["gun"] = g.index.date
    gunler = sorted(g["gun"].unique())[-3:]
    for gun in gunler[:-1]:
        x = g[g["gun"] == gun]
        ham.append((x["h"].max(), 3.0, "gün"))
        ham.append((x["l"].min(), 3.0, "gün"))
    # yuvarlak sayılar (50'nin katları)
    taban = int(simdi // 50) * 50
    for r in range(taban - 100, taban + 151, 50):
        ham.append((float(r), 2.0, "yuvarlak"))
    ham.sort(key=lambda x: x[0])
    # kümele (1.5$ içindekiler tek seviye)
    seviyeler, grup = [], []
    for p in ham:
        if grup and p[0] - grup[-1][0] > 1.5:
            seviyeler.append(_birlestir(grup))
            grup = []
        grup.append(p)
    if grup:
        seviyeler.append(_birlestir(grup))
    return [s for s in seviyeler if s.skor >= MIN_SKOR]


def _birlestir(grup):
    w = sum(g[1] for g in grup)
    fiyat = sum(g[0] * g[1] for g in grup) / w
    kaynak = "+".join(sorted({g[2] for g in grup}))
    return Seviye(float(fiyat), float(w), kaynak)


# --- mum kalıpları (1 dk) ---------------------------------------------------------
def _govde(r):
    return abs(r.c - r.o)


def _aralik(r):
    return r.h - r.l


def kalip(df1, i, yon):
    """df1.iloc[i] kapanmış 1 dk mumu için dönüş kalıbı. -> (ad, en_uc_fiyat) | None
    en_uc: LONG için kalıbın dibi, SHORT için tepesi."""
    r = df1.iloc[i]
    p = df1.iloc[i - 1]
    rng, body = _aralik(r), _govde(r)
    if rng < MIN_KALIP_ARALIK:
        return None
    if yon == "LONG":
        alt_fitil = min(r.o, r.c) - r.l
        if alt_fitil >= 2 * max(body, 0.05) and alt_fitil >= 0.55 * rng and r.c >= r.l + 0.6 * rng:
            return ("pin bar (alt fitil)", r.l)
        if p.c < p.o and _govde(p) >= 0.4 and r.c > r.o and r.c > p.o and r.o <= p.c + 0.1 and body >= 0.6:
            return ("yutan boğa mumu", min(r.l, p.l))
    else:
        ust_fitil = r.h - max(r.o, r.c)
        if ust_fitil >= 2 * max(body, 0.05) and ust_fitil >= 0.55 * rng and r.c <= r.h - 0.6 * rng:
            return ("pin bar (üst fitil)", r.h)
        if p.c > p.o and _govde(p) >= 0.4 and r.c < r.o and r.c < p.o and r.o >= p.c - 0.1 and body >= 0.6:
            return ("yutan ayı mumu", max(r.h, p.h))
    return None


# --- bölge tespiti ------------------------------------------------------------------
def _kirilim_retest(d15, lvl, yon):
    """LONG: fiyat seviyenin altındaydı, yukarı kırdı ve şimdi geri test ediyor (eski direnç = destek).
    SHORT: tersi."""
    c = d15["c"].values[-96:]
    if len(c) < 20:
        return False
    if yon == "LONG":
        alt = np.where(c < lvl - 0.5)[0]
        return len(alt) > 0 and alt[-1] < len(c) - 4 and (c[alt[-1] + 1:] > lvl + 2.0).any()
    ust = np.where(c > lvl + 0.5)[0]
    return len(ust) > 0 and ust[-1] < len(c) - 4 and (c[ust[-1] + 1:] < lvl - 2.0).any()


def _ema(s, n):
    return s.ewm(span=n, adjust=False).mean()


def bolgeler(yon, uc, kapanis, d15, seviyeler):
    """Kalıbın uç noktası (uc) ve kapanışı bir bölgeye değiyor mu? -> liste[(etiket, lo, hi, skor, lvl)]"""
    out = []
    e20, e50 = _ema(d15["c"], 20), _ema(d15["c"], 50)
    for s in seviyeler:
        L = s.fiyat
        if yon == "LONG":
            # dip seviyeyi hafif deleyebilir (stop avı) ama kapanış seviyenin üstüne dönmüş olmalı
            if L - 2.5 <= uc <= L + 1.0 and kapanis > L - 0.3:
                et = f"destek {L:.1f} ({s.kaynak}, skor {s.skor:.0f})"
                if _kirilim_retest(d15, L, "LONG"):
                    et = f"kırılım retesti: eski direnç → destek {L:.1f} ({s.kaynak})"
                out.append((et, L - ZONE_HW, L + ZONE_HW, s.skor + (1 if "retest" in et else 0), L))
        else:
            if L - 1.0 <= uc <= L + 2.5 and kapanis < L + 0.3:
                et = f"direnç {L:.1f} ({s.kaynak}, skor {s.skor:.0f})"
                if _kirilim_retest(d15, L, "SHORT"):
                    et = f"kırılım retesti: eski destek → direnç {L:.1f} ({s.kaynak})"
                out.append((et, L - ZONE_HW, L + ZONE_HW, s.skor + (1 if "retest" in et else 0), L))
    # trend yönünde geri çekilme: 15 dk EMA20/50 bölgesi
    a, b = float(e20.iloc[-1]), float(e50.iloc[-1])
    egim = float(e50.iloc[-1] - e50.iloc[-8])
    lo, hi = min(a, b) - 1.0, max(a, b) + 1.0
    if EMA_BOLGE and hi - lo <= 8:
        if yon == "LONG" and a > b and egim > 0 and lo - 1.5 <= uc <= hi and kapanis > lo:
            out.append((f"trend yönünde geri çekilme (15d EMA20/50 {b:.1f}-{a:.1f}, yükseliş trendi devamı)", lo, hi, 3.5, b))
        if yon == "SHORT" and a < b and egim < 0 and lo <= uc <= hi + 1.5 and kapanis < hi:
            out.append((f"trend yönünde geri çekilme (15d EMA20/50 {a:.1f}-{b:.1f}, düşüş trendi devamı)", lo, hi, 3.5, b))
    return out


def degerlendir(d1, d15, d1h, d4h, simdi, yas_dk=3):
    """Kapanmış 1 dk mumlara bakıp sinyal üretir. d* = kapalı + oluşan mum içeren (XM cinsine kaydırılmış) veri.
    simdi = güncel XM spot tahmini. -> (Sinyal | None, açıklama)"""
    c1 = d1[d1["closed"]]
    c15 = d15[d15["closed"]]
    c1h = d1h[d1h["closed"]]
    c4h = d4h[d4h["closed"]]
    if len(c1) < 30 or len(c15) < 60:
        return None, "veri yetersiz"
    son = c1.index[-1]
    # piyasa kapalı / bayat veri kontrolü sarmalayıcıda yapılır (main). Burada sadece son 2 mum denenir.
    if (c15["h"].iloc[-3:] - c15["l"].iloc[-3:]).mean() > MAX_VOL_15M:
        return None, "aşırı volatilite (haber?) - sinyal yok"
    seviyeler = seviyeleri_bul(c15, c1h, c4h, simdi)
    notlar = []
    adaylar = []
    for yon in ("LONG", "SHORT"):
        for geri in (1, 2):                     # son kapanan mum veya bir önceki
            i = len(c1) - geri
            r = c1.iloc[i]
            if (son - c1.index[i]).total_seconds() > (yas_dk - 1) * 60 + 1:
                continue
            k = kalip(c1, i, yon)
            if not k:
                continue
            ad, uc = k
            # önceden hareket: bölgeye doğru gelmiş olmalı (range ortası / yerinde sayma değil)
            onceki = c1.iloc[max(0, i - 15):i]
            if yon == "LONG" and not (onceki["h"].max() - r.l >= 3.0):
                notlar.append("LONG kalıbı var ama bölgeye doğru düşüş yok")
                continue
            if yon == "SHORT" and not (r.h - onceki["l"].min() >= 3.0):
                notlar.append("SHORT kalıbı var ama bölgeye doğru yükseliş yok")
                continue
            zs = bolgeler(yon, uc, r.c, c15, seviyeler)
            if not zs:
                notlar.append(f"{yon} {ad} var ama onaylı bölgede değil (range ortası)")
                continue
            z = max(zs, key=lambda x: x[3])
            sig, neden = _kur(yon, ad, uc, z, simdi, seviyeler, c1.index[i], r, c15)
            if sig:
                adaylar.append(sig)
            else:
                notlar.append(neden)
    if adaylar:
        return max(adaylar, key=lambda s: (s.rr, -s.risk)), "sinyal"
    return None, "; ".join(dict.fromkeys(notlar)) or "kurulum yok"


def _kur(yon, ad, uc, z, simdi, seviyeler, zaman, mum, d15):
    etiket, lo, hi, skor, lvl = z
    if abs(simdi - mum.c) > ENTRY_TOL:
        return None, f"fiyat onay mumundan >${ENTRY_TOL:.0f} uzaklaştı"
    if yon == "LONG":
        giris = simdi + SPREAD / 2                       # XM alış (ask)
        stop = min(uc, lvl - ZONE_HW * 0.5) - STOP_BUF
        risk = giris - stop
        if risk < MIN_RISK:
            stop, risk = giris - MIN_RISK, MIN_RISK
        if risk > MAX_RISK:
            return None, f"LONG stop mesafesi ${risk:.1f} > ${MAX_RISK:.0f} (atla)"
        hedef = giris + MIN_RR * risk
        engel = [s for s in seviyeler if giris + 1.0 < s.fiyat < hedef - 0.5 and s.skor >= 4.0]
        if engel:
            return None, f"LONG hedef yolunda güçlü direnç {engel[0].fiyat:.1f} (R:R<1:3, atla)"
        sonraki = [s for s in seviyeler if hedef <= s.fiyat <= giris + 5 * risk and s.skor >= 4.0]
        if sonraki:
            hedef = max(hedef, sonraki[0].fiyat - 0.6)
        kazanc = hedef - giris
    else:
        giris = simdi - SPREAD / 2                       # XM satış (bid)
        stop = max(uc, lvl + ZONE_HW * 0.5) + STOP_BUF
        risk = stop - giris
        if risk < MIN_RISK:
            stop, risk = giris + MIN_RISK, MIN_RISK
        if risk > MAX_RISK:
            return None, f"SHORT stop mesafesi ${risk:.1f} > ${MAX_RISK:.0f} (atla)"
        hedef = giris - MIN_RR * risk
        engel = [s for s in seviyeler if hedef + 0.5 < s.fiyat < giris - 1.0 and s.skor >= 4.0]
        if engel:
            return None, f"SHORT hedef yolunda güçlü destek {engel[-1].fiyat:.1f} (R:R<1:3, atla)"
        sonraki = [s for s in seviyeler if giris - 5 * risk <= s.fiyat <= hedef and s.skor >= 4.0]
        if sonraki:
            hedef = min(hedef, sonraki[-1].fiyat + 0.6)
        kazanc = giris - hedef
    rr = kazanc / risk
    if rr < MIN_RR - 0.01:
        return None, "R:R < 1:3"
    sebep = f"{etiket}; 1 dk onay: {ad}"
    return Sinyal(yon, round(giris, 2), round(stop, 2), round(hedef, 2), round(risk, 2), round(kazanc, 2),
                  round(rr, 2), sebep, (round(lo, 2), round(hi, 2)), zaman, ad), "ok"
