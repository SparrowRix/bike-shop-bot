"""Bazani zaxira nusxadan tiklaydi: python -m bot.restore < shop-2026-12-31.db (bot to'xtatilgan bo'lsin)."""

import os
import sqlite3
import sys
import tempfile
from contextlib import closing
from pathlib import Path

from bot.db import check_copy


def restore(content: bytes, db_path: str) -> tuple[int, int]:
    """Nusxani tekshirib, bazaga ko'chiradi. Hozirgi baza yonida .old nomi bilan qoladi."""
    with tempfile.TemporaryDirectory() as folder:
        copy = Path(folder) / "copy.db"
        copy.write_bytes(content)
        try:
            counts = check_copy(copy)
        except sqlite3.Error as error:
            raise SystemExit(f"Bu fayl yaroqli zaxira nusxa emas: {error}") from None
        with closing(sqlite3.connect(copy)) as source, closing(sqlite3.connect(db_path)) as target:
            with closing(sqlite3.connect(f"{db_path}.old")) as old:
                target.backup(old)
            source.backup(target)
    return counts


if __name__ == "__main__":
    path = os.getenv("DB_PATH", "").strip() or "data/shop.db"
    print("Tiklandi: mahsulot %s ta, buyurtma %s ta" % restore(sys.stdin.buffer.read(), path))
