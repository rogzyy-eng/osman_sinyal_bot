"""Kullanım:
  python -m sinyal                 # tara, sinyal varsa ntfy ile gönder (NTFY_TOPIC gerekli)
  python -m sinyal --dry-run       # tara, sinyalleri ekrana yaz, GÖNDERME, state.json'a dokunma
  python -m sinyal --test-notify   # bağlantı testi: tek bir TEST bildirimi gönder (state.json'a dokunmaz)

Bu program SADECE sinyal üretir. Hiçbir borsa hesabına bağlanmaz, emir vermez, API anahtarı kullanmaz.
"""
import argparse
import json
import os
import sys
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from zoneinfo import ZoneInfo

from . import chart, message, notify, state as st
from .data import Market
from .indicators import enrich, market_state, trend_state
from .setups import breakout_setups, passes_filters, sr_setups

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def log(*a):
    print(*a, file=sys.stderr, flush=True)


def load_config(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def in_quiet_hours(now, q):
    h1, m1 = map(int, q["start"].split(":"))
    h2, m2 = map(int, q["end"].split(":"))
    t, a, b = now.hour * 60 + now.minute, h1 * 60 + m1, h2 * 60 + m2
    return a <= t < b if a <= b else (t >= a or t < b)


def scan(cfg, tz, now_str):
    pairs = json.load(open(os.path.join(ROOT, cfg["pairs_file"]), encoding="utf-8"))
    wanted = [p.upper() for p in pairs if p.upper() not in {x.upper() for x in cfg["exclude"]}]
    mkt = Market(cfg["data_sources"], log=log)
    uni = mkt.universe(wanted)
    liquid = {s: u for s, u in uni.items() if u["vol_usd"] >= cfg["min_volume_usd"]}
    log(f"[evren] {len(wanted)} parite, {len(uni)} veri kaynağında var, {len(liquid)} tanesi 24s hacim >= ${cfg['min_volume_usd']:,.0f}")

    n = cfg["kline_limit"]
    bf = cfg["btc_eth_filter"]
    ctx = {}
    for sym in ("BTCUSDT", "ETHUSDT"):
        df = enrich(mkt.klines(sym, bf["tf"], n)).iloc[:-1]
        ctx[sym] = market_state(df, bf["ema"], bf["recent_candles"], bf["lookback_candles"])
    log(f"[BTC/ETH] {message.btc_eth_text(ctx)}")

    tfs = sorted(set(cfg["breakout_timeframes"]) | set(cfg["sr_timeframes"]) | {cfg["trend_tf"]})
    rejects = Counter()

    def work(sym):
        u = liquid[sym]
        try:
            raw = {tf: mkt.klines(sym, tf, n) for tf in tfs}
        except Exception as e:
            log(f"[uyarı] {e}")
            return []
        price = float(raw["5m"].c.iloc[-1]) if "5m" in raw else u["price"]
        coin_trend = trend_state(enrich(raw[cfg["trend_tf"]]).iloc[:-1])
        cands = []
        for tf in cfg["breakout_timeframes"]:
            cands += breakout_setups(sym, raw[tf], tf, price, cfg, u.get("tick"), tz)
        for tf in cfg["sr_timeframes"]:
            cands += sr_setups(sym, raw[tf], tf, price, cfg, u.get("tick"), tz)
        ok = []
        for c in cands:
            why = passes_filters(c, coin_trend, ctx, cfg)
            if why:
                rejects[f"{c['side']} {c['tf']}: " + why.split(" (")[0].split(" >")[0].split(" <")[0]] += 1
                continue
            c["coin_trend"] = coin_trend
            c["tick"], c["step"] = u.get("tick"), u.get("step")
            ok.append(c)
        return ok

    with ThreadPoolExecutor(cfg.get("workers", 8)) as ex:
        allc = [c for lst in ex.map(work, list(liquid)) for c in lst]
    # coin+yön başına en iyi kurulum
    best = {}
    for c in allc:
        k = st.key(c)
        if k not in best or c["score"] > best[k]["score"]:
            best[k] = c
    cands = sorted(best.values(), key=lambda c: c["score"], reverse=True)
    info = dict(source=mkt.primary.name if mkt.primary else None, served_by=dict(mkt.served),
                source_errors=mkt.errors, pairs=len(wanted), available=len(uni), liquid=len(liquid),
                candidates=len(cands), filtered_out=dict(rejects), btc_eth=ctx)
    return cands, ctx, info


def tv_link(sym):
    return f"https://www.tradingview.com/chart/?symbol=BINANCE:{sym}.P"


def main(argv=None):
    ap = argparse.ArgumentParser(description="Osman sinyal botu (sadece sinyal, işlem yok)")
    ap.add_argument("--config", default=os.path.join(ROOT, "config.json"))
    ap.add_argument("--state", default=os.path.join(ROOT, "state.json"))
    ap.add_argument("--charts", default=os.path.join(ROOT, "charts"))
    ap.add_argument("--dry-run", action="store_true", help="gönderme, state.json'a yazma, sadece ekrana yaz")
    ap.add_argument("--test-notify", action="store_true", help="tek bir TEST bildirimi gönder")
    ap.add_argument("--ignore-quiet", action="store_true", help="sessiz saatleri yok say (test için)")
    ap.add_argument("--topic", default=None, help="ntfy konusu (varsayılan: NTFY_TOPIC ortam değişkeni)")
    A = ap.parse_args(argv)

    cfg = load_config(A.config)
    tz = ZoneInfo(cfg["quiet_hours"].get("timezone", "Europe/Istanbul"))
    now = datetime.now(tz)
    now_str = now.strftime("%d.%m.%Y %H:%M")
    topic = (A.topic or os.environ.get("NTFY_TOPIC", "")).strip()
    sending = not A.dry_run

    if sending and not topic:
        log("HATA: NTFY_TOPIC tanımlı değil. GitHub > Settings > Secrets and variables > Actions > NTFY_TOPIC ekle.")
        return 1
    quiet = in_quiet_hours(now, cfg["quiet_hours"])
    if quiet and not A.ignore_quiet and not A.test_notify:
        log(f"[sessiz saat] {now_str} İstanbul: {cfg['quiet_hours']['start']}–{cfg['quiet_hours']['end']} arası tarama/gönderim yok.")
        if not A.dry_run:
            return 0
        log("[sessiz saat] dry-run olduğu için yine de taranıyor (gönderim zaten yok).")

    t0 = time.time()
    cands, ctx, info = scan(cfg, tz, now_str)
    state = st.prune(st.load(A.state))
    os.makedirs(A.charts, exist_ok=True)

    picked, skipped = [], []
    for c in cands:
        if not A.test_notify and st.recently_sent(state, c, cfg["dedupe_hours"]):
            skipped.append(st.key(c))
            continue
        picked.append(c)
        if len(picked) >= (1 if A.test_notify else cfg["max_signals_per_run"]):
            break

    out, failed = [], 0
    server = os.environ.get("NTFY_SERVER", "").strip() or cfg["ntfy_server"]
    stamp = now.strftime("%Y%m%d-%H%M")
    for s in picked:
        message.add_sizing(s, cfg, s.get("step"))
        title, body = message.build(s, ctx, now_str, cfg, s.get("tick"))
        prefix = "🧪 TEST · " if A.test_notify else ""
        png = os.path.join(A.charts, f"{stamp}_{s['symbol']}_{s['tf']}_{s['side']}.png")
        chart.draw(s, png, tz, now_str, s.get("tick"), title_prefix="TEST · " if A.test_notify else "")
        if A.test_notify:
            body = "🧪 TEST BİLDİRİMİ – format kontrolü, bu sinyale göre emir verme.\n\n" + body
        rec = {k: v for k, v in s.items() if not k.startswith("_")}
        rec.update(title=prefix + title, message=body, chart=png)
        if sending:
            tags = "chart_with_upwards_trend" if s["side"] == "LONG" else "chart_with_downwards_trend"
            try:
                rec["ntfy"] = notify.send(server, topic, prefix + title, body, png, tags,
                                          cfg["ntfy_priority"], tv_link(s["symbol"]))
                if not A.test_notify:
                    st.mark(state, s, now_str)
                log(f"[gönderildi] {s['symbol']} {s['side']} {s['tf']}")
            except Exception as e:
                log(f"[HATA] bildirim gönderilemedi: {notify._err(e)}")
                failed += 1
                rec["ntfy_error"] = str(e)
        out.append(rec)

    if A.test_notify and not picked:
        # Şu an kurulum yoksa bile bağlantıyı test etmek için örnek bildirim
        from .data import Market as _M
        m = _M(cfg["data_sources"], log=log)
        m.universe(["BTCUSDT"])
        df = enrich(m.klines("BTCUSDT", "15m", cfg["kline_limit"]))
        p, a = float(df.c.iloc[-1]), float(df.atr.iloc[-2])
        e = round(p - 0.5 * a, 1)
        s = dict(symbol="BTCUSDT", tf="15m", side="LONG", setup="test", setup_tr="Örnek (test)", zone=[e - 0.3 * a, e],
                 touches=2, price=p, atr=a, rsi=50.0, vol_mult=None, entry=e, sl=round(e - a, 1),
                 tp1=round(e + 2 * a, 1), tp2=round(e + 3.5 * a, 1), rr1=1.8, rr2=3.2, _df=df, _bi=None)
        message.add_sizing(s, cfg)
        title, body = message.build(s, ctx, now_str, cfg, 0.1)
        body = "🧪 TEST BİLDİRİMİ – bağlantı çalışıyor. Bu gerçek bir sinyal değil, emir verme.\n\n" + body
        png = chart.draw(s, os.path.join(A.charts, f"{stamp}_TEST.png"), tz, now_str, 0.1, "TEST · ")
        if sending:
            try:
                notify.send(server, topic, "🧪 TEST · " + title, body, png, "test_tube", 3)
            except Exception as e:
                log(f"[HATA] test bildirimi gönderilemedi: {notify._err(e)}")
                failed += 1
        out.append(dict(title="🧪 TEST · " + title, message=body, chart=png))

    if sending and not A.test_notify:
        st.save(state, A.state)
    info.update(time=now_str + " (Europe/Istanbul)", quiet_hours=quiet, dry_run=A.dry_run, test_notify=A.test_notify,
                skipped_recently_sent=skipped, sent_or_printed=len(out), seconds=round(time.time() - t0, 1))
    info.pop("btc_eth", None)
    print(json.dumps({"summary": info, "signals": out}, ensure_ascii=False, indent=1, default=str))
    for r in out:
        print("\n" + "=" * 60 + f"\n{r['title']}\n" + "-" * 60 + f"\n{r['message']}\n(grafik: {r['chart']})")
    if failed:
        log(f"[HATA] {failed} bildirim gönderilemedi. ntfy.sh günlük kota (429) ise NTFY_TOKEN ekle (README).")
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
