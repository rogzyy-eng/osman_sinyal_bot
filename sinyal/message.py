"""Türkçe bildirim metni."""
import math

from .data import split_symbol
from .sizing import display_qty, loss_at_stop, position_size, tp_net

DISCLAIMER = "Hiçbir şey garanti değil, yatırım tavsiyesi değildir."


def tr_num(x, dec):
    s = f"{x:,.{dec}f}"
    return s.replace(",", "\0").replace(".", ",").replace("\0", ".")


def price_decimals(price, tick=None):
    if tick:
        return max(0, -int(math.floor(math.log10(tick) + 1e-9)))
    return max(0, 4 - int(math.floor(math.log10(abs(price))))) if price else 2


def usd(x, dec=1):
    sign = "+" if x > 0 else ("-" if x < 0 else "")
    return f"{sign}${tr_num(abs(x), dec)}"


def add_sizing(s, cfg, step=None):
    fee, risk = cfg["fee_rate"], cfg["risk_usd"]
    base, mult = split_symbol(s["symbol"])
    raw = position_size(s["entry"], s["sl"], risk, fee)          # borsa birimi (1000PEPE vb.)
    coins = display_qty(raw, mult)                                # gerçek coin adedi, aşağı yuvarlanmış
    size = coins / mult
    s.update(base=base, mult=mult, size_exchange=size, qty_coins=coins, notional_usd=size * s["entry"],
             risk_total_usd=loss_at_stop(size, s["entry"], s["sl"], fee),
             tp1_net_usd=tp_net(size, s["entry"], s["tp1"], fee), tp2_net_usd=tp_net(size, s["entry"], s["tp2"], fee))
    return s


def btc_eth_text(ctx):
    if not ctx:
        return "bilinmiyor"
    parts = []
    for sym, name in (("BTCUSDT", "BTC"), ("ETHUSDT", "ETH")):
        c = ctx[sym]
        t = f"{name} 15m EMA50 {'altında' if c['below'] else 'üstünde'}"
        if c["below"] and c["new_low"]:
            t += ", yeni dip yapıyor"
        elif not c["below"] and c["new_high"]:
            t += ", yeni zirve yapıyor"
        parts.append(t)
    return " · ".join(parts)


def build(s, ctx, now_str, cfg, tick=None):
    d = price_decimals(s["entry"], tick)
    p = lambda x: tr_num(x, d)  # noqa: E731
    side_icon = "🟢" if s["side"] == "LONG" else "🔴"
    q = s["qty_coins"]
    qd = 0 if q >= 100 else (1 if q >= 10 else (2 if q >= 1 else min(8, len(f"{q:.8f}".rstrip("0").split(".")[1]))))
    title = f"{side_icon} {s['base']} {s['side']} · {s['tf']} · Limit {p(s['entry'])}"
    lines = [
        f"{side_icon} {s['symbol']} – {s['side']}",
        f"⏱ Zaman dilimi: {s['tf']}",
        f"🧩 Kurulum: {s['setup_tr']} ({s['touches']} kez test edilmiş {p(s['zone'][0])}–{p(s['zone'][1])} bölgesi"
        + (f", kırılım {s['breakout_time']} mumunda {tr_num(s['vol_mult'], 1)}x hacimle" if s.get("vol_mult") else "")
        + ")",
        f"₿ BTC/ETH: {btc_eth_text(ctx)}",
        "",
        f"📍 Giriş: {p(s['entry'])} LİMİT emir (şu an fiyat {p(s['price'])})",
        f"🛑 Stop: {p(s['sl'])}",
        f"🎯 TP1: {p(s['tp1'])} (net {usd(s['tp1_net_usd'])}, R:R {tr_num(s['rr1'], 1)})",
        f"🎯 TP2: {p(s['tp2'])} (net {usd(s['tp2_net_usd'])}, R:R {tr_num(s['rr2'], 1)})",
        f"📦 Miktar: {tr_num(s['qty_coins'], qd)} {s['base']} (~${tr_num(s['notional_usd'], 0)} pozisyon)",
        f"💸 Risk: ~${tr_num(s['risk_total_usd'], 2)} (ücretler dahil)",
        "",
        "⚠️ Piyasadan girme, fiyatın peşinden koşma. Tam bu fiyat ve miktarla limit emir ver. "
        "Stopu daraltma, pozisyona ekleme yapma.",
        f"Emir dolmadan fiyat TP1'e ulaşır ya da stopun ({p(s['sl'])}) ötesine geçerse emri iptal et.",
        f"RSI {tr_num(s['rsi'], 0)} · 15m trend {'yukarı' if s['side'] == 'LONG' else 'aşağı'} · Sinyal saati {now_str} (İstanbul)",
        "",
        DISCLAIMER,
    ]
    return title, "\n".join(lines)
