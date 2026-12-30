from aiogram.exceptions import TelegramBadRequest
from aiogram.types import CallbackQuery, InlineKeyboardMarkup, Message


async def replace_buttons(call: CallbackQuery, markup: InlineKeyboardMarkup | None = None) -> None:
    """Xabar tugmalarini almashtiradi. Eski xabarni Telegram tahrirlashga bermasa, jim o'tadi."""
    if not isinstance(call.message, Message):
        return
    try:
        await call.message.edit_reply_markup(reply_markup=markup)
    except TelegramBadRequest:
        pass
