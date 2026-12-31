"""Mini app so'rovlari uchun umumiy qismlar: foydalanuvchini aniqlash va javoblar."""

from datetime import datetime, timedelta, timezone

from aiogram import Bot
from aiogram.utils.web_app import WebAppUser, safe_parse_webapp_init_data
from aiohttp import web

from bot.config import Config
from bot.db import Database
from bot.staff import rights_of
from bot.web.media import MediaCache

INIT_DATA_AGE = timedelta(hours=24)

BOT = web.AppKey("bot", Bot)
DB = web.AppKey("db", Database)
CONFIG = web.AppKey("config", Config)
MEDIA = web.AppKey("media", MediaCache)


def fail(status: int, text: str) -> web.Response:
    return web.json_response({"error": text}, status=status)


def telegram_user(request: web.Request) -> WebAppUser | None:
    """Foydalanuvchini Telegram imzosi bo'yicha aniqlaydi, sahifa yuborgan ismga ishonmaydi."""
    try:
        data = safe_parse_webapp_init_data(request.app[CONFIG].bot_token, request.headers.get("X-Init-Data", ""))
    except ValueError:
        return None
    if datetime.now(timezone.utc) - data.auth_date > INIT_DATA_AGE:
        return None
    return data.user


def seller_rights(request: web.Request) -> set[str] | None:
    """So'rov yuborgan sotuvchining imkoniyatlari, sotuvchi bo'lmasa None."""
    user = telegram_user(request)
    return rights_of(request.app[DB], request.app[CONFIG], user.id) if user else None


async def read_json(request: web.Request) -> dict:
    try:
        body = await request.json()
    except ValueError:
        body = None
    return body if isinstance(body, dict) else {}


def row_id(value) -> int:
    """Baza raqami. Noto'g'ri qiymat 0 bo'ladi, bunday qator yo'q."""
    return value if type(value) is int and 0 < value < 2**63 else 0
