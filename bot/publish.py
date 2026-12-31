"""Tasdiqlangan videoni mahsulot ma'lumoti va buyurtma tugmasi bilan rasta kanaliga chiqaradi."""

import logging
from collections.abc import Awaitable, Callable

from aiogram import Bot
from aiogram.exceptions import TelegramAPIError
from aiogram.types import ChatMemberAdministrator, ChatMemberOwner, Message, ReplyParameters

from bot import keyboards as kb
from bot import texts
from bot.db import Database

log = logging.getLogger(__name__)
CAPTION_LIMIT = 1024


async def channel_problem(bot: Bot, owner_id: int, chat_id: int) -> str | None:
    """Kanalga post chiqarib bo'lmasa, sababini qaytaradi."""
    try:
        me = await bot.get_chat_member(chat_id, bot.id)
        owner = await bot.get_chat_member(chat_id, owner_id)
    except TelegramAPIError:
        return "Bot bu kanalda administrator emas. Avval uni administrator qiling."
    if not isinstance(me, ChatMemberAdministrator):
        return "Bot bu kanalda administrator emas. Avval uni administrator qiling."
    if not me.can_post_messages:
        return "Botga kanalda «Post Messages» (xabar joylash) huquqini bering."
    if not isinstance(owner, (ChatMemberOwner, ChatMemberAdministrator)):
        return "Rasta egasi bu kanalda administrator emas."
    return None


def target_channel(db: Database, video_id: int | None) -> tuple[int, str] | None:
    """Video chiqadigan kanal. Kanalning o'zidan olingan video qayta chiqarilmaydi."""
    channel = texts.parse_channel(db.get_settings())
    video = db.get_video(video_id) if video_id else None
    if not channel or not video or video["published"] or video["source_chat_id"] == channel[0]:
        return None
    return channel


def publish_notice(db: Database, video_id: int | None) -> str:
    channel = target_channel(db, video_id)
    if not channel:
        return ""
    cards = db.count_open_cards(video_id)
    if cards > 1:
        return (f"\n\n📢 Bu videoda yana {cards - 1} ta karta bor. Hammasini tasdiqlab yoki bekor qilib bo'lgach,"
                f" video {texts.quote(channel[1])} kanaliga bitta post bo'lib chiqadi.")
    return f"\n\n📢 Tasdiqlasangiz, video {texts.quote(channel[1])} kanaliga ham chiqadi."


async def publish_video(
    bot: Bot, db: Database, video_id: int | None, answer: Callable[..., Awaitable], now: bool = False
) -> None:
    """Videoning hamma kartalari yopilgach, uni bitta post qilib chiqaradi va natijani sotuvchiga yozadi."""
    channel = target_channel(db, video_id)
    if not channel:
        return
    chat_id, name = channel
    products = db.video_products(video_id)
    if not db.claim_publication(video_id, now):
        waiting = db.count_open_cards(video_id)
        if products and waiting:
            await answer(
                f"⏳ Video hali {texts.quote(name)} kanaliga chiqmadi: {len(products)} ta mahsuloti tayyor,"
                f" yana {waiting} ta karta tasdiq kutyapti. Hammasi yopilgach, o'zim chiqaraman.",
                reply_markup=kb.publish_now(video_id),
            )
        return
    try:
        post = await send_post(bot, chat_id, db.get_video(video_id), products)
    except TelegramAPIError as error:
        db.release_publication(video_id)
        log.warning("Video #%s kanalga chiqmadi: %s", video_id, error)
        await answer(
            f"⚠️ Mahsulot katalogda, lekin video {texts.quote(name)} kanaliga chiqmadi."
            " Bot kanalda administrator ekanini va post joylash huquqini tekshiring.",
            reply_markup=kb.publish_again(video_id),
        )
        return
    text = f"📢 Video {texts.quote(name)} kanaliga chiqdi."
    if post.chat.username:
        link = f"https://t.me/{post.chat.username}/{post.message_id}"
        db.set_video_link([product["id"] for product in products], link)
        text = texts.with_video(text, link)
    await answer(text)


async def send_post(bot: Bot, chat_id: int, video: dict, products: list[dict]) -> Message:
    text = texts.channel_post(products)
    markup = kb.order_links((await bot.me()).username, products)
    # Dumaloq videoga matn yozib bo'lmaydi, uzun matn esa video tagiga sig'maydi.
    separate = video["kind"] == "video_note" or len(text) > CAPTION_LIMIT
    under = {} if separate else {"caption": text, "reply_markup": markup}
    if video["kind"] == "video_note":
        post = await bot.send_video_note(chat_id, video["file_id"])
    elif video["kind"] == "document":
        post = await bot.send_document(chat_id, video["file_id"], **under)
    else:
        post = await bot.send_video(chat_id, video["file_id"], **under)
    if separate:
        try:
            await bot.send_message(
                chat_id, text, reply_markup=markup, reply_parameters=ReplyParameters(message_id=post.message_id)
            )
        except TelegramAPIError:
            await bot.delete_message(chat_id, post.message_id)  # ma'lumotsiz video kanalda qolmasin
            raise
    return post
