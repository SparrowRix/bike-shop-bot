import io
from pathlib import Path

import av
import pytest
from aiogram.exceptions import TelegramBadRequest, TelegramNetworkError
from aiogram.methods import DeleteMessage, EditMessageCaption, EditMessageText, GetMe, SendDocument, SendMessage, SendVideo, SendVideoNote

from bot import keyboards as kb
from bot.db import Database
from bot.gemini import clean_product
from bot.publish import refresh_posts
from tests.conftest import ALI, OWNER, bot_admin
from tests.test_gemini import BIKE
from tests.test_web import make_video
from tests.test_video import CHANNEL, VIDEO, gemini, post, tick, worker  # noqa: F401

ERROR = TelegramBadRequest(method=GetMe(), message="not enough rights")
FILE = {"file_id": "f", "file_unique_id": "u"}


@pytest.fixture
def channel(db):
    db.set_setting("channel", "-100|@velikolaman")


def sent(client, method):
    return [c for c in client.session.calls if isinstance(c, method) and c.chat_id == -100]


def urls(message):
    return [button.url for row in message.reply_markup.inline_keyboard for button in row]


async def analyzed(client, worker, gemini, *products, **content):
    gemini.result = [clean_product(BIKE | {"stock": 1} | product) for product in products or ({},)]
    await client.send(OWNER, **(content or {"video": VIDEO}))
    await tick(client, worker)


async def test_confirmed_video_is_posted_with_details(client, worker, gemini, db, channel):
    db.set_setting("address", "Chilonzor")
    await analyzed(client, worker, gemini, {"brake": "no"})
    assert "@velikolaman kanaliga ham chiqadi" in client.all_text(OWNER)
    assert not sent(client, SendVideo)  # tasdiqsiz chiqmaydi
    await client.press(OWNER, kb.VideoDraftCb(action="save", id=1))
    video = sent(client, SendVideo)[0]
    for part in ("Java", "6 000 000 so'm", "167-175 sm", "Tormozi yo'q"):
        assert part in video.caption
    assert "Chilonzor" not in video.caption  # manzil faqat buyurtma tasdiqlanganda yuboriladi
    assert "olti million" not in video.caption and "dona" not in video.caption
    assert urls(video) == ["https://t.me/shop_bot?start=p1"]
    assert db.get_product(1)["video_url"].startswith("https://t.me/velikolaman/")
    assert "kanaliga chiqdi" in client.all_text(OWNER)


async def test_edited_values_are_posted_once(client, worker, gemini, db, channel):
    await analyzed(client, worker, gemini)
    await client.press(OWNER, kb.VideoDraftCb(action="edit", id=1))
    await client.press(OWNER, kb.EditCb(field="price"))
    await client.send(OWNER, "5 mln")
    assert "kanaliga ham chiqadi" in client.all_text(OWNER)
    await client.press(OWNER, kb.DraftCb(action="save"))
    assert "5 000 000" in sent(client, SendVideo)[0].caption
    await client.press(OWNER, kb.PublishCb(video=1))
    assert not sent(client, SendVideo)


async def test_every_product_gets_its_own_post(client, worker, gemini, db, channel):
    await analyzed(client, worker, gemini, {}, {"name": "Route"}, {"name": "Chicano"})
    links = set()
    for number, name in ((1, "Java"), (2, "Route")):
        await client.press(OWNER, kb.VideoDraftCb(action="save", id=number))
        (video,) = sent(client, SendVideo)
        assert name in video.caption and urls(video) == [f"https://t.me/shop_bot?start=p{number}"]
        assert f"«{name}»" in client.all_text(OWNER)
        links.add(db.get_product(number)["video_url"])
    assert len(links) == 2
    await client.press(OWNER, kb.VideoDraftCb(action="cancel", id=3))
    assert not sent(client, SendVideo)


async def test_cancelled_video_is_not_posted(client, worker, gemini, channel):
    await analyzed(client, worker, gemini)
    await client.press(OWNER, kb.VideoDraftCb(action="cancel", id=1))
    assert not sent(client, SendVideo)


async def test_round_video_gets_separate_text(client, worker, gemini, channel):
    await analyzed(client, worker, gemini, video_note=FILE | {"length": 1, "duration": 1})
    await client.press(OWNER, kb.VideoDraftCb(action="save", id=1))
    assert sent(client, SendVideoNote)
    text = sent(client, SendMessage)[0]
    assert "6 000 000" in text.text and text.reply_parameters and urls(text)


async def test_long_text_goes_to_separate_message(client, worker, gemini, channel, monkeypatch):
    monkeypatch.setattr("bot.publish.CAPTION_LIMIT", 50)
    await analyzed(client, worker, gemini)
    await client.press(OWNER, kb.VideoDraftCb(action="save", id=1))
    assert sent(client, SendVideo)[0].caption is None and "Java" in sent(client, SendMessage)[0].text


async def test_video_file(client, worker, gemini, channel):
    await analyzed(client, worker, gemini, document=FILE | {"mime_type": "video/mp4"})
    await client.press(OWNER, kb.VideoDraftCb(action="save", id=1))
    assert "Java" in sent(client, SendDocument)[0].caption


async def test_video_from_the_same_channel_is_not_reposted(client, worker, gemini, db, channel):
    gemini.result = [clean_product(BIKE | {"stock": 1})]
    await post(client)
    await tick(client, worker)
    assert "kanaliga ham chiqadi" not in client.all_text(OWNER)
    await client.press(OWNER, kb.VideoDraftCb(action="save", id=1))
    assert not sent(client, SendVideo) and len(db.list_products(5, 0)) == 1
    origin = {"type": "channel", "date": 1, "message_id": 5, "chat": CHANNEL}
    await analyzed(client, worker, gemini, video=VIDEO, forward_origin=origin)
    await client.press(OWNER, kb.VideoDraftCb(action="save", id=2))
    assert not sent(client, SendVideo)


async def test_no_channel_no_post(client, worker, gemini):
    await analyzed(client, worker, gemini)
    assert "kanaliga" not in client.all_text(OWNER)
    await client.press(OWNER, kb.VideoDraftCb(action="save", id=1))
    assert not sent(client, SendVideo)


async def test_failed_post_keeps_product_and_can_be_repeated(client, worker, gemini, db, channel):
    await analyzed(client, worker, gemini)
    client.session.fail_methods[SendVideo] = ERROR
    await client.press(OWNER, kb.VideoDraftCb(action="save", id=1))
    assert "chiqmadi" in client.all_text(OWNER) and db.get_product(1)
    assert kb.PublishCb(video=1).pack() in client.buttons()
    client.session.fail_methods.clear()
    await client.press(OWNER, kb.PublishCb(video=1))
    assert sent(client, SendVideo)


async def test_round_video_without_text_is_removed(client, worker, gemini, db, channel):
    await analyzed(client, worker, gemini, video_note=FILE | {"length": 1, "duration": 1})
    client.session.fail_for = {}
    original = client.session.make_request

    async def broken(bot, method, timeout=None):
        if isinstance(method, SendMessage) and method.chat_id == -100:
            raise ERROR
        return await original(bot, method, timeout)

    client.session.make_request = broken
    await client.press(OWNER, kb.VideoDraftCb(action="save", id=1))
    assert sent(client, DeleteMessage) and len(db.unpublished_products(1)) == 1


async def test_manually_entered_video_is_posted(client, db, channel):
    await client.send(OWNER, video=VIDEO)
    await client.press(OWNER, kb.NewCb(section="acc"))
    for value in ("Qulf", None, None, None, "50 ming", "1", None, None):
        if value:
            await client.send(OWNER, value)
        else:
            await client.press(OWNER, next(b for b in client.buttons() if b.startswith("skip:")))
    assert "kanaliga ham chiqadi" in client.all_text(OWNER)
    await client.press(OWNER, kb.DraftCb(action="save"))
    assert "50 000" in sent(client, SendVideo)[0].caption


async def test_private_channel_keeps_link_empty(client, worker, gemini, db, channel):
    client.session.channel_username = None
    await analyzed(client, worker, gemini)
    await client.press(OWNER, kb.VideoDraftCb(action="save", id=1))
    assert sent(client, SendVideo) and db.get_product(1)["video_url"] is None


# --- kanalni ulash ---

async def rights(client, member, user=OWNER, chat=CHANNEL):
    old = {"status": "left", "user": {"id": 999, "is_bot": True, "first_name": "Bot"}}
    await client._feed(my_chat_member={
        "chat": chat, "date": 1, "old_chat_member": old, "new_chat_member": member,
        "from": {"id": user, "is_bot": False, "first_name": "x"}})


async def test_channel_connects_and_disconnects_itself(client, db):
    admin = bot_admin().model_dump(mode="json", exclude_none=True)
    await rights(client, admin, user=ALI)
    assert db.get_settings() == {}
    await rights(client, bot_admin(can_post=False).model_dump(mode="json", exclude_none=True))
    assert db.get_settings() == {} and "Post Messages" in client.all_text(OWNER)
    await rights(client, admin)
    assert db.get_settings()["channel"] == "-100|@velikolaman" and "ulandi" in client.all_text(OWNER)
    await rights(client, admin, chat=CHANNEL | {"id": -200, "username": "boshqa"})
    assert db.get_settings()["channel"].startswith("-100|") and "almashtirish" in client.all_text(OWNER)
    await rights(client, {"status": "left", "user": admin["user"]})
    assert db.get_settings() == {} and "uzildi" in client.all_text(OWNER)


async def test_channel_from_settings(client, db):
    await client.press(OWNER, kb.SettingCb(key="channel"))
    await client.send(OWNER, "salom hammaga")
    assert db.get_settings() == {}
    client.session.bot_can_post = False
    await client.send(OWNER, "@velikolaman")
    assert "Post Messages" in client.all_text(OWNER) and db.get_settings() == {}
    client.session.bot_can_post = True
    await client.send(OWNER, "https://t.me/velikolaman")
    assert db.get_settings()["channel"] == "-100|@velikolaman" and "@velikolaman" in client.all_text(OWNER)
    await client.press(ALI, kb.MenuCb(action="terms"))
    assert "-100" not in client.all_text(ALI)
    await client.press(OWNER, kb.SettingClearCb(key="channel"))
    assert db.get_settings() == {}


async def test_channel_from_forward_requires_owner_rights(client, db):
    origin = {"type": "channel", "date": 1, "message_id": 5, "chat": CHANNEL}
    await client.press(OWNER, kb.SettingCb(key="channel"))
    client.session.owned_channels.clear()
    await client.send(OWNER, "post", forward_origin=origin)
    assert "Rasta egasi bu kanalda administrator emas" in client.all_text(OWNER)
    client.session.owned_channels.add(-100)
    await client.send(OWNER, video=VIDEO, forward_origin=origin)
    assert "channel" in db.get_settings() and db.get_video(1) is None


# --- kanaldagi tugma ---

@pytest.mark.parametrize("user", [ALI, OWNER])
async def test_button_opens_product(client, add, user):
    product = add()
    await client.send(user, f"/start p{product}")
    assert "Route" in client.all_text(user)
    assert kb.PickCb(product=product, height=0).pack() in client.buttons()


@pytest.mark.parametrize("args", ["p99", "abc", "p1x"])
async def test_wrong_link_shows_home(client, args):
    await client.send(ALI, f"/start {args}")
    assert kb.SectionCb(section="bike").pack() in client.buttons()


def test_old_database_is_upgraded(tmp_path):
    path = str(tmp_path / "shop.db")
    old = Database(path)
    old.conn.executescript(
        "ALTER TABLE videos DROP COLUMN kind; ALTER TABLE videos DROP COLUMN source_chat_id;"
        "ALTER TABLE videos DROP COLUMN published; ALTER TABLE drafts DROP COLUMN product_id;"
        "INSERT INTO videos (file_id, unique_id, mime_type, status, next_try_at, created_at)"
        " VALUES ('f', 'u', 'video/mp4', 'done', 0, 0);"
        "INSERT INTO drafts (video_id, data, status) VALUES (1, '{}', 'saved');")
    old.close()
    for _ in range(2):
        new = Database(path)
        assert new.get_video(1)["kind"] == "video" and new.get_video(1)["published"] == 0
        assert not new.claim_publication(1)  # eski videolar o'z-o'zidan chiqib ketmaydi
        new.close()


# --- bir videoda bir nechta mahsulot ---

@pytest.fixture
def cards(db, client, tmp_path):
    """Uch soniyalik video: Cello qizil qismda, Trek ko'k qismda, Java vaqti noma'lum."""
    make_video(tmp_path / "v.mp4")

    async def stream(*args, **kwargs):
        yield (tmp_path / "v.mp4").read_bytes()
    client.session.stream_content = stream

    def _cards(kind="video"):
        video = db.add_video(file_id="whole", unique_id="many", mime_type="video/mp4", video_url=None, caption=None,
                             queued=True, kind=kind)
        times = {"Cello": {"clip_from": 0, "clip_to": 1}, "Trek": {"clip_from": 1.1, "clip_to": 3}, "Java": {}}
        db.finish_video(video, [{"section": "bike", "name": name, "price": 1, "stock": 1} | clip
                                for name, clip in times.items()])
        return [draft["id"] for draft in db.unsent_drafts()]
    return _cards


@pytest.fixture
def uploads(client):
    """Kanalga yuborilgan fayllarning nusxasi: vaqtinchalik fayl keyin o'chadi."""
    seen, original = [], client.session.make_request

    async def spy(bot, method, timeout=None):
        if isinstance(method, (SendVideo, SendVideoNote)) and method.chat_id == -100:
            file = getattr(method, "video", None) or method.video_note
            seen.append(file if isinstance(file, str) else Path(file.path).read_bytes())
        return await original(bot, method, timeout)
    client.session.make_request = spy
    return seen


def colours(data):
    with av.open(io.BytesIO(data)) as file:
        pixels = [frame.to_image().getpixel((60, 100)) for frame in file.decode(video=0)]
    return ["red" if red > blue else "blue" for red, _, blue in pixels]


async def test_post_has_only_its_part_of_the_video(client, channel, cards, uploads):
    for draft in cards():
        await client.press(OWNER, kb.VideoDraftCb(action="save", id=draft))
    first, second, third = uploads
    assert set(colours(first)) == {"red"} and set(colours(second)) == {"blue"}
    assert third == "whole"  # vaqti noma'lum mahsulot butun video bilan chiqadi


async def test_clip_has_size_and_length(client, channel, cards):
    await client.press(OWNER, kb.VideoDraftCb(action="save", id=cards()[0]))
    (video,) = sent(client, SendVideo)
    assert (video.width, video.height, video.duration) == (120, 200, 1)


async def test_round_video_is_cut_too(client, channel, cards, uploads):
    await client.press(OWNER, kb.VideoDraftCb(action="save", id=cards("video_note")[1]))
    assert sent(client, SendVideoNote) and "Trek" in sent(client, SendMessage)[0].text
    assert set(colours(uploads[0])) == {"blue"}


async def test_broken_video_is_posted_whole(client, channel, cards, uploads):
    draft = cards()[0]

    async def broken(*args, **kwargs):
        yield b"x"
    client.session.stream_content = broken
    await client.press(OWNER, kb.VideoDraftCb(action="save", id=draft))
    assert uploads == ["whole"]


def test_published_videos_stay_published_after_upgrade(tmp_path):
    path = str(tmp_path / "shop.db")
    old = Database(path)
    for published in (1, 0):
        video = old.add_video(file_id="f", unique_id="u", mime_type="video/mp4", video_url=None, caption=None, queued=False)
        old.add_video_product(video, {"section": "acc", "name": "Qulf", "stock": 1})
        old.conn.execute("UPDATE videos SET published = ? WHERE id = ?", (published, video))
    old.conn.commit()
    old.conn.execute("ALTER TABLE drafts DROP COLUMN published")
    old.close()
    for _ in range(2):
        new = Database(path)
        assert [len(new.unpublished_products(video)) for video in (1, 2)] == [0, 1]
        new.close()


# --- kanaldagi postni yangilab turish ---

@pytest.fixture
def refresh(client, db):
    async def _refresh(method=EditMessageCaption):
        client.session.calls.clear()
        await refresh_posts(client.bot, db)
        return sent(client, method)
    return _refresh


@pytest.fixture
async def posted(client, worker, gemini, db, channel):
    await analyzed(client, worker, gemini)
    await client.press(OWNER, kb.VideoDraftCb(action="save", id=1))
    return db.get_product(1)


async def test_new_price_reaches_the_post(refresh, posted, db):
    assert not await refresh()  # o'zgarish bo'lmasa, kanalga tegilmaydi
    db.update_product(1, {"price": 5_500_000})
    (edit,) = await refresh()
    assert "5 500 000" in edit.caption and urls(edit) == ["https://t.me/shop_bot?start=p1"]
    assert posted["video_url"].endswith(f"/{edit.message_id}")
    assert not await refresh()


async def test_sold_mark_comes_and_goes_with_the_order(refresh, posted, db):
    order = db.add_order(user_id=ALI, username=None, name="Ali", phone="+998901234567",
                         product=posted, height=None, delivery="pickup")
    assert not await refresh()  # yangi buyurtma hali mahsulotni band qilmaydi
    db.confirm_order(order["id"])
    (edit,) = await refresh()
    assert edit.caption.startswith("❌ <b>Sotildi</b>") and "Oldindan" in edit.reply_markup.inline_keyboard[0][0].text
    db.sell_order(order["id"])
    assert not await refresh()
    db.cancel_deal(order["id"])
    (edit,) = await refresh()
    assert "Sotildi" not in edit.caption


async def test_removed_product_loses_its_button(refresh, posted, db):
    db.hide_product(1)
    (edit,) = await refresh()
    assert "Sotuvda yo'q" in edit.caption and edit.reply_markup is None


async def test_text_under_round_video_is_updated(client, worker, gemini, db, channel, refresh):
    await analyzed(client, worker, gemini, video_note=FILE | {"length": 1, "duration": 1})
    await client.press(OWNER, kb.VideoDraftCb(action="save", id=1))
    video_id = int(db.get_product(1)["video_url"].rsplit("/", 1)[1])
    db.sell_product(1)
    (edit,) = await refresh(EditMessageText)
    assert "Sotildi" in edit.text and edit.message_id == video_id + 1


async def test_deleted_post_is_not_retried_but_lost_connection_is(client, refresh, posted, db):
    client.session.fail_methods[EditMessageCaption] = TelegramNetworkError(method=GetMe(), message="x")
    db.sell_product(1)
    with pytest.raises(TelegramNetworkError):
        await refresh()
    client.session.fail_methods.clear()
    assert await refresh()
    client.session.fail_methods[EditMessageCaption] = ERROR
    db.update_product(1, {"stock": 1})
    await refresh()
    client.session.fail_methods.clear()
    assert not await refresh()


async def test_failed_publication_has_no_post(client, worker, gemini, db, channel):
    await analyzed(client, worker, gemini)
    client.session.fail_methods[SendVideo] = ERROR
    await client.press(OWNER, kb.VideoDraftCb(action="save", id=1))
    assert not db.list_posts()
