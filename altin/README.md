# ALTIN (XAU/USD) sinyal botu

GitHub Actions üzerinde çalışır, **sadece ntfy bildirimi** gönderir. Hiçbir aracı kuruma giriş yapmaz, işlem açmaz/yönetmez.
Mevcut kripto botundan bağımsızdır (ayrı klasör, ayrı iş akışı `.github/workflows/altin.yml`, aynı `NTFY_TOPIC` gizli değişkeni).

## Çalışma
- İş ~5s45dk boyunca her dakika yeni 1 dk mumu kontrol eder, bitince `workflow_dispatch` ile kendini yeniden başlatır (zincir; aynı anda tek kopya, `concurrency`).
  Cron (hafta içi + Pazar 22-24 UTC, her 20 dk) sadece YEDEK başlatıcıdır: zaten aktif bir iş varsa hemen çıkar. Hafta sonu kapanışında (Cuma ~22:00 → Pazar 22:00 UTC) zincir durur.
  Sinyal gönderilince `altin/state.json` hemen depoya yazılır.
- Veri (anahtarsız): OKX XAU-USDT-SWAP mumları (yedek: Bitget, Bybit, Binance). Perp fiyatı spottan birkaç $ farklı olduğundan
  her turda **ofset = perp fiyat − (Swissquote XAU/USD orta fiyat − 1.5)** hesaplanır ve tüm mumlar bu ofsetle XM/spot cinsine kaydırılır.
  Swissquote fiyatı bayatsa (piyasa kapalı) bot sinyal vermez.
- Kurallar: 15 dk ana grafik; bölge (destek/direnç retesti, kırılım retesti, EMA20/50 trend geri çekilmesi) içinde
  1 dk pin bar / yutan mum kapanınca sinyal; giriş güncel fiyata ≤ $2; stop yapının ötesinde, risk $3–4 (0.01 lot);
  R:R ≥ 1:3; spread ~0.55 dahil; aynı kurulum tekrar gönderilmez (`altin/state.json`).
- Test bildirimi: Actions → "Altın sinyalleri" → Run workflow → `test_bildirimi`.
- Yerelde: `python -m altin --tek-tur --kuru`

Yatırım tavsiyesi değildir.
