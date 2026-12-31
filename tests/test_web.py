import hashlib
import hmac
import json
import time
from dataclasses import replace
from urllib.parse import urlencode

import pytest
from aiogram.exceptions import TelegramBadRequest
from aiogram.methods import GetFile, GetMe, SendMessage, SetChatMenuButton
from aiohttp.test_utils import TestClient, TestServer

from bot import keyboards as kb
from bot.app import set_commands
from bot.config import load_config
from bot.web.server import create_app
from tests.conftest import ALI, CONFIG, OWNER, VALI

ERROR = TelegramBadRequest(method=GetMe(), message="blocked")
ORDER = {"delivery": "pickup", "name": "Ali", "phone": "90 123 45 67", "height": 172}


def signed(user=ALI, age=0, token=CONFIG.bot_token):
    data = {"auth_date": str(int(time.time()) - age), "query_id": "q",
            "user": json.dumps({"id": user, "first_name": "Ali <b>", "username": "ali"})}
    secret = hmac.new(b"WebAppData", token.encode(), hashlib.sha256).digest()
    check = "\n".join(f"{key}={data[key]}" for key in sorted(data))
    return {"X-Init-Data": urlencode(data | {"hash": hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()})}


@pytest.fixture
async def shop(client, db, tmp_path):
    async with TestClient(TestServer(create_app(client.bot, db, CONFIG, tmp_path / "media"))) as http:
        yield http


@pytest.fixture
def add_video(db):
    def _add(thumb="t", **values):
        video = db.add_video(file_id="f", unique_id="u/../1", mime_type="video/mp4", video_url=None, caption=None,
                             queued=False, kind="video_note", thumb_id=thumb)
        return db.add_video_product(video, {"section": "bike", "name": "Raleigh", "stock": 3} | values)
    return _add


def sent(client, chat):
    return [c for c in client.session.calls if isinstance(c, SendMessage) and c.chat_id == chat]


async def test_page_and_static_files(shop):
    page = await shop.get("/")
    assert page.status == 200 and "static/app.js" in await page.text()
    assert "telegram.org" in page.headers["Content-Security-Policy"]
    for name in ("app.js", "app.css", "logo.jpg"):
        assert (await shop.get(f"/static/{name}")).status == 200
    assert (await shop.get("/static/../server.py")).status == 404


async def test_catalog_has_only_public_data(shop, db, add, add_video):
    add(name="Yashirin")
    db.hide_product(1)
    add(stock=0)
    add_video()
    db.set_setting("channel", "-100|@kanal")
    db.set_setting("location", "41.1,69.2")
    db.set_setting("delivery", "Bepul")
    text = await (await shop.get("/api/catalog")).text()
    data = json.loads(text)
    assert [p["name"] for p in data["products"]] == ["Raleigh", "Route"]
    assert data["products"][0]["video"] and data["products"][0]["thumb"] and data["products"][0]["price"] is None
    assert data["products"][1]["height"] == [167, 175] and data["products"][1]["in_stock"] is False
    assert data["terms"][0] == {"label": "Yetkazish", "text": "Bepul"}
    for secret in ("-100", "41.1", "stock\":", "file_id", "Yashirin"):
        assert secret not in text.replace("in_stock", "")


async def test_media_is_downloaded_once(shop, client, add_video, db):
    product = add_video()
    for _ in range(2):
        response = await shop.get(f"/media/video/{product}")
        assert response.status == 200 and await response.read() == b"video"
    assert sum(isinstance(c, GetFile) for c in client.session.calls) == 1
    part = await shop.get(f"/media/video/{product}", headers={"Range": "bytes=0-1"})  # iPhone shunday so'raydi
    assert part.status == 206 and await part.read() == b"vi"
    assert (await shop.get(f"/media/thumb/{product}")).status == 200
    db.hide_product(product)
    assert (await shop.get(f"/media/video/{product}")).status == 404


async def test_media_errors(shop, client, add, add_video):
    assert (await shop.get(f"/media/video/{add()}")).status == 404
    product = add_video(thumb=None)
    assert (await shop.get(f"/media/thumb/{product}")).status == 404
    client.session.fail_methods[GetFile] = ERROR
    assert (await shop.get(f"/media/video/{product}")).status == 502
    client.session.fail_methods.clear()
    assert (await shop.get(f"/media/video/{product}")).status == 200


async def test_old_media_is_removed(client, db, add_video, tmp_path):
    add_video()
    (tmp_path / "eski.mp4").write_bytes(b"x")
    (tmp_path / "u____1.mp4").write_bytes(b"x")
    create_app(client.bot, db, CONFIG, tmp_path)
    assert [f.name for f in tmp_path.iterdir()] == ["u____1.mp4"]


async def test_order_reaches_seller_and_customer(shop, client, db, add):
    response = await shop.post("/api/order", json=ORDER | {"product": add()}, headers=signed())
    assert response.status == 200 and await response.json() == {"id": 1, "preorder": False}
    order = db.get_order(1)
    assert (order["user_id"], order["username"], order["phone"], order["height"]) == (ALI, "ali", "+998901234567", 172)
    card = sent(client, OWNER)[0]
    assert "Buyurtma #1" in card.text and card.reply_markup
    assert "#1" in sent(client, ALI)[0].text
    again = await shop.post("/api/order", json=ORDER | {"product": 1}, headers=signed())
    assert again.status == 409 and len(db.open_orders()) == 1
    other = await shop.post("/api/order", json=ORDER | {"product": 1}, headers=signed(VALI))
    assert other.status == 200 and "yana 1 ta ochiq buyurtma" in sent(client, OWNER)[-1].text


@pytest.mark.parametrize("headers", [
    {}, {"X-Init-Data": "x"}, signed(token="999:boshqa"), signed(age=90_000),
    {"X-Init-Data": signed()["X-Init-Data"].replace("100", "1")},
])
async def test_forged_user_is_rejected(shop, client, db, add, headers):
    response = await shop.post("/api/order", json=ORDER | {"product": add()}, headers=headers)
    assert response.status == 401 and not db.open_orders()
    assert (await shop.post("/api/question", json={"text": "salom"}, headers=headers)).status == 401
    assert not client.session.calls


@pytest.mark.parametrize("change, status", [
    ({"product": 99}, 404), ({"product": "1"}, 404), ({"product": True}, 404), ({"product": 2**70}, 404),
    ({"name": " "}, 400), ({"name": 5}, 400), ({"name": "x" * 61}, 400), ({"phone": "123"}, 400),
    ({"phone": None}, 400), ({"delivery": "x"}, 400), ({"delivery": ["pickup"]}, 400),
])
async def test_bad_order_is_rejected(shop, db, add, change, status):
    response = await shop.post("/api/order", json=ORDER | {"product": add()} | change, headers=signed())
    assert response.status == status and (await response.json())["error"]
    assert not db.open_orders()


async def test_not_json_and_too_big(shop, add):
    add()
    assert (await shop.post("/api/order", data="[1", headers=signed())).status == 404
    assert (await shop.post("/api/order", data="x" * 20_000, headers=signed())).status == 413


@pytest.mark.parametrize("height", [None, 5, "172", 999])
async def test_strange_height_is_ignored(shop, db, add, height):
    response = await shop.post("/api/order", json=ORDER | {"product": add(), "height": height}, headers=signed())
    assert response.status == 200 and db.get_order(1)["height"] is None


async def test_order_is_saved_when_messages_fail(shop, client, db, add):
    client.session.fail_methods[SendMessage] = ERROR
    response = await shop.post("/api/order", json=ORDER | {"product": add()}, headers=signed())
    assert response.status == 200 and len(db.open_orders()) == 1


async def test_question_and_reply(shop, client, db, add):
    body = {"product": add(), "text": "Narxi <tushadimi>?"}
    assert (await shop.post("/api/question", json=body, headers=signed())).status == 200
    text = sent(client, OWNER)[0].text
    assert "Narxi &lt;tushadimi&gt;?" in text and "Route" in text and "Ali &lt;b&gt;" in text
    assert db.relay_user(1000) == ALI
    assert (await shop.post("/api/question", json=body, headers=signed())).status == 429
    assert (await shop.post("/api/question", json={"text": ""}, headers=signed(VALI))).status == 400
    client.session.fail_methods[SendMessage] = ERROR
    assert (await shop.post("/api/question", json=body, headers=signed(VALI))).status == 502


async def test_seller_video_keeps_thumbnail(client, db):
    thumb = {"file_id": "rasm", "file_unique_id": "r", "width": 1, "height": 1}
    await client.send(OWNER, video_note={"file_id": "f", "file_unique_id": "u", "length": 1, "duration": 1,
                                         "thumbnail": thumb})
    assert db.get_video(1)["thumb_id"] == "rasm"


def web_buttons(markup):
    return [b.web_app.url for row in markup.inline_keyboard for b in row if b.web_app]


async def test_shop_buttons_only_when_enabled(client):
    assert web_buttons(kb.home()) == [] and web_buttons(kb.pick({"id": 7, "stock": 1}, 0)) == []
    assert web_buttons(kb.home("https://x.uz")) == ["https://x.uz"]
    assert web_buttons(kb.pick({"id": 7, "stock": 1}, 0, "https://x.uz")) == ["https://x.uz/?p=7"]
    await set_commands(client.bot, replace(CONFIG, webapp_url="https://x.uz"))
    menus = [c for c in client.session.calls if isinstance(c, SetChatMenuButton)]
    assert [(m.chat_id, m.menu_button.type) for m in menus] == [(None, "web_app"), (OWNER, "commands")]


def test_webapp_url_must_be_https(monkeypatch):
    monkeypatch.setenv("BOT_TOKEN", "1:x")
    monkeypatch.setenv("OWNER_ID", "1")
    monkeypatch.setenv("WEBAPP_URL", "https://x.uz/")
    assert load_config().webapp_url == "https://x.uz"
    monkeypatch.setenv("WEBAPP_URL", "http://x.uz")
    with pytest.raises(SystemExit):
        load_config()
