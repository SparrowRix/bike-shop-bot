from urllib.parse import quote

from aiogram.filters.callback_data import CallbackData
from aiogram.types import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    ReplyKeyboardMarkup,
    WebAppInfo,
)

from bot.catalog import BRAKES, FIELDS, LABELS, SECTIONS, TYPES
from bot.texts import CHANNEL, DELIVERY, LOCATION, SETTINGS

ANY = "any"


# --- xaridor ---

class SectionCb(CallbackData, prefix="sec"):
    section: str


class TypeCb(CallbackData, prefix="typ"):
    section: str
    type: str


class PageCb(CallbackData, prefix="pg"):
    section: str
    type: str
    height: int
    offset: int


class PickCb(CallbackData, prefix="pick"):
    product: int
    height: int


class DeliveryCb(CallbackData, prefix="dlv"):
    kind: str


class MenuCb(CallbackData, prefix="menu"):
    action: str  # home | terms | ask


# --- sotuvchi ---

class NewCb(CallbackData, prefix="new"):
    section: str


class ValueCb(CallbackData, prefix="val"):
    field: str
    value: str


class SkipCb(CallbackData, prefix="skip"):
    field: str


class DraftCb(CallbackData, prefix="drf"):
    action: str  # save | edit | back | cancel


class VideoDraftCb(CallbackData, prefix="vdr"):
    action: str  # save | edit | cancel
    id: int


class PublishCb(CallbackData, prefix="pub"):
    video: int


class PublishNowCb(CallbackData, prefix="pubnow"):
    video: int


class ManualCb(CallbackData, prefix="man"):
    video: int


class EditCb(CallbackData, prefix="edt"):
    field: str


class ListCb(CallbackData, prefix="lst"):
    offset: int


class ProductCb(CallbackData, prefix="prd"):
    action: str  # open | sold | other | edit | hide | hide_ok
    id: int


class OrderCb(CallbackData, prefix="ord"):
    action: str  # confirm | reject | sold | undo
    id: int


class SettingCb(CallbackData, prefix="set"):
    key: str


class SettingClearCb(CallbackData, prefix="setclr"):
    key: str


class InviteCb(CallbackData, prefix="inv"):
    pass


class TeamCb(CallbackData, prefix="team"):
    action: str  # open | approve | right | remove | remove_ok
    id: int
    right: str = ""


def _button(text: str, data: CallbackData) -> InlineKeyboardButton:
    return InlineKeyboardButton(text=text, callback_data=data.pack())


def _markup(rows: list[list[InlineKeyboardButton]]) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _grid(buttons: list[InlineKeyboardButton], width: int = 2) -> list[list[InlineKeyboardButton]]:
    return [buttons[i:i + width] for i in range(0, len(buttons), width)]


def _open_shop(label: str, url: str) -> list[list[InlineKeyboardButton]]:
    """Mini app tugmasi. Mini app o'chiq bo'lsa (url bo'sh), tugma chiqmaydi."""
    return [[InlineKeyboardButton(text=label, web_app=WebAppInfo(url=url))]] if url else []


def home(webapp_url: str = "") -> InlineKeyboardMarkup:
    rows = _open_shop("🛍 Rastani ochish", webapp_url)
    rows += [[_button(label, SectionCb(section=key))] for key, label in SECTIONS.items()]
    rows.append([_button("ℹ️ Yetkazish, kafolat, to'lov", MenuCb(action="terms"))])
    return _markup(rows)


def seller_app(webapp_url: str) -> InlineKeyboardMarkup | None:
    return _markup(_open_shop("🛠 Boshqaruvni ochish", webapp_url)) if webapp_url else None


def types(section: str, keys: list[str]) -> InlineKeyboardMarkup:
    buttons = [_button(TYPES[section][key], TypeCb(section=section, type=key)) for key in keys]
    label = "Farqi yo'q" if section == "bike" else "Hammasi"
    rows = _grid(buttons) + [[_button(label, TypeCb(section=section, type=ANY))]]
    return _markup(rows)


def pick(product: dict, height: int, webapp_url: str = "") -> InlineKeyboardMarkup:
    label = "🛒 Tanlash" if product["stock"] else "⏳ Oldindan buyurtma"
    rows = _open_shop("▶️ Rastada ko'rish", webapp_url and f"{webapp_url}/?p={product['id']}")
    return _markup([[_button(label, PickCb(product=product["id"], height=height))], *rows])


def after_results(next_page: PageCb | None) -> InlineKeyboardMarkup:
    rows = [[_button("Yana ko'rsatish", next_page)]] if next_page else []
    rows.append([_button("🏠 Bosh sahifa", MenuCb(action="home"))])
    return _markup(rows)


def delivery() -> InlineKeyboardMarkup:
    return _markup([[_button(label, DeliveryCb(kind=key))] for key, label in DELIVERY.items()])


def phone() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(text="📱 Raqamimni yuborish", request_contact=True)]],
        resize_keyboard=True,
        one_time_keyboard=True,
    )


def ask_seller() -> InlineKeyboardMarkup:
    return _markup([[_button("Savolni sotuvchiga yuborish", MenuCb(action="ask"))]])


def new_product() -> InlineKeyboardMarkup:
    return _markup([[_button(label, NewCb(section=key))] for key, label in SECTIONS.items()])


def field_input(section: str, field: str, can_skip: bool) -> InlineKeyboardMarkup | None:
    options = {"type": TYPES[section], "brake": BRAKES}.get(field, {})
    rows = _grid([_button(label, ValueCb(field=field, value=key)) for key, label in options.items()])
    if can_skip:
        rows.append([_button("Aniqlanmadi, o'tkazish", SkipCb(field=field))])
    return _markup(rows) if rows else None


def _review(save: CallbackData, edit: CallbackData, cancel: CallbackData) -> InlineKeyboardMarkup:
    return _markup([
        [_button("✅ Tasdiqlash", save), _button("✏️ Tuzatish", edit)],
        [_button("❌ Bekor qilish", cancel)],
    ])


def review() -> InlineKeyboardMarkup:
    return _review(*(DraftCb(action=action) for action in ("save", "edit", "cancel")))


def video_draft(draft_id: int) -> InlineKeyboardMarkup:
    return _review(*(VideoDraftCb(action=action, id=draft_id) for action in ("save", "edit", "cancel")))


def publish_again(video_id: int) -> InlineKeyboardMarkup:
    return _markup([[_button("📢 Kanalga chiqarish", PublishCb(video=video_id))]])


def publish_now(video_id: int) -> InlineKeyboardMarkup:
    return _markup([[_button("📢 Tayyorlari bilan hozir chiqarish", PublishNowCb(video=video_id))]])


def order_links(bot_username: str, products: list[dict]) -> InlineKeyboardMarkup:
    """Kanal postidagi tugmalar: xaridorni botda aynan shu mahsulotga olib boradi."""
    return _markup([
        [InlineKeyboardButton(
            text="🛒 Buyurtma berish" if len(products) == 1 else f"🛒 {product['name'][:40]}",
            url=f"https://t.me/{bot_username}?start=p{product['id']}",
        )]
        for product in products
    ])


def manual_entry(video_id: int) -> InlineKeyboardMarkup:
    return _markup([[_button("✍️ Qo'lda kiritish", ManualCb(video=video_id))]])


def edit_fields(section: str) -> InlineKeyboardMarkup:
    buttons = [_button(LABELS[field], EditCb(field=field)) for field in FIELDS[section]]
    return _markup(_grid(buttons) + [[_button("⬅️ Orqaga", DraftCb(action="back"))]])


def product_list(products: list[dict], offset: int, page: int, has_more: bool) -> InlineKeyboardMarkup:
    rows = [
        [_button(f"{p['name'][:40]} · {p['stock']} dona", ProductCb(action="open", id=p["id"]))]
        for p in products
    ]
    nav = []
    if offset:
        nav.append(_button("⬅️", ListCb(offset=max(0, offset - page))))
    if has_more:
        nav.append(_button("➡️", ListCb(offset=offset + page)))
    return _markup(rows + ([nav] if nav else []))


def product_actions(product: dict) -> InlineKeyboardMarkup:
    def action(label: str, name: str) -> InlineKeyboardButton:
        return _button(label, ProductCb(action=name, id=product["id"]))

    rows = [[action("✏️ Tuzatish", "edit"), action("🗑 O'chirish", "hide")]]
    if product["stock"]:
        rows.insert(0, [action("💰 Sotildi", "sold")])
    return _markup(rows)


def confirm_hide(product_id: int) -> InlineKeyboardMarkup:
    return _markup([[
        _button("Ha, o'chirish", ProductCb(action="hide_ok", id=product_id)),
        _button("Yo'q", ProductCb(action="open", id=product_id)),
    ]])


def choose_buyer(product_id: int, orders: list[dict]) -> InlineKeyboardMarkup:
    rows = [[_button(f"#{o['id']} {o['name'][:40]}", OrderCb(action="sold", id=o["id"]))] for o in orders[:50]]
    rows.append([_button("Boshqa odamga", ProductCb(action="other", id=product_id))])
    return _markup(rows)


def order_actions(order: dict) -> InlineKeyboardMarkup | None:
    """Tugmalar buyurtma holatiga qarab o'zgaradi."""
    options = {
        "new": [("✅ Tasdiqlash", "confirm"), ("❌ Rad etish", "reject")],
        "confirmed": [("💰 Xaridor olib ketdi", "sold"), ("↩️ Kelishuv bekor bo'ldi", "undo")],
        "sold": [("↩️ Sotuvni bekor qilish", "undo")],
    }.get(order["status"])
    if not options:
        return None
    return _markup([[_button(label, OrderCb(action=action, id=order["id"]))] for label, action in options])


def settings() -> InlineKeyboardMarkup:
    rows = [[_button(label, SettingCb(key=key))] for key, label in SETTINGS.items()]
    rows.append([_button("📍 Lokatsiya", SettingCb(key=LOCATION))])
    rows.append([_button("📢 Kanal", SettingCb(key=CHANNEL))])
    return _markup(rows)


def setting_input(key: str) -> InlineKeyboardMarkup:
    return _markup([[_button("Bo'shatish", SettingClearCb(key=key))]])


def sellers(found: list[dict]) -> InlineKeyboardMarkup:
    rows = [[_button(f"{'👤' if s['status'] == 'active' else '⏳'} {s['name'][:40]}",
                     TeamCb(action="open", id=s["user_id"]))] for s in found[:90]]
    return _markup([*rows, [_button("➕ Sotuvchi qo'shish", InviteCb())]])


def share(link: str) -> InlineKeyboardMarkup:
    url = f"https://t.me/share/url?url={quote(link, safe='')}"
    return _markup([[InlineKeyboardButton(text="📤 Telegramda yuborish", url=url)]])


def join_request(user_id: int) -> InlineKeyboardMarkup:
    return _markup([[_button("✅ Qo'shish", TeamCb(action="approve", id=user_id)),
                     _button("❌ Rad etish", TeamCb(action="remove_ok", id=user_id))]])


def seller_rights(seller: dict, labels: dict[str, str]) -> InlineKeyboardMarkup:
    rows = [[_button(f"{'✅' if key in seller['rights'] else '⬜️'} {label}",
                     TeamCb(action="right", id=seller["user_id"], right=key))] for key, label in labels.items()]
    return _markup([*rows, [_button("🗑 Sotuvchilikdan olish", TeamCb(action="remove", id=seller["user_id"]))]])


def confirm_remove(user_id: int) -> InlineKeyboardMarkup:
    return _markup([[_button("Ha, olib tashlash", TeamCb(action="remove_ok", id=user_id)),
                     _button("Yo'q", TeamCb(action="open", id=user_id))]])
