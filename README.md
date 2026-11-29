# Osman Sinyal Botu 📈

Breakout hesabın için kripto vadeli **sinyal** botu. GitHub'ın ücretsiz sunucularında her 15 dakikada bir kendi kendine çalışır, kurallara uyan bir kurulum bulursa **grafiğiyle birlikte telefonuna bildirim** gönderir.

> 🔒 **Bot hiçbir zaman işlem açmaz.** Hiçbir borsa hesabına bağlanmaz, şifre ya da API anahtarı kullanmaz. Sadece herkese açık fiyat verisini okur. Emri her zaman **sen** verirsin.

---

## ⭐ Bakiye ve işlemleri nasıl güncellerim

Bot bakiyeni ve açık işlemlerini **hesap.json** dosyasından okur. Bakiyen değişince, emir verince ya da işlem kapanınca bunu güncelle (telefondan 1 dakika):

1. Safari'de **github.com/rogzyy-eng/osman_sinyal_bot** adresini aç.
2. Dosya listesinde **hesap.json**'a dokun.
3. Sağ üstteki **kalem ✏️** simgesine dokun.
4. Sayıları değiştir (aşağıdaki örneğe bak).
5. Yeşil **Commit changes...** düğmesine, açılan pencerede yine **Commit changes**'e dokun.

Bir sonraki taramada (en geç ~15 dakika) geçerli olur.

**Örnek:**

```json
{
  "_nasil": "...açıklama, dokunma...",
  "bakiye": 4874.90,
  "acik_islemler": [
    {"coin": "PENGUUSDT", "yon": "LONG"},
    {"coin": "FILUSDT", "yon": "LONG"}
  ],
  "guncelleme": "2026-11-29 22:25"
}
```

- **bakiye:** Breakout'taki gerçekleşmiş bakiye. Ondalık için **nokta** kullan: `4874.90`
- **acik_islemler:** Açık pozisyonların **ve** bekleyen limit emirlerin. Her biri bir slot (en fazla 2).
  - Hiç yoksa: `"acik_islemler": []`
  - Bir tane varsa: `"acik_islemler": [{"coin": "FILUSDT", "yon": "LONG"}]`
- **guncelleme:** Bugünün tarihi ve saati. 3 günden eskiyse bildirimlerde **⚠️ Bakiyeni güncelle** yazar.
- Tırnakları `"` ve virgülleri silme. Bozulursa bot çökmez: **"hesap.json bozuk, şu satırı düzelt"** bildirimi gönderir (en fazla 6 saatte bir) ve düzeltene kadar son doğru bilgileri kullanır.

**Slotlar:** 2 slot doluysa bot yeni sinyal göndermez. Listede olan coin için de sinyal göndermez. İşlem kapanınca listeden silmeyi unutma.

## 💰 Risk kademeleri (bakiyeye göre)

| Bakiye | İşlem başı risk (ücretler dahil) |
|---|---|
| 4.950 $'dan az | 5 $ |
| 4.950 – 5.100 $ | 10 $ |
| 5.100 – 5.300 $ | 15 $ |
| 5.300 $ ve üstü | 20 $ |

- **Güvenlik sınırı:** Risk hiçbir zaman (bakiye − 4.850) × 0,25'i geçmez, en az 2 $. Örnek: bakiye 4.860 $ → risk 2,5 $.
- Bakiye **4.850 $** (taban) ya da altındaysa bot **sinyal göndermez**, bir kez uyarı yollar.
- Miktar ayrıca 5x kaldıraç sınırına göre kısılır: tek sinyalin pozisyonu en fazla 5 × bakiye ÷ 2.
- Kademeler `config.json` içinde `risk_kademeleri`, taban ve diğer sınırlar `hesap` bölümünde. Değiştirmek istersen önce bana sor.

## 🎉 Hedef geçilince (fonlu hesap)

hesap.json'daki bakiye **5.450 $** (hedef) ya da üstüne çıkınca bot bir kez **"🎉 Hedef $5,450 geçildi, fonlu hesap: bakiye $5,000'e sıfırlandı"** bildirimi gönderir. Sonra bakiyeyi **5.000 $** kabul eder, açık işlem listesini ve bekleyen hatırlatmaları sıfırlar, aynı kademelerle devam eder (5.000 $ → işlem başı 10 $). Fonlu hesapta taban da **4.850 $** kabul edilir.

- Fonlu hesap açılınca hesap.json'daki bakiyeyi ve işlemleri güncelle. Senin yazdığın bakiye her zaman geçerlidir.
- ⚠️ Breakout'un fonlu hesap kuralları (taban, günlük zarar) farklı olabilir. Gerçek kuralı kontrol et; farklıysa `config.json` → `hesap` → `taban_fonlu` değerini düzelt.

## ⏰ "Kaçırdıysan hâlâ geçerli" bildirimi

Bir sinyal geldi ama emri vermediysen (coin hesap.json'da yoksa), bot yaklaşık **1 saat sonra** fiyata bakar:
- Limit fiyatı henüz dolmadıysa, fiyat stopa ya da TP1'e gitmediyse ve fiyat girişe hâlâ yakınsa (1,5 ATR içinde) **bir kez** ⏰ bildirimi gelir. Seviyeler aynıdır, miktar şimdiki bakiyene göre yeniden hesaplanır.
- Fiyat TP1'e ya da stopa gittiyse hatırlatma gelmez (sonucu günlük özette görürsün).
- Sinyaller **12 saat** sonra geçersiz olur.
- Emri verdiysen coin'i hesap.json'a ekle, hatırlatma gelmez. Boş slot yoksa hatırlatma da gelmez.

## ☀️ Günlük özet

Her sabah **09:00'dan sonraki ilk taramada** (genelde 09:00–09:30 arası) kısa bir özet gelir: bakiye, işlem başı risk, boş slot ve dünkü sinyallerin sonucu (✅ TP1 / ❌ Stop / ⏸ Dolmadı). Sonuçlar fiyat verisinden tahmindir, senin gerçek işlemlerin değildir.

---

## 1. Telefonuna ntfy uygulamasını kur

1. App Store'dan **ntfy** uygulamasını indir (ücretsiz).
2. Uygulamayı aç, bildirim iznini **ver**.
3. Sağ üstteki **+** düğmesine bas.
4. **Topic (konu)** kısmına tahmin edilmesi zor bir isim yaz. Örnek: `osman-sinyal-7k29xq4m`
   - Bu isim bir **şifre gibidir**. İsmi bilen herkes bildirimlerini görebilir. Kimseyle paylaşma, kısa ve kolay bir isim seçme.
   - Sunucu ayarına dokunma, `ntfy.sh` kalsın.
5. **Subscribe (abone ol)** de.

## 2. Konu adını GitHub'a gizli olarak ekle

Telefondan tarayıcıyla github.com'a gir (gerekirse menüden “Masaüstü sitesi”ni seç):

1. `osman-sinyal-bot` deposunu aç.
2. **Settings** → **Secrets and variables** → **Actions** → **New repository secret**.
3. **Name:** `NTFY_TOPIC`
4. **Secret:** 1. adımda yazdığın konu adı (ör. `osman-sinyal-7k29xq4m`).
5. **Add secret** de.

Konu adı depoda görünmez. Depo herkese açık olsa bile gizli kalır.

## 3. Çalıştığını dene

1. Depoda **Actions** sekmesine gir.
2. Soldan **Sinyal taraması**nı seç.
3. **Run workflow** → **“Sadece TEST bildirimi gönder”** kutusunu işaretle → **Run workflow**.
4. 1–2 dakika içinde telefonuna **🧪 TEST** bildirimi ve grafik gelmeli. Bu gerçek bir sinyal değil.

Test geldiyse her şey hazır. Bot artık her 15 dakikada bir kendisi tarar.

## 4. Kapatma / açma

Telefonda **Actions** sekmesi görünmüyorsa Safari'de **aA** → **Masaüstü Web Sitesi İste** seç.

- **Tamamen durdurmak:** **Actions** → **Sinyal taraması** → sağ üstteki **⋯** → **Disable workflow**.
- **Tekrar açmak:** aynı yerden **Enable workflow**.
- **Sadece bildirimleri susturmak:** ntfy uygulamasında konuya basılı tut → sessize al.

## 5. Bildirim gelmiyorsa

1. **Actions** sekmesinde son çalışmaya bak. Kırmızı ❌ ise içine gir, **Tara ve gönder** adımındaki `[HATA]` satırını oku.
2. `NTFY_TOPIC tanımlı değil` → 2. adımı tekrar yap, isim tam olarak `NTFY_TOPIC` olmalı.
3. `HTTP 429 ... daily message quota` → ntfy.sh'nin ücretsiz günlük limiti (250 mesaj) GitHub'ın **paylaşılan** sunucu adresinde dolmuş. Çözüm:
   - ntfy.sh'de ücretsiz hesap aç (ntfy.sh → **Sign up**), giriş yap.
   - **Account** → **Access tokens** → **Create access token**. `tk_` ile başlayan anahtarı kopyala.
   - GitHub'da 2. adımdaki gibi yeni bir secret ekle: **Name:** `NTFY_TOKEN`, **Secret:** kopyaladığın anahtar.
   - Böylece limitler paylaşılan adrese değil senin hesabına sayılır.
4. Sinyal yoksa bildirim de gelmez. Bu normal: bot sadece kurallara uyan kurulum bulunca yazar.

---

## Bildirimde ne var?

- Coin, **LONG / SHORT**, zaman dilimi (5m / 15m / 1h)
- Kurulum türü: kırılım sonrası geri test ya da destek/direnç tepkisi
- BTC/ETH durumu
- **Limit giriş**, stop, TP1 / TP2, ücret sonrası R:R
- Miktar (coin ve $), ücretler dahil risk (bakiyene göre), TP'lerdeki net kazanç
- Bakiye, işlem başı risk ve boş slot sayısı
- Grafik (giriş, stop, TP çizgileriyle). Bildirime basınca TradingView grafiği açılır.

Her sinyal **limit emirdir**: piyasadan girme, fiyatın peşinden koşma, stopu daraltma, pozisyona ekleme yapma.

## Kurallar (config.json içinde değiştirilebilir)

| Kural | Değer |
|---|---|
| Coinler | `breakout_pairs.json` (WLD ve BNB hariç), 24 saatlik hacim en az 10 milyon $ |
| Kurulumlar | 5m/15m: en az 2 kez test edilmiş bölgenin kırılımı / geri testi · 15m/1h: destek/direnç tepkisi |
| Trend | Coinin 15m trendi yönle aynı olmalı (fiyat EMA20 ve EMA50'nin üstünde → LONG, altında → SHORT) |
| BTC/ETH | LONG sadece BTC **ve** ETH 15m EMA50 altında yeni dip yaparken engellenir; SHORT tersi |
| RSI | LONG için en fazla 75, SHORT için en az 25 |
| Giriş | Fiyattan en fazla 1,5 ATR uzakta |
| Stop | Bölgenin ötesinde, girişten en az 0,7 ATR ve %0,3 |
| Risk | Ücretler dahil, bakiyeye göre kademe (yukarıdaki tablo) · miktar = risk / (\|giriş−stop\| + (giriş+stop)×0,0004) |
| Hedef | TP1'de ücret sonrası en az 1,5 R:R · TP2 bir sonraki yapı seviyesi |
| Tekrar | Aynı coin + yön 6 saat içinde tekrar gönderilmez · tarama başına en fazla boş slot kadar sinyal (en fazla 2) |
| Sessiz saat | 03:30–09:00 (İstanbul) arası hiçbir şey gönderilmez |

## Bilmen gerekenler ⚠️

- **GitHub zamanlaması gecikebilir.** “Her 15 dakika” garanti değil. Yoğun saatlerde 5–30 dakika gecikme, bazen atlanan tarama olabilir. Sinyal geldiğinde **fiyatı kontrol et**: fiyat girişten çok uzaklaştıysa ya da stopu geçtiyse emri verme.
- **Bot senin hesabını görmez.** Bakiyeni ve açık işlemlerini sadece **hesap.json**'dan bilir. Onu güncel tutmazsan risk ve slot hesabı yanlış olur. Günlük zarar sınırını **sen** takip edersin.
- **Bot sadece sabit kurallarla çalışır.** Grafiğe insan gibi yorum katmaz; zayıf sinyal de gelebilir. Emir vermeden önce grafiğe bir bak.
- Fiyat verisi önce Binance Futures'tan alınır. GitHub sunucuları Binance tarafından engellenirse (451/403) otomatik olarak **Bybit**, sonra OKX, en son Binance Spot verisine geçer. Borsalar arasında fiyatlar çok az farklı olabilir; emri Breakout terminalindeki fiyata göre ver.
- Miktar her zaman **aşağı** yuvarlanır, risk kademedeki tutarı geçmez. Breakout'ta minimum emir büyüklüğünü terminaldeki Instrument info'dan kontrol et.
- ntfy.sh'deki grafik ekleri 3 saat sonra silinir; metin kalır. Grafikler ayrıca GitHub'da **Actions** → ilgili çalışma → **Artifacts** altında 3 gün durur.
- Depo **herkese açık (public)** olmalı: GitHub herkese açık depolarda Actions'ı ücretsiz ve sınırsız çalıştırır. Özel (private) depoda aylık ücretsiz dakika her 15 dakikada bir tarama için yetmez.
- GitHub, 60 gün hareketsiz depolarda zamanlanmış işi kapatır. Bot bunu önlemek için her gün (günlük özet sırasında) kendini yeniden etkinleştirir. Yine de sinyaller ve günlük özet durursa **Actions** → **Sinyal taraması** → **Enable workflow** yap.

**Hiçbir şey garanti değil, yatırım tavsiyesi değildir.**

---

## Teknik (bilgisayardan bakan biri için)

```
python -m pip install -r requirements.txt
python -m sinyal --dry-run          # tara, ekrana yaz, gönderme
NTFY_TOPIC=konu python -m sinyal    # tara ve gönder
python -m sinyal --test-notify      # tek TEST bildirimi
python -m unittest discover tests   # testler
```

- `sinyal/data.py`: herkese açık veri (Binance → Bybit → OKX → Binance Spot). `SINYAL_SIMULATE_BLOCK=binance` ile Binance engeli taklit edilir.
- `sinyal/setups.py`: kurulumlar ve filtreler · `sinyal/sizing.py`: miktar/ücret hesabı · `sinyal/message.py`: Türkçe mesaj
- `sinyal/chart.py`: grafik · `sinyal/notify.py`: ntfy · `state.json`: gönderilen sinyaller, hatırlatmalar, faz (iş akışı tarafından geri kaydedilir)
- `sinyal/hesap.py`: hesap.json okuma, risk kademeleri, slotlar, hedef → fonlu geçişi · `sinyal/takip.py`: ⏰ hatırlatma ve günlük özet sonuçları
- `python -m sinyal --dry-run --hesap baska.json --state /tmp/s.json`: farklı hesap/state ile deneme
