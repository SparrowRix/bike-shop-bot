import pytest

from bot.app import create_bot
from bot.config import load_config


@pytest.fixture
def env(monkeypatch):
    for name in ("MAX_VIDEO_MB", "TELEGRAM_API_URL", "GEMINI_API_KEY", "GEMINI_MODEL", "DB_PATH"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("BOT_TOKEN", "1:test")
    monkeypatch.setenv("OWNER_ID", "5")
    return monkeypatch


def test_defaults(env):
    config = load_config()
    assert (config.owner_id, config.max_video_mb, config.telegram_api_url) == (5, 20, "")


def test_cloud_cannot_exceed_its_limit(env):
    env.setenv("MAX_VIDEO_MB", "50")
    assert load_config().max_video_mb == 20


async def test_own_server_allows_big_videos(env, tmp_path):
    env.setenv("MAX_VIDEO_MB", "50")
    env.setenv("TELEGRAM_API_URL", "http://telegram-api:8081")
    config = load_config()
    assert config.max_video_mb == 50
    bot = create_bot(config)
    assert bot.session.api.api_url("1:test", "getMe") == "http://telegram-api:8081/bot1:test/getMe"
    path = tmp_path / "video.mp4"
    path.write_bytes(b"video")
    assert (await bot.download_file(str(path))).read() == b"video"  # fayl umumiy papkadan o'qiladi


@pytest.mark.parametrize("name, value", [("BOT_TOKEN", ""), ("OWNER_ID", "abc"), ("MAX_VIDEO_MB", "0")])
def test_bad_values_stop_the_bot(env, name, value):
    env.setenv(name, value)
    with pytest.raises(SystemExit):
        load_config()
