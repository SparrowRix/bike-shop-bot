import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Config:
    bot_token: str
    owner_id: int
    db_path: str = "data/shop.db"
    max_video_mb: int = 20
    gemini_api_key: str = ""  # bo'sh bo'lsa, sotuvchi ma'lumotni qo'lda kiritadi
    gemini_model: str = "gemini-helium"


def _int(name: str, raw: str) -> int:
    try:
        value = int(raw)
    except ValueError:
        value = 0
    if value <= 0:
        raise SystemExit(f"{name} musbat butun son bo'lishi kerak (.env faylini tekshiring)")
    return value


def load_config() -> Config:
    token = os.getenv("BOT_TOKEN", "").strip()
    if not token:
        raise SystemExit("BOT_TOKEN kiritilmagan (.env faylini tekshiring)")
    return Config(
        bot_token=token,
        owner_id=_int("OWNER_ID", os.getenv("OWNER_ID", "").strip()),
        db_path=os.getenv("DB_PATH", "").strip() or "data/shop.db",
        max_video_mb=_int("MAX_VIDEO_MB", os.getenv("MAX_VIDEO_MB", "").strip() or "20"),
        gemini_api_key=os.getenv("GEMINI_API_KEY", "").strip(),
        gemini_model=os.getenv("GEMINI_MODEL", "").strip() or "gemini-helium",
    )
