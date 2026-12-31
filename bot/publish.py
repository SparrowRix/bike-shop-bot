"""Tasdiqlangan videoni mahsulot ma'lumoti va buyurtma tugmasi bilan rasta kanaliga chiqaradi."""

import asyncio
import logging
import tempfile
from collections.abc import Awaitable, Callable
from pathlib import Path

from aiogram import Bot
from aiogram.exceptions import (
    TelegramAPIError,
    TelegramBadRequest,
    TelegramForbiddenError,
    TelegramRetryAfter,
)
from aiogram.types import ChatMemberAdministrator, ChatMemberOwner, FSInputFile, Message, ReplyParameters
from aiohttp import ClientError
from av import FFmpegError

from bot import keyboards as kb
from bot import texts
from bot.db import Database
from bot.video import cut_clip

log = logging.getLogger(__name__)
CAPTION_LIMIT = 1024
REFRESH_SECONDS = 5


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
    if not channel or not video or video["source_chat_id"] == channel[0]:
        return None
    return channel


def publish_notice(db: Database, video_id: int | None) -> str:
    channel = target_channel(db, video_id)
    return f"\n\n📢 Tasdiqlasangiz, video {texts.quote(channel[1])} kanaliga ham chiqadi." if channel else ""


async def publish_video(bot: Bot, db: Database, video_id: int | None, answer: Callable[..., Awaitable]) -> None:
    """Videoning tasdiqlangan har bir mahsulotini alohida post qiladi va natijani sotuvchiga yozadi."""
    channel = target_channel(db, video_id)
    if not channel:
        return
    chat_id, name = channel
    video = db.get_video(video_id)
    for product in db.unpublished_products(video_id):
        if not db.claim_publication(product["id"]):
            continue
        title = texts.quote(product["name"])
        try:
            post, card = await send_post(bot, chat_id, video, product)
        except TelegramAPIError as error:
            db.release_publication(product["id"])
            log.warning("Mahsulot #%s kanalga chiqmadi: %s", product["id"], error)
            await answer(
                f"⚠️ «{title}» katalogda, lekin {texts.quote(name)} kanaliga chiqmadi."
                " Bot kanalda administrator ekanini va post joylash huquqini tekshiring.",
                reply_markup=kb.publish_again(video_id),
            )
            return
        db.save_post(product["id"], chat_id, card.message_id, card is not post, texts.channel_post(product))
        text = f"📢 «{title}» {texts.quote(name)} kanaliga chiqdi."
        if post.chat.username:
            link = f"https://t.me/{post.chat.username}/{post.message_id}"
            db.update_product(product["id"], {"video_url": link})
            text = texts.with_video(text, link)
        await answer(text)


async def make_clip(bot: Bot, video: dict, product: dict, folder: str) -> tuple[Path, dict] | None:
    """Bir nechta mahsulotli videodan shu mahsulot lavhasini kesadi. Kesib bo'lmasa, None: butun video chiqadi."""
    if product["clip_from"] is None or product["clip_to"] is None:
        return None
    source, clip = Path(folder) / "video", Path(folder) / f"{product['id']}.mp4"
    try:
        file = await bot.get_file(video["file_id"], request_timeout=300)
        await bot.download_file(file.file_path, destination=source, timeout=120)
        return clip, await asyncio.to_thread(cut_clip, source, clip, product["clip_from"], product["clip_to"])
    except (TelegramAPIError, ClientError, OSError, TimeoutError, ValueError, FFmpegError):
        log.exception("Mahsulot #%s lavhasi kesilmadi, butun video chiqadi", product["id"])
        return None


async def send_post(bot: Bot, chat_id: int, video: dict, product: dict) -> tuple[Message, Message]:
    """Video xabarini va mahsulot ma'lumoti yozilgan xabarni qaytaradi (odatda ikkalasi bitta)."""
    text = texts.channel_post(product)
    markup = kb.order_link((await bot.me()).username, product)
    # Dumaloq videoga matn yozib bo'lmaydi, uzun matn esa video tagiga sig'maydi.
    separate = video["kind"] == "video_note" or len(text) > CAPTION_LIMIT
    under = {} if separate else {"caption": text, "reply_markup": markup}
    with tempfile.TemporaryDirectory() as folder:
        clip = await make_clip(bot, video, product, folder)
        file = FSInputFile(clip[0]) if clip else video["file_id"]
        if video["kind"] == "video_note":
            post = await bot.send_video_note(chat_id, file, request_timeout=300)
        elif clip:
            post = await bot.send_video(chat_id, file, supports_streaming=True, request_timeout=300, **clip[1], **under)
        elif video["kind"] == "document":
            post = await bot.send_document(chat_id, file, **under)
        else:
            post = await bot.send_video(chat_id, file, **under)
    card = post
    if separate:
        try:
            card = await bot.send_message(
                chat_id, text, reply_markup=markup, reply_parameters=ReplyParameters(message_id=post.message_id)
            )
        except TelegramAPIError:
            await bot.delete_message(chat_id, post.message_id)  # ma'lumotsiz video kanalda qolmasin
            raise
    return post, card


async def refresh_posts(bot: Bot, db: Database) -> None:
    """Narxi, ma'lumoti yoki soni o'zgargan mahsulotlarning kanaldagi postini to'g'rilaydi."""
    for product in db.list_posts():
        text = texts.channel_post(product)
        if text == product["shown"]:
            continue
        chat_id, message_id = product["chat_id"], product["message_id"]
        place = {"chat_id": chat_id, "message_id": message_id,
                 "reply_markup": kb.order_link((await bot.me()).username, product)}
        try:
            if product["is_text"]:
                await bot.edit_message_text(text, **place)
            else:
                await bot.edit_message_caption(caption=text, **place)
        except (TelegramBadRequest, TelegramForbiddenError) as error:
            # Post o'chirilgan yoki allaqachon shunday: qayta urinish foyda bermaydi, keyingi o'zgarishda yana sinaladi.
            if "not modified" not in str(error):
                log.warning("Mahsulot #%s posti yangilanmadi: %s", product["id"], error)
        db.save_post(product["id"], chat_id, message_id, product["is_text"], text)


async def run_post_updates(bot: Bot, db: Database) -> None:
    while True:
        delay = REFRESH_SECONDS
        try:
            await refresh_posts(bot, db)
        except TelegramRetryAfter as error:
            delay = error.retry_after
        except TelegramAPIError as error:  # aloqa uzilgan: keyingi aylanishda qayta uriniladi
            log.warning("Kanal postlari yangilanmadi: %s", error)
            delay = 60
        except Exception:
            log.exception("Kanal postlarini yangilashda xato")
            delay = 60
        await asyncio.sleep(delay)
