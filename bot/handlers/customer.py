import logging

from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramAPIError
from aiogram.filters import Command, CommandObject, CommandStart, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message, ReplyKeyboardRemove, User

from bot import keyboards as kb
from bot import texts
from bot.catalog import SECTIONS, TYPES, parse_height, parse_phone
from bot.config import Config
from bot.db import Database
from bot.handlers.common import replace_buttons

log = logging.getLogger(__name__)
router = Router(name="customer")


async def count_visit(handler, event: Message | CallbackQuery, data: dict):
    if event.from_user and event.from_user.id != data["config"].owner_id:
        data["db"].add_visit(event.from_user.id)
    return await handler(event, data)


router.message.middleware(count_visit)
router.callback_query.middleware(count_visit)
PAGE = 5


class Browse(StatesGroup):
    height = State()


class Order(StatesGroup):
    delivery = State()
    name = State()
    phone = State()


HOME_TEXT = "Assalomu alaykum! Bu AKAMANAVELIK do'konining yordamchi boti.\nSizga nima kerak?"


@router.message(CommandStart(deep_link=True, magic=F.args.regexp(r"^p\d{1,12}$")))
async def start_from_channel(
    message: Message, command: CommandObject, state: FSMContext, db: Database, config: Config
) -> None:
    """Kanal postidagi tugma: xaridor darrov o'sha mahsulotni ko'radi."""
    await state.clear()
    product = db.get_product(int(command.args[1:]))
    if not product:
        await message.answer("Bu mahsulot endi sotuvda yo'q. Boshqasini tanlang:",
                             reply_markup=kb.home(config.webapp_url))
        return
    if message.from_user.id != config.owner_id:
        db.add_visit(message.from_user.id, product["id"])
    await message.answer(texts.product_card(product), reply_markup=kb.pick(product, 0, config.webapp_url))
    await message.answer("Savolingiz bo'lsa, shu yerga yozing.", reply_markup=kb.after_results(None))


@router.message(CommandStart())
@router.message(Command("xaridor"))
async def start(message: Message, state: FSMContext, config: Config) -> None:
    await state.clear()
    await message.answer(HOME_TEXT, reply_markup=kb.home(config.webapp_url))


@router.message(Command("bekor"))
async def cancel(message: Message, state: FSMContext) -> None:
    await state.clear()
    await message.answer("Bekor qilindi.", reply_markup=ReplyKeyboardRemove())
    await message.answer("Sizga nima kerak?", reply_markup=kb.home())


@router.callback_query(kb.MenuCb.filter(F.action == "home"))
async def home(call: CallbackQuery, state: FSMContext, config: Config) -> None:
    await state.clear()
    await call.answer()
    await call.message.answer("Sizga nima kerak?", reply_markup=kb.home(config.webapp_url))


@router.callback_query(kb.MenuCb.filter(F.action == "terms"))
async def terms(call: CallbackQuery, db: Database) -> None:
    await call.answer()
    await call.message.answer(texts.terms_text(db.get_settings()))


# --- tanlash ---

@router.callback_query(kb.SectionCb.filter(F.section.in_(SECTIONS)))
async def choose_section(call: CallbackQuery, callback_data: kb.SectionCb, state: FSMContext, db: Database) -> None:
    await state.clear()
    await call.answer()
    section = callback_data.section
    if section == "bike":
        keys = ["track", "road"]
    else:
        used = db.used_types(section)
        keys = [key for key in TYPES[section] if key in used]
    await call.message.answer("Qaysi turi kerak?", reply_markup=kb.types(section, keys))


@router.callback_query(kb.TypeCb.filter(F.section.in_(SECTIONS)))
async def choose_type(call: CallbackQuery, callback_data: kb.TypeCb, state: FSMContext, db: Database) -> None:
    await state.clear()
    await call.answer()
    if callback_data.section == "bike":
        await state.set_state(Browse.height)
        await state.update_data(type=callback_data.type)
        await call.message.answer("Bo'yingiz necha santimetr? Masalan: 172")
        return
    await show_results(call.message, db, callback_data.section, callback_data.type, 0, 0)


@router.message(Browse.height)
async def enter_height(message: Message, state: FSMContext, db: Database) -> None:
    try:
        height = parse_height(message.text or "")
    except ValueError as error:
        await message.answer(str(error))
        return
    data = await state.get_data()
    await state.clear()
    await show_results(message, db, "bike", data["type"], height, 0)


@router.callback_query(kb.PageCb.filter(F.section.in_(SECTIONS)))
async def next_page(call: CallbackQuery, callback_data: kb.PageCb, db: Database) -> None:
    await call.answer()
    await replace_buttons(call)
    await show_results(
        call.message, db, callback_data.section, callback_data.type, callback_data.height, callback_data.offset
    )


async def show_results(message: Message, db: Database, section: str, type_: str, height: int, offset: int) -> None:
    wanted_type = None if type_ == kb.ANY else type_
    found = db.find_products(section, wanted_type, height or None, PAGE + 1, offset)
    if not found:
        text = "Hozircha mos mahsulot yo'q. Savolingizni shu yerga yozsangiz, sotuvchiga yuboraman."
        await message.answer(text, reply_markup=kb.after_results(None))
        return
    for product in found[:PAGE]:
        await message.answer(texts.product_card(product), reply_markup=kb.pick(product, height))
    more = None
    if len(found) > PAGE:
        more = kb.PageCb(section=section, type=type_, height=height, offset=offset + PAGE)
    await message.answer(
        "Yoqqanini tanlang. Savolingiz bo'lsa, shu yerga yozing.", reply_markup=kb.after_results(more)
    )


# --- buyurtma ---

@router.callback_query(kb.PickCb.filter())
async def pick_product(call: CallbackQuery, callback_data: kb.PickCb, state: FSMContext, db: Database) -> None:
    product = db.get_product(callback_data.product)
    if not product:
        await call.answer("Bu mahsulot endi sotuvda yo'q.", show_alert=True)
        return
    if any(order["user_id"] == call.from_user.id for order in db.open_orders(product["id"])):
        await call.answer("Bu mahsulotga buyurtmangiz bor. Sotuvchi siz bilan bog'lanadi.", show_alert=True)
        return
    await call.answer()
    await state.clear()
    await state.set_state(Order.delivery)
    await state.update_data(product=product["id"], height=callback_data.height)
    delivery_terms = texts.quote(db.get_settings().get("delivery", texts.SELLER_TELLS))
    await call.message.answer(
        f"<b>{texts.quote(product['name'])}</b>\nYetkazish sharti: {delivery_terms}\n\nQanday olasiz?",
        reply_markup=kb.delivery(),
    )


@router.callback_query(Order.delivery, kb.DeliveryCb.filter(F.kind.in_(texts.DELIVERY)))
async def choose_delivery(call: CallbackQuery, callback_data: kb.DeliveryCb, state: FSMContext) -> None:
    await call.answer()
    await state.update_data(delivery=callback_data.kind)
    await state.set_state(Order.name)
    await call.message.answer("Ismingizni yozing. To'xtatish uchun: /bekor")


@router.message(Order.delivery)
async def delivery_needs_button(message: Message) -> None:
    await message.answer("Olish usulini tugmadan tanlang. To'xtatish uchun: /bekor", reply_markup=kb.delivery())


@router.message(Order.name)
async def enter_name(message: Message, state: FSMContext) -> None:
    name = (message.text or "").strip()
    if not 2 <= len(name) <= 60:
        await message.answer("Ismingizni matn bilan yozing.")
        return
    await state.update_data(name=name)
    await state.set_state(Order.phone)
    await message.answer(
        "Telefon raqamingizni yozing yoki pastdagi tugmani bosing. Raqamni faqat sotuvchi ko'radi.",
        reply_markup=kb.phone(),
    )


@router.message(Order.phone)
async def enter_phone(message: Message, state: FSMContext, db: Database, bot: Bot, config: Config) -> None:
    try:
        phone = parse_phone(message.contact.phone_number if message.contact else message.text or "")
    except ValueError as error:
        await message.answer(str(error))
        return
    data = await state.get_data()
    await state.clear()
    product = db.get_product(data["product"])
    if not product:
        await message.answer("Afsus, bu mahsulot endi sotuvda yo'q.", reply_markup=ReplyKeyboardRemove())
        return
    order = db.add_order(
        user_id=message.from_user.id, username=message.from_user.username, name=data["name"], phone=phone,
        product=product, height=data["height"] or None, delivery=data["delivery"],
    )
    await notify_order(bot, config.owner_id, db, order)
    kind = "Oldindan buyurtmangiz" if order["preorder"] else "Buyurtmangiz"
    await message.answer(
        f"✅ {kind} qabul qilindi, raqami #{order['id']}. Sotuvchi siz bilan bog'lanadi.",
        reply_markup=ReplyKeyboardRemove(),
    )


async def notify_order(bot: Bot, owner_id: int, db: Database, order: dict) -> None:
    text = texts.order_card(order)
    others = [o for o in db.open_orders(order["product_id"]) if o["id"] != order["id"]]
    if others:
        listed = "\n".join(texts.order_line(o) for o in others[:10])
        text += f"\n\n⚠️ Bu mahsulotga yana {len(others)} ta ochiq buyurtma bor:\n{listed}\nKimga sotishni o'zingiz tanlaysiz."
    text += "\n\nXaridorga yozish uchun shu xabarga reply qiling."
    try:
        sent = await bot.send_message(owner_id, text, reply_markup=kb.order_actions(order))
        db.add_relay(sent.message_id, order["user_id"])
    except TelegramAPIError:
        # Buyurtma bazada saqlangan, sotuvchi uni /buyurtmalar orqali ko'radi.
        log.exception("Buyurtma #%s haqida sotuvchiga xabar bormadi", order["id"])


# --- savollar ---

async def relay_question(bot: Bot, owner_id: int, db: Database, user: User, message_id: int) -> bool:
    username = f" (@{texts.quote(user.username)})" if user.username else ""
    header = f"❓ Savol: {texts.quote(user.full_name)}{username}\nJavob berish uchun reply qiling."
    try:
        intro = await bot.send_message(owner_id, header)
        db.add_relay(intro.message_id, user.id)
        copy = await bot.copy_message(owner_id, user.id, message_id)
        db.add_relay(copy.message_id, user.id)
    except TelegramAPIError:
        log.exception("Savol sotuvchiga yetib bormadi")
        return False
    return True


def relay_result(sent: bool) -> str:
    if sent:
        return "Savolingizni sotuvchiga yubordim, javobi shu yerga keladi."
    return "Savolni yuborib bo'lmadi. Birozdan keyin qayta yozing."


@router.callback_query(kb.MenuCb.filter(F.action == "ask"))
async def ask_seller(call: CallbackQuery, db: Database, bot: Bot, config: Config) -> None:
    question = getattr(call.message, "reply_to_message", None)
    if not question:
        await call.answer("Savolingizni qayta yozing.", show_alert=True)
        return
    await call.answer()
    await replace_buttons(call)
    sent = await relay_question(bot, config.owner_id, db, call.from_user, question.message_id)
    await call.message.answer(relay_result(sent))


@router.message(StateFilter(None), F.text.startswith("/"))
async def unknown_command(message: Message) -> None:
    await message.answer("Bunday buyruq yo'q.", reply_markup=kb.home())


@router.message(StateFilter(None))
async def question(message: Message, db: Database, bot: Bot, config: Config) -> None:
    key = texts.match_setting(message.text or "")
    answer = db.get_settings().get(key) if key else None
    if answer:
        await message.reply(
            f"<b>{texts.SETTINGS[key]}:</b> {texts.quote(answer)}", reply_markup=kb.ask_seller()
        )
        return
    sent = await relay_question(bot, config.owner_id, db, message.from_user, message.message_id)
    prefix = "Buni sotuvchi aytadi. " if key and sent else ""
    await message.answer(prefix + relay_result(sent))


@router.callback_query()
async def stale_button(call: CallbackQuery) -> None:
    await call.answer("Bu tugma eskirgan. /start ni bosing.", show_alert=True)
