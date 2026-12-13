# SDYT Kampüs Etkinlik ve Biletleme

Servise Dayalı Yazılım Tasarımı dersi proje ödevi. Sınırlı kontenjanlı kampüs etkinlikleri için
mikroservis mimarisinde biletleme sistemi. Temel problem: **ödeme başarısız olursa ayrılan
kontenjanın geri verilmesi** (saga + telafi).

![Sistem mimarisi](docs/diagrams/png/architecture.png)

## Gereksinimler

- Docker Desktop (Docker Compose v2). Başka hiçbir şey kurmak gerekmez.
- Testleri yerelde çalıştırmak için (isteğe bağlı): Node.js 18+

## Çalıştırma

```bash
docker compose up -d --build
```

İlk çalıştırma imajları indirdiği için birkaç dakika sürer. Hazır olduğunu görmek için:

```bash
docker compose ps
```

Tüm servisler `healthy` olduğunda:

| Bileşen | Adres | Açıklama |
|---|---|---|
| **Web arayüzü** | http://localhost:3000 | Giriş/kayıt, etkinlikler, satın alma, biletlerim, yönetim |
| API Gateway (Kong) | http://localhost:8000 | Tüm API isteklerinin tek giriş noktası |
| Merkezi loglar (Dozzle) | http://localhost:9999 | Tüm servislerin JSON logları; korelasyon ID'si ile aranır |
| RabbitMQ yönetim paneli | http://localhost:15672 | Kullanıcı `sdyt`, şifre `sdyt` |

Hazır hesap (ADMIN): `admin@kampus.edu.tr` / `Admin123!`
Öğrenci hesabı arayüzdeki "Kayıt Ol" formuyla açılır (yeni hesaplar STUDENT rolündedir).

Kapatmak için `docker compose down`, verileri de silmek için `docker compose down -v`.

> Depoyu daha önce çalıştırdıysanız ve gateway eski rotalarla kaldıysa
> `docker compose up -d --build --force-recreate` komutunu kullanın.

## Demo senaryosu

1. http://localhost:3000 adresinde **Kayıt Ol** ile bir öğrenci hesabı açın.
2. **Etkinlikler** ekranında bir etkinlikte **Bilet Al**'a basın, kart `4111111111111111` ile satın alın.
   Ekranda bilet `Bekliyor → Kontenjan ayrıldı → Onaylandı` adımlarından geçer.
3. Aynı etkinlikte bu kez `4111111111110000` kartını kullanın (0000 ile biten kart reddedilir).
   Ekranda **"İşlem başarısız oldu ve geri alındı"** mesajını ve kontenjanın geri verildiğini görürsünüz.
4. **Biletlerim** ekranında onaylı bileti **İptal Et ve İade Al** ile iptal edin; bilet `İade edildi` olur.
5. Çıkış yapıp admin hesabıyla girin. **Yönetim** ekranında etkinlik oluşturun/düzenleyin/iptal edin,
   tüm biletleri ve ödemeleri görün, bilete giriş yaptırın (check-in).
6. Yönetim ekranında **"Tüm ödemeleri reddet"** kutusunu işaretleyin; artık geçerli kartla yapılan
   satın almalar da telafi akışına girer.
7. Arayüzde görünen korelasyon ID'sini http://localhost:9999 adresindeki log ekranında aratın;
   tek bir satın almanın gateway, Ticket, Event, Payment ve serverless fonksiyondaki izini görürsünüz.

## Mimari özeti

| Servis | Sorumluluk | Veritabanı |
|---|---|---|
| Auth | Kullanıcılar, giriş, JWT üretimi, roller (STUDENT / ADMIN) | auth-db |
| Event | Etkinlikler ve kontenjan (kontenjanın tek sahibi) | event-db |
| Ticket | Biletler, durum geçmişi, satın alma saga'sının orkestratörü | ticket-db |
| Payment | Simüle ödeme ve iade, hata simülasyonu ayarı | payment-db |
| notify-function | Serverless bildirim fonksiyonu (AWS Lambda, yerelde Runtime Interface Emulator) | yok (durumsuz) |

- **Senkron (REST):** arayüz → gateway → servisler; Ticket → Event (satın alma başında etkinlik kontrolü).
- **Asenkron (RabbitMQ, `sdyt.saga` topic exchange):** kontenjan ayırma, ödeme, iade ve bildirimler.
- **Saga:** `reserve.seat → seat.reserved → process.payment → payment.succeeded → CONFIRMED`.
  Ödeme başarısızsa telafi: `payment.failed → release.seat → seat.released → CANCELLED`.
- **Versiyonlama:** `GET /api/v1/events` (düz liste) ve `GET /api/v2/events` (sayfalama + kalan kontenjan) birlikte sunulur.
- **Hata formatı:** tüm servislerde RFC 7807 `application/problem+json`.
- **Korelasyon ID'si:** gateway üretir (`X-Correlation-ID`); HTTP başlıklarında, RabbitMQ mesajlarında ve her log satırında taşınır.

Diyagramlar: [kullanım durumları](docs/diagrams/png/use-cases.png) ·
[bilet durum diyagramı](docs/diagrams/png/ticket-state.png) ·
[saga sekans diyagramı](docs/diagrams/png/saga-sequence.png)

## Proje yapısı

```
docker-compose.yml        Tüm sistemi tek komutla ayağa kaldırır
gateway/kong.yml          API Gateway rotaları, korelasyon ID ve CORS eklentileri
docs/openapi/             API sözleşmeleri (OpenAPI 3.0) — kodlamadan önce yazıldı
docs/diagrams/            PlantUML kaynakları (*.puml) ve png/ altında çıktıları
docs/rapor/               Proje raporu (PDF)
libs/sdyt_common/         Servislerin ortak altyapısı
  errors.py                 RFC 7807 hata formatı
  security.py               JWT doğrulama ve rol kontrolü
  correlation.py            Korelasyon ID middleware'i
  logging_setup.py          Tek satır JSON loglama
  messaging.py              RabbitMQ yayıncı/tüketici, kuyruk topolojisi
  database.py               Veritabanı bağlantısı
services/auth/            Auth servisi
services/event/           Event servisi   (app/main.py: REST, app/saga.py: kontenjan ayırma/geri verme)
services/ticket/          Ticket servisi  (app/main.py: REST, app/saga.py: saga orkestratörü)
services/payment/         Payment servisi (app/main.py: REST, app/saga.py: tahsilat/iade)
functions/notify/         Serverless fonksiyon (Lambda handler)
functions/trigger/        Kuyruktaki olayları fonksiyona ileten tetikleyici
frontend/                 Web arayüzü (sade HTML + JavaScript)
postman/                  Postman koleksiyonu ve ortam dosyası
.github/workflows/ci.yml  GitHub Actions: sözleşme denetimi + Postman testleri
```

## Testler

Postman koleksiyonu tüm uç noktaları ve saga senaryolarını (başarılı satın alma, ödeme hatası ve
telafi, iptal/iade, kontenjan sınırı, yetkisiz erişim, geçersiz girdi) kapsar: 74 istek.

Sistem çalışırken komut satırından:

```bash
npx newman run postman/sdyt-biletleme.postman_collection.json -e postman/sdyt-local.postman_environment.json
```

Postman uygulamasında: `postman/` klasöründeki iki dosyayı içe aktarın, ortam olarak **SDYT Yerel**'i
seçin ve koleksiyonu **Run collection** ile baştan sona çalıştırın (istekler sıraya bağlıdır).

Aynı testler her push'ta GitHub Actions üzerinde otomatik çalışır (`.github/workflows/ci.yml`).

## API sözleşmelerini doğrulama

```bash
cd docs/openapi
npx @redocly/cli lint
```

## Bilinen sınırlamalar

- Veritabanı kaydı ile mesaj yayını tek işlemde değildir (outbox deseni uygulanmadı); servis tam bu
  arada çökerse bilet `PENDING` durumunda kalabilir.
- Ödeme simüledir; gerçek bir ödeme sağlayıcısına bağlanmaz.
- Merkezi loglama için Dozzle kullanılır; loglar kalıcı olarak saklanmaz, konteyner loglarından okunur.
- JWT imzası servisler arasında paylaşılan simetrik anahtarla (HS256) doğrulanır.
