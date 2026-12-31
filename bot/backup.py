"""Har kecha bazadan nusxa olib, sotuvchining shaxsiy chatiga yuboradi."""

import asyncio
import logging
from datetime import datetime
from pathlib import Path

from aiogram import Bot
from aiogram.types import FSInputFile

from bot.config import Config
from bot.db import TASHKENT, Database

log = logging.getLogger(__name__)
HOUR = 3  # Toshkent vaqti
KEEP = 7
CHECK_SECONDS = 600
SENT_DAY = "backup_day"


async def send_backup(bot: Bot, db: Database, config: Config, now: datetime, chat_id: int | None = None) -> None:
    folder = Path(config.db_path).parent / "backups"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"shop-{now:%Y-%m-%d}.db"
    products, orders = await asyncio.to_thread(db.backup, path)
    for old in sorted(folder.glob("shop-*.db"))[:-KEEP]:
        old.unlink()
    await bot.send_document(
        chat_id or config.owner_id, FSInputFile(path), disable_notification=True,
        caption=f"🗄 Zaxira nusxa, {now:%d.%m.%Y}\nMahsulot: {products} ta, buyurtma: {orders} ta."
                "\nIchida xaridorlar telefoni bor, faylni boshqalarga yubormang.")


async def backup_if_due(bot: Bot, db: Database, config: Config, now: datetime) -> bool:
    today = f"{now:%Y-%m-%d}"
    if now.hour < HOUR or db.get_settings().get(SENT_DAY) == today:
        return False
    await send_backup(bot, db, config, now)
    db.set_setting(SENT_DAY, today)
    return True


async def run_backups(bot: Bot, db: Database, config: Config) -> None:
    while True:
        try:
            await backup_if_due(bot, db, config, datetime.now(TASHKENT))
        except Exception:  # internet uzilsa ham, keyingi tekshiruvda yana uriniladi
            log.exception("Zaxira nusxa yuborilmadi, keyinroq qayta uriniladi")
        await asyncio.sleep(CHECK_SECONDS)
