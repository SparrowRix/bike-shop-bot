"""Navbatdagi videolarni birma-bir tahlil qilib, sotuvchiga tasdiqlash kartalarini yuboradi."""

import asyncio
import logging
import time

import aiohttp
from aiogram import Bot
from aiogram.exceptions import TelegramAPIError, TelegramBadRequest
from aiogram.types import InlineKeyboardMarkup

from bot import keyboards as kb
from bot import staff, texts
from bot.config import Config
from bot.db import Database
from bot.gemini import Gemini, GeminiError, GeminiRetry
from bot.publish import publish_notice

log = logging.getLogger(__name__)
IDLE_SECONDS = 3
RETRY_FIRST, RETRY_MAX = 60, 3600
GIVE_UP_AFTER = 36 * 3600  # kunlik bepul limit yangilanishiga yetadi


class VideoWorker:
    def __init__(self, bot: Bot, db: Database, config: Config, gemini: Gemini):
        self.bot, self.db, self.config, self.gemini = bot, db, config, gemini

    async def run(self) -> None:
        while True:
            busy = False
            try:
                busy = await self.tick()
            except Exception:
                log.exception("Video navbatida kutilmagan xato")
            if not busy:
                await asyncio.sleep(IDLE_SECONDS)

    async def tick(self) -> bool:
        await self.send_cards()
        video = self.db.next_video(time.time())
        if not video:
            return False
        try:
            data = await self.download(video["file_id"])
            products = await self.gemini.analyze(data, video["mime_type"], video["caption"])
        except TelegramBadRequest as error:
            await self.give_up(video, f"Telegram videoni bermadi: {error.message}")
        except GeminiError as error:
            await self.give_up(video, str(error))
        except (GeminiRetry, TelegramAPIError, aiohttp.ClientError, asyncio.TimeoutError) as error:
            log.warning("Video #%s keyinroq qayta uriniladi: %s", video["id"], error)
            await self.retry(video)
        except Exception:
            log.exception("Video #%s tahlilida kutilmagan xato", video["id"])
            await self.give_up(video, "kutilmagan xato")
        else:
            await self.finish(video, products)
        return True

    async def download(self, file_id: str) -> bytes:
        # O'z serverimiz faylni shu so'rov paytida yuklaydi, katta video uchun vaqt kerak.
        file = await self.bot.get_file(file_id, request_timeout=300)
        buffer = await self.bot.download_file(file.file_path, timeout=120)
        return buffer.read()

    async def finish(self, video: dict, products: list[dict]) -> None:
        for product in products:
            product["video_url"] = video["video_url"]
        if not self.db.finish_video(video["id"], products):
            return  # sotuvchi bu orada qo'lda kiritishni tanlagan
        if products:
            await self.send_cards()
        else:
            await self.notify(video, "Videoda sotiladigan mahsulot topilmadi.")

    async def retry(self, video: dict) -> None:
        now = time.time()
        if now - video["created_at"] > GIVE_UP_AFTER:
            await self.give_up(video, "servis uzoq vaqt javob bermadi")
            return
        delay = min(RETRY_FIRST * 2 ** video["attempts"], RETRY_MAX)
        if self.db.delay_video(video["id"], now + delay) and video["attempts"] == 0:
            await self.notify(
                video, "Tahlil servisi hozir band yoki bepul limit tugagan. Video navbatda, o'zim qayta urinaman."
            )

    async def give_up(self, video: dict, reason: str) -> None:
        if self.db.fail_video(video["id"]):
            await self.notify(video, f"Videoni tahlil qilib bo'lmadi: {texts.quote(reason)}.")

    async def send(self, video: dict, text: str, markup: InlineKeyboardMarkup) -> bool:
        """Videoni yuborgan sotuvchiga yozadi. Unga bormasa yoki huquqi olingan bo'lsa, egasiga."""
        sellers = staff.team(self.db, self.config, "products")
        for chat_id in dict.fromkeys([c for c in sellers if c == video["added_by"]] + [self.config.owner_id]):
            try:
                await self.bot.send_message(chat_id, text, reply_markup=markup)
                return True
            except TelegramAPIError:
                log.warning("Video #%s haqida sotuvchiga xabar bormadi", video["id"])
        return False

    async def notify(self, video: dict, text: str) -> None:
        await self.send(video, texts.with_video(text, video["video_url"]), kb.manual_entry(video["id"]))

    async def send_cards(self) -> None:
        """Yuborilmagan kartalar bazada qoladi va keyingi safar yana uriniladi."""
        for draft in self.db.unsent_drafts():
            text = texts.draft_card(draft["data"]) + publish_notice(self.db, draft["video_id"])
            if not await self.send(self.db.get_video(draft["video_id"]), text, kb.video_draft(draft["id"])):
                log.warning("Tasdiqlash kartasi #%s yuborilmadi, qayta uriniladi", draft["id"])
                return
            self.db.mark_draft_sent(draft["id"])
