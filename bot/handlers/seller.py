import logging
import re
from datetime import datetime

from aiogram import Bot, F, Router, flags
from aiogram.dispatcher.event.bases import SkipHandler
from aiogram.dispatcher.flags import get_flag
from aiogram.exceptions import TelegramAPIError
from aiogram.filters import BaseFilter, Command, CommandObject, CommandStart, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (
    CallbackQuery,
    Chat,
    ChatMemberAdministrator,
    ChatMemberUpdated,
    Message,
    MessageOriginChannel,
    ReplyKeyboardRemove,
)

from bot import deals, staff, texts
from bot import keyboards as kb
from bot.backup import send_backup
from bot.catalog import FIELDS, LABELS, PROMPTS, REQUIRED, SECTIONS, empty_field, parse_field
from bot.config import Config
from bot.db import TASHKENT, Database
from bot.handlers.common import remove_message, replace_buttons
from bot.publish import channel_problem, publish_notice, publish_video

log = logging.getLogger(__name__)
router = Router(name="seller")
PAGE = 10


class Draft(StatesGroup):
    field = State()
    review = State()


class Setting(StatesGroup):
    value = State()
    location = State()
    channel = State()


SETTING_KEYS = {*texts.SETTINGS, texts.LOCATION, texts.CHANNEL}


class IsSeller(BaseFilter):
    async def __call__(self, event: Message | CallbackQuery, config: Config, db: Database) -> bool | dict:
        rights = staff.rights_of(db, config, event.from_user.id) if event.from_user else None
        return False if rights is None else {"rights": rights}


async def check_right(handler, event: Message | CallbackQuery, data: dict):
    """Har bir amalda @flags.right turadi. Belgisi yo'q amal hech kimga ochilmaydi."""
    right = get_flag(data, "right")
    if right == "any" or right in data["rights"]:
        return await handler(event, data)
    await data["state"].clear()
    if isinstance(event, CallbackQuery):
        await event.answer(staff.DENIED, show_alert=True)
    else:
        await event.answer(staff.DENIED)


router.message.filter(IsSeller())
router.callback_query.filter(IsSeller())
router.message.middleware(check_right)
router.callback_query.middleware(check_right)


class RelayTarget(BaseFilter):
    async def __call__(self, message: Message, db: Database) -> bool | dict:
        if not message.reply_to_message:
            return False
        relay = db.get_relay(message.chat.id, message.reply_to_message.message_id)
        return {"relay": relay} if relay else False


@router.message(RelayTarget())
@flags.right("orders")
async def answer_customer(message: Message, relay: dict, bot: Bot, db: Database, config: Config) -> None:
    target_user = relay["user_id"]
    try:
        await bot.send_message(target_user, "💬 Sotuvchidan javob:")
        await bot.copy_message(target_user, message.chat.id, message.message_id)
    except TelegramAPIError:
        await message.reply("Javob yetib bormadi. Xaridor botni to'xtatgan bo'lishi mumkin.")
        return
    await message.reply("Javob xaridorga yuborildi.")
    if relay["topic"]:
        said = f": {texts.quote(message.text[:300])}" if message.text else "."
        await staff.tell_others(bot, db, config, relay["topic"], message.from_user.id,
                                f"💬 {texts.quote(staff.person(message.from_user))} xaridorga javob berdi{said}")


@router.message(CommandStart())
@flags.right("any")
async def start(
    message: Message, command: CommandObject, state: FSMContext, config: Config, rights: set[str]
) -> None:
    if command.args:
        raise SkipHandler  # kanal postidagi tugma: mahsulotni xaridor ko'rinishida ochadi
    await state.clear()
    await message.answer(staff.help_text(rights), reply_markup=kb.seller_app(config.webapp_url))


@router.message(Command("bekor"))
@flags.right("any")
async def cancel(message: Message, state: FSMContext) -> None:
    await state.clear()
    await message.answer("Bekor qilindi.", reply_markup=ReplyKeyboardRemove())


# --- mahsulot qo'shish va tuzatish ---

@router.message(Command("qoshish"))
@flags.right("products")
async def add(message: Message, state: FSMContext) -> None:
    await state.clear()
    await message.answer("Qaysi bo'limga qo'shamiz?", reply_markup=kb.new_product())


def channel_link(message: Message) -> str | None:
    origin = message.forward_origin
    if isinstance(origin, MessageOriginChannel) and origin.chat.username:
        return f"https://t.me/{origin.chat.username}/{origin.message_id}"
    return None


IS_VIDEO = F.video | F.video_note | F.document.mime_type.startswith("video/")


def video_source(message: Message) -> int | None:
    """Video joylangan kanal: postning o'zi yoki forward manbasi."""
    if message.chat.type == "channel":
        return message.chat.id
    origin = message.forward_origin
    return origin.chat.id if isinstance(origin, MessageOriginChannel) else None


def store_video(message: Message, link: str | None, db: Database, config: Config) -> tuple[int | None, str]:
    """Videoni bazaga yozadi. Video raqamini (navbatda bo'lsa None) va sotuvchiga xabarni qaytaradi."""
    file = message.video or message.video_note or message.document
    too_big = (file.file_size or 0) > config.max_video_mb * 1024 * 1024
    queued = bool(config.gemini_api_key) and not too_big
    video_id = db.add_video(
        file_id=file.file_id, unique_id=file.file_unique_id, mime_type=getattr(file, "mime_type", None) or "video/mp4",
        video_url=link, caption=message.caption, queued=queued, source_chat_id=video_source(message),
        kind="video" if message.video else "video_note" if message.video_note else "document",
        added_by=message.from_user.id if message.from_user else None,
    )
    if video_id is None:
        return None, "Bu video allaqachon navbatda."
    if queued:
        return video_id, "🎬 Videoni oldim, tahlil qilyapman. Natijasini tasdiqlash uchun yuboraman."
    if too_big:
        return video_id, f"Video {config.max_video_mb} MB dan katta, uni tahlil qila olmayman."
    return video_id, "Video tahlili yoqilmagan."


@router.message(StateFilter(None, Draft), IS_VIDEO)
@flags.right("products")
async def add_from_video(message: Message, state: FSMContext, db: Database, config: Config) -> None:
    busy = await state.get_state() is not None
    if busy and not config.gemini_api_key:
        raise SkipHandler  # qo'lda kiritish tugamagan
    link = channel_link(message)
    video_id, text = store_video(message, link, db, config)
    if video_id and db.get_video(video_id)["status"] == "manual":
        text += "\nMa'lumotni qo'lda kiriting."
        if not link:
            text += " Kanal havolasi topilmadi, uni ham o'zingiz yozasiz."
        if busy:
            await message.answer(text, reply_markup=kb.manual_entry(video_id))
            return
        await state.update_data(video_url=link, video=video_id)
        await message.answer(f"{text}\nQaysi bo'limga qo'shamiz?", reply_markup=kb.new_product())
        return
    await message.answer(text)


@router.callback_query(kb.ManualCb.filter())
@flags.right("products")
async def manual_entry(call: CallbackQuery, callback_data: kb.ManualCb, state: FSMContext, db: Database) -> None:
    video = db.get_video(callback_data.video)
    if not video:
        await call.answer("Video topilmadi.", show_alert=True)
        return
    await call.answer()
    db.take_video_manually(video["id"])
    await replace_buttons(call)
    await state.clear()
    await state.update_data(video_url=video["video_url"], video=video["id"])
    await call.message.answer("Qaysi bo'limga qo'shamiz?", reply_markup=kb.new_product())


# --- kanal ---

channel_router = Router(name="channel")


@channel_router.channel_post(IS_VIDEO)
async def channel_video(message: Message, bot: Bot, db: Database, config: Config) -> None:
    # Begona odam botni o'z kanaliga qo'shib, bepul limitni sarflab qo'ymasin.
    try:
        member = await bot.get_chat_member(message.chat.id, config.owner_id)
    except TelegramAPIError:
        log.warning("Kanal %s da sotuvchining huquqini tekshirib bo'lmadi", message.chat.id)
        return
    if member.status not in ("creator", "administrator"):
        log.warning("Kanal %s sotuvchiniki emas, video olinmadi", message.chat.id)
        return
    link = f"https://t.me/{message.chat.username}/{message.message_id}" if message.chat.username else None
    video_id, text = store_video(message, link, db, config)
    if video_id is None:
        return
    manual = db.get_video(video_id)["status"] == "manual"
    try:
        await bot.send_message(
            config.owner_id, texts.with_video(f"Kanalda yangi video. {text}", link),
            reply_markup=kb.manual_entry(video_id) if manual else None,
        )
    except TelegramAPIError:
        log.exception("Kanaldagi video haqida sotuvchiga xabar bormadi")


def save_channel(db: Database, chat: Chat) -> str:
    name = f"@{chat.username}" if chat.username else chat.title
    db.set_setting(texts.CHANNEL, f"{chat.id}|{name}")
    return name


@channel_router.my_chat_member(F.chat.type == "channel")
async def channel_rights_changed(event: ChatMemberUpdated, bot: Bot, db: Database, config: Config) -> None:
    """Sotuvchi botni kanalga administrator qilsa, kanal o'zi ulanadi."""
    current = texts.parse_channel(db.get_settings())
    member = event.new_chat_member
    can_post = isinstance(member, ChatMemberAdministrator) and bool(member.can_post_messages)
    title = texts.quote(event.chat.title or "")
    if current and current[0] == event.chat.id:
        if can_post:
            return
        db.set_setting(texts.CHANNEL, None)
        text = f"⚠️ Bot «{title}» kanaliga post joylay olmaydi, kanal uzildi. Qayta ulash: /sozlamalar"
    elif event.from_user.id != config.owner_id or not isinstance(member, ChatMemberAdministrator):
        return
    elif current:
        text = f"Bot «{title}» kanalida ham administrator. Videolar hozir {texts.quote(current[1])} ga chiqadi, almashtirish: /sozlamalar"
    elif not can_post:
        text = f"Bot «{title}» kanalida administrator, lekin post joylash huquqi yo'q. Videolar chiqishi uchun «Post Messages» ni yoqing."
    else:
        name = save_channel(db, event.chat)
        text = (f"📢 {texts.quote(name)} kanali ulandi. Botga yuborgan videongiz siz tasdiqlagandan keyin"
                " shu kanalga chiqadi. O'chirish: /sozlamalar")
    try:
        await bot.send_message(config.owner_id, text)
    except TelegramAPIError:
        log.warning("Kanal o'zgarishi haqida sotuvchiga xabar bormadi")


# --- videodan olingan kartalar ---

@router.callback_query(kb.VideoDraftCb.filter())
@flags.right("products")
async def video_draft(
    call: CallbackQuery, callback_data: kb.VideoDraftCb, state: FSMContext, db: Database, bot: Bot
) -> None:
    draft = db.get_draft(callback_data.id)
    if not draft:
        await call.answer("Bu karta allaqachon yopilgan.", show_alert=True)
        return
    video_id = db.draft_video(callback_data.id)
    missing = missing_fields(draft)
    closing = callback_data.action == "cancel" or (callback_data.action == "save" and not missing)
    if closing and (await state.get_data()).get("video_draft") == callback_data.id:
        await state.clear()  # shu karta tuzatilayotgan edi
    if callback_data.action == "cancel":
        db.cancel_draft(callback_data.id)
        await call.answer("Bekor qilindi")
        await replace_buttons(call)
        await publish_video(bot, db, video_id, call.message.answer)  # shu videodan saqlangan boshqa mahsulot bo'lsa
        return
    if callback_data.action == "save" and not missing:
        product_id = db.save_draft(callback_data.id, draft)
        await call.answer("Saqlandi")
        await replace_buttons(call)
        await call.message.answer(saved_text(db, product_id))
        await publish_video(bot, db, video_id, call.message.answer)
        return
    await call.answer()
    await state.clear()
    queue = missing if callback_data.action == "save" else []
    await state.set_data(
        {"draft": draft, "changes": {}, "product": None, "queue": queue, "video_draft": callback_data.id,
         "video": video_id, "notice": publish_notice(db, video_id)}
    )
    if callback_data.action == "edit":
        await choose_field(call.message, state)
    else:
        await ask_next(call.message, state)


@router.callback_query(kb.PublishCb.filter())
@flags.right("products")
async def publish_again(call: CallbackQuery, callback_data: kb.PublishCb, db: Database, bot: Bot) -> None:
    await call.answer()
    await replace_buttons(call)
    await publish_video(bot, db, callback_data.video, call.message.answer)


@router.callback_query(kb.PublishNowCb.filter())
@flags.right("products")
async def publish_now(call: CallbackQuery, callback_data: kb.PublishNowCb, db: Database, bot: Bot) -> None:
    """Qolgan kartalar keyin tasdiqlansa, katalogga qo'shiladi, lekin bu postga kirmaydi."""
    video = db.get_video(callback_data.video)
    if not video or video["published"]:
        await call.answer("Video allaqachon chiqqan.", show_alert=True)
        return
    await call.answer()
    await replace_buttons(call)
    await publish_video(bot, db, callback_data.video, call.message.answer, now=True)


def missing_fields(draft: dict) -> list[str]:
    return [field for field in FIELDS[draft["section"]] if field in REQUIRED and draft.get(field) is None]


def saved_text(db: Database, product_id: int) -> str:
    return ("✅ Katalogga qo'shildi. Xaridorga shunday ko'rinadi:\n\n"
            + texts.product_card(db.get_product(product_id)))


@router.callback_query(StateFilter(None), kb.NewCb.filter(F.section.in_(SECTIONS)))
@flags.right("products")
async def new_section(call: CallbackQuery, callback_data: kb.NewCb, state: FSMContext, db: Database) -> None:
    await call.answer()
    section = callback_data.section
    data = await state.get_data()
    video_url, video_id = data.get("video_url"), data.get("video")
    # Mos bo'y jadvaldan hisoblanadi, uni tasdiqlash kartasida tuzatish mumkin.
    queue = [f for f in FIELDS[section] if f != "height" and not (f == "video_url" and video_url)]
    draft = {"section": section, "video_url": video_url}
    await state.set_data({"draft": draft, "changes": {}, "product": None, "queue": queue, "video": video_id,
                          "notice": publish_notice(db, video_id)})
    await ask_next(call.message, state)


async def ask_next(message: Message, state: FSMContext) -> None:
    data = await state.get_data()
    if not data["queue"]:
        await show_review(message, state)
        return
    field, *queue = data["queue"]
    await state.update_data(queue=queue, field=field)
    await ask_field(message, state, data["draft"]["section"], field)


async def ask_field(message: Message, state: FSMContext, section: str, field: str) -> None:
    await state.set_state(Draft.field)
    await message.answer(PROMPTS[field], reply_markup=kb.field_input(section, field, field not in REQUIRED))


async def show_review(message: Message, state: FSMContext) -> None:
    await state.set_state(Draft.review)
    data = await state.get_data()
    text = texts.review_card(data["draft"]) + data.get("notice", "") + "\n\nMa'lumot to'g'rimi?"
    await message.answer(text, reply_markup=kb.review())


async def choose_field(message: Message, state: FSMContext) -> None:
    """Karta yuqorida ko'rinib turadi, shuning uchun qayta yuborilmaydi."""
    await state.set_state(Draft.review)
    draft = (await state.get_data())["draft"]
    name = f"«{texts.quote(draft['name'])}»: q" if draft.get("name") else "Q"
    await message.answer(f"{name}aysi maydonni tuzatamiz?", reply_markup=kb.edit_fields(draft["section"]))


async def store_field(message: Message, state: FSMContext, db: Database, values: dict) -> None:
    data = await state.get_data()
    draft = data["draft"] | values
    if "price" in values:
        draft.pop("price_heard", None)
    await state.update_data(draft=draft, changes=data["changes"] | values)
    if data.get("video_draft"):  # videodan kelgan karta tuzatilgan holda saqlanib tursin
        db.update_draft(data["video_draft"], draft)
    await ask_next(message, state)


@router.message(Draft.field, ~F.text.startswith("/"))
@flags.right("products")
async def field_text(message: Message, state: FSMContext, db: Database) -> None:
    data = await state.get_data()
    try:
        values = parse_field(data["draft"]["section"], data["field"], message.text or "")
    except ValueError as error:
        await message.answer(str(error))
        return
    await store_field(message, state, db, values)


@router.callback_query(Draft.field, kb.ValueCb.filter())
@flags.right("products")
async def field_button(call: CallbackQuery, callback_data: kb.ValueCb, state: FSMContext, db: Database) -> None:
    data = await state.get_data()
    try:
        if callback_data.field != data["field"]:
            raise ValueError("Bu savolga javob berilgan.")
        values = parse_field(data["draft"]["section"], callback_data.field, callback_data.value)
    except ValueError as error:
        await call.answer(str(error))
        return
    await call.answer()
    await store_field(call.message, state, db, values)


@router.callback_query(Draft.field, kb.SkipCb.filter())
@flags.right("products")
async def field_skip(call: CallbackQuery, callback_data: kb.SkipCb, state: FSMContext, db: Database) -> None:
    field = (await state.get_data())["field"]
    if callback_data.field != field or field in REQUIRED:
        await call.answer("Bu savolga javob berilgan.")
        return
    await call.answer()
    await store_field(call.message, state, db, empty_field(field))


@router.callback_query(Draft.review, kb.DraftCb.filter(F.action == "edit"))
@flags.right("products")
async def review_edit(call: CallbackQuery, state: FSMContext) -> None:
    await call.answer()
    await choose_field(call.message, state)


@router.callback_query(Draft.review, kb.DraftCb.filter(F.action == "back"))
@flags.right("products")
async def review_back(call: CallbackQuery, state: FSMContext) -> None:
    await call.answer()
    if not (await state.get_data())["changes"]:
        await state.clear()  # hech narsa o'zgarmadi, yuqoridagi kartaning o'z tugmalari ishlaydi
    await remove_message(call)


@router.callback_query(Draft.review, kb.EditCb.filter(F.field.in_(LABELS)))
@flags.right("products")
async def edit_field(call: CallbackQuery, callback_data: kb.EditCb, state: FSMContext) -> None:
    section = (await state.get_data())["draft"]["section"]
    if callback_data.field not in FIELDS[section]:
        await call.answer("Bu maydon ushbu bo'limda yo'q.")
        return
    await call.answer()
    await state.update_data(field=callback_data.field, queue=[])
    await ask_field(call.message, state, section, callback_data.field)


@router.callback_query(Draft.review, kb.DraftCb.filter(F.action == "save"))
@flags.right("products")
async def review_save(call: CallbackQuery, state: FSMContext, db: Database, bot: Bot) -> None:
    data = await state.get_data()
    draft, product_id = data["draft"], data["product"]
    missing = missing_fields(draft)
    if missing:
        await call.answer()
        await state.update_data(queue=missing)
        await ask_next(call.message, state)
        return
    await state.clear()
    if product_id is None:
        video_draft_id = data.get("video_draft")
        video_id = data.get("video")
        if video_draft_id:
            product_id = db.save_draft(video_draft_id, draft)
        elif video_id:
            product_id = db.add_video_product(video_id, draft)
        else:
            product_id = db.add_product(draft)
        if product_id is None:
            await call.answer("Bu karta allaqachon yopilgan.", show_alert=True)
            return
        await call.answer("Saqlandi")
        await replace_buttons(call)
        await call.message.answer(saved_text(db, product_id))
        await publish_video(bot, db, video_id, call.message.answer)
        return
    # Faqat o'zgargan maydonlar yoziladi: tuzatish paytida sotilgan bo'lsa, qoldiq buzilmaydi.
    db.update_product(product_id, data["changes"])
    await call.answer("Saqlandi")
    await replace_buttons(call)
    product = db.get_product(product_id)
    if not product:
        await call.message.answer("Bu mahsulot o'chirilgan.")
        return
    await call.message.answer(f"✅ Yangilandi. Xaridorga shunday ko'rinadi:\n\n{texts.product_card(product)}")


@router.callback_query(Draft.review, kb.DraftCb.filter(F.action == "cancel"))
@flags.right("products")
async def review_cancel(call: CallbackQuery, state: FSMContext, db: Database, bot: Bot) -> None:
    data = await state.get_data()
    video_draft_id = data.get("video_draft")
    if video_draft_id:
        db.cancel_draft(video_draft_id)
    await state.clear()
    await call.answer("Bekor qilindi")
    await replace_buttons(call)
    if video_draft_id:
        await publish_video(bot, db, data["video"], call.message.answer)


@router.message(Draft.review, ~F.text.startswith("/"))
@flags.right("products")
async def review_needs_button(message: Message) -> None:
    await message.answer("Yuqoridagi tugmalardan foydalaning yoki /bekor ni bosing.")


# --- katalog ---

def product_page(db: Database, offset: int):
    products = db.list_products(PAGE + 1, offset)
    markup = kb.product_list(products[:PAGE], offset, PAGE, len(products) > PAGE)
    return products, markup


@router.message(Command("mahsulotlar"))
@flags.right("products")
async def products(message: Message, state: FSMContext, db: Database) -> None:
    await state.clear()
    found, markup = product_page(db, 0)
    if not found:
        await message.answer("Katalog bo'sh. Mahsulot qo'shish: /qoshish")
        return
    await message.answer("Mahsulotni tanlang:", reply_markup=markup)


@router.callback_query(kb.ListCb.filter())
@flags.right("products")
async def products_page(call: CallbackQuery, callback_data: kb.ListCb, db: Database) -> None:
    await call.answer()
    _, markup = product_page(db, callback_data.offset)
    await replace_buttons(call, markup)


@router.callback_query(kb.ProductCb.filter())
@flags.right("products")
async def product_action(
    call: CallbackQuery, callback_data: kb.ProductCb, state: FSMContext, db: Database, rights: set[str]
) -> None:
    product = db.get_product(callback_data.id)
    if not product:
        await call.answer("Bu mahsulot o'chirilgan.", show_alert=True)
        return
    action = callback_data.action
    message = call.message
    orders = db.open_orders(product["id"])

    if action == "sold" and product["stock"] and orders and "orders" in rights:
        await call.answer()
        await message.answer("Bu mahsulotga ochiq buyurtma bor. Kimga sotildi?",
                             reply_markup=kb.choose_buyer(product["id"], orders))
    elif action in ("sold", "other"):
        if not db.sell_product(product["id"]):
            await call.answer("Qoldiq 0. Avval qoldiqni yangilang.", show_alert=True)
            return
        await call.answer("Sotildi")
        await replace_buttons(call)
        await message.answer(sold_text(db, product["id"], "orders" in rights))
    elif action == "edit":
        await call.answer()
        await state.set_data({"draft": product, "changes": {}, "product": product["id"], "queue": []})
        await choose_field(message, state)
    elif action == "hide":
        await call.answer()
        warning = f"\nUnga {len(orders)} ta ochiq buyurtma bor." if orders else ""
        await message.answer(f"«{texts.quote(product['name'])}» katalogdan o'chirilsinmi?{warning}",
                             reply_markup=kb.confirm_hide(product["id"]))
    elif action == "hide_ok":
        db.hide_product(product["id"])
        await call.answer("O'chirildi")
        await message.answer(f"«{texts.quote(product['name'])}» katalogdan o'chirildi.")
    else:
        await call.answer()
        await message.answer(texts.review_card(product), reply_markup=kb.product_actions(product))


def sold_text(db: Database, product_id: int, show_orders: bool = True) -> str:
    product = db.get_product(product_id)
    if not product:
        return "✅ Sotildi."
    text = f"✅ Sotildi: {texts.quote(product['name'])}. Qoldiq: {product['stock']} dona."
    if product["stock"] == 0:
        text += "\nBot endi oldindan buyurtma oladi."
    waiting = db.open_orders(product_id) if show_orders else []
    if waiting:
        listed = "\n".join(texts.order_line(o) for o in waiting[:10])
        text += f"\n\nYana {len(waiting)} ta ochiq buyurtma qoldi (/buyurtmalar):\n{listed}"
    return text


# --- buyurtmalar ---

@router.message(Command("buyurtmalar"))
@flags.right("orders")
async def orders_list(message: Message, state: FSMContext, db: Database) -> None:
    await state.clear()
    orders = db.open_orders()
    if not orders:
        await message.answer("Ochiq buyurtma yo'q.")
        return
    for order in orders[:PAGE]:
        sent = await message.answer(texts.order_card(order), reply_markup=kb.order_actions(order))
        db.add_relay(sent.chat.id, sent.message_id, order["user_id"], f"o{order['id']}")
    if len(orders) > PAGE:
        await message.answer(f"Yana {len(orders) - PAGE} ta bor. Bularni yopsangiz, qolganlari ko'rinadi.")


ORDER_ERRORS = {
    "no_stock": "Qoldiq 0. Avval /mahsulotlar orqali qoldiqni yangilang.",
    "closed": "Bu buyurtma holati allaqachon o'zgargan. /buyurtmalar ni bosing.",
}


@router.callback_query(kb.OrderCb.filter(F.action == "confirm"))
@flags.right("orders")
async def order_confirm(
    call: CallbackQuery, callback_data: kb.OrderCb, db: Database, bot: Bot, config: Config
) -> None:
    result = db.confirm_order(callback_data.id)
    if result != "ok":
        await call.answer(ORDER_ERRORS[result], show_alert=True)
        return
    await call.answer("Tasdiqlandi")
    order = db.get_order(callback_data.id)
    await replace_buttons(call, kb.order_actions(order))
    text = f"✅ Buyurtma {texts.order_line(order)}\nMahsulot xaridorga ajratildi, qoldiq bittaga kamaydi."
    if await deals.tell_confirmed(bot, db, order):
        text += "\nXaridorga xabar yuborildi."
    else:
        text += "\n⚠️ Xaridorga xabar yetib bormadi, unga telefon qiling."
    if deals.location_missing(db, order):
        text += ("\n⚠️ Lokatsiya kiritilmagan, xaridorga yuborilmadi. Uni /sozlamalar da belgilang,"
                 " bu xaridorga esa buyurtma xabariga reply qilib yuboring.")
    await call.message.answer(text)
    await staff.order_changed(bot, db, config, order, "confirm", call.from_user, in_bot=True)


@router.callback_query(kb.OrderCb.filter(F.action == "sold"))
@flags.right("orders")
async def order_sold(
    call: CallbackQuery, callback_data: kb.OrderCb, db: Database, bot: Bot, config: Config
) -> None:
    result = db.sell_order(callback_data.id)
    if result != "ok":
        await call.answer(ORDER_ERRORS[result], show_alert=True)
        return
    await call.answer("Sotildi")
    await replace_buttons(call)
    order = db.get_order(callback_data.id)
    await call.message.answer(
        f"Buyurtma {texts.order_line(order)}\n{sold_text(db, order['product_id'])}",
        reply_markup=kb.order_actions(order),
    )
    await staff.order_changed(bot, db, config, order, "sold", call.from_user, in_bot=True)


@router.callback_query(kb.OrderCb.filter(F.action == "undo"))
@flags.right("orders")
async def order_undo(
    call: CallbackQuery, callback_data: kb.OrderCb, db: Database, bot: Bot, config: Config
) -> None:
    previous = db.cancel_deal(callback_data.id)
    if not previous:
        await call.answer(ORDER_ERRORS["closed"], show_alert=True)
        return
    await call.answer("Bekor qilindi")
    await replace_buttons(call)
    order = db.get_order(callback_data.id)
    product = db.get_product(order["product_id"])
    text = f"↩️ Buyurtma #{order['id']} bekor qilindi, mahsulot qoldiqqa qaytarildi."
    if product:
        text += f"\n{texts.quote(product['name'])}. Qoldiq: {product['stock']} dona."
    if previous == "confirmed":  # xaridorga "olib ketishingiz mumkin" deyilgan edi
        reached = await deals.tell_cancelled(bot, order)
        text += "\nXaridorga xabar berildi." if reached else "\n⚠️ Xaridorga xabar yetib bormadi."
    await call.message.answer(text)
    await staff.order_changed(bot, db, config, order, "undo", call.from_user, in_bot=True)


@router.callback_query(kb.OrderCb.filter(F.action == "reject"))
@flags.right("orders")
async def order_reject(
    call: CallbackQuery, callback_data: kb.OrderCb, db: Database, bot: Bot, config: Config
) -> None:
    if not db.reject_order(callback_data.id):
        await call.answer(ORDER_ERRORS["closed"], show_alert=True)
        return
    await call.answer("Rad etildi")
    await replace_buttons(call)
    order = db.get_order(callback_data.id)
    reached = await deals.tell_rejected(bot, order)
    result = f"Buyurtma #{order['id']} rad etildi, " + (
        "xaridorga xabar berildi." if reached else "lekin xaridorga xabar yetib bormadi.")
    await call.message.answer(result)
    await staff.order_changed(bot, db, config, order, "reject", call.from_user, in_bot=True)


@router.message(Command("zaxira"))
@flags.right("backup")
async def backup_now(message: Message, bot: Bot, db: Database, config: Config) -> None:
    await send_backup(bot, db, config, datetime.now(TASHKENT), message.chat.id)
    if message.from_user.id != config.owner_id:
        try:
            await bot.send_message(config.owner_id, f"🗄 {texts.quote(message.from_user.full_name)} zaxira nusxa oldi.")
        except TelegramAPIError:
            log.warning("Zaxira nusxa olingani haqida egasiga xabar bormadi")


# --- sozlamalar ---

@router.message(Command("sozlamalar"))
@flags.right("settings")
async def settings(message: Message, state: FSMContext, db: Database) -> None:
    await state.clear()
    await message.answer(
        settings_text(db) + "\n\nQaysi birini o'zgartiramiz?", reply_markup=kb.settings()
    )


def settings_text(db: Database) -> str:
    values = db.get_settings()
    location = "belgilangan" if texts.LOCATION in values else "belgilanmagan"
    channel = texts.parse_channel(values)
    return (f"{texts.terms_text(values)}\n<b>📍 Lokatsiya:</b> {location}"
            f"\n<b>📢 Kanal:</b> {texts.quote(channel[1]) if channel else 'ulanmagan'}")


@router.callback_query(kb.SettingCb.filter(F.key == texts.CHANNEL))
@flags.right("settings")
async def channel_choose(call: CallbackQuery, state: FSMContext) -> None:
    await call.answer()
    await state.set_state(Setting.channel)
    await call.message.answer(
        "Avval botni kanalga administrator qilib, «Post Messages» huquqini bering."
        " Keyin kanal nomini yozing, masalan @kanal, yoki kanaldan istalgan xabarni shu yerga forward qiling.",
        reply_markup=kb.setting_input(texts.CHANNEL),
    )


@router.message(Setting.channel, ~F.text.startswith("/"))
@flags.right("settings")
async def channel_save(message: Message, state: FSMContext, db: Database, bot: Bot, config: Config) -> None:
    origin = message.forward_origin
    match = re.fullmatch(r"(?:https?://)?(?:t\.me/|@)(\w{4,32})/?", (message.text or "").strip())
    if isinstance(origin, MessageOriginChannel):
        target = origin.chat.id
    elif match:
        target = f"@{match.group(1)}"
    else:
        await message.answer("Kanal nomini @kanal ko'rinishida yozing yoki undan xabar forward qiling.")
        return
    try:
        chat = await bot.get_chat(target)
    except TelegramAPIError:
        await message.answer("Bunday kanal topilmadi yoki bot unga qo'shilmagan.")
        return
    problem = "Bu kanal emas." if chat.type != "channel" else await channel_problem(bot, config.owner_id, chat.id)
    if problem:
        await message.answer(problem)
        return
    save_channel(db, chat)
    await state.clear()
    await message.answer("✅ Saqlandi. Tasdiqlangan videolar shu kanalga chiqadi.\n\n" + settings_text(db),
                         reply_markup=kb.settings())


@router.callback_query(kb.SettingCb.filter(F.key == texts.LOCATION))
@flags.right("settings")
async def location_choose(call: CallbackQuery, state: FSMContext) -> None:
    await call.answer()
    await state.set_state(Setting.location)
    await call.message.answer(
        "Rasta lokatsiyasini yuboring: 📎 → Location (Lokatsiya) → rasta joyini tanlang."
        " Telegram telefon ilovasida qulayroq.",
        reply_markup=kb.setting_input(texts.LOCATION),
    )


@router.message(Setting.location, F.location)
@flags.right("settings")
async def location_save(message: Message, state: FSMContext, db: Database) -> None:
    db.set_setting(texts.LOCATION, f"{message.location.latitude},{message.location.longitude}")
    await state.clear()
    await message.answer("✅ Saqlandi.\n\n" + settings_text(db), reply_markup=kb.settings())


@router.message(Setting.location, ~F.text.startswith("/"))
@flags.right("settings")
async def location_needed(message: Message) -> None:
    await message.answer("Matn emas, Telegram lokatsiyasini yuboring. To'xtatish uchun: /bekor")


@router.callback_query(kb.SettingCb.filter(F.key.in_(texts.SETTINGS)))
@flags.right("settings")
async def setting_choose(call: CallbackQuery, callback_data: kb.SettingCb, state: FSMContext) -> None:
    await call.answer()
    await state.set_state(Setting.value)
    await state.set_data({"key": callback_data.key})
    await call.message.answer(
        f"{texts.SETTINGS[callback_data.key]}: xaridorga ko'rinadigan matnni yozing.",
        reply_markup=kb.setting_input(callback_data.key),
    )


@router.callback_query(kb.SettingClearCb.filter(F.key.in_(SETTING_KEYS)))
@flags.right("settings")
async def setting_clear(call: CallbackQuery, callback_data: kb.SettingClearCb, state: FSMContext, db: Database) -> None:
    await state.clear()
    db.set_setting(callback_data.key, None)
    await call.answer("Bo'shatildi")
    await call.message.answer(settings_text(db), reply_markup=kb.settings())


@router.message(Setting.value, ~F.text.startswith("/"))
@flags.right("settings")
async def setting_save(message: Message, state: FSMContext, db: Database) -> None:
    value = (message.text or "").strip()
    if not 1 <= len(value) <= 500:
        await message.answer("Matn 1 dan 500 belgigacha bo'lsin.")
        return
    db.set_setting((await state.get_data())["key"], value)
    await state.clear()
    await message.answer("✅ Saqlandi.\n\n" + settings_text(db), reply_markup=kb.settings())


@router.message(StateFilter(None, Draft, Setting), ~Command("xaridor", "start"))
@flags.right("any")
async def hint(message: Message, rights: set[str]) -> None:
    await message.answer(staff.help_text(rights))
