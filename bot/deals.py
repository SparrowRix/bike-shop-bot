"""Buyurtma holati o'zgarganda xaridorga boradigan xabarlar: bot va mini app uchun bitta joyda."""

from aiogram import Bot
from aiogram.exceptions import TelegramAPIError

from bot import texts
from bot.db import Database


async def _tell(bot: Bot, user_id: int, text: str) -> bool:
    try:
        await bot.send_message(user_id, text)
    except TelegramAPIError:
        return False
    return True


async def tell_confirmed(bot: Bot, db: Database, order: dict) -> bool:
    settings = db.get_settings()
    location = texts.parse_location(settings)
    try:
        await bot.send_message(order["user_id"], texts.confirmed_text(order, settings))
        if order["delivery"] == "pickup" and location:
            await bot.send_location(order["user_id"], latitude=location[0], longitude=location[1])
    except TelegramAPIError:
        return False
    return True


def location_missing(db: Database, order: dict) -> bool:
    return order["delivery"] == "pickup" and texts.LOCATION not in db.get_settings()


async def tell_cancelled(bot: Bot, order: dict) -> bool:
    return await _tell(
        bot, order["user_id"],
        f"«{texts.quote(order['product_name'])}» bo'yicha #{order['id']} buyurtmangiz bekor qilindi."
        " Savolingiz bo'lsa, shu yerga yozing.")


async def tell_rejected(bot: Bot, order: dict) -> bool:
    return await _tell(
        bot, order["user_id"],
        f"Afsus, «{texts.quote(order['product_name'])}» bo'yicha #{order['id']} buyurtmangizni"
        " sotuvchi qabul qila olmadi. Boshqasini tanlash uchun: /start")
