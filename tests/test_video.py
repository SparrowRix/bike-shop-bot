import dataclasses

import pytest
from aiogram.exceptions import TelegramNetworkError
from aiogram.methods import GetMe

from bot import keyboards as kb
from bot.db import Database
from bot.gemini import GeminiError, GeminiRetry, clean_product
from bot.worker import VideoWorker
from tests.conftest import ALI, CONFIG, OWNER
from tests.test_gemini import BIKE

AI_CONFIG = dataclasses.replace(CONFIG, gemini_api_key="k")
VIDEO = {"file_id": "f", "file_unique_id": "u", "width": 1, "height": 1, "duration": 1}
CHANNEL = {"id": -100, "type": "channel", "title": "V", "username": "velikolaman"}


class FakeGemini:
    def __init__(self):
        self.result = [clean_product(BIKE)]
        self.calls = []

    async def analyze(self, data, mime_type, caption):
        self.calls.append((data, mime_type, caption))
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


@pytest.fixture
def gemini():
    return FakeGemini()


@pytest.fixture
def worker(client, db, gemini):
    client.dp["config"] = AI_CONFIG
    return VideoWorker(client.bot, db, AI_CONFIG, gemini)


async def post(client, chat=CHANNEL, **content):
    message = {"message_id": 55, "date": 1, "chat": chat, **(content or {"video": VIDEO, "caption": "Java"})}
    await client._feed(channel_post=message)


async def tick(client, worker):
    client.session.calls.clear()
    return await worker.tick()


def make_due(db):
    with db.conn:
        db.conn.execute("UPDATE videos SET next_try_at = 0")


async def test_channel_video_to_catalog(client, worker, gemini, db):
    await post(client)
    assert "tahlil qilyapman" in client.all_text(OWNER)
    assert await tick(client, worker)
    assert gemini.calls == [(b"video", "video/mp4", "Java")]
    card = client.all_text(OWNER)
    assert "6 000 000 so'm" in card and "olti million" in card and "Qoldig'i: aniqlanmadi" in card
    assert db.list_products(10, 0) == []  # tasdiqsiz xaridorga ko'rinmaydi

    await client.press(OWNER, kb.VideoDraftCb(action="save", id=1))
    assert "Nechta bor" in client.all_text(OWNER)  # qoldiq majburiy
    await client.send(OWNER, "2")
    await client.press(OWNER, kb.DraftCb(action="save"))
    product = db.list_products(10, 0)[0]
    assert (product["name"], product["price"], product["stock"]) == ("Java", 6_000_000, 2)
    assert product["video_url"] == "https://t.me/velikolaman/55"
    await client.press(OWNER, kb.VideoDraftCb(action="save", id=1))
    assert "yopilgan" in client.alerts()[0] and len(db.list_products(10, 0)) == 1


async def test_round_channel_video(client, worker, db):
    await post(client, video_note={"file_id": "f", "file_unique_id": "u", "length": 1, "duration": 1})
    assert db.get_video(1)["mime_type"] == "video/mp4"


async def test_several_products_are_separate_cards(client, worker, gemini, db):
    gemini.result = [clean_product(BIKE | {"stock": 1}), clean_product(BIKE | {"name": "Route", "stock": 1})]
    await client.send(OWNER, video=VIDEO)
    await tick(client, worker)
    assert len(client.texts(OWNER)) == 2
    await client.press(OWNER, kb.VideoDraftCb(action="cancel", id=1))
    await client.press(OWNER, kb.VideoDraftCb(action="save", id=2))
    assert [p["name"] for p in db.list_products(10, 0)] == ["Route"]


async def test_edited_card_keeps_changes(client, worker, db):
    await client.send(OWNER, video=VIDEO)
    await tick(client, worker)
    await client.press(OWNER, kb.VideoDraftCb(action="edit", id=1))
    await client.press(OWNER, kb.EditCb(field="price"))
    await client.send(OWNER, "5 mln")
    assert "olti million" not in client.all_text(OWNER)
    await client.send(OWNER, "/bekor")
    assert db.get_draft(1)["price"] == 5_000_000


async def test_edit_button_opens_fields_without_repeating_card(client, worker, db):
    await client.send(OWNER, video=VIDEO)
    await tick(client, worker)
    await client.press(OWNER, kb.VideoDraftCb(action="edit", id=1))
    assert client.texts(OWNER) == ["«Java»: qaysi maydonni tuzatamiz?"]
    assert kb.EditCb(field="price").pack() in client.buttons()
    await client.press(OWNER, kb.DraftCb(action="back"))
    assert client.texts(OWNER) == []
    assert any(type(call).__name__ == "DeleteMessage" for call in client.session.calls)
    await client.press(OWNER, kb.VideoDraftCb(action="edit", id=1))
    await client.press(OWNER, kb.EditCb(field="stock"))
    await client.send(OWNER, "3")
    await client.press(OWNER, kb.VideoDraftCb(action="save", id=1))  # eski kartaning tugmasi
    assert db.list_products(5, 0)[0]["stock"] == 3
    await client.send(OWNER, "salom")
    assert "Sotuvchi bo'limi" in client.all_text(OWNER)  # tuzatish rejimida qolib ketmaydi


async def test_limit_reached_retries_and_notifies_once(client, worker, gemini, db):
    await client.send(OWNER, video=VIDEO)
    gemini.result = GeminiRetry("429")
    await tick(client, worker)
    assert "navbatda" in client.all_text(OWNER)
    assert not await tick(client, worker)  # vaqti kelmaguncha urinmaydi
    make_due(db)
    await tick(client, worker)
    assert not client.texts(OWNER) and db.get_video(1)["attempts"] == 2
    gemini.result = [clean_product(BIKE)]
    make_due(db)
    await tick(client, worker)
    assert "Java" in client.all_text(OWNER)


async def test_gives_up_after_long_outage(client, worker, gemini, db):
    await client.send(OWNER, video=VIDEO)
    with db.conn:
        db.conn.execute("UPDATE videos SET created_at = 0")
    gemini.result = GeminiRetry("503")
    await tick(client, worker)
    assert db.get_video(1)["status"] == "failed" and kb.ManualCb(video=1).pack() in client.buttons()


@pytest.mark.parametrize("result, text", [
    (GeminiError("kalit"), "tahlil qilib bo'lmadi"), ([], "topilmadi"), (RuntimeError(), "kutilmagan")])
async def test_failure_offers_manual_entry(client, worker, gemini, db, result, text):
    await post(client)
    gemini.result = result
    await tick(client, worker)
    assert text in client.all_text(OWNER)
    await client.press(OWNER, kb.ManualCb(video=1))
    await client.press(OWNER, kb.NewCb(section="acc"))
    for value in ("Qulf", None, None, None, "50 ming", "1", None):
        if value:
            await client.send(OWNER, value)
        else:
            field = next(b for b in client.buttons() if b.startswith("skip:"))
            await client.press(OWNER, field)
    await client.press(OWNER, kb.DraftCb(action="save"))
    assert db.list_products(10, 0)[0]["video_url"] == "https://t.me/velikolaman/55"


async def test_manual_entry_during_analysis_discards_result(client, worker, gemini, db):
    await client.send(OWNER, video=VIDEO)
    video = db.get_video(1)
    await client.press(OWNER, kb.ManualCb(video=1))
    client.session.calls.clear()
    await worker.finish(video, gemini.result)
    assert not client.texts(OWNER) and db.unsent_drafts() == []


async def test_big_video_is_not_queued(client, worker, db):
    await post(client, video=VIDEO | {"file_size": 21 * 1024 * 1024})
    assert "20 MB dan katta" in client.all_text(OWNER) and kb.ManualCb(video=1).pack() in client.buttons()
    assert db.next_video(9e12) is None


async def test_same_video_is_queued_once(client, worker, db):
    await post(client)
    await client.send(OWNER, video=VIDEO)
    assert "allaqachon navbatda" in client.all_text(OWNER) and db.get_video(2) is None


async def test_foreign_channel_and_customer_videos_are_not_analyzed(client, worker, db):
    await post(client, chat=CHANNEL | {"id": -999})
    await client.send(ALI, video=VIDEO)
    assert db.get_video(1) is None


async def test_channel_text_is_ignored(client, worker):
    await post(client, text="salom")
    assert client.session.calls == []


async def test_card_is_resent_after_telegram_outage(client, worker, gemini, db):
    await client.send(OWNER, video=VIDEO)
    client.session.fail_for[OWNER] = TelegramNetworkError(method=GetMe(), message="uzildi")
    await tick(client, worker)
    assert len(db.unsent_drafts()) == 1
    client.session.fail_for.clear()
    await tick(client, worker)
    assert "Java" in client.all_text(OWNER) and db.unsent_drafts() == [] and len(gemini.calls) == 1


async def test_without_key_channel_video_offers_manual_entry(client, db):
    await post(client)
    assert "yoqilmagan" in client.all_text(OWNER) and kb.ManualCb(video=1).pack() in client.buttons()


def test_old_database_gets_new_tables(tmp_path):
    path = str(tmp_path / "shop.db")
    old = Database(path)
    old.conn.executescript("DROP TABLE drafts; DROP TABLE videos;")
    old.add_product({"section": "acc", "name": "Qulf", "stock": 1})
    old.close()
    new = Database(path)
    assert new.next_video(9e12) is None and new.list_products(1, 0)[0]["name"] == "Qulf"
    new.close()
