"""15 dk mum grafiği (PNG): giriş / stop / hedef çizgileri ve bölge."""
import os

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.patches import Rectangle  # noqa: E402


def ciz(d15, sig, yol, bar_sayisi=64, onek=""):
    df = d15.iloc[-bar_sayisi:]
    fig, ax = plt.subplots(figsize=(10, 6), dpi=110)
    bg = "#0f141a"
    fig.patch.set_facecolor(bg)
    ax.set_facecolor(bg)
    for i, (t, r) in enumerate(df.iterrows()):
        up = r.c >= r.o
        col = "#26a69a" if up else "#ef5350"
        ax.plot([i, i], [r.l, r.h], color=col, lw=1)
        ax.add_patch(Rectangle((i - 0.3, min(r.o, r.c)), 0.6, max(abs(r.c - r.o), 0.05), color=col))
    n = len(df)
    lo, hi = sig.bolge
    ax.add_patch(Rectangle((-1, lo), n + 1.6, hi - lo, color="#ffd54f", alpha=0.15, lw=0))
    cizgi = [(sig.giris, "#90caf9", f"GİRİŞ {sig.giris:.2f}"),
             (sig.stop, "#ef5350", f"STOP {sig.stop:.2f}  (-${sig.risk:.2f})"),
             (sig.hedef, "#26a69a", f"HEDEF {sig.hedef:.2f}  (+${sig.kazanc:.2f})")]
    for y, c, et in cizgi:
        ax.hlines(y, -1, n + 0.6, color=c, lw=1.4, linestyles="--")
        ax.text(n + 1.0, y, et, color=c, va="center", fontsize=9, fontweight="bold")
    ax.axhspan(min(sig.giris, sig.stop), max(sig.giris, sig.stop), color="#ef5350", alpha=0.07)
    ax.axhspan(min(sig.giris, sig.hedef), max(sig.giris, sig.hedef), color="#26a69a", alpha=0.07)
    ax.set_xlim(-1, n + 11)
    ys = [df["l"].min(), df["h"].max(), sig.stop, sig.hedef]
    pad = (max(ys) - min(ys)) * 0.04
    ax.set_ylim(min(ys) - pad, max(ys) + pad)
    step = max(1, n // 8)
    ax.set_xticks(range(0, n, step))
    ax.set_xticklabels([df.index[i].tz_convert("Europe/Istanbul").strftime("%H:%M") for i in range(0, n, step)],
                       color="#9aa5b1", fontsize=8)
    ax.tick_params(axis="y", colors="#9aa5b1")
    for s in ax.spines.values():
        s.set_color("#2a3441")
    ax.grid(color="#1c2530", lw=0.6)
    ax.set_title(f"{onek}ALTIN (XAU/USD) {sig.yon}  |  15 dk  |  R:R 1:{sig.rr:.1f}  |  saat: İstanbul", color="#e6edf3", fontsize=11)
    fig.tight_layout()
    os.makedirs(os.path.dirname(yol) or ".", exist_ok=True)
    fig.savefig(yol, facecolor=bg)
    plt.close(fig)
    return yol
