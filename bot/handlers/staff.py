"""Sotuvchilarni qo'shish va imkoniyatlarini belgilash. Faqat rasta egasi uchun, havolani ochishdan tashqari."""

import logging
import time

from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramAPIError
from aiogram.filters import Command, CommandObject, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from bot import keyboards as kb
from bot import staff, texts
from bot.config import Config
from bot.db import Database
from bot.handlers.common import replace_buttons

log = logging.getLogger(__name__)
join_router = Router(name="join")
router = Router(name="staff")


async def only_owner(event: Message | CallbackQuery, config: Config) -> bool:
    return event.from_user is not None and event.from_user.id == config.owner_id


router.message.filter(only_owner)
router.callback_query.filter(only_owner)


@join_router.message(CommandStart(deep_link=True, magic=F.args.regexp(r"^s_[\w-]{22}$")))
async def join(message: Message, command: CommandObject, state: FSMContext, db: Database, bot: Bot,
               config: Config) -> None:
    """Taklif havolasi ochildi. Egasi tasdiqlamaguncha odam hech qanday huquq olmaydi."""
    user = message.from_user
    if user.id == config.owner_id:
        await message.answer("Bu havolani o'zingiz ochmang, yangi sotuvchiga yuboring.")
        return
    if staff.rights_of(db, config, user.id) is not None:
        await message.answer("Siz allaqachon sotuvchisiz. /start")
        return
    if not db.use_invite(command.args[2:], time.time(), staff.INVITE_SECONDS):
        await message.answer("Havola eskirgan yoki ishlatilgan. Rasta egasidan yangisini so'rang.")
        return
    await state.clear()
    db.request_seller(user.id, user.full_name, user.username)
    await message.answer("So'rovingiz rasta egasiga yuborildi. U tasdiqlasa, shu yerga xabar keladi.")
    try:
        await bot.send_message(
            config.owner_id, f"👤 {seller_name(db.get_seller(user.id))} sotuvchi bo'lmoqchi. Uni taniysizmi?",
            reply_markup=kb.join_request(user.id))
    except TelegramAPIError:
        log.exception("Yangi sotuvchi so'rovi egasiga bormadi")


def seller_name(seller: dict) -> str:
    username = f" (@{texts.quote(seller['username'])})" if seller["username"] else ""
    return f"<b>{texts.quote(seller['name'])}</b>{username}"


def seller_card(seller: dict) -> str:
    return (f"👤 {seller_name(seller)}\n\nImkoniyatini yoqish yoki o'chirish uchun bosing."
            "\nZaxira nusxada hamma xaridorlarning telefoni bor.")


@router.message(Command("sotuvchilar"))
async def sellers(message: Message, state: FSMContext, db: Database) -> None:
    await state.clear()
    found = db.list_sellers()
    text = "Sotuvchini tanlang:" if found else "Hozircha faqat o'zingiz sotuvchisiz."
    await message.answer(text, reply_markup=kb.sellers(found))


@router.callback_query(kb.InviteCb.filter())
async def invite(call: CallbackQuery, db: Database, bot: Bot) -> None:
    await call.answer()
    link = await staff.invite(bot, db)
    await call.message.answer(
        f"Bu havolani yangi sotuvchiga yuboring:\n{link}\n\n"
        "U 24 soat amal qiladi va bir marta ishlaydi. Sotuvchi ochgach, sizdan tasdiq so'rayman.",
        reply_markup=kb.share(link))


@router.callback_query(kb.TeamCb.filter())
async def seller_action(call: CallbackQuery, callback_data: kb.TeamCb, db: Database, bot: Bot,
                        config: Config) -> None:
    seller, action = db.get_seller(callback_data.id), callback_data.action
    if not seller:
        await call.answer("Bu odam ro'yxatda yo'q.", show_alert=True)
        return
    if action == "right":
        on = callback_data.right not in seller["rights"]
        seller = await staff.set_right(bot, db, config, seller["user_id"], callback_data.right, on)
        if not seller:
            await call.answer("Avval sotuvchini tasdiqlang.", show_alert=True)
            return
        await call.answer("Yoqildi" if on else "O'chirildi")
        await replace_buttons(call, kb.seller_rights(seller, staff.RIGHTS))
    elif action == "approve":
        seller = await staff.approve(bot, db, config, seller["user_id"])
        if not seller:
            await call.answer("U allaqachon sotuvchi.", show_alert=True)
            return
        await call.answer("Qo'shildi")
        await replace_buttons(call)
        await call.message.answer("✅ Qo'shildi. " + seller_card(seller),
                                  reply_markup=kb.seller_rights(seller, staff.RIGHTS))
    elif action == "remove":
        await call.answer()
        await call.message.answer(f"{seller_name(seller)} sotuvchilikdan olib tashlansinmi?",
                                  reply_markup=kb.confirm_remove(seller["user_id"]))
    elif action == "remove_ok":
        await staff.remove(bot, db, seller["user_id"])
        await call.answer("Olib tashlandi")
        await replace_buttons(call)
        await call.message.answer(f"{seller_name(seller)} endi sotuvchi emas.")
    elif seller["status"] == "pending":
        await call.answer()
        await call.message.answer(f"👤 {seller_name(seller)} tasdiq kutyapti.",
                                  reply_markup=kb.join_request(seller["user_id"]))
    else:
        await call.answer()
        await call.message.answer(seller_card(seller), reply_markup=kb.seller_rights(seller, staff.RIGHTS))
