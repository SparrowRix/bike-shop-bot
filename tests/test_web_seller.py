import json

import pytest
from aiogram.exceptions import TelegramBadRequest
from aiogram.methods import GetMe, SendLocation, SendMessage, SendVideo
from aiohttp.test_utils import TestClient, TestServer

from bot.web.server import create_app
from tests.conftest import ALI, CONFIG, OWNER, VALI
from tests.test_web import make_video, sent, signed

ERROR = TelegramBadRequest(method=GetMe(), message="blocked")


@pytest.fixture
async def shop(client, db, tmp_path):
    async with TestClient(TestServer(create_app(client.bot, db, CONFIG, tmp_path / "media"))) as http:
        yield http


@pytest.fixture
def post(shop):
    async def _post(path, body, user=OWNER):
        response = await shop.post(f"/api/seller/{path}", json=body, headers=signed(user))
        return response.status, await response.json()
    return _post


@pytest.fixture
def add_order(db):
    def _add(product, user=ALI, delivery="pickup"):
        return db.add_order(user_id=user, username="ali", name="Ali", phone="+998901234567",
                            product=db.get_product(product), height=172, delivery=delivery)["id"]
    return _add


@pytest.fixture
def add_draft(db):
    def _add(**data):
        video = db.add_video(file_id="f", unique_id="uniq", mime_type="video/mp4", video_url=None, caption=None, queued=True)
        db.finish_video(video, [{"section": "bike", "name": "Java", "price": 6_000_000} | data])
        return db.unsent_drafts()[-1]["id"]
    return _add


async def test_only_owner_gets_in(shop, client, db, add, add_order, add_draft):
    product, draft = add(), add_draft()
    order = add_order(product)
    calls = [("order", {"id": order, "action": "confirm"}), ("product", {"id": product, "action": "hide"}),
             ("product/save", {"id": product, "values": {"price": "1 mln"}}),
             ("draft", {"id": draft, "action": "cancel"}), ("setting", {"key": "delivery", "value": "x"})]
    def dump():
        return [line for line in db.conn.iterdump() if '"visits"' not in line]
    before = dump()
    for headers in ({}, signed(ALI), signed(OWNER, token="999:boshqa"), signed(OWNER, age=90_000)):
        for path, body in calls:
            assert (await shop.post(f"/api/seller/{path}", json=body, headers=headers)).status == 403
        assert (await shop.get("/api/seller", headers=headers)).status == 403
        assert (await shop.get("/api/seller/stats?days=7", headers=headers)).status == 403
        assert (await shop.get(f"/api/seller/draft/{draft}/cover", headers=headers)).status == 403
        assert (await (await shop.get("/api/catalog", headers=headers)).json())["seller"] is False
    assert dump() == before and not client.session.calls
    assert (await (await shop.get("/api/catalog", headers=signed(OWNER))).json())["seller"] is True


async def test_overview(shop, db, add, add_order, add_draft):
    product = add(stock=3)
    order = add_order(product)
    add_draft(frame_at=2.0, price_heard="olti million")
    db.set_setting("channel", "-100|@kanal")
    data = await (await shop.get("/api/seller", headers=signed(OWNER))).json()
    assert data["products"][0]["stock"] == 3 and data["products"][0]["values"]["height"] == "167-175"
    assert data["products"][0]["values"]["price"] == "2 500 000"
    assert (data["orders"][0]["id"], data["orders"][0]["phone"], data["orders"][0]["status"]) == (order, "+998901234567", "new")
    assert "user_id" not in data["orders"][0]
    assert data["drafts"][0]["channel"] == "@kanal" and data["drafts"][0]["price_heard"] == "olti million"
    assert data["channel"] == "@kanal" and data["location"] is False and "-100" not in json.dumps(data)


async def test_confirm_sell_and_undo(post, client, db, add, add_order):
    order = add_order(add(stock=1))
    db.set_setting("location", "41.1,69.2")
    status, data = await post("order", {"id": order, "action": "confirm"})
    assert status == 200 and "xabar yuborildi" in data["note"] and data["state"]["products"][0]["stock"] == 0
    assert "tasdiqlandi" in sent(client, ALI)[0].text
    assert any(isinstance(c, SendLocation) and c.chat_id == ALI for c in client.session.calls)
    assert (await post("order", {"id": order, "action": "confirm"}))[0] == 409
    assert (await post("order", {"id": order, "action": "sold"}))[0] == 200
    assert db.get_product(1)["stock"] == 0
    status, data = await post("order", {"id": order, "action": "undo"})
    assert status == 200 and db.get_product(1)["stock"] == 1 and data["state"]["orders"] == []
    assert len(sent(client, ALI)) == 1  # sotilgan narsa qaytarilsa, xaridorga yozilmaydi
    assert (await post("order", {"id": order, "action": "undo"}))[0] == 409 and db.get_product(1)["stock"] == 1


async def test_undo_of_confirmed_and_reject_tell_customer(post, client, db, add, add_order):
    product = add(stock=2)
    first, second = add_order(product), add_order(product, VALI)
    await post("order", {"id": first, "action": "confirm"})
    assert "Xaridorga xabar berildi" in (await post("order", {"id": first, "action": "undo"}))[1]["note"]
    assert "bekor qilindi" in sent(client, ALI)[-1].text and db.get_product(product)["stock"] == 2
    assert (await post("order", {"id": second, "action": "reject"}))[0] == 200
    assert "qabul qila olmadi" in sent(client, VALI)[-1].text
    assert (await post("order", {"id": second, "action": "reject"}))[0] == 409


async def test_order_without_stock_or_reachable_customer(post, client, db, add, add_order):
    empty = add_order(add(stock=0))
    assert (await post("order", {"id": empty, "action": "confirm"}))[0] == 409
    assert db.get_order(empty)["status"] == "new"
    client.session.fail_methods[SendMessage] = ERROR
    status, data = await post("order", {"id": add_order(add(stock=1)), "action": "confirm"})
    assert status == 200 and "telefon qiling" in data["note"] and "Lokatsiya kiritilmagan" in data["note"]


@pytest.mark.parametrize("body", [{}, {"id": 1}, {"id": 1, "action": "x"}, {"id": 1, "action": ["sold"]}])
async def test_unknown_actions(post, db, add, add_order, add_draft, body):
    add_order(add())
    add_draft()
    for path in ("order", "product", "draft"):
        assert (await post(path, body))[0] in (400, 404, 409)
    assert db.get_order(1)["status"] == "new" and db.get_product(1) and db.get_draft(1)


async def test_product_sold_and_hidden(post, db, add):
    product = add(stock=1)
    assert "Qoldiq: 0" in (await post("product", {"id": product, "action": "sold"}))[1]["note"]
    assert (await post("product", {"id": product, "action": "sold"}))[0] == 409
    assert (await post("product", {"id": product, "action": "hide"}))[1]["state"]["products"] == []
    assert (await post("product", {"id": product, "action": "hide"}))[0] == 404


async def test_edit_changes_only_sent_fields(post, db, add):
    product = add(stock=2)
    db.sell_product(product)  # oyna ochiq turganda botda sotildi
    assert (await post("product/save", {"id": product, "values": {"price": "3,2 mln", "color": ""}}))[0] == 200
    saved = db.get_product(product)
    assert (saved["price"], saved["color"], saved["stock"], saved["name"]) == (3_200_000, None, 1, "Route")
    await post("product/save", {"id": product, "values": {"size": "58"}})
    assert db.get_product(product)["height_min"] == 181
    await post("product/save", {"id": product, "values": {"height": "150-190", "size": "50"}})
    assert (db.get_product(product)["height_min"], db.get_product(product)["size"]) == (150, "50")


@pytest.mark.parametrize("values, error", [
    ({"price": "arzon"}, "Narxi: "), ({"stock": "-1"}, "Qoldig'i: "), ({"stock": ""}, "Qoldig'i: "),
    ({"name": " "}, "Nomi: "), ({"type": "helmet"}, "Turi: "), ({"video_url": "javascript:alert(1)"}, "Video: "),
    ({"price": 5}, "noto'g'ri"), (None, "noto'g'ri"), ([], "noto'g'ri"),
])
async def test_bad_values_are_rejected(post, db, add, values, error):
    product = add()
    before = db.get_product(product)
    status, data = await post("product/save", {"id": product, "values": values})
    assert status == 400 and error in data["error"] and db.get_product(product) == before


async def test_unknown_columns_are_ignored(post, db, add):
    product = add()
    await post("product/save", {"id": product, "values": {"active": "0", "id": "9", "fits": "x"}})
    assert db.get_product(product)["fits"] is None


async def test_create_product(post, db):
    assert (await post("product/save", {"section": "acc", "values": {"name": "Qulf"}}))[1]["error"].startswith("Qoldig'i")
    for section in (None, "x", ["acc"]):
        assert (await post("product/save", {"section": section, "values": {}}))[0] == 400
    status, data = await post("product/save", {"section": "acc", "values": {"name": "Qulf <b>", "stock": "4"}})
    assert status == 200 and (data["state"]["products"][0]["name"], db.get_product(1)["stock"]) == ("Qulf <b>", 4)


async def test_draft_is_saved_and_published(post, client, db, add_draft):
    draft = add_draft(price_heard="olti million")
    db.set_setting("channel", "-100|@kanal")
    assert (await post("draft", {"id": draft, "action": "save", "values": {}}))[1]["error"].startswith("Qoldig'i")
    assert db.get_draft(draft) and not db.shop_products()
    status, data = await post("draft", {"id": draft, "action": "save", "values": {"stock": "1", "price": "5 mln"}})
    assert status == 200 and data["state"]["drafts"] == [] and db.get_product(1)["price"] == 5_000_000
    assert any(isinstance(c, SendVideo) and c.chat_id == -100 for c in client.session.calls)
    assert "kanaliga chiqdi" in sent(client, OWNER)[-1].text
    assert (await post("draft", {"id": draft, "action": "save", "values": {"stock": "1"}}))[0] == 409


async def test_draft_is_cancelled(post, db, add_draft):
    draft = add_draft()
    assert (await post("draft", {"id": draft, "action": "cancel"}))[1]["state"]["drafts"] == []
    assert not db.shop_products()


async def test_draft_cover(shop, db, add_draft, tmp_path):
    draft = add_draft(frame_at=0.2)
    make_video(tmp_path / "media" / "uniq.mp4")
    response = await shop.get(f"/api/seller/draft/{draft}/cover", headers=signed(OWNER))
    assert response.status == 200 and response.content_type == "image/jpeg"
    db.cancel_draft(draft)
    assert (await shop.get(f"/api/seller/draft/{draft}/cover", headers=signed(OWNER))).status == 404


async def test_settings(post, db):
    assert (await post("setting", {"key": "delivery", "value": " Bepul "}))[0] == 200
    assert db.get_settings() == {"delivery": "Bepul"}
    for body in ({"key": "channel", "value": "-1|x"}, {"key": "location", "value": "1"}, {"key": "delivery"},
                 {"key": "delivery", "value": "x" * 501}):
        assert (await post("setting", body))[0] == 400
    await post("setting", {"key": "delivery", "value": ""})
    assert db.get_settings() == {}
