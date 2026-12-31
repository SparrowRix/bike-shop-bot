# bike-shop-bot

Velosiped rastasi uchun Telegram bot. Xaridor velosiped, ehtiyot qism yoki aksessuar tanlab buyurtma qoldiradi, buyurtma va savollar sotuvchining Telegramiga boradi.

## Ishga tushirish

1. [@BotFather](https://t.me/BotFather) da bot oching va tokenini oling.
2. Sotuvchining Telegram ID raqamini bilib oling.
3. `.env.example` dan `.env` nusxa oling, `BOT_TOKEN` va `OWNER_ID` ni to'ldiring.
4. Sotuvchi botga `/start` yozsin, aks holda bot unga xabar yubora olmaydi.
5. Botni ishga tushiring:

```sh
docker compose up -d --build
```

Loglar: `docker compose logs -f`. Katalog va buyurtmalar `bot-data` volume'ida saqlanadi. `docker compose down -v` buyrug'i bu volume'ni ham o'chiradi.

## Sotuvchi buyruqlari

| Buyruq | Vazifasi |
|---|---|
| `/qoshish` yoki videoni forward qilish | Mahsulot qo'shish |
| `/mahsulotlar` | Katalog, tuzatish, «Sotildi» |
| `/buyurtmalar` | Ochiq buyurtmalar: tasdiqlash, rad etish, olib ketildi, kelishuvni bekor qilish |
| `/sozlamalar` | Yetkazish, kafolat, bo'lib to'lash, ish vaqti, manzil, lokatsiya, kanal |
| `/zaxira` | Bazaning zaxira nusxasini hozir olish |
| `/sotuvchilar` | Sotuvchi qo'shish va imkoniyatlarini belgilash (faqat egasi) |
| `/xaridor` | Botni xaridor ko'zi bilan ko'rish |
| `/bekor` | Boshlangan ishni to'xtatish |

## Sozlamalar (`.env`)

| Nomi | Ma'nosi |
|---|---|
| `BOT_TOKEN` | Bot tokeni |
| `OWNER_ID` | Rasta egasining Telegram ID raqami |
| `MAX_VIDEO_MB` | Video hajmi chegarasi, standart 20. Kattasi uchun "Katta videolar" qismiga qarang |
| `GEMINI_API_KEY` | Video tahlili kaliti. Bo'sh bo'lsa, ma'lumot qo'lda kiritiladi |
| `GEMINI_MODEL` | Standart `gemini-helium`, bepul tarifda ishlaydi |

## Video tahlili

1. [Google AI Studio](https://aistudio.google.com/apikey) da kalit oching, to'lov kartasini ulamang. Kalitni `.env` ga yozing.
2. Botni kanalga administrator qiling. Sotuvchi ham shu kanalda administrator bo'lishi kerak, begona kanal videolari olinmaydi.
3. Yangi video chiqsa yoki sotuvchi videoni botga forward qilsa, bot uni navbatga qo'yadi va tasdiqlash kartasini yuboradi.

Bepul limit tugasa yoki servis javob bermasa, bot 36 soatgacha qayta urinadi. Bepul tarifda Google yuborilgan videolardan o'z mahsulotlarini yaxshilashda foydalanadi.

Narx aniqligini tekshirish uchun papkaga videolarni va `narxlar.csv` ni (`video1.mp4;2500000`) qo'ying:

```sh
docker compose run --rm -v "./videolar:/videos:ro" bot python -m bot.check_videos /videos
```

## Kanalga chiqarish

Botni kanalga administrator qilib, **Post Messages** huquqini bering. Sotuvchi buni o'zi qilsa, kanal avtomatik ulanadi, aks holda `/sozlamalar` → **Kanal** da belgilanadi. Shundan keyin botga yuborilgan video tasdiqlangach, ma'lumoti va «Buyurtma berish» tugmasi bilan kanalga chiqadi. Bir videoda bir nechta mahsulot bo'lsa, har biri o'z lavhasi bilan alohida post bo'ladi: lavha vaqtini Gemini aniqlaydi, aniqlay olmasa, butun video chiqadi.

Mahsulot o'zgarsa, kanaldagi post bir necha soniyada o'zi yangilanadi: yangi narx va ma'lumot yoziladi, qolmagan mahsulotga «Sotildi», katalogdan olinganiga «Sotuvda yo'q» deb qo'yiladi. Kelishuv bekor bo'lib, mahsulot qaytsa, belgi olinadi. Kanalning o'zidan olingan video qayta chiqarilmaydi.

## Mini app

Xaridor rastani Telegram ichida ochadi: dumaloq videolar, bo'yga mos velosipedlar, buyurtma va savol. Buyurtma sotuvchiga botdagi kabi keladi.

1. HTTPS manzil kerak. `.env` da `WEBAPP_URL=https://manzil` ni yozing. Sahifa konteynerning 8080 portida ochiladi.
2. Proksi (Caddy) alohida Docker tarmog'ida bo'lsa, `.env` ga `COMPOSE_FILE=docker-compose.yml:docker-compose.proxy.yml` ni ham qo'shing. Tarmoq nomi `PROXY_NETWORK` da, standart qiymati `app_net`. Proksida so'rovlarni `bike-shop-bot:8080` ga yo'naltiring.

Videolar birinchi ochilganda Telegramdan yuklanib, `/data/media` da saqlanadi. Muqova videoning o'zidan olinadi: mahsulot eng yaxshi ko'ringan soniyani Gemini tanlaydi, bo'lmasa 1-soniya olinadi.

Sotuvchi mini appni ochsa, boshqaruv sahifasi chiqadi: buyurtmalar, mahsulotlar, videodan kelgan kartalar va rasta shartlari. Huquqni server Telegram imzosi bo'yicha tekshiradi. Lokatsiya va kanal faqat botdagi `/sozlamalar` da o'zgaradi.

## Katta videolar (20 MB dan ortiq)

Telegram buluti botga 20 MB dan katta faylni bermaydi. Kattaroq video uchun o'z serverimizda rasmiy Bot API serveri ishlaydi:

1. [my.telegram.org/apps](https://my.telegram.org/apps) da ilova oching, `api_id` va `api_hash` ni oling. Ularni hech kimga bermang.
2. `.env` ga yozing:

```
MAX_VIDEO_MB=50
TELEGRAM_API_ID=...
TELEGRAM_API_HASH=...
TELEGRAM_API_URL=http://telegram-api:8081
COMPOSE_PROFILES=bigvideo
```

3. Botni o'z serverimizga o'tkazing (bir marta):

```sh
docker compose stop bot
docker compose run --rm bot python -m bot.use_local_api
docker compose up -d
```

O'tgandan keyin 10 daqiqa davomida Telegram bulutiga qaytib bo'lmaydi. Yuklangan videolar 1-2 kunda o'chiriladi.

## Sotuvchilar

`OWNER_ID` dagi odam rasta egasi, unda hamma imkoniyat bor. U `/sotuvchilar` yoki Boshqaruvdagi "Sozlama" orqali yangi sotuvchi qo'shadi: bot 24 soatlik bir martalik havola beradi, havolani ochgan odam egasi tasdiqlagandan keyin sotuvchi bo'ladi.

Har bir sotuvchiga quyidagilar alohida yoqiladi: buyurtmalar va savollar, mahsulotlar va videolar, hisobot, shartlar va kanal, zaxira nusxa. Yangi sotuvchida birinchi ikkitasi yoqilgan. Sotuvchilarni faqat egasi boshqaradi.

Yangi buyurtma va savol shu imkoniyati bor hamma sotuvchiga boradi, kim javob bergani qolganlarga yoziladi.

## Hisobot

Boshqaruvdagi "Hisobot" bo'limi oxirgi 7, 14 yoki 30 kunda kirganlar, raqam qoldirganlar va sotib olganlar sonini ko'rsatadi. Bir odam bir marta hisoblanadi, sotuvchilarning o'z sinovlari qo'shilmaydi.

## Zaxira nusxa

Bot har kecha soat 3 dan keyin (Toshkent vaqti) bazaning nusxasini rasta egasining shaxsiy chatiga yuboradi, oxirgi 7 tasi `/data/backups` da ham turadi. Hozir olish uchun: `/zaxira`. Nusxada xaridorlar telefoni bor. Videolar nusxaga kirmaydi, ular Telegramda saqlanadi.

Tiklash (hozirgi baza yonida `.old` nomi bilan qoladi):

```sh
docker compose stop bot
docker compose run --rm -T bot python -m bot.restore < shop-2026-12-31.db
docker compose up -d
```

## Testlar

```sh
docker build --target test -t bike-shop-bot:test .
docker run --rm bike-shop-bot:test
```

## Hozirgi cheklovlar

- Video tahlili haqiqiy videolarda hali o'lchanmagan. Sotuvchi har bir kartani, ayniqsa narxni tekshirishi kerak.
- Rama o'lchamidan mos bo'yni hisoblash jadvali taxminiy (`bot/catalog.py`), natijani sotuvchi tasdiqlaydi.
- Bot qayta yonganda saqlangan ma'lumot qoladi, lekin yarim qolgan suhbat boshidan boshlanadi.
