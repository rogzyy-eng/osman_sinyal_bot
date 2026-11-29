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


def add_sizing(s, cfg, step=None, risk=None, max_notional=None):
    """risk: işlem başı $ (ücretler dahil, hesap.json bakiyesinden). max_notional: kaldıraç sınırı ($)."""
    fee = cfg["fee_rate"]
    risk = float(risk if risk is not None else cfg["risk_usd"])
    base, mult = split_symbol(s["symbol"])
    raw = position_size(s["entry"], s["sl"], risk, fee)          # borsa birimi (1000PEPE vb.)
    capped = False
    if max_notional and raw * s["entry"] > max_notional:          # 5x kaldıraç sınırı: pozisyon küçültülür
        raw, capped = max_notional / s["entry"], True
    coins = display_qty(raw, mult)                                # gerçek coin adedi, aşağı yuvarlanmış
    size = coins / mult
    s.update(base=base, mult=mult, size_exchange=size, qty_coins=coins, notional_usd=size * s["entry"],
             risk_target_usd=risk, leverage_capped=capped,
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


def money(x):
    x = float(x or 0)
    return f"${tr_num(x, 0 if x.is_integer() else 2)}"


def qty_decimals(q):
    return 0 if q >= 100 else (1 if q >= 10 else (2 if q >= 1 else min(8, len(f"{q:.8f}".rstrip("0").split(".")[1]))))


def account_lines(acct):
    """Bildirimin altına eklenen kısa hesap satırları."""
    if not acct:
        return []
    r = float(acct.get("risk") or 0)
    tahmin = " (tahmini)" if acct.get("tahmini_kar") else ""
    out = [f"💰 Bakiye ${tr_num(acct['bakiye'], 2)}{tahmin} → işlem başı risk ${tr_num(r, 0 if r.is_integer() else 2)}"
           f" · boş slot {acct['bos_slot']}/{acct.get('max_slot', 2)}"]
    if acct.get("bayat_uyari"):
        out.append(acct["bayat_uyari"])
    return out


def setup_text(r, p):
    t = f"{r['setup_tr']} ({r.get('touches')} kez test edilmiş {p(r['zone'][0])}–{p(r['zone'][1])} bölgesi"
    if r.get("vol_mult"):
        t += f", kırılım {r.get('breakout_time')} mumunda {tr_num(r['vol_mult'], 1)}x hacimle"
    return t + ")"


def build_entry(r, plan, now, acct, ctx=None, test=False):
    """🟢 ŞİMDİ GİR (piyasa): fiyat giriş seviyesine geldi. Miktar şu anki fiyat ve riske göre."""
    d = price_decimals(r["entry"], r.get("tick"))
    p = lambda x: tr_num(x, d)  # noqa: E731
    base, side = plan["base"], r["side"]
    stamp = now.strftime("%H:%M:%S")
    q = plan["qty_coins"]
    title = f"🟢 ŞİMDİ GİR (piyasa): {base} {side}"
    lines = [
        f"🟢 ŞİMDİ GİR (piyasa): {r['symbol']} {side} ({r['tf']})",
        f"💲 Fiyat şu an {p(plan['price'])} · bildirim saati {stamp} (İstanbul)",
        "",
        f"📦 Miktar: {tr_num(q, qty_decimals(q))} {base} (~${tr_num(plan['notional_usd'], 0)} pozisyon), PİYASA emri",
        f"🛑 Stop: {p(r['sl'])}",
        f"🎯 TP: {p(r['tp1'])} → TÜM pozisyonu burada kapat (net {usd(plan['tp1_net_usd'])}, R:R {tr_num(plan['rr1'], 1)})",
        f"💸 Risk: ~${tr_num(plan['risk_total_usd'], 2)} (ücretler dahil)"
        + (" · 5x kaldıraç sınırı yüzünden pozisyon küçültüldü" if plan.get("leverage_capped") else ""),
        *account_lines(acct),
        "",
        "Fiyat bu seviyeden uzaklaştıysa girme.",
        f"Girince stopu ({p(r['sl'])}) ve TP'yi ({p(r['tp1'])}, tüm miktar) hemen koy. Stopu daraltma, pozisyona ekleme yapma.",
        "",
        f"🧩 Kurulum: {setup_text(r, p)}",
        f"📍 Plan giriş seviyesi {p(r['entry'])} · kurulum {r['at']} saatinde bulundu",
    ]
    if r.get("tp2"):
        lines.append(f"ℹ️ Sonraki direnç/destek {p(r['tp2'])} (sadece bilgi, TP olarak kullanma)")
    if ctx:
        lines.append(f"₿ BTC/ETH: {btc_eth_text(ctx)}")
    if not test:
        lines += ["",
                  "Bot bu işleme girdiğini varsayar, TP ya da stopa kadar takip eder ve bakiyeyi kendisi günceller. "
                  "Bir şey yapmana gerek yok."]
    lines += ["", DISCLAIMER]
    return title, "\n".join(lines)
