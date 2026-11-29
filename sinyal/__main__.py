"""Kullanım:
  python -m sinyal                 # tara, sinyal varsa ntfy ile gönder (NTFY_TOPIC gerekli)
  python -m sinyal --dry-run       # tara, sinyalleri ekrana yaz, GÖNDERME, state.json'a dokunma
  python -m sinyal --test-notify   # bağlantı testi: tek bir TEST bildirimi gönder (state.json'a dokunmaz)

Her çalışmada: hesap.json okunur (bakiye, açık işlemler) -> risk kademesi ve boş slot hesaplanır ->
günlük özet (09:00'dan sonraki ilk çalışma) -> boş slot varsa tam tarama; bulunan kurulumlar SESSİZCE
izlemeye alınır -> ~13 dk boyunca her 60 sn fiyat kontrolü; fiyat girişe gelince tek '🟢 ŞİMDİ GİR (piyasa)'.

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


def build_summary(state, acct, now, cfg):
    """Kısa günlük özet: bakiye, risk, slotlar, dün izlenen kurulumlar ve ŞİMDİ GİR sonuçları."""
    from datetime import timedelta
    day_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    y0, y1 = (day_start - timedelta(days=1)).timestamp(), day_start.timestamp()
    sigs = [r for r in state.get("sinyaller", []) if y0 <= r["ts"] < y1 and r["durum"] != "yenilendi"]
    entries = [r for r in sigs if r.get("giris_ts")]
    rest = Counter(takip.outcome(r) for r in sigs if not r.get("giris_ts"))
    hc = cfg["hesap"]
    risk = acct["risk"]
    acik = [f"{hesap.coin_base(t['coin'])} {t['yon']}".strip() for t in acct["acik_islemler"]]
    acik += [f"{hesap.coin_base(s)} (bot)" for s in acct["sanal_acik"]]
    faz = ("Fonlu hesap" if acct["faz"] == hesap.FAZ_FONLU else f"Değerlendirme · hedef ${message.tr_num(hc['hedef'], 0)}")
    bak = f"💰 Bakiye: ${message.tr_num(acct['bakiye'], 2)}"
    if acct.get("tahmini_kar"):
        bak += f" (hesap.json ${message.tr_num(acct['hesap_bakiye'], 2)} {message.usd(acct['tahmini_kar'], 2)} tahmini)"
    lines = [
        bak,
        f"🕒 hesap.json son güncelleme: {acct['guncelleme'] or 'yok'}",
        "🎯 İşlem başı risk: " + (f"${message.tr_num(risk, 0 if float(risk).is_integer() else 2)}" if risk else "YOK (taban)"),
        f"🧩 Boş slot: {acct['bos_slot']}/{hc['max_slot']} (açık: {', '.join(acik) or 'yok'})",
        f"🏁 {faz} · taban ${message.tr_num(acct['taban'], 0)}",
        "",
        f"📊 Dün {len(sigs)} kurulum izlendi, {len(entries)} ŞİMDİ GİR gönderildi.",
    ]
    for r in entries[:6]:
        o = takip.outcome(r)
        k = f" {message.usd(r['kar'], 2)}" if r.get("kar") is not None else ""
        lines.append(f"• {hesap.coin_base(r['symbol'])} {r['side']} ({r['giris_at'][-5:]}): {takip.SONUC_TR.get(o, o)}{k}")
    other = [f"{takip.SONUC_TR.get(k, k)} {v}" for k, v in rest.items()]
    if other:
        lines.append("Girilmeyenler: " + " · ".join(other))
    if entries:
        lines.append("(Sonuçlar fiyat verisinden tahmin: ŞİMDİ GİR fiyatından girdiğin, TP1 ya da stopta çıktığın varsayılır.)")
    if acct.get("bayat_uyari"):
        lines += ["", acct["bayat_uyari"]]
    if acct.get("hata"):
        lines += ["", f"⚠️ hesap.json okunamadı: {acct['hata']}"]
    lines += ["", message.DISCLAIMER]
    return f"☀️ Günlük özet · {now.strftime('%d.%m.%Y')}", "\n".join(lines)


def chart_for(mkt, r, plan, tz, now_str, charts_dir, stamp, prefix=""):
    """Giriş anı grafiği (GİRİŞ çizgisi = şu anki fiyat). Hata olursa None (bildirim yine gider)."""
    try:
        df = enrich(mkt.klines(r["symbol"], r["tf"], 150))
        s = dict(r, entry=plan["price"], _df=df, _bi=None)
        return chart.draw(s, os.path.join(charts_dir, f"{stamp}_{r['symbol']}_{r['tf']}_{r['side']}.png"),
                          tz, now_str, r.get("tick"), title_prefix=prefix + "ŞİMDİ GİR · ")
    except Exception as e:
        log(f"[uyarı] grafik çizilemedi ({r['symbol']}): {e}")
        return None


def main(argv=None):
    ap = argparse.ArgumentParser(description="Osman sinyal botu (sadece sinyal, işlem yok)")
    ap.add_argument("--config", default=os.path.join(ROOT, "config.json"))
    ap.add_argument("--state", default=os.path.join(ROOT, "state.json"))
    ap.add_argument("--hesap", default=None, help="hesap.json yolu (varsayılan: config hesap.dosya)")
    ap.add_argument("--charts", default=os.path.join(ROOT, "charts"))
    ap.add_argument("--dry-run", action="store_true", help="gönderme, state.json'a yazma, sadece ekrana yaz")
    ap.add_argument("--test-notify", action="store_true", help="tek bir TEST bildirimi gönder")
    ap.add_argument("--ignore-quiet", action="store_true", help="sessiz saatleri yok say (test için)")
    ap.add_argument("--izleme-dakika", type=float, default=None,
                    help="fiyat izleme döngüsü süresi (varsayılan config; --dry-run'da 0 = tek kontrol)")
    ap.add_argument("--topic", default=None, help="ntfy konusu (varsayılan: NTFY_TOPIC ortam değişkeni)")
    A = ap.parse_args(argv)

    t0 = time.time()
    cfg = load_config(A.config)
    tc = cfg["takip"]
    tz = ZoneInfo(cfg["quiet_hours"].get("timezone", "Europe/Istanbul"))
    now = datetime.now(tz)
    now_str = now.strftime("%d.%m.%Y %H:%M")
    topic = (A.topic or os.environ.get("NTFY_TOPIC", "")).strip()
    sending = not A.dry_run
    saving = sending and not A.test_notify
    loop_min = A.izleme_dakika if A.izleme_dakika is not None else (0 if (A.dry_run or A.test_notify) else tc["izleme_dakika"])

    if sending and not topic:
        log("HATA: NTFY_TOPIC tanımlı değil. GitHub > Settings > Secrets and variables > Actions > NTFY_TOPIC ekle.")
        return 1
    quiet = in_quiet_hours(now, cfg["quiet_hours"])
    if quiet and not A.ignore_quiet and not A.test_notify:
        log(f"[sessiz saat] {now_str} İstanbul: {cfg['quiet_hours']['start']}–{cfg['quiet_hours']['end']} arası tarama/gönderim yok.")
        if not A.dry_run:
            return 0
        log("[sessiz saat] dry-run olduğu için yine de taranıyor (gönderim zaten yok).")

    server = os.environ.get("NTFY_SERVER", "").strip() or cfg["ntfy_server"]
    state = st.prune(st.load(A.state))
    takip.prune(state, now_ts=now.timestamp())
    hpath = A.hesap or os.path.join(ROOT, cfg["hesap"]["dosya"])
    acct, notes = hesap.resolve(read_text(hpath), state, cfg, tz, now.timestamp())

    def acct_log():
        log(f"[hesap] bakiye ${acct['bakiye']:.2f} ({acct['kaynak']}, tahmini kâr {acct['tahmini_kar']}) · faz {acct['faz']} · "
            f"taban ${acct['taban']} · risk {acct['risk']} ({acct['risk_neden']}) · boş slot {acct['bos_slot']} · "
            f"açık: {[t['coin'] for t in acct['acik_islemler']]} · bot: {acct['sanal_acik']}"
            + (f" · HATA: {acct['hata']}" if acct["hata"] else ""))
    acct_log()
    os.makedirs(A.charts, exist_ok=True)
    out, failed = [], 0
    events = []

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

    def save():
        if saving:
            st.save(state, A.state)

    # 1) Uyarılar (hesap.json bozuk / taban / hedef geçildi) – test modunda gönderilmez
    if not A.test_notify:
        for title, body, tags in notes:
            push(title, body, None, tags, 4)

    mkt = Market(cfg["data_sources"], log=log)

    # 2) Günlük özet (09:00'dan sonraki ilk çalışma). state.json her gün değişir -> depo canlı kalır.
    if not A.test_notify and summary_due(state, now, cfg):
        title, body = build_summary(state, acct, now, cfg)
        if push(title, body, None, "sunny", 3) or A.dry_run:
            state["gunluk_ozet"] = now.strftime("%Y-%m-%d")
            gh_output("gunluk", "true")

    # 3) Tam tarama (iş başında bir kez). Bulunan kurulumlar BİLDİRİLMEZ, sessizce izlemeye alınır.
    n_watch = len(takip.watching(state))
    can_scan = acct["risk"] is not None and acct["bos_slot"] > 0 and n_watch < tc["max_izleme"]
    cands, ctx, info, skipped = [], {}, {}, []
    if A.test_notify or can_scan:
        cands, ctx, info = scan(cfg, tz, now_str)
    else:
        why = ("bakiye taban seviyesinde" if acct["risk"] is None else
               "boş slot yok" if acct["bos_slot"] == 0 else f"zaten {n_watch} kurulum izleniyor")
        log(f"[tarama yok] {why}")
        info = dict(scan_skipped=why)
    risk = acct["risk"] or cfg["risk_usd"]

    if A.test_notify:
        # Format testi: en iyi aday (yoksa BTC örneği) şu anki fiyattan girilecekmiş gibi gösterilir
        if cands:
            r = dict(cands[0])
            r.setdefault("at", now_str)
        else:
            df = enrich(mkt.klines("BTCUSDT", "15m", cfg["kline_limit"]))
            p, a = float(df.c.iloc[-1]), float(df.atr.iloc[-2])
            r = dict(symbol="BTCUSDT", tf="15m", side="LONG", setup="test", setup_tr="Örnek (test)", zone=[p - 0.3 * a, p],
                     touches=2, price=p, atr=a, entry=p, sl=round(p - a, 1), tp1=round(p + 2 * a, 1),
                     tp2=round(p + 3.5 * a, 1), tick=0.1, at=now_str)
        r["at"] = now_str
        plan = takip.market_plan(r, float(r["price"]), risk, acct["max_notional"], cfg)
        title, body = message.build_entry(r, plan, now, acct, ctx, test=True)
        body = "🧪 TEST BİLDİRİMİ – bağlantı ve format kontrolü. Bu gerçek bir sinyal değil, emir verme.\n\n" + body
        png = chart_for(mkt, r, plan, tz, now_str, A.charts, now.strftime("%Y%m%d-%H%M%S"), "TEST · ")
        push("🧪 TEST · " + title, body, png, "test_tube", 3)
    else:
        added = 0
        room = min(cfg["max_signals_per_run"], tc["max_izleme"] - n_watch)
        for c in cands:
            if added >= room:
                break
            if hesap.busy_coin(c["symbol"], acct, state):
                skipped.append(st.key(c) + " (açık/izleniyor)")
                continue
            if st.recently_sent(state, c, cfg["dedupe_hours"]):
                skipped.append(st.key(c) + " (yakında izlendi)")
                continue
            takip.record_watch(state, c, now_str, now.timestamp())
            st.mark(state, c, now_str, now.timestamp())
            added += 1
            events.append(f"izlemeye alındı: {c['symbol']} {c['side']} {c['tf']} giriş {c['entry']} (fiyat {c['price']})")
            log(f"[izleniyor] {c['symbol']} {c['side']} {c['tf']} giriş {c['entry']} stop {c['sl']} TP1 {c['tp1']} (fiyat {c['price']})")
        save()

    # 4) Fiyat izleme döngüsü: her ~60 sn hafif fiyat sorgusu
    deadline = t0 + loop_min * 60
    first = True
    while not A.test_notify:
        now = datetime.now(tz)
        now_ts = now.timestamp()
        at = now.strftime("%d.%m.%Y %H:%M")
        if in_quiet_hours(now, cfg["quiet_hours"]) and not A.ignore_quiet and not A.dry_run:
            log("[döngü] sessiz saat başladı, çıkılıyor")
            break
        key_now = lambda: (state.get("defter") or {}).get("anahtar")  # noqa: E731

        def closed(r, res, k, how=""):
            for title, body, tags in hesap.refresh(acct, state, cfg, now_ts):
                push(title, body, None, tags, 4)
            b = hesap.coin_base(r["symbol"])
            head = f"✅ {b} TP1" if res == "tp1" else f"❌ {b} stop"
            title = f"{head} · tahmini bakiye ${message.tr_num(acct['bakiye'], 2)}"
            body = (f"{title}\n{r['symbol']} {r['side']} · giriş {r['giris']} → "
                    f"{r['tp1'] if res == 'tp1' else r['sl']} · tahmini {message.usd(k, 2)} (ücretler dahil)\n"
                    f"İşlem başı risk artık {message.money(acct['risk'])} · boş slot {acct['bos_slot']}/{acct['max_slot']}\n"
                    f"{how}Tahmindir: fiyat verisine göre hesaplandı.")
            push(title, body, None, "white_check_mark" if res == "tp1" else "x", 3)
            events.append(f"kapandı: {r['symbol']} {res} {k:+.2f}$ {how.strip()}")
            log(f"[kapandı] {r['symbol']} {res} tahmini {k:+.2f}$")

        def cancelled(r, why="iptal"):
            r["durum"], r["sonuc"] = "iptal", why
            hesap.refresh(acct, state, cfg, now_ts)
            b = hesap.coin_base(r["symbol"])
            reason = (f"emir dolmadan fiyat TP1'e ({r['tp1']}) gitti" if why == "iptal_tp1"
                      else f"{tc['limit_gecerlilik_saat']} saatte dolmadı")
            push(f"⌛ {b} limit emrini iptal et",
                 f"⌛ {r['symbol']} {r['side']} limit emri ({r['entry']}): {reason}.\n"
                 f"Breakout'ta bu emri İPTAL ET. Bot artık bu işlemi takip etmiyor, slot boşaldı "
                 f"({acct['bos_slot']}/{acct['max_slot']}).", None, "hourglass", 4)
            events.append(f"limit iptal ({why}): {r['symbol']}")

        for r in takip.watching(state):
            if now_ts - r["ts"] > tc["gecerlilik_saat"] * 3600:
                r["durum"], r["sonuc"] = "suresi_doldu", "suresi_doldu"
                events.append(f"süresi doldu: {r['symbol']} {r['side']}")
        active = takip.watching(state) + takip.limits(state) + takip.entered(state)
        if not active:
            log("[döngü] izlenen kurulum, bekleyen limit ya da açık sanal işlem yok")
            break
        syms = sorted({r["symbol"] for r in active})
        if first:
            # İki iş arasında (ya da sessiz saatte) olanlar: 5 dakikalık mumlarla kontrol
            for r in active:
                last = max(r.get("son_kontrol") or r["ts"], r.get("giris_ts") or 0)
                if now_ts - last < 90:
                    continue
                try:
                    df = mkt.klines(r["symbol"], "5m", 200)
                except Exception as e:
                    log(f"[uyarı] {r['symbol']} mum verisi alınamadı: {e}")
                    continue
                since = int(last * 1000)
                if r["durum"] == "limit":
                    exp_ms = int((r["ts"] + tc["limit_gecerlilik_saat"] * 3600) * 1000)
                    res, fill_ms = takip.limit_gap(r, df, since, takip.TF_MS["5m"], exp_ms, tc["limit_tp1_iptal"])
                    if res == "iptal_tp1":
                        cancelled(r, "iptal_tp1")
                    elif res == "iptal" or (res is None and now_ts * 1000 >= exp_ms):
                        cancelled(r)
                    elif res:
                        fat = datetime.fromtimestamp(fill_ms / 1000, tz).strftime("%d.%m.%Y %H:%M")
                        takip.mark_filled(r, fill_ms / 1000, fat, key_now(), tc["maker_ucret"])
                        events.append(f"limit doldu: {r['symbol']} {fat}")
                        if res in ("tp1", "sl"):
                            closed(r, res, takip.close_position(state, r, res, now_ts, at), f"(limit {fat} doldu) ")
                elif r["durum"] == "girildi":
                    res = takip.position_gap_status(r, df, since, takip.TF_MS["5m"])
                    if res:
                        closed(r, res, takip.close_position(state, r, res, now_ts, at))
                else:
                    res = takip.watch_gap_status(r, df, since, takip.TF_MS["5m"], cfg)
                    if res:
                        r["durum"] = r["sonuc"] = res
                        events.append(f"{res}: {r['symbol']} {r['side']} (aradaki mumlar)")
            first = False
        prices = mkt.prices(syms)
        for r in takip.limits(state):
            if now_ts >= r["ts"] + tc["limit_gecerlilik_saat"] * 3600:
                cancelled(r)
                continue
            px = prices.get(r["symbol"])
            if px is not None and tc["limit_tp1_iptal"] and takip.limit_tp1_before_fill(r, px):
                cancelled(r, "iptal_tp1")
                continue
            if px is not None and takip.limit_touched(r, px):
                takip.mark_filled(r, now_ts, at, key_now(), tc["maker_ucret"])
                events.append(f"limit doldu: {r['symbol']} (fiyat {px})")
            r["son_kontrol"] = int(now_ts)
        for r in takip.entered(state):
            px = prices.get(r["symbol"])
            if px is None:
                continue
            res = takip.position_status(r, px)
            if res:
                closed(r, res, takip.close_position(state, r, res, now_ts, at))
            r["son_kontrol"] = int(now_ts)
        new_notes = hesap.refresh(acct, state, cfg, now_ts)
        for title, body, tags in new_notes:
            push(title, body, None, tags, 4)
        for r in sorted(takip.watching(state), key=lambda x: x["ts"]):
            px = prices.get(r["symbol"])
            if px is None:
                continue
            r["son_kontrol"] = int(now_ts)
            stt = takip.watch_status(r, px, cfg)
            if stt in ("kacirildi", "kacti_tp1"):
                r["durum"] = r["sonuc"] = stt
                events.append(f"{stt}: {r['symbol']} {r['side']} (fiyat {px})")
                log(f"[{stt}] {r['symbol']} {r['side']} fiyat {px} giriş {r['entry']}")
                continue
            if stt != "gir":
                continue
            if acct["risk"] is None or acct["bos_slot"] <= 0 or hesap.is_open_coin(r["symbol"], acct["acik_islemler"]):
                log(f"[bekle] {r['symbol']} girişte ama boş slot/risk yok")
                continue
            plan = takip.market_plan(r, px, acct["risk"], acct["max_notional"], cfg)
            if not plan["ok"]:
                log(f"[bekle] {r['symbol']} girişte ama piyasa fiyatından R:R {plan['rr1']:.2f} < {cfg['min_rr_tp1']}")
                continue
            title, body = message.build_entry(r, plan, now, dict(acct, bos_slot=acct["bos_slot"] - 1), ctx)
            png = chart_for(mkt, r, plan, tz, at, A.charts, now.strftime("%Y%m%d-%H%M%S"))
            if push(title, body, png, "rotating_light", 5, tv_link(r["symbol"])) or A.dry_run:
                takip.mark_entered(r, plan, now_ts, at, (state.get("defter") or {}).get("anahtar"))
                events.append(f"ŞİMDİ GİR: {r['symbol']} {r['side']} fiyat {px}")
                hesap.refresh(acct, state, cfg, now_ts)
        save()
        if time.time() + tc["kontrol_saniye"] > deadline:
            break
        time.sleep(max(1.0, tc["kontrol_saniye"] - (time.time() - now_ts)))

    save()
    info.update(time=now_str + " (Europe/Istanbul)", quiet_hours=quiet, dry_run=A.dry_run, test_notify=A.test_notify,
                account={k: acct[k] for k in ("bakiye", "tahmini_kar", "faz", "taban", "risk", "bos_slot", "kaynak", "hata")},
                watching=[f"{r['symbol']} {r['side']} giriş {r['entry']}" for r in takip.watching(state)],
                bot_open=acct["sanal_acik"], skipped=skipped, events=events, pushes=len(out),
                seconds=round(time.time() - t0, 1))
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
