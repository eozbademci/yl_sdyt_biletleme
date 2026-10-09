# SDYT Kampüs Etkinlik ve Biletleme

Servise Dayalı Yazılım Tasarımı dersi proje ödevi. Mikroservis mimarisinde, sınırlı kontenjanlı etkinlik biletleme sistemi.

## Gereksinimler

- Docker Desktop (Docker Compose v2)

## Çalıştırma

```bash
docker compose up --build
```

Tüm istekler API Gateway üzerinden geçer: `http://localhost:8000`

| Bileşen | Adres |
|---|---|
| API Gateway (Kong) | http://localhost:8000 |
| RabbitMQ yönetim paneli | http://localhost:15672 (sdyt / sdyt) |

Varsayılan admin hesabı: `admin@kampus.edu.tr` / `Admin123!`

## Hızlı deneme

```bash
curl -X POST http://localhost:8000/api/v1/auth/register \
  -H "Content-Type: application/json" \
  -d '{"email":"ogrenci@ogr.edu.tr","password":"Sifre1234","fullName":"Test Öğrenci"}'

curl -X POST http://localhost:8000/api/v1/auth/login \
  -H "Content-Type: application/json" \
  -d '{"email":"ogrenci@ogr.edu.tr","password":"Sifre1234"}'
```

## Proje yapısı

```
docs/openapi/     API sözleşmeleri (OpenAPI 3.0) — kodlamadan önce yazıldı
docs/diagrams/    Use case ve durum diyagramları
gateway/          Kong API Gateway yapılandırması
libs/sdyt_common/ Ortak kütüphane: hata formatı, korelasyon ID'si, loglama, JWT
services/         Mikroservisler (her biri kendi veritabanıyla)
```

## API sözleşmelerini doğrulama

```bash
cd docs/openapi
npx @redocly/cli lint
```
