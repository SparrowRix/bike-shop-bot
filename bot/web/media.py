"""Mahsulot videosi va rasmini Telegramdan bir marta yuklab, diskda saqlaydi."""

import asyncio
import re
from collections import defaultdict
from pathlib import Path

from aiogram import Bot


class MediaCache:
    def __init__(self, bot: Bot, folder: Path):
        self.bot, self.folder = bot, folder
        self.folder.mkdir(parents=True, exist_ok=True)
        self.locks: dict[str, asyncio.Lock] = defaultdict(asyncio.Lock)

    def path(self, video: dict, kind: str) -> Path:
        name = re.sub(r"[^\w-]", "_", video["unique_id"])
        return self.folder / (f"{name}.mp4" if kind == "video" else f"{name}.jpg")

    async def get(self, video: dict, kind: str) -> Path:
        path = self.path(video, kind)
        async with self.locks[path.name]:  # bir vaqtda ochgan xaridorlar uchun bitta yuklash
            if not path.exists():
                file_id = video["file_id"] if kind == "video" else video["thumb_id"]
                file = await self.bot.get_file(file_id, request_timeout=300)
                part = path.with_suffix(".part")
                try:
                    await self.bot.download_file(file.file_path, destination=part, timeout=120)
                    part.replace(path)
                finally:
                    part.unlink(missing_ok=True)
        return path

    def clean(self, videos: list[dict]) -> None:
        """Katalogdan chiqqan mahsulotlarning fayllarini o'chiradi."""
        keep = {self.path(video, kind).name for video in videos for kind in ("video", "thumb")}
        for file in self.folder.iterdir():
            if file.is_file() and file.name not in keep:
                file.unlink()
