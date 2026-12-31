import logging
import os
from dataclasses import dataclass

CLOUD_LIMIT_MB = 20  # api.telegram.org botga bundan katta faylni bermaydi


@dataclass(frozen=True)
class Config:
    bot_token: str
    owner_id: int
    db_path: str = "data/shop.db"
    max_video_mb: int = CLOUD_LIMIT_MB
    telegram_api_url: str = ""  # o'z Bot API serverimiz, bo'sh bo'lsa Telegram buluti
    gemini_api_key: str = ""  # bo'sh bo'lsa, sotuvchi ma'lumotni qo'lda kiritadi
    gemini_model: str = "gemini-helium"
    webapp_url: str = ""  # mini app manzili (https), bo'sh bo'lsa mini app o'chiq
    webapp_port: int = 8080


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
    api_url = os.getenv("TELEGRAM_API_URL", "").strip()
    max_video_mb = _int("MAX_VIDEO_MB", os.getenv("MAX_VIDEO_MB", "").strip() or str(CLOUD_LIMIT_MB))
    if max_video_mb > CLOUD_LIMIT_MB and not api_url:
        logging.warning("TELEGRAM_API_URL yo'q: video chegarasi %s MB bo'lib qoladi", CLOUD_LIMIT_MB)
        max_video_mb = CLOUD_LIMIT_MB
    webapp_url = os.getenv("WEBAPP_URL", "").strip().rstrip("/")
    if webapp_url and not webapp_url.startswith("https://"):
        raise SystemExit("WEBAPP_URL https:// bilan boshlanishi kerak (.env faylini tekshiring)")
    return Config(
        bot_token=token,
        owner_id=_int("OWNER_ID", os.getenv("OWNER_ID", "").strip()),
        db_path=os.getenv("DB_PATH", "").strip() or "data/shop.db",
        max_video_mb=max_video_mb,
        telegram_api_url=api_url,
        gemini_api_key=os.getenv("GEMINI_API_KEY", "").strip(),
        gemini_model=os.getenv("GEMINI_MODEL", "").strip() or "gemini-helium",
        webapp_url=webapp_url,
    )
