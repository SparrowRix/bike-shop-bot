"""Sotuvchilar: kim nima qila oladi, yangi sotuvchini qo'shish va jamoaga xabarlar."""

import logging
import time
from collections.abc import AsyncIterator, Callable

from aiogram import Bot
from aiogram.exceptions import TelegramAPIError
from aiogram.types import (
    BotCommand,
    BotCommandScopeChat,
    MenuButtonCommands,
    MenuButtonDefault,
    MenuButtonWebApp,
    ReplyParameters,
    User,
    WebAppInfo,
)
from aiogram.utils.web_app import WebAppUser

from bot import keyboards as kb
from bot import texts
from bot.config import Config
from bot.db import Database

log = logging.getLogger(__name__)
INVITE_SECONDS = 24 * 3600
RIGHTS = {
    "orders": "Buyurtmalar va savollar",
    "products": "Mahsulotlar va videolar",
    "stats": "Hisobot",
    "settings": "Shartlar, lokatsiya, kanal",
    "backup": "Zaxira nusxa",
}
DEFAULT_RIGHTS = {"orders", "products"}
MANAGE = "sellers"  # sotuvchilarni boshqarish: faqat egasida, boshqaga berilmaydi
DENIED = "Bu imkoniyat sizga ochilmagan. Uni rasta egasi yoqadi."

COMMANDS = [
    ("qoshish", "products", "Mahsulot qo'shish", "mahsulot qo'shish"),
    ("mahsulotlar", "products", "Katalog", "katalog, qoldiq, «Sotildi»"),
    ("buyurtmalar", "orders", "Ochiq buyurtmalar", "ochiq buyurtmalar"),
    ("sozlamalar", "settings", "Yetkazish, kafolat, ish vaqti, manzil, lokatsiya",
     "yetkazish, kafolat, to'lov, ish vaqti, manzil, lokatsiya, kanal"),
    ("zaxira", "backup", "Zaxira nusxani hozir olish", "bazaning zaxira nusxasini hozir olish"),
    ("sotuvchilar", MANAGE, "Sotuvchi qo'shish va imkoniyatlari", "sotuvchi qo'shish va imkoniyatlarini belgilash"),
    ("xaridor", None, "Xaridor ko'rinishi", "botni xaridor ko'zi bilan ko'rish"),
    ("bekor", None, "Bekor qilish", "boshlangan ishni to'xtatish"),
]


# --- huquqlar ---

def rights_of(db: Database, config: Config, user_id: int) -> set[str] | None:
    """Sotuvchining imkoniyatlari. Sotuvchi bo'lmagan odamga None qaytadi."""
    if user_id == config.owner_id:
        return {*RIGHTS, MANAGE}
    seller = db.get_seller(user_id)
    return seller["rights"] & RIGHTS.keys() if seller and seller["status"] == "active" else None


def team(db: Database, config: Config, right: str) -> list[int]:
    """Shu imkoniyati bor odamlar, birinchi bo'lib egasi."""
    helpers = [s["user_id"] for s in db.list_sellers() if s["status"] == "active" and right in s["rights"]]
    return list(dict.fromkeys([config.owner_id, *helpers]))


def help_text(rights: set[str]) -> str:
    lines = [f"/{command} - {text}" for command, right, _, text in COMMANDS if right is None or right in rights]
    text = "<b>Sotuvchi bo'limi</b>\n" + "\n".join(lines)
    if "products" in rights:
        text += ("\n\n🎬 Mahsulot videosini shu yerga yuboring: ma'lumotini o'zim ajrataman, siz tasdiqlaysiz."
                 " Kanal ulangan bo'lsa, video tasdiqdan keyin kanalga ham chiqadi.")
    return text


def person(user: User | WebAppUser) -> str:
    return " ".join(filter(None, [user.first_name, user.last_name]))


# --- menyu ---

async def show_menu(bot: Bot, config: Config, user_id: int, rights: set[str]) -> None:
    """Sotuvchining chatidagi buyruqlar va «Boshqaruv» tugmasi."""
    panel = MenuButtonWebApp(text="Boshqaruv", web_app=WebAppInfo(url=config.webapp_url)) if config.webapp_url else None
    commands = [BotCommand(command=name, description=label)
                for name, right, label, _ in COMMANDS if right is None or right in rights]
    try:
        await bot.set_chat_menu_button(chat_id=user_id, menu_button=panel or MenuButtonCommands())
        await bot.set_my_commands(commands, scope=BotCommandScopeChat(chat_id=user_id))
    except TelegramAPIError:
        log.warning("Sotuvchi menyusi o'rnatilmadi: u hali botga /start yozmagan bo'lishi mumkin")


async def hide_menu(bot: Bot, user_id: int) -> None:
    try:
        await bot.set_chat_menu_button(chat_id=user_id, menu_button=MenuButtonDefault())
        await bot.delete_my_commands(scope=BotCommandScopeChat(chat_id=user_id))
    except TelegramAPIError:
        log.warning("Sobiq sotuvchining menyusi olib tashlanmadi")


async def _tell(bot: Bot, user_id: int, text: str, **extra) -> None:
    try:
        await bot.send_message(user_id, text, **extra)
    except TelegramAPIError:
        log.warning("Sotuvchilar ro'yxatidagi o'zgarish haqida xabar bormadi")


# --- qo'shish va o'chirish: bot va mini app uchun bitta joyda ---

async def invite(bot: Bot, db: Database) -> str:
    """24 soat amal qiladigan bir martalik havola."""
    return f"https://t.me/{(await bot.me()).username}?start=s_{db.add_invite(time.time(), INVITE_SECONDS)}"


async def approve(bot: Bot, db: Database, config: Config, user_id: int) -> dict | None:
    if not db.activate_seller(user_id, DEFAULT_RIGHTS):
        return None
    await show_menu(bot, config, user_id, DEFAULT_RIGHTS)
    await _tell(bot, user_id, "✅ Siz sotuvchi qilib qo'shildingiz.\n\n" + help_text(DEFAULT_RIGHTS),
                reply_markup=kb.seller_app(config.webapp_url))
    return db.get_seller(user_id)


async def remove(bot: Bot, db: Database, user_id: int) -> dict | None:
    seller = db.delete_seller(user_id)
    if not seller:
        return None
    if seller["status"] == "active":
        await hide_menu(bot, user_id)
        await _tell(bot, user_id, "Siz endi bu rastaning sotuvchisi emassiz. Xaridor sifatida davom etish: /start")
    else:
        await _tell(bot, user_id, "Sotuvchi bo'lish so'rovingiz qabul qilinmadi.")
    return seller


async def set_right(bot: Bot, db: Database, config: Config, user_id: int, right: str, on: bool) -> dict | None:
    seller = db.get_seller(user_id)
    if not seller or seller["status"] != "active" or right not in RIGHTS:
        return None
    rights = seller["rights"] | {right} if on else seller["rights"] - {right}
    db.set_seller_rights(user_id, rights)
    await show_menu(bot, config, user_id, rights)
    return db.get_seller(user_id)


# --- jamoaga xabarlar ---

async def ask_team(db: Database, config: Config, user_id: int, topic: str,
                   send: Callable[[int], AsyncIterator[int]]) -> bool:
    """Xaridor xabarini buyurtma va savollarga javob beradiganlarga yuboradi. Kamida bittasiga borsa, True."""
    reached = False
    for chat_id in team(db, config, "orders"):
        try:
            async for message_id in send(chat_id):
                db.add_relay(chat_id, message_id, user_id, topic)
            reached = True
        except TelegramAPIError:
            log.exception("%s haqida sotuvchilardan biriga xabar bormadi", topic)
    return reached


async def tell_others(bot: Bot, db: Database, config: Config, topic: str, actor_id: int, text: str) -> None:
    """Ishni kim olganini qolgan sotuvchilarga ovozsiz yozadi."""
    cards = db.topic_messages(topic)
    for chat_id in team(db, config, "orders"):
        if chat_id == actor_id:
            continue
        card = cards.get(chat_id)
        reply = ReplyParameters(message_id=card, allow_sending_without_reply=True) if card else None
        try:
            await bot.send_message(chat_id, text, disable_notification=True, reply_parameters=reply)
        except TelegramAPIError:
            log.warning("%s bo'yicha sotuvchilardan biriga xabar bormadi", topic)


ORDER_DONE = {
    "confirm": "✅ {who} tasdiqladi", "reject": "❌ {who} rad etdi",
    "sold": "💰 {who} sotildi deb belgiladi", "undo": "↩️ {who} kelishuvni bekor qildi",
}


async def order_changed(bot: Bot, db: Database, config: Config, order: dict, action: str,
                        actor: User | WebAppUser, in_bot: bool) -> None:
    """Qolgan sotuvchilardagi buyurtma kartasi tugmalarini yangilaydi va kim nima qilganini yozadi."""
    topic = f"o{order['id']}"
    cards = db.topic_messages(topic)
    for chat_id in team(db, config, "orders"):
        if chat_id not in cards or (in_bot and chat_id == actor.id):
            continue
        try:
            await bot.edit_message_reply_markup(
                chat_id=chat_id, message_id=cards[chat_id], reply_markup=kb.order_actions(order))
        except TelegramAPIError:
            pass  # eski xabar tahrirlanmaydi, eskirgan tugmani baza baribir qabul qilmaydi
    who = texts.quote(person(actor))
    text = f"Buyurtma #{order['id']} «{texts.quote(order['product_name'])}»: " + ORDER_DONE[action].format(who=who)
    await tell_others(bot, db, config, topic, actor.id, text)
