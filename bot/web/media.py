"""Mahsulot videosini Telegramdan bir marta yuklab saqlaydi va undan muqova kadrini oladi."""

import asyncio
import re
from collections import defaultdict
from pathlib import Path

import av
from aiogram import Bot

from bot.video import cut_clip

COVER_SIZE = 400
DEFAULT_SECOND = 1.0  # sotuvchi odatda videoni mahsulotni to'liq ko'rsatib boshlaydi


def save_cover(video: Path, cover: Path, second: float) -> None:
    """Videoning shu soniyasidagi kadrni kvadrat qilib kesib saqlaydi."""
    with av.open(str(video)) as container:
        stream = container.streams.video[0]
        if container.duration:
            second = min(second, container.duration / av.time_base)
        container.seek(int(second * av.time_base))
        frame = None
        for frame in container.decode(stream):
            if frame.time is None or frame.time >= second:
                break
        if frame is None:
            raise ValueError("Videoda kadr topilmadi")
        image = frame.to_image()
        if frame.rotation:  # telefon videosi yonboshlab yozilgan bo'lishi mumkin
            image = image.rotate(frame.rotation, expand=True)
    side = min(image.size)
    left, top = (image.width - side) // 2, (image.height - side) // 2
    image = image.crop((left, top, left + side, top + side)).resize((COVER_SIZE, COVER_SIZE))
    image.save(cover, "JPEG", quality=85)


class MediaCache:
    def __init__(self, bot: Bot, folder: Path):
        self.bot, self.folder = bot, folder
        self.folder.mkdir(parents=True, exist_ok=True)
        self.locks: dict[str, asyncio.Lock] = defaultdict(asyncio.Lock)

    def path(self, video: dict, kind: str) -> Path:
        name = re.sub(r"[^\w-]", "_", video["unique_id"])
        if kind == "video" and has_clip(video):
            return self.folder / f"{name}.{video['clip_from']:.1f}-{video['clip_to']:.1f}.mp4"
        return self.folder / (f"{name}.{cover_second(video):.1f}.jpg" if kind == "thumb" else f"{name}.mp4")

    async def get(self, video: dict, kind: str) -> Path:
        path = self.path(video, kind)
        async with self.locks[path.name]:  # bir vaqtda ochgan xaridorlar uchun bitta yuklash
            if not path.exists():
                part = path.with_suffix(".part")
                try:
                    if kind == "video" and has_clip(video):
                        source = await self.get(video, "full")
                        await asyncio.to_thread(cut_clip, source, part, video["clip_from"], video["clip_to"])
                    elif kind in ("video", "full"):
                        file = await self.bot.get_file(video["file_id"], request_timeout=300)
                        await self.bot.download_file(file.file_path, destination=part, timeout=120)
                    else:
                        source = await self.get(video, "full")
                        await asyncio.to_thread(save_cover, source, part, cover_second(video))
                    part.replace(path)
                finally:
                    part.unlink(missing_ok=True)
        return path

    def clean(self, videos: list[dict]) -> None:
        """Katalogdan chiqqan mahsulotlarning fayllarini o'chiradi."""
        keep = {self.path(video, kind).name for video in videos for kind in ("video", "full", "thumb")}
        for file in self.folder.iterdir():
            if file.is_file() and file.name not in keep:
                file.unlink()


def has_clip(video: dict) -> bool:
    return video.get("clip_from") is not None and video.get("clip_to") is not None


def cover_second(video: dict) -> float:
    return DEFAULT_SECOND if video["frame_at"] is None else video["frame_at"]
