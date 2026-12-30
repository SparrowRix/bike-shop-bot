# bike-shop-bot

Velosiped do'koni uchun Telegram bot. Xaridor velosiped, ehtiyot qism yoki aksessuar tanlab buyurtma qoldiradi, buyurtma va savollar sotuvchining Telegramiga boradi.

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
| `/sozlamalar` | Yetkazish, kafolat, bo'lib to'lash, ish vaqti, manzil, lokatsiya |
| `/xaridor` | Botni xaridor ko'zi bilan ko'rish |
| `/bekor` | Boshlangan ishni to'xtatish |

## Sozlamalar (`.env`)

| Nomi | Ma'nosi |
|---|---|
| `BOT_TOKEN` | Bot tokeni |
| `OWNER_ID` | Sotuvchining Telegram ID raqami |
| `MAX_VIDEO_MB` | Video hajmi chegarasi, standart 20. 2-bosqichda ishlatiladi |

## Testlar

```sh
docker build --target test -t bike-shop-bot:test .
docker run --rm bike-shop-bot:test
```

## Hozirgi cheklovlar

- Video hali avtomatik tahlil qilinmaydi (2-bosqich): sotuvchi ma'lumotni qo'lda kiritadi.
- Rama o'lchamidan mos bo'yni hisoblash jadvali taxminiy (`bot/catalog.py`), natijani sotuvchi tasdiqlaydi.
- Bot qayta yonganda saqlangan ma'lumot qoladi, lekin yarim qolgan suhbat boshidan boshlanadi.
