from aiogram import Bot, Dispatcher, F
from aiogram.client.default import DefaultBotProperties
from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.client.telegram import TelegramAPIServer
from aiogram.enums import ParseMode
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import (
    BotCommand,
    LinkPreviewOptions,
    MenuButtonCommands,
    MenuButtonWebApp,
    WebAppInfo,
)

from bot.config import Config
from bot.db import Database
from bot.handlers import customer, seller, staff
from bot.staff import rights_of, show_menu

CUSTOMER_COMMANDS = [
    BotCommand(command="start", description="Bosh sahifa"),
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
    dp.include_routers(staff.join_router, staff.router, seller.router, seller.channel_router, customer.router)
    return dp


async def set_commands(bot: Bot, config: Config, db: Database) -> None:
    await bot.set_my_commands(CUSTOMER_COMMANDS)
    shop = MenuButtonWebApp(text="Rasta", web_app=WebAppInfo(url=config.webapp_url)) if config.webapp_url else None
    await bot.set_chat_menu_button(menu_button=shop or MenuButtonCommands())
    for user_id in [config.owner_id, *(s["user_id"] for s in db.list_sellers() if s["status"] == "active")]:
        await show_menu(bot, config, user_id, rights_of(db, config, user_id))
