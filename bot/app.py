import logging

from aiogram import Bot, Dispatcher, F
from aiogram.client.default import DefaultBotProperties
from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.client.telegram import TelegramAPIServer
from aiogram.enums import ParseMode
from aiogram.exceptions import TelegramAPIError
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import (
    BotCommand,
    BotCommandScopeChat,
    LinkPreviewOptions,
    MenuButtonCommands,
    MenuButtonWebApp,
    WebAppInfo,
)

from bot.config import Config
from bot.db import Database
from bot.handlers import customer, seller

log = logging.getLogger(__name__)

CUSTOMER_COMMANDS = [
    BotCommand(command="start", description="Bosh sahifa"),
    BotCommand(command="bekor", description="Bekor qilish"),
]
SELLER_COMMANDS = [
    BotCommand(command="qoshish", description="Mahsulot qo'shish"),
    BotCommand(command="mahsulotlar", description="Katalog"),
    BotCommand(command="buyurtmalar", description="Ochiq buyurtmalar"),
    BotCommand(command="sozlamalar", description="Yetkazish, kafolat, ish vaqti, manzil, lokatsiya"),
    BotCommand(command="zaxira", description="Zaxira nusxani hozir olish"),
    BotCommand(command="xaridor", description="Xaridor ko'rinishi"),
    BotCommand(command="bekor", description="Bekor qilish"),
]


def create_bot(config: Config, session=None) -> Bot:
    defaults = DefaultBotProperties(
        parse_mode=ParseMode.HTML, link_preview=LinkPreviewOptions(is_disabled=True)
    )
    if session is None and config.telegram_api_url:
        session = AiohttpSession(api=TelegramAPIServer.from_base(config.telegram_api_url, is_local=True))
    return Bot(config.bot_token, session=session, default=defaults)


def create_dispatcher(config: Config, db: Database) -> Dispatcher:
    dp = Dispatcher(storage=MemoryStorage(), config=config, db=db)
    dp.message.filter(F.chat.type == "private")
    # Sotuvchi oldin: uning buyruqlari xaridor oqimiga tushib ketmasin.
    dp.include_routers(seller.router, seller.channel_router, customer.router)
    return dp


async def set_commands(bot: Bot, config: Config) -> None:
    await bot.set_my_commands(CUSTOMER_COMMANDS)
    shop = MenuButtonWebApp(text="Do'kon", web_app=WebAppInfo(url=config.webapp_url)) if config.webapp_url else None
    panel = shop and shop.model_copy(update={"text": "Boshqaruv"})
    await bot.set_chat_menu_button(menu_button=shop or MenuButtonCommands())
    try:
        # Buyruqlar ro'yxati sotuvchida "/" yozilganda chiqadi.
        await bot.set_chat_menu_button(chat_id=config.owner_id, menu_button=panel or MenuButtonCommands())
        await bot.set_my_commands(SELLER_COMMANDS, scope=BotCommandScopeChat(chat_id=config.owner_id))
    except TelegramAPIError:
        log.warning("Sotuvchi hali botga /start yozmagan. Yozgach, botni qayta ishga tushiring.")
