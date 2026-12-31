from aiogram.exceptions import TelegramAPIError, TelegramBadRequest
from aiogram.types import CallbackQuery, InlineKeyboardMarkup, Message


async def replace_buttons(call: CallbackQuery, markup: InlineKeyboardMarkup | None = None) -> None:
    """Xabar tugmalarini almashtiradi. Eski xabarni Telegram tahrirlashga bermasa, jim o'tadi."""
    if not isinstance(call.message, Message):
        return
    try:
        await call.message.edit_reply_markup(reply_markup=markup)
    except TelegramBadRequest:
        pass


async def remove_message(call: CallbackQuery) -> None:
    """Keraksiz menyuni o'chiradi, bo'lmasa tugmalarini olib tashlaydi."""
    if not isinstance(call.message, Message):
        return
    try:
        await call.message.delete()
    except TelegramAPIError:
        await replace_buttons(call)
