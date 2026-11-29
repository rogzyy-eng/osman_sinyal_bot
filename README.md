# Osman Sinyal Botu 📈

Breakout hesabın için kripto vadeli **sinyal** botu. GitHub'ın ücretsiz sunucularında kendi kendine çalışır.

**Nasıl çalışır (kısaca):**
1. Bot kurallara uyan bir kurulum bulunca **bildirim göndermez**, sessizce **izlemeye** alır (en fazla 12 saat).
2. Her dakika fiyata bakar. Fiyat giriş seviyesine gelince **tek bir bildirim** gelir: **🟢 ŞİMDİ GİR (piyasa)**. Grafik, stop, TP ve şu anki fiyata göre miktar içinde yazar.
3. Fiyat girişi çok geçerse ya da girişe gelmeden TP1'e giderse bildirim gelmez (kaçmış sayılır).
4. Bot girdiğini varsayar, işlemi TP ya da stopa kadar takip eder, kapanınca **✅ TP1 / ❌ stop · tahmini bakiye** diye kısa not yollar ve riski yeni bakiyeye göre ayarlar. **Senin hiçbir şey güncellemen gerekmez.**

> 🔒 **Bot hiçbir zaman işlem açmaz.** Hiçbir borsa hesabına bağlanmaz, şifre ya da API anahtarı kullanmaz. Sadece herkese açık fiyat verisini okur. Emri her zaman **sen** verirsin.

---

## ⭐ Benim bir şey yapmam gerekiyor mu?

**Hayır.** Bot bakiyeni kendisi tahmin eder: ŞİMDİ GİR fiyatından girdiğini, **tüm pozisyonu TP'de** (TP1) ya da stopta kapattığını varsayar ve tahmini kâr/zararı bakiyeye ekler. Bu yüzden:

- ŞİMDİ GİR gelince bildirimdeki **miktarla** gir, **stopu** ve **TP'yi tüm miktar için** hemen koy. (Gerçek işlemin botun hesabıyla aynı olsun diye TP2 kullanma.)
- İşlem kapanınca bot kısa not yollar: **✅ PENGU TP1 · tahmini bakiye $…** ya da **❌ … stop**.
- **⌛ … limit emrini iptal et** gelirse Breakout'taki o bekleyen limit emri iptal et (dolmadan TP1'e gitti ya da 12 saat doldu).

**PENGU ve FIL limit emirlerin** de bot tarafından takip ediliyor: fiyat girişe dokununca dolmuş sayılır, sonra TP1 ya da stopta kapanır (aynı 5 dakikalık mumda ikisi de olursa stop sayılır). 12 saatte dolmazsa ya da dolmadan fiyat TP1'e giderse iptal sayılır ve sana "iptal et" notu gelir. Limit emir ücreti %0,04 hesaba katılır.

## ✏️ İsteğe bağlı: hesap.json ile düzeltme

Sadece botun tahmini bakiyesi gerçek bakiyenden çok saparsa (ör. ŞİMDİ GİR'e girmedin ya da elle işlem açtın) **hesap.json**'u düzelt (telefondan 1 dakika):

1. Safari'de **github.com/rogzyy-eng/osman_sinyal_bot** adresini aç.
2. Dosya listesinde **hesap.json**'a dokun.
3. Sağ üstteki **kalem ✏️** simgesine dokun.
4. Sayıları değiştir (aşağıdaki örneğe bak).
5. Yeşil **Commit changes...** düğmesine, açılan pencerede yine **Commit changes**'e dokun.

Bir sonraki işte (en geç ~15 dakika) geçerli olur.

**Örnek:**

```json
{
  "_nasil": "...açıklama, dokunma...",
  "bakiye": 4874.90,
  "acik_islemler": [],
  "guncelleme": "2026-11-29 21:10"
}
```

- **bakiye:** Breakout'taki gerçekleşmiş bakiye. Ondalık için **nokta** kullan: `4874.90`. Kaydettiğin an botun tahmini yerine bu geçerli olur.
- **acik_islemler:** Botun **bilmediği** açık pozisyonların / bekleyen limit emirlerin (her biri bir slot). Hiç yoksa `[]`. Örnek: `[{"coin": "SOLUSDT", "yon": "LONG"}]`
- **guncelleme:** Bugünün tarihi ve saati. Bot bu saatten **önce** açılmış kendi işlemlerini unutur (bu yüzden o an hâlâ açık olan işlemlerini `acik_islemler`'e yaz).
- Tırnakları `"` ve virgülleri silme. Bozulursa bot çökmez: **"hesap.json bozuk, şu satırı düzelt"** bildirimi gönderir (en fazla 6 saatte bir) ve düzeltene kadar son doğru bilgileri kullanır.

**Slotlar (en fazla 2):** botun takip ettiği işlemler (bekleyen limitler + ŞİMDİ GİR ile açılanlar, TP/stop olana kadar) + hesap.json'daki işlemler. 2 doluysa yeni ŞİMDİ GİR gelmez.

## 💰 Risk kademeleri (bakiyeye göre)

| Bakiye | İşlem başı risk (ücretler dahil) |
|---|---|
| 5.000 $'dan az | 5 $ |
| 5.000 – 5.250 $ | 15 $ |
| 5.250 $ ve üstü | 30 $ |

- **Güvenlik sınırı:** Risk hiçbir zaman (bakiye − taban) × 0,25'i geçmez, en az 2 $. Değerlendirmede taban 4.850 $ (örnek: bakiye 4.860 $ → risk 2,5 $). Fonlu hesapta `taban_fonlu` kullanılır.
- Bakiye **4.850 $** (taban) ya da altındaysa bot **ŞİMDİ GİR göndermez**, bir kez uyarı yollar.
- Bakiye = hesap.json'daki bakiye + o tarihten sonra kapanan bot işlemlerinin tahmini kâr/zararı (TP1'de tam kapanış varsayımı).
- Miktar ayrıca 5x kaldıraç sınırına göre kısılır: tek işlemin pozisyonu en fazla 5 × bakiye ÷ 2.
- Piyasa emri ücreti %0,05 (giriş ve çıkış) hesaba katılır, limit emirde %0,04. Şu anki fiyattan TP R:R ücret sonrası 1,5'in altındaysa ŞİMDİ GİR gönderilmez.
- Kademeler `config.json` içinde `risk_kademeleri`, taban ve diğer sınırlar `hesap` bölümünde. Değiştirmek istersen önce bana sor.

## 🎉 Hedef geçilince (fonlu hesap)

Bakiye (hesap.json + botun tahmini kâr/zararı) **5.450 $** (hedef) ya da üstüne çıkınca bot bir kez **"🎉 Hedef $5,450 geçildi, fonlu hesap: bakiye $5,000'e sıfırlandı"** bildirimi gönderir. Sonra bakiyeyi **5.000 $** kabul eder, açık işlem listesini, izlenen kurulumları ve bot işlemlerini sıfırlar, aynı kademelerle devam eder (5.000 $ → işlem başı 15 $, güvenlik sınırı fonlu tabana göre). Fonlu hesapta taban da **4.850 $** kabul edilir.

- Fonlu hesapta bakiye farklıysa hesap.json'dan düzeltebilirsin (isteğe bağlı). Senin yazdığın bakiye her zaman geçerlidir.
- ⚠️ Breakout'un fonlu hesap kuralları (taban, günlük zarar) farklı olabilir. Gerçek kuralı kontrol et; farklıysa `config.json` → `hesap` → `taban_fonlu` değerini düzelt.

## 🟢 "ŞİMDİ GİR" bildirimi

- Bot her 15 dakikada bir tam tarama yapar, sonra ~13 dakika boyunca **her 60 saniyede** izlenen kurulumların fiyatına bakar.
- Fiyat giriş seviyesine gelince (0,15 ATR ya da %0,1 yakınına) ve kurulum hâlâ geçerliyse (stopa ya da TP1'e gitmediyse) **bir kez** bildirim gelir.
- Bildirimde: **fiyat şu an**, bildirim saati (saniyesiyle), stop, **TP (tüm pozisyon)**, şu anki fiyata ve bakiyene göre **miktar**, risk ve grafik. Sonraki seviye sadece bilgi olarak yazar, TP olarak kullanma.
- **Fiyat bu seviyeden uzaklaştıysa girme.** Bildirim geç okunduysa önce terminaldeki fiyata bak.
- **Piyasa emriyle** gir, sonra stopu ve TP'yi (tüm miktar) hemen koy.
- Fiyat girişi 0,5 ATR'den fazla geçerse ya da girişe gelmeden TP1'e giderse bildirim gelmez ("kaçtı"). 12 saatte girişe gelmeyen kurulum silinir.

## ☀️ Günlük özet

Her sabah **09:00'dan sonraki ilk çalışmada** (genelde 09:00–09:30 arası) kısa bir özet gelir: bakiye, işlem başı risk, boş slot, dün kaç kurulum izlendi, kaç ŞİMDİ GİR gönderildi ve sonuçları (✅ TP1 / ❌ Stop / ⏩ Kaçtı / ⌛ Girişe gelmedi). Sonuçlar fiyat verisinden tahmindir (ŞİMDİ GİR fiyatından girip TP1 ya da stopta çıktığın varsayılır).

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
4. ŞİMDİ GİR yoksa bildirim de gelmez. Bu normal: bot sadece fiyat bir kurulumun girişine gelince yazar. Her sabah günlük özet gelmeli.

---

## Bildirimde ne var?

- Coin, **LONG / SHORT**, zaman dilimi (5m / 15m / 1h)
- Kurulum türü: kırılım sonrası geri test ya da destek/direnç tepkisi
- BTC/ETH durumu
- **Fiyat şu an** ve bildirim saati, stop, TP (tüm pozisyon burada kapanır), ücret sonrası R:R (şu anki fiyattan)
- Miktar (coin ve $), ücretler dahil risk (bakiyene göre), TP'lerdeki net kazanç
- Bakiye, işlem başı risk ve boş slot sayısı
- Grafik (giriş, stop, TP çizgileriyle). Bildirime basınca TradingView grafiği açılır.

Her bildirim **piyasa emri** içindir: hemen gir, fiyat uzaklaştıysa girme, stopu daraltma, pozisyona ekleme yapma.

## Kurallar (config.json içinde değiştirilebilir)

| Kural | Değer |
|---|---|
| Coinler | `breakout_pairs.json` (WLD ve BNB hariç), 24 saatlik hacim en az 10 milyon $ |
| Kurulumlar | 5m/15m: en az 2 kez test edilmiş bölgenin kırılımı / geri testi · 15m/1h: destek/direnç tepkisi |
| Trend | Coinin 15m trendi yönle aynı olmalı (fiyat EMA20 ve EMA50'nin üstünde → LONG, altında → SHORT) |
| BTC/ETH | LONG sadece BTC **ve** ETH 15m EMA50 altında yeni dip yaparken engellenir; SHORT tersi |
| RSI | LONG için en fazla 75, SHORT için en az 25 |
| Giriş | Kurulum fiyattan en fazla 1,5 ATR uzakta bulunur · ŞİMDİ GİR: fiyat girişe 0,15 ATR / %0,1 yakın · kaçtı: girişi 0,5 ATR geçti ya da TP1 |
| Stop | Bölgenin ötesinde, girişten en az 0,7 ATR ve %0,3 |
| Risk | Ücretler dahil, bakiyeye göre kademe (yukarıdaki tablo) · miktar = risk / (\|fiyat−stop\| + (fiyat+stop)×0,0005) |
| Hedef | TP1'de ücret sonrası en az 1,5 R:R · tüm pozisyon TP1'de kapanır (sonraki yapı seviyesi sadece bilgi) |
| Tekrar | Aynı coin + yön 6 saat içinde tekrar izlenmez · aynı anda en fazla 4 kurulum izlenir · ŞİMDİ GİR sadece boş slot varsa |
| Sessiz saat | 03:30–09:00 (İstanbul) arası hiçbir şey gönderilmez |

## Bilmen gerekenler ⚠️

- **GitHub zamanlaması gecikebilir.** İşler bazen 5–30 dakika geç başlar; arada fiyat kontrolü olmaz. Bot sonraki işte aradaki mumlara bakar ve kaçan kurulumu siler. Bildirim geldiğinde **fiyatı kontrol et**: fiyat bildirimdekinden uzaklaştıysa girme.
- **Bot senin hesabını görmez.** Bakiyeyi fiyat verisinden **tahmin eder** (bildirimdeki miktarla girdiğin, TP ya da stopta tam çıktığın varsayımıyla). Farklı işlem yaparsan tahmin sapar; o zaman hesap.json'dan düzelt. Günlük zarar sınırını **sen** takip edersin.
- **Bot sadece sabit kurallarla çalışır.** Grafiğe insan gibi yorum katmaz; zayıf sinyal de gelebilir. Emir vermeden önce grafiğe bir bak.
- Fiyat verisi önce Binance Futures'tan alınır. GitHub sunucuları Binance tarafından engellenirse (451/403) otomatik olarak **Bybit**, sonra OKX, en son Binance Spot verisine geçer. Borsalar arasında fiyatlar çok az farklı olabilir; emri Breakout terminalindeki fiyata göre ver.
- Miktar her zaman **aşağı** yuvarlanır, risk kademedeki tutarı geçmez. Breakout'ta minimum emir büyüklüğünü terminaldeki Instrument info'dan kontrol et.
- ntfy.sh'deki grafik ekleri 3 saat sonra silinir; metin kalır. Grafikler ayrıca GitHub'da **Actions** → ilgili çalışma → **Artifacts** altında 3 gün durur.
- Depo **herkese açık (public)** olmalı: GitHub herkese açık depolarda Actions'ı ücretsiz ve sınırsız çalıştırır. Özel (private) depoda aylık ücretsiz dakika bu sürekli izleme için yetmez.
- GitHub, 60 gün hareketsiz depolarda zamanlanmış işi kapatır. Bot bunu önlemek için her gün (günlük özet sırasında) kendini yeniden etkinleştirir. Yine de günlük özet gelmezse **Actions** → **Sinyal taraması** → **Enable workflow** yap.

**Hiçbir şey garanti değil, yatırım tavsiyesi değildir.**

---

## Teknik (bilgisayardan bakan biri için)

```
python -m pip install -r requirements.txt
python -m sinyal --dry-run          # tara, tek fiyat kontrolü, ekrana yaz, gönderme
python -m sinyal --dry-run --izleme-dakika 3   # 3 dk izleme döngüsüyle dene
NTFY_TOPIC=konu python -m sinyal    # tara ve gönder
python -m sinyal --test-notify      # tek TEST bildirimi
python -m unittest discover tests   # testler
```

- `sinyal/data.py`: herkese açık veri (Binance → Bybit → OKX → Binance Spot). `SINYAL_SIMULATE_BLOCK=binance` ile Binance engeli taklit edilir.
- `sinyal/setups.py`: kurulumlar ve filtreler · `sinyal/sizing.py`: miktar/ücret hesabı · `sinyal/message.py`: Türkçe mesaj
- `sinyal/chart.py`: grafik · `sinyal/notify.py`: ntfy · `state.json`: izlenen kurulumlar, bot işlemleri, tahmini kâr defteri, faz (iş akışı tarafından geri kaydedilir)
- `sinyal/hesap.py`: hesap.json okuma, risk kademeleri, slotlar, hedef → fonlu geçişi · `sinyal/takip.py`: izleme, ŞİMDİ GİR kararı, sanal işlem takibi
- `python -m sinyal --dry-run --hesap baska.json --state /tmp/s.json`: farklı hesap/state ile deneme
