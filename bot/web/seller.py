"""Mini appning sotuvchi qismi: buyurtmalar, mahsulotlar, videodan kelgan kartalar, shartlar va sotuvchilar."""

import logging
from functools import partial, wraps

from aiogram.exceptions import TelegramAPIError
from aiohttp import ClientError, web
from av import FFmpegError

from bot import deals, staff, texts
from bot.catalog import BRAKES, FIELDS, LABELS, REQUIRED, SECTIONS, TYPES, empty_field, parse_field
from bot.db import Database
from bot.handlers.seller import missing_fields
from bot.publish import publish_video, target_channel
from bot.web.base import BOT, CONFIG, DB, MEDIA, fail, read_json, row_id, seller_rights, telegram_user
from bot.web.media import cover_second

log = logging.getLogger(__name__)
MAX_SETTING = 500
STAT_DAYS = ("7", "14", "30")
CLOSED = "Bu buyurtma holati allaqachon o'zgargan."
NO_STOCK = "Qoldiq 0. Avval mahsulot qoldig'ini yangilang."
GONE = "Bu mahsulot o'chirilgan."

FORM = {
    "fields": FIELDS,
    "labels": LABELS,
    "required": sorted(REQUIRED),
    "types": TYPES,
    "brakes": BRAKES,
}


def allowed(right: str | None):
    """Amalni faqat shu imkoniyati bor sotuvchiga ochadi. None: har qanday sotuvchiga."""
    def decorator(handler):
        @wraps(handler)
        async def wrapper(request: web.Request) -> web.StreamResponse:
            rights = seller_rights(request)
            if rights is None:
                return fail(403, "Bu bo'lim faqat sotuvchi uchun. Sahifani botdan qayta oching.")
            if right and right not in rights:
                return fail(403, staff.DENIED)
            return await handler(request)
        return wrapper
    return decorator


def form_values(product: dict) -> dict[str, str]:
    """Mahsulot maydonlari tahrirlash oynasidagi matn ko'rinishida."""
    values = {field: product.get(field) for field in FIELDS[product["section"]]}
    if "height" in values and product.get("height_min") is not None:
        values["height"] = f"{product['height_min']}-{product['height_max']}"
    if values["price"] is not None:
        values["price"] = f"{values['price']:,}".replace(",", " ")
    return {field: "" if value is None else str(value) for field, value in values.items()}


def read_values(section: str, raw) -> dict:
    """Yuborilgan maydonlarni botdagi qoidalar bilan tekshiradi."""
    if not isinstance(raw, dict) or not all(isinstance(value, str) for value in raw.values()):
        raise ValueError("Ma'lumot noto'g'ri yuborildi.")
    values = {}
    for field in FIELDS[section]:  # o'lcham bo'ydan oldin: qo'lda yozilgan bo'y jadvaldagidan ustun
        if field not in raw:
            continue
        try:
            if raw[field].strip():
                values |= parse_field(section, field, raw[field])
            elif field in REQUIRED:
                raise ValueError("to'ldirish shart.")
            else:
                values |= empty_field(field)
        except ValueError as error:
            raise ValueError(f"{LABELS[field]}: {error}") from None
    return values


def state(db: Database, rights: set[str]) -> dict:
    """Boshqaruv ma'lumoti. Sotuvchiga ochilmagan qismlar umuman yuborilmaydi."""
    videos = db.product_videos()
    settings = db.get_settings()
    channel = texts.parse_channel(settings)
    products = [{
        "id": p["id"], "section": p["section"], "name": p["name"], "price": p["price"], "stock": p["stock"],
        "type": TYPES[p["section"]].get(p["type"], p["type"]),
        "thumb": f"media/thumb/{p['id']}?t={cover_second(videos[p['id']]):.1f}" if p["id"] in videos else None,
        "values": form_values(p),
    } for p in db.shop_products()]
    drafts = []
    for draft in db.open_drafts() if "products" in rights else []:
        target = target_channel(db, draft["video_id"])
        drafts.append({
            "id": draft["id"], "section": draft["data"]["section"], "name": draft["data"].get("name"),
            "price": draft["data"].get("price"), "price_heard": draft["data"].get("price_heard"),
            "channel": target[1] if target else None, "cards": db.count_open_cards(draft["video_id"]), "values": form_values(draft["data"]),
        })
    keys = ("id", "created_at", "status", "preorder", "product_id", "product_name", "price", "name", "phone",
            "username", "height")
    orders = db.open_orders() + db.sold_orders(10) if "orders" in rights else []
    return {
        "rights": sorted(rights),
        "form": FORM,
        "orders": [{key: o[key] for key in keys} | {"delivery": texts.DELIVERY[o["delivery"]]}
                   for o in orders],
        "products": products,
        "drafts": drafts,
        "analyzing": db.count_pending_videos(),
        "settings": [{"key": key, "label": label.split(" ", 1)[1], "value": settings.get(key, "")}
                     for key, label in texts.SETTINGS.items()] if "settings" in rights else [],
        "channel": channel[1] if channel else None,
        "location": texts.LOCATION in settings,
        "sellers": [{"id": s["user_id"], "name": s["name"], "username": s["username"], "status": s["status"],
                     "rights": sorted(s["rights"])} for s in db.list_sellers()] if staff.MANAGE in rights else [],
        "right_labels": staff.RIGHTS,
    }


def done(request: web.Request, note: str, **extra) -> web.Response:
    return web.json_response({"note": note, "state": state(request.app[DB], seller_rights(request) or set()), **extra})


@allowed(None)
async def overview(request: web.Request) -> web.Response:
    return web.json_response(state(request.app[DB], seller_rights(request)))


@allowed("stats")
async def stats(request: web.Request) -> web.Response:
    days = request.query.get("days")
    if days not in STAT_DAYS:
        return fail(400, "Davrni tanlang.")
    return web.json_response(request.app[DB].stats(int(days), request.app[CONFIG].owner_id))


@allowed("orders")
async def order_action(request: web.Request) -> web.Response:
    db, bot = request.app[DB], request.app[BOT]
    body = await read_json(request)
    order_id, action = row_id(body.get("id")), body.get("action")

    async def tell_team() -> None:
        await staff.order_changed(bot, db, request.app[CONFIG], db.get_order(order_id), action,
                                  telegram_user(request), in_bot=False)

    if action in ("confirm", "sold"):
        result = db.confirm_order(order_id) if action == "confirm" else db.sell_order(order_id)
        if result != "ok":
            return fail(409, NO_STOCK if result == "no_stock" else CLOSED)
        await tell_team()
        if action == "sold":
            return done(request, f"Buyurtma #{order_id} sotildi.")
        order = db.get_order(order_id)
        reached = await deals.tell_confirmed(bot, db, order)
        note = f"Buyurtma #{order_id} tasdiqlandi, mahsulot xaridorga ajratildi. "
        note += "Xaridorga xabar yuborildi." if reached else "Xaridorga xabar bormadi, unga telefon qiling."
        if deals.location_missing(db, order):
            note += " Lokatsiya kiritilmagan, uni botdagi /sozlamalar da belgilang."
        return done(request, note)
    if action == "undo":
        previous = db.cancel_deal(order_id)
        if not previous:
            return fail(409, CLOSED)
        await tell_team()
        note = f"Buyurtma #{order_id} bekor qilindi, mahsulot qoldiqqa qaytdi."
        if previous == "confirmed":  # xaridorga "olib ketishingiz mumkin" deyilgan edi
            reached = await deals.tell_cancelled(bot, db.get_order(order_id))
            note += " Xaridorga xabar berildi." if reached else " Xaridorga xabar bormadi."
        return done(request, note)
    if action == "reject":
        if not db.reject_order(order_id):
            return fail(409, CLOSED)
        await tell_team()
        reached = await deals.tell_rejected(bot, db.get_order(order_id))
        return done(request, f"Buyurtma #{order_id} rad etildi. "
                             + ("Xaridorga xabar berildi." if reached else "Xaridorga xabar bormadi."))
    return fail(400, "Noma'lum amal.")


@allowed("products")
async def product_action(request: web.Request) -> web.Response:
    db = request.app[DB]
    body = await read_json(request)
    product = db.get_product(row_id(body.get("id")))
    if not product:
        return fail(404, GONE)
    if body.get("action") == "sold":
        if not db.sell_product(product["id"]):
            return fail(409, NO_STOCK)
        return done(request, f"{product['name']} sotildi. Qoldiq: {product['stock'] - 1} dona.")
    if body.get("action") == "hide":
        db.hide_product(product["id"])
        return done(request, f"{product['name']} katalogdan o'chirildi.")
    return fail(400, "Noma'lum amal.")


@allowed("products")
async def product_save(request: web.Request) -> web.Response:
    """Faqat o'zgargan maydonlar keladi: tuzatish paytida sotilgan bo'lsa, qoldiq buzilmaydi."""
    db = request.app[DB]
    body = await read_json(request)
    new = body.get("id") is None
    product = {"section": body.get("section")} if new else db.get_product(row_id(body.get("id")))
    if not product:
        return fail(404, GONE)
    if not isinstance(product["section"], str) or product["section"] not in SECTIONS:
        return fail(400, "Bo'limni tanlang.")
    try:
        values = read_values(product["section"], body.get("values"))
    except ValueError as error:
        return fail(400, str(error))
    if not new:
        db.update_product(product["id"], values)
        return done(request, "Saqlandi.")
    missing = missing_fields(product | values)
    if missing:
        return fail(400, f"{LABELS[missing[0]]}: to'ldirish shart.")
    db.add_product(product | values)
    return done(request, "Mahsulot katalogga qo'shildi.")


@allowed("products")
async def draft_action(request: web.Request) -> web.Response:
    db, bot = request.app[DB], request.app[BOT]
    body = await read_json(request)
    draft_id = row_id(body.get("id"))
    draft = db.get_draft(draft_id)
    if not draft:
        return fail(409, "Bu karta allaqachon yopilgan.")
    if body.get("action") == "cancel":
        db.cancel_draft(draft_id)
        note = "Karta bekor qilindi."
    elif body.get("action") == "save":
        try:
            values = read_values(draft["section"], body.get("values"))
        except ValueError as error:
            return fail(400, str(error))
        missing = missing_fields(draft | values)
        if missing:
            return fail(400, f"{LABELS[missing[0]]}: to'ldirish shart.")
        db.save_draft(draft_id, draft | values)
        note = "Mahsulot katalogga qo'shildi."
    else:
        return fail(400, "Noma'lum amal.")
    # Kanalga chiqqani yoki chiqmagani haqida bot sotuvchiga o'zi yozadi.
    answer = partial(bot.send_message, telegram_user(request).id)
    try:
        await publish_video(bot, db, db.draft_video(draft_id), answer)
    except TelegramAPIError:
        log.warning("Karta #%s: kanal natijasi haqida sotuvchiga xabar bormadi", draft_id)
    return done(request, note)


@allowed("products")
async def draft_cover(request: web.Request) -> web.StreamResponse:
    """Tasdiqlanmagan videoning muqovasi faqat sotuvchiga ko'rinadi."""
    db = request.app[DB]
    draft_id = int(request.match_info["draft"])
    draft = db.get_draft(draft_id)
    if not draft:
        raise web.HTTPNotFound
    video = db.get_video(db.draft_video(draft_id)) | {"frame_at": draft.get("frame_at")}
    try:
        path = await request.app[MEDIA].get(video, "thumb")
    except (TelegramAPIError, ClientError, OSError, TimeoutError, ValueError, FFmpegError):
        log.exception("Karta #%s muqovasi olinmadi", draft_id)
        raise web.HTTPBadGateway from None
    return web.FileResponse(path, headers={"Cache-Control": "private, no-store"})


@allowed("settings")
async def setting_save(request: web.Request) -> web.Response:
    body = await read_json(request)
    key, value = body.get("key"), body.get("value")
    if not isinstance(key, str) or key not in texts.SETTINGS or not isinstance(value, str):
        return fail(400, "Ma'lumot noto'g'ri yuborildi.")
    value = value.strip()
    if len(value) > MAX_SETTING:
        return fail(400, f"Matn {MAX_SETTING} belgigacha bo'lsin.")
    request.app[DB].set_setting(key, value or None)
    return done(request, "Saqlandi.")


@allowed(staff.MANAGE)
async def team_action(request: web.Request) -> web.Response:
    """Sotuvchi qo'shish, tasdiqlash, imkoniyatini almashtirish va olib tashlash."""
    db, bot, config = request.app[DB], request.app[BOT], request.app[CONFIG]
    body = await read_json(request)
    action, user_id = body.get("action"), row_id(body.get("id"))
    if action == "invite":
        return done(request, "Havola tayyor.", link=await staff.invite(bot, db))
    if action == "approve":
        seller, note = await staff.approve(bot, db, config, user_id), "sotuvchilarga qo'shildi."
    elif action == "remove":
        seller, note = await staff.remove(bot, db, user_id), "ro'yxatdan olindi."
    elif action == "right" and isinstance(body.get("right"), str) and isinstance(body.get("on"), bool):
        seller = await staff.set_right(bot, db, config, user_id, body["right"], body["on"])
        note = "imkoniyati yoqildi." if body["on"] else "imkoniyati o'chirildi."
    else:
        return fail(400, "Noma'lum amal.")
    if not seller:
        return fail(409, "Ro'yxat o'zgargan. Sahifani qayta oching.")
    return done(request, f"{seller['name']}: {note}")


ROUTES = [
    web.post("/api/seller/team", team_action),
    web.get("/api/seller", overview),
    web.get("/api/seller/stats", stats),
    web.post("/api/seller/order", order_action),
    web.post("/api/seller/product", product_action),
    web.post("/api/seller/product/save", product_save),
    web.post("/api/seller/draft", draft_action),
    web.get(r"/api/seller/draft/{draft:\d{1,12}}/cover", draft_cover),
    web.post("/api/seller/setting", setting_save),
]
