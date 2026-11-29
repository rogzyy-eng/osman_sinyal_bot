"""Kullanım:
  python -m sinyal                 # tara, sinyal varsa ntfy ile gönder (NTFY_TOPIC gerekli)
  python -m sinyal --dry-run       # tara, sinyalleri ekrana yaz, GÖNDERME, state.json'a dokunma
  python -m sinyal --test-notify   # bağlantı testi: tek bir TEST bildirimi gönder (state.json'a dokunmaz)

Her çalışmada: hesap.json okunur (bakiye, açık işlemler) -> risk kademesi ve boş slot hesaplanır ->
günlük özet (09:00'dan sonraki ilk çalışma) -> boş slot varsa tarama ve yeni sinyal ->
kaçırılan ama hâlâ geçerli sinyaller için tek seferlik ⏰ hatırlatma.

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

from . import chart, hesap, message, notify, state as st, takip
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


def read_text(path):
    try:
        with open(path, encoding="utf-8") as f:
            return f.read()
    except FileNotFoundError:
        return None
    except Exception as e:  # okunamayan dosya = bozuk kabul
        return "<<okunamadı: %s>>" % e


def gh_output(key, val):
    """GitHub Actions adımına çıktı yaz (canlı tutma adımı için)."""
    p = os.environ.get("GITHUB_OUTPUT")
    if p:
        with open(p, "a", encoding="utf-8") as f:
            f.write(f"{key}={val}\n")


def summary_due(state, now, cfg):
    h, m = map(int, cfg["takip"]["gunluk_ozet_saat"].split(":"))
    return now.hour * 60 + now.minute >= h * 60 + m and state.get("gunluk_ozet") != now.strftime("%Y-%m-%d")


def build_summary(state, acct, now, tz, cfg, mkt):
    """Kısa günlük özet: bakiye, risk, slotlar, dünkü sinyaller ve sonuçları (fiyat verisinden)."""
    from datetime import timedelta
    day_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    y0, y1 = (day_start - timedelta(days=1)).timestamp(), day_start.timestamp()
    sigs = [r for r in state.get("sinyaller", []) if y0 <= r["ts"] < y1]
    now_ms = int(now.timestamp() * 1000)
    res, rows = [], []
    for r in sigs:
        try:
            df = mkt.klines(r["symbol"], "15m", 300)
            o = takip.evaluate(r, df, takip.TF_MS["15m"], now_ms,
                               fill_deadline_ms=(r["ts"] + cfg["takip"]["gecerlilik_saat"] * 3600) * 1000)
            if o == "bekliyor" and now.timestamp() - r["ts"] > cfg["takip"]["gecerlilik_saat"] * 3600:
                o = "dolmadi"
        except Exception as e:
            log(f"[uyarı] özet için {r['symbol']} verisi alınamadı: {e}")
            o = "veri_yok"
        r["sonuc_ozet"] = o
        res.append(o)
        rows.append(f"• {hesap.coin_base(r['symbol'])} {r['side']} {r['tf']} ({r['at'][-5:]}): {takip.SONUC_TR.get(o, o)}")
    c = takip.outcome_counts(res)
    hc = cfg["hesap"]
    risk = acct["risk"]
    acik = ", ".join(f"{hesap.coin_base(t['coin'])} {t['yon']}".strip() for t in acct["acik_islemler"]) or "yok"
    faz = ("Fonlu hesap" if acct["faz"] == hesap.FAZ_FONLU else f"Değerlendirme · hedef ${message.tr_num(hc['hedef'], 0)}")
    lines = [
        f"💰 Bakiye: ${message.tr_num(acct['bakiye'], 2)} (son güncelleme: {acct['guncelleme'] or 'yok'})",
        "🎯 İşlem başı risk: " + (f"${message.tr_num(risk, 0 if float(risk).is_integer() else 2)}" if risk else "YOK (taban)"),
        f"🧩 Boş slot: {acct['bos_slot']}/{hc['max_slot']} (açık: {acik})",
        f"🏁 {faz} · taban ${message.tr_num(acct['taban'], 0)}",
        "",
        f"📊 Dün {len(sigs)} sinyal" + (":" if sigs else "."),
    ]
    if sigs:
        parts = [f"{takip.SONUC_TR[k]} {c[k]}" for k in ("tp1", "sl", "dolmadi", "kacti_tp1", "doldu", "veri_yok") if c.get(k)]
        lines.append(" · ".join(parts))
        lines += rows[:8]
        if len(rows) > 8:
            lines.append(f"… ve {len(rows) - 8} sinyal daha")
        lines.append("(Sonuçlar fiyat verisinden tahmin; senin gerçek işlemlerin değil.)")
    if acct.get("bayat_uyari"):
        lines += ["", acct["bayat_uyari"]]
    if acct.get("hata"):
        lines += ["", f"⚠️ hesap.json okunamadı: {acct['hata']}"]
    lines += ["", message.DISCLAIMER]
    return f"☀️ Günlük özet · {now.strftime('%d.%m.%Y')}", "\n".join(lines)


def main(argv=None):
    ap = argparse.ArgumentParser(description="Osman sinyal botu (sadece sinyal, işlem yok)")
    ap.add_argument("--config", default=os.path.join(ROOT, "config.json"))
    ap.add_argument("--state", default=os.path.join(ROOT, "state.json"))
    ap.add_argument("--hesap", default=None, help="hesap.json yolu (varsayılan: config hesap.dosya)")
    ap.add_argument("--charts", default=os.path.join(ROOT, "charts"))
    ap.add_argument("--dry-run", action="store_true", help="gönderme, state.json'a yazma, sadece ekrana yaz")
    ap.add_argument("--test-notify", action="store_true", help="tek bir TEST bildirimi gönder")
    ap.add_argument("--ignore-quiet", action="store_true", help="sessiz saatleri yok say (test için)")
    ap.add_argument("--topic", default=None, help="ntfy konusu (varsayılan: NTFY_TOPIC ortam değişkeni)")
    A = ap.parse_args(argv)

    cfg = load_config(A.config)
    tz = ZoneInfo(cfg["quiet_hours"].get("timezone", "Europe/Istanbul"))
    now = datetime.now(tz)
    now_ts = now.timestamp()
    now_str = now.strftime("%d.%m.%Y %H:%M")
    topic = (A.topic or os.environ.get("NTFY_TOPIC", "")).strip()
    sending = not A.dry_run
    saving = sending and not A.test_notify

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
    server = os.environ.get("NTFY_SERVER", "").strip() or cfg["ntfy_server"]
    state = st.prune(st.load(A.state))
    takip.prune(state, now_ts=now_ts)
    hpath = A.hesap or os.path.join(ROOT, cfg["hesap"]["dosya"])
    acct, notes = hesap.resolve(read_text(hpath), state, cfg, tz, now_ts)
    log(f"[hesap] bakiye ${acct['bakiye']:.2f} ({acct['kaynak']}) · faz {acct['faz']} · taban ${acct['taban']} · "
        f"risk {acct['risk']} ({acct['risk_neden']}) · boş slot {acct['bos_slot']} · açık: "
        f"{[t['coin'] for t in acct['acik_islemler']]}" + (f" · HATA: {acct['hata']}" if acct["hata"] else ""))
    os.makedirs(A.charts, exist_ok=True)
    out, failed = [], 0

    def push(title, body, png=None, tags="", prio=None, click=None):
        nonlocal failed
        rec = dict(title=title, message=body, chart=png)
        if sending:
            try:
                rec["ntfy"] = notify.send(server, topic, title, body, png, tags, prio or cfg["ntfy_priority"], click)
                log(f"[gönderildi] {title}")
            except Exception as e:
                log(f"[HATA] bildirim gönderilemedi: {notify._err(e)}")
                failed += 1
                rec["ntfy_error"] = str(e)
        out.append(rec)
        return "ntfy_error" not in rec

    # 1) Uyarılar (hesap.json bozuk / taban / hedef geçildi) – test modunda gönderilmez
    if not A.test_notify:
        for title, body, tags in notes:
            push(title, body, None, tags, 4)

    mkt = Market(cfg["data_sources"], log=log)

    # 2) Günlük özet (09:00'dan sonraki ilk çalışma). state.json her gün değişir -> depo canlı kalır.
    if not A.test_notify and summary_due(state, now, cfg):
        title, body = build_summary(state, acct, now, tz, cfg, mkt)
        if push(title, body, None, "sunny", 3) or A.dry_run:
            state["gunluk_ozet"] = now.strftime("%Y-%m-%d")
            gh_output("gunluk", "true")

    # 3) Tarama: test modunda her zaman; normalde risk varsa ve boş slot varsa
    can_trade = acct["risk"] is not None and acct["bos_slot"] > 0
    cands, ctx, info, skipped = [], {}, {}, []
    if A.test_notify or can_trade:
        cands, ctx, info = scan(cfg, tz, now_str)
    else:
        why = "bakiye taban seviyesinde" if acct["risk"] is None else "boş slot yok (2/2 dolu)"
        log(f"[tarama yok] {why}; yeni sinyal gönderilmiyor.")
        info = dict(scan_skipped=why)

    risk = acct["risk"] or cfg["risk_usd"]
    picked = []
    limit = 1 if A.test_notify else min(cfg["max_signals_per_run"], acct["bos_slot"])
    for c in cands:
        if len(picked) >= limit:
            break
        if not A.test_notify:
            if hesap.is_open_coin(c["symbol"], acct["acik_islemler"]):
                skipped.append(st.key(c) + " (açık işlem)")
                continue
            if st.recently_sent(state, c, cfg["dedupe_hours"]):
                skipped.append(st.key(c))
                continue
        picked.append(c)

    stamp = now.strftime("%Y%m%d-%H%M")
    for s in picked:
        message.add_sizing(s, cfg, s.get("step"), risk=risk, max_notional=acct["max_notional"])
        title, body = message.build(s, ctx, now_str, cfg, s.get("tick"), acct)
        prefix = "🧪 TEST · " if A.test_notify else ""
        png = os.path.join(A.charts, f"{stamp}_{s['symbol']}_{s['tf']}_{s['side']}.png")
        chart.draw(s, png, tz, now_str, s.get("tick"), title_prefix="TEST · " if A.test_notify else "")
        if A.test_notify:
            body = "🧪 TEST BİLDİRİMİ – format kontrolü, bu sinyale göre emir verme.\n\n" + body
        tags = "chart_with_upwards_trend" if s["side"] == "LONG" else "chart_with_downwards_trend"
        ok = push(prefix + title, body, png, tags, cfg["ntfy_priority"], tv_link(s["symbol"]))
        if ok and saving:
            st.mark(state, s, now_str, now_ts)
            takip.record(state, s, now_str, now_ts)

    if A.test_notify and not picked:
        # Şu an kurulum yoksa bile bağlantıyı test etmek için örnek bildirim
        df = enrich(mkt.klines("BTCUSDT", "15m", cfg["kline_limit"]))
        p, a = float(df.c.iloc[-1]), float(df.atr.iloc[-2])
        e = round(p - 0.5 * a, 1)
        s = dict(symbol="BTCUSDT", tf="15m", side="LONG", setup="test", setup_tr="Örnek (test)", zone=[e - 0.3 * a, e],
                 touches=2, price=p, atr=a, rsi=50.0, vol_mult=None, entry=e, sl=round(e - a, 1),
                 tp1=round(e + 2 * a, 1), tp2=round(e + 3.5 * a, 1), rr1=1.8, rr2=3.2, _df=df, _bi=None)
        message.add_sizing(s, cfg, risk=risk, max_notional=acct["max_notional"])
        title, body = message.build(s, ctx, now_str, cfg, 0.1, acct)
        body = "🧪 TEST BİLDİRİMİ – bağlantı çalışıyor. Bu gerçek bir sinyal değil, emir verme.\n\n" + body
        png = chart.draw(s, os.path.join(A.charts, f"{stamp}_TEST.png"), tz, now_str, 0.1, "TEST · ")
        push("🧪 TEST · " + title, body, png, "test_tube", 3)

    # 4) ⏰ Kaçırılan ama hâlâ geçerli sinyaller (en fazla 1 hatırlatma / sinyal)
    reminded = []
    if not A.test_notify:
        due = takip.reminder_candidates(state, lambda sym: hesap.is_open_coin(sym, acct["acik_islemler"]), now_ts, cfg)
        room = acct["bos_slot"] - len(picked) if can_trade else 0
        for r in due:
            if room <= 0:
                break
            if any(p["symbol"] == r["symbol"] for p in picked):
                continue
            try:
                df = mkt.klines(r["symbol"], "5m", 200)
            except Exception as e:
                log(f"[uyarı] hatırlatma için {r['symbol']} verisi alınamadı: {e}")
                continue
            go, price = takip.check_reminder(r, df, now_ts, cfg)
            if not go:
                log(f"[hatırlatma yok] {r['symbol']} {r['side']}: {r.get('sonuc') or 'girişten çok uzak'}")
                continue
            s = dict(symbol=r["symbol"], entry=r["entry"], sl=r["sl"], tp1=r["tp1"], tp2=r["tp2"])
            message.add_sizing(s, cfg, r.get("step"), risk=risk, max_notional=acct["max_notional"])
            title, body = message.build_reminder(r, s, price, now_str, acct)
            if push(title, body, None, "alarm_clock", cfg["ntfy_priority"], tv_link(r["symbol"])) or A.dry_run:
                r["durum"], r["hatirlatma_at"] = "hatirlatildi", now_str
                reminded.append(r["id"])
                room -= 1

    if saving:
        st.save(state, A.state)
    info.update(time=now_str + " (Europe/Istanbul)", quiet_hours=quiet, dry_run=A.dry_run, test_notify=A.test_notify,
                account={k: acct[k] for k in ("bakiye", "faz", "taban", "risk", "bos_slot", "kaynak", "hata")},
                skipped=skipped, reminded=reminded, sent_or_printed=len(out), seconds=round(time.time() - t0, 1))
    info.pop("btc_eth", None)
    print(json.dumps({"summary": info, "messages": out}, ensure_ascii=False, indent=1, default=str))
    for r in out:
        print("\n" + "=" * 60 + f"\n{r['title']}\n" + "-" * 60 + f"\n{r['message']}\n(grafik: {r['chart']})")
    if failed:
        log(f"[HATA] {failed} bildirim gönderilemedi. ntfy.sh günlük kota (429) ise NTFY_TOKEN ekle (README).")
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
