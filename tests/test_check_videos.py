from bot import check_videos
from bot.gemini import GeminiRetry, clean_product
from tests.test_gemini import BIKE


async def test_counts_correct_prices(tmp_path, monkeypatch, capsys):
    class Fake:
        def __init__(self, *args):
            pass

        async def analyze(self, data, mime_type):
            if data == b"limit":
                raise GeminiRetry("429")
            return [clean_product(BIKE)]

    monkeypatch.setattr(check_videos, "Gemini", Fake)
    monkeypatch.setenv("GEMINI_API_KEY", "k")
    for number in range(4):
        (tmp_path / f"{number}.mp4").write_bytes(b"v")
    rows = [f"{n}.mp4;6 000 000" for n in range(4)]
    (tmp_path / "narxlar.csv").write_text("\n".join(rows), encoding="utf-8")
    assert await check_videos.main(tmp_path) == 0
    assert "4/4" in capsys.readouterr().out
    (tmp_path / "0.mp4").write_bytes(b"limit")
    rows[1] = "1.mp4;5000000"
    (tmp_path / "narxlar.csv").write_text("\n".join(rows), encoding="utf-8")
    assert await check_videos.main(tmp_path) == 1
    assert "2/4, tahlil o'tmagan: 1" in capsys.readouterr().out
