"""Botni Telegram bulutidan o'z serverimizga (TELEGRAM_API_URL) o'tkazadi. Bir marta ishga tushiriladi.

Shundan keyin 10 daqiqa davomida bulutga qaytib bo'lmaydi.
"""

import asyncio

from aiogram import Bot

from bot.config import load_config


async def main() -> None:
    config = load_config()
    if not config.telegram_api_url:
        raise SystemExit("Avval .env da TELEGRAM_API_URL ni yozing")
    async with Bot(config.bot_token) as bot:
        await bot.log_out()
    print("Bot bulutdan chiqdi. Endi: docker compose up -d")


if __name__ == "__main__":
    asyncio.run(main())
