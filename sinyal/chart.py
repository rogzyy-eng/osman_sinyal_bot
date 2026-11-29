"""Grafik PNG (matplotlib): mumlar, EMA20/EMA50, bölge, GİRİŞ/STOP/TP1/TP2 çizgileri."""
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import pandas as pd  # noqa: E402

from .message import price_decimals, tr_num  # noqa: E402


def draw(s, path, tz, now_str, tick=None, title_prefix=""):
    df = s["_df"].iloc[-120:].reset_index(drop=True)
    d = price_decimals(s["entry"], tick)
    fig, (ax, axv) = plt.subplots(2, 1, figsize=(12, 7), sharex=True, gridspec_kw={"height_ratios": [4, 1]})
    up = df.c >= df.o
    col = ["#26a69a" if u else "#ef5350" for u in up]
    x = range(len(df))
    ax.vlines(x, df.l, df.h, color=col, linewidth=0.8)
    ax.bar(x, (df.c - df.o).abs().clip(lower=df.c.abs() * 1e-5), bottom=df[["o", "c"]].min(axis=1), color=col, width=0.6)
    ax.plot(x, df.e20, color="#ab47bc", lw=1, label="EMA20")
    ax.plot(x, df.e50, color="#2962ff", lw=1, label="EMA50")
    axv.bar(x, df.v, color=col, width=0.6)
    axv.set_yticks([])
    zc = "#26a69a" if s["side"] == "LONG" else "#ef5350"
    ax.axhspan(s["zone"][0], s["zone"][1], color=zc, alpha=0.15)
    if s.get("_bi") is not None:
        bx = len(df) - (len(s["_df"]) - s["_bi"])
        if 0 <= bx < len(df):
            ax.axvline(bx, color="#7b1fa2", lw=1, ls=":")
    lv = [(s["entry"], "GİRİŞ", "#1565c0"), (s["sl"], "STOP", "#d50000"),
          (s["tp1"], "TP", "#00a152")] + ([(s["tp2"], "bilgi", "#9e9e9e")] if s.get("tp2") else [])
    for y, lab, c in lv:
        ax.axhline(y, color=c, ls="--", lw=1.2)
        ax.text(len(df) + 0.5, y, f" {lab} {tr_num(y, d)}", color="white", fontsize=9, va="center", ha="left",
                bbox=dict(facecolor=c, edgecolor="none", pad=2), clip_on=False)
    lv_y = [y for y, _, _ in lv]
    lo = min(df.l.min(), *lv_y)
    hi = max(df.h.max(), *lv_y)
    pad = (hi - lo) * 0.04
    ax.set_ylim(lo - pad, hi + pad)
    ts = pd.to_datetime(df.t, unit="ms", utc=True).dt.tz_convert(tz)
    ticks = list(range(0, len(df), max(1, len(df) // 8)))
    axv.set_xticks(ticks)
    axv.set_xticklabels([ts.iloc[i].strftime("%d.%m %H:%M") for i in ticks], fontsize=8)
    ax.grid(alpha=0.2)
    ax.legend(loc="upper left", fontsize=8)
    ax.set_title(f"{title_prefix}{s['symbol']}  {s['tf']}  {s['side']}  ·  {s['setup_tr']}  ·  {now_str} (İstanbul)",
                 fontsize=12, fontweight="bold")
    fig.tight_layout()
    fig.savefig(path, dpi=100, bbox_inches="tight")
    plt.close(fig)
    return path
