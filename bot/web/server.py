"""Mini app: sahifa, katalog, videolar va buyurtma qabul qilish."""

import logging
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from aiogram import Bot
from aiogram.exceptions import TelegramAPIError
from aiogram.types import User
from aiogram.utils.web_app import WebAppUser, safe_parse_webapp_init_data
from aiohttp import ClientError, web
from av import FFmpegError

from bot import texts
from bot.catalog import MAX_HEIGHT, MIN_HEIGHT, SECTIONS, parse_phone
from bot.config import Config
from bot.db import Database
from bot.handlers.customer import notify_order
from bot.web.media import MediaCache, cover_second

log = logging.getLogger(__name__)
STATIC = Path(__file__).parent / "static"
INIT_DATA_AGE = timedelta(hours=24)
QUESTION_PAUSE = 10  # soniya
MAX_QUESTION = 1000

BOT = web.AppKey("bot", Bot)
DB = web.AppKey("db", Database)
CONFIG = web.AppKey("config", Config)
MEDIA = web.AppKey("media", MediaCache)
ASKED = web.AppKey("asked", dict)

HEADERS = {
    "Content-Security-Policy": (
        "default-src 'self'; script-src 'self' https://telegram.org;"
        " style-src 'self' https://fonts.googleapis.com; font-src https://fonts.gstatic.com;"
        " img-src 'self' data:; base-uri 'none'; form-action 'none';"
        " frame-ancestors https://web.telegram.org https://*.telegram.org"
    ),
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
}


@web.middleware
async def common(request: web.Request, handler) -> web.StreamResponse:
    try:
        response = await handler(request)
    except web.HTTPException as error:
        error.headers.update(HEADERS)
        raise
    response.headers.update(HEADERS)
    response.headers.setdefault("Cache-Control", "no-cache")
    return response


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


async def read_json(request: web.Request) -> dict:
    try:
        body = await request.json()
    except ValueError:
        body = None
    return body if isinstance(body, dict) else {}


def public_product(product: dict, video: dict | None) -> dict:
    """Xaridorga ko'rinadigan maydonlar. Aniq qoldiq soni yuborilmaydi."""
    height = [product["height_min"], product["height_max"]] if product["height_min"] is not None else None
    return {
        **{key: product[key] for key in ("id", "section", "name", "size", "color", "brake", "fits", "price", "note")},
        "type": texts.TYPES[product["section"]].get(product["type"], product["type"]),
        "height": height,
        "in_stock": product["stock"] > 0,
        "video": bool(video),
        "thumb": f"media/thumb/{product['id']}?t={cover_second(video):.1f}" if video else None,
        "video_url": product["video_url"],
    }


async def index(request: web.Request) -> web.StreamResponse:
    return web.FileResponse(STATIC / "index.html")


async def catalog(request: web.Request) -> web.Response:
    db = request.app[DB]
    videos = db.product_videos()
    settings = db.get_settings()
    sections = {key: label.split(" ", 1)[1] for key, label in SECTIONS.items()}
    terms = [{"label": label.split(" ", 1)[1], "text": settings.get(key, texts.SELLER_TELLS)}
             for key, label in texts.SETTINGS.items()]
    products = [public_product(p, videos.get(p["id"])) for p in db.shop_products()]
    return web.json_response({"sections": sections, "products": products, "terms": terms})


async def media(request: web.Request) -> web.StreamResponse:
    kind = request.match_info["kind"]
    video = request.app[DB].product_videos().get(int(request.match_info["product"]))
    if not video:
        raise web.HTTPNotFound
    try:
        path = await request.app[MEDIA].get(video, kind)
    except (TelegramAPIError, ClientError, OSError, TimeoutError, ValueError, FFmpegError):
        log.exception("Video #%s (%s) yuklanmadi", video["id"], kind)
        raise web.HTTPBadGateway from None
    return web.FileResponse(path, headers={"Cache-Control": "public, max-age=86400"})


async def order(request: web.Request) -> web.Response:
    user = telegram_user(request)
    if not user:
        return fail(401, "Do'konni botdan qayta oching, keyin buyurtma bering.")
    body = await read_json(request)
    db, bot, config = request.app[DB], request.app[BOT], request.app[CONFIG]
    product_id, height = body.get("product"), body.get("height")
    product = db.get_product(product_id) if type(product_id) is int and 0 < product_id < 2**63 else None
    if not product:
        return fail(404, "Bu mahsulot endi sotuvda yo'q.")
    name = body["name"].strip() if isinstance(body.get("name"), str) else ""
    if not 2 <= len(name) <= 60:
        return fail(400, "Ismingizni yozing.")
    try:
        phone = parse_phone(body["phone"] if isinstance(body.get("phone"), str) else "")
    except ValueError as error:
        return fail(400, str(error))
    if not isinstance(body.get("delivery"), str) or body["delivery"] not in texts.DELIVERY:
        return fail(400, "Olish usulini tanlang.")
    if type(height) is not int or not MIN_HEIGHT <= height <= MAX_HEIGHT or product["section"] != "bike":
        height = None
    if any(o["user_id"] == user.id for o in db.open_orders(product["id"])):
        return fail(409, "Bu mahsulotga buyurtmangiz bor. Sotuvchi siz bilan bog'lanadi.")
    saved = db.add_order(user_id=user.id, username=user.username, name=name, phone=phone, product=product,
                         height=height, delivery=body["delivery"])
    await notify_order(bot, config.owner_id, db, saved)
    kind = "Oldindan buyurtmangiz" if saved["preorder"] else "Buyurtmangiz"
    try:
        await bot.send_message(
            user.id, f"✅ {kind} qabul qilindi, raqami #{saved['id']}: {texts.quote(product['name'])}."
                     " Sotuvchi siz bilan bog'lanadi.")
    except TelegramAPIError:
        log.warning("Buyurtma #%s haqida xaridorga xabar bormadi", saved["id"])
    return web.json_response({"id": saved["id"], "preorder": bool(saved["preorder"])})


async def question(request: web.Request) -> web.Response:
    user = telegram_user(request)
    if not user:
        return fail(401, "Do'konni botdan qayta oching, keyin savol bering.")
    body = await read_json(request)
    text = body["text"].strip() if isinstance(body.get("text"), str) else ""
    if not 2 <= len(text) <= MAX_QUESTION:
        return fail(400, f"Savolni yozing, {MAX_QUESTION} belgigacha.")
    asked, now = request.app[ASKED], time.monotonic()
    if now - asked.get(user.id, -QUESTION_PAUSE) < QUESTION_PAUSE:
        return fail(429, "Savolingiz ketdi. Keyingisini bir ozdan so'ng yuboring.")
    db, bot = request.app[DB], request.app[BOT]
    product_id = body.get("product")
    product = db.get_product(product_id) if type(product_id) is int and 0 < product_id < 2**63 else None
    sender = User(id=user.id, is_bot=False, first_name=user.first_name, last_name=user.last_name)
    username = f" (@{texts.quote(user.username)})" if user.username else ""
    about = f"\nMahsulot: {texts.quote(product['name'])}" if product else ""
    try:
        sent = await bot.send_message(
            request.app[CONFIG].owner_id,
            f"❓ Savol: {texts.quote(sender.full_name)}{username}{about}\n\n{texts.quote(text)}"
            "\n\nJavob berish uchun reply qiling.")
    except TelegramAPIError:
        log.exception("Savol sotuvchiga yetib bormadi")
        return fail(502, "Savolni yuborib bo'lmadi. Birozdan keyin qayta urinib ko'ring.")
    for old in [key for key, at in asked.items() if now - at > QUESTION_PAUSE]:
        del asked[old]
    asked[user.id] = now
    db.add_relay(sent.message_id, user.id)
    return web.json_response({"ok": True})


def create_app(bot: Bot, db: Database, config: Config, media_folder: Path) -> web.Application:
    app = web.Application(middlewares=[common], client_max_size=16 * 1024)
    app[BOT], app[DB], app[CONFIG], app[ASKED] = bot, db, config, {}
    app[MEDIA] = MediaCache(bot, media_folder)
    app[MEDIA].clean(list(db.product_videos().values()))
    app.add_routes([
        web.get("/", index),
        web.get("/api/catalog", catalog),
        web.get(r"/media/{kind:video|thumb}/{product:\d{1,12}}", media),
        web.post("/api/order", order),
        web.post("/api/question", question),
        web.static("/static", STATIC),
    ])
    return app


async def start_web(bot: Bot, db: Database, config: Config) -> web.AppRunner:
    app = create_app(bot, db, config, Path(config.db_path).parent / "media")
    runner = web.AppRunner(app, access_log=None)
    await runner.setup()
    await web.TCPSite(runner, "0.0.0.0", config.webapp_port).start()
    log.info("Mini app %s portda ishlayapti", config.webapp_port)
    return runner
