"""Narx aniqligini haqiqiy videolarda tekshiradi.

Papkada videolar va narxlar.csv bo'lishi kerak, har qatorda: fayl nomi;to'g'ri narx (so'm).
Ishga tushirish: python -m bot.check_videos <papka>
"""

import asyncio
import csv
import os
import sys
import time
from pathlib import Path

from bot.gemini import Gemini, GeminiError, GeminiRetry

PARALLEL = 3


async def check(gemini: Gemini, limit: asyncio.Semaphore, path: Path, expected: int) -> bool | None:
    """To'g'ri bo'lsa True, xato bo'lsa False, tahlil o'tmagan bo'lsa None qaytaradi."""
    async with limit:
        started = time.monotonic()
        try:
            products = await gemini.analyze(path.read_bytes(), "video/mp4")
        except (GeminiRetry, GeminiError) as error:
            print(f"?   {path.name}: {error}", flush=True)
            return None
    prices = [product["price"] for product in products]
    correct = expected in prices
    found = ", ".join(f"{p['name']}: {p['price']} «{p.get('price_heard', '')}»" for p in products) or "mahsulot topilmadi"
    print(f"{'OK ' if correct else 'XATO'} {path.name}: kutilgan {expected}, topilgan {found}"
          f" ({time.monotonic() - started:.0f} s)", flush=True)
    return correct


async def main(folder: Path) -> int:
    with open(folder / "narxlar.csv", encoding="utf-8-sig", newline="") as file:
        rows = [(folder / row[0].strip(), int(row[1].replace(" ", ""))) for row in csv.reader(file, delimiter=";") if row]
    missing = [path.name for path, _ in rows if not path.is_file()]
    if not rows or missing:
        print("Video topilmadi:", ", ".join(missing) or "narxlar.csv bo'sh")
        return 2
    key = os.getenv("GEMINI_API_KEY", "").strip()
    if not key:
        print("GEMINI_API_KEY kiritilmagan")
        return 2
    gemini = Gemini(key, os.getenv("GEMINI_MODEL", "").strip() or "gemini-helium")
    limit = asyncio.Semaphore(PARALLEL)
    results = await asyncio.gather(*(check(gemini, limit, path, price) for path, price in rows))
    correct, failed = results.count(True), results.count(None)
    print(f"\nTo'g'ri narx: {correct}/{len(results)}, tahlil o'tmagan: {failed}")
    return 0 if correct >= 0.8 * len(results) else 1


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    raise SystemExit(asyncio.run(main(Path(sys.argv[1]))))
