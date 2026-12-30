import pytest
from aiogram.exceptions import TelegramForbiddenError
from aiogram.methods import GetMe

from bot import keyboards as kb
from bot.db import Database
from tests.conftest import ALI, OWNER, VALI
from tests.test_customer import order


async def fill_bike(client):
    await client.press(OWNER, kb.NewCb(section="bike"))
    await client.send(OWNER, "Chicano")
    await client.press(OWNER, kb.ValueCb(field="type", value="track"))
    await client.send(OWNER, "54")
    await client.send(OWNER, "Qora")
    await client.press(OWNER, kb.SkipCb(field="brake"))
    await client.send(OWNER, "3,5 mln")
    await client.send(OWNER, "2")
    await client.press(OWNER, kb.SkipCb(field="note"))


async def test_add_bike_from_forwarded_video(client):
    origin = {"type": "channel", "date": 1, "message_id": 77,
              "chat": {"id": -100, "type": "channel", "title": "V", "username": "velikolaman"}}
    video = {"file_id": "f", "file_unique_id": "u", "width": 1, "height": 1, "duration": 1}
    await client.send(OWNER, video=video, forward_origin=origin)
    await fill_bike(client)
    review = client.all_text(OWNER)
    assert "Mos bo'y: 167-175 sm" in review and "Tormozi: aniqlanmadi" in review
    assert client.db.list_products(10, 0) == []  # tasdiqsiz katalogga tushmaydi

    await client.press(OWNER, kb.DraftCb(action="edit"))
    await client.press(OWNER, kb.EditCb(field="price"))
    await client.send(OWNER, "3 400 000")
    assert "3 400 000 so'm" in client.all_text(OWNER)
    await client.press(OWNER, kb.DraftCb(action="save"))
    product = client.db.list_products(10, 0)[0]
    assert (product["price"], product["stock"], product["brake"]) == (3_400_000, 2, None)
    assert product["video_url"] == "https://t.me/velikolaman/77"


async def test_cancel_and_required_fields(client):
    await client.press(OWNER, kb.NewCb(section="acc"))
    await client.press(OWNER, kb.SkipCb(field="name"))
    await client.send(OWNER, sticker={"file_id": "f", "file_unique_id": "u", "type": "regular", "width": 1,
                                      "height": 1, "is_animated": False, "is_video": False})
    assert "Matn" in client.all_text(OWNER)
    await client.send(OWNER, "/bekor")
    await client.press(OWNER, kb.DraftCb(action="save"))
    assert client.db.list_products(10, 0) == []


async def test_edit_does_not_restore_stock_sold_meanwhile(client, add):
    product = add(stock=2)
    await client.press(OWNER, kb.ProductCb(action="edit", id=product))
    await client.press(OWNER, kb.EditCb(field="color"))
    await client.send(OWNER, "Qizil")
    client.db.sell_product(product)
    await client.press(OWNER, kb.DraftCb(action="save"))
    saved = client.db.get_product(product)
    assert (saved["color"], saved["stock"]) == ("Qizil", 1)


async def test_sold_reduces_stock_to_preorder(client, add):
    product = add(stock=1)
    await client.press(OWNER, kb.ProductCb(action="sold", id=product))
    assert "Qoldiq: 0" in client.all_text(OWNER) and "oldindan" in client.all_text(OWNER)
    await client.press(OWNER, kb.ProductCb(action="sold", id=product))
    assert "Qoldiq 0" in client.alerts()[0]


async def test_seller_chooses_between_two_customers(client, add):
    product = add(stock=1)
    await order(client, product, ALI)
    await order(client, product, VALI)
    await client.press(OWNER, kb.ProductCb(action="sold", id=product))
    assert client.db.get_product(product)["stock"] == 1  # avval kimga sotilgani so'raladi
    assert kb.OrderCb(action="sold", id=2).pack() in client.buttons()

    await client.press(OWNER, kb.OrderCb(action="sold", id=2))
    assert client.db.get_product(product)["stock"] == 0
    assert "Yana 1 ta ochiq buyurtma" in client.all_text(OWNER)
    await client.press(OWNER, kb.OrderCb(action="sold", id=2))
    assert "yopilgan" in client.alerts()[0]
    await client.press(OWNER, kb.OrderCb(action="sold", id=1))
    assert "Qoldiq 0" in client.alerts()[0]
    await client.press(OWNER, kb.OrderCb(action="reject", id=1))
    assert "qabul qila olmadi" in client.all_text(ALI)
    assert client.db.open_orders() == []


async def test_reject_reports_unreachable_customer(client, add):
    await order(client, add())
    client.session.fail_for[ALI] = TelegramForbiddenError(method=GetMe(), message="blocked")
    await client.press(OWNER, kb.OrderCb(action="reject", id=1))
    assert "yetib bormadi" in client.all_text(OWNER)


async def test_settings(client):
    await client.press(OWNER, kb.SettingCb(key="delivery"))
    await client.send(OWNER, "Toshkent ichida <50 ming>")
    assert client.db.get_settings() == {"delivery": "Toshkent ichida <50 ming>"}
    await client.press(ALI, kb.MenuCb(action="terms"))
    assert "&lt;50 ming&gt;" in client.all_text(ALI) and "sotuvchi aytadi" in client.all_text(ALI)
    await client.press(OWNER, kb.SettingClearCb(key="delivery"))
    assert client.db.get_settings() == {}


async def test_seller_can_view_as_customer(client, add):
    add()
    await client.send(OWNER, "/xaridor")
    assert "Sizga nima kerak" in client.all_text(OWNER)
    await client.press(OWNER, kb.TypeCb(section="bike", type=kb.ANY))
    await client.send(OWNER, "170")
    assert "Route" in client.all_text(OWNER)


async def test_hide_product(client, add):
    product = add()
    await client.press(OWNER, kb.ProductCb(action="hide", id=product))
    assert client.db.get_product(product)
    await client.press(OWNER, kb.ProductCb(action="hide_ok", id=product))
    assert client.db.get_product(product) is None


@pytest.mark.parametrize("command", ["/mahsulotlar", "/buyurtmalar", "/sozlamalar", "/qoshish", "/start", "salom"])
async def test_commands_answer(client, add, command):
    await order(client, add())
    await client.send(OWNER, command)
    assert client.texts(OWNER)


def test_data_survives_restart(tmp_path):
    path = str(tmp_path / "data" / "shop.db")
    first = Database(path)
    product = first.get_product(first.add_product({"section": "acc", "name": "Qulf", "stock": 1}))
    first.add_order(user_id=1, username=None, name="Ali", phone="+998901234567", product=product,
                    height=None, delivery="pickup")
    first.close()
    second = Database(path)
    assert second.open_orders()[0]["product_name"] == "Qulf"
    second.close()


FILE = {"file_id": "f", "file_unique_id": "u"}


@pytest.mark.parametrize("content", [
    {"video_note": FILE | {"length": 1, "duration": 40}},
    {"document": FILE | {"mime_type": "video/mp4"}},
])
async def test_round_video_and_video_file_start_adding(client, content):
    origin = {"type": "channel", "date": 1, "message_id": 78,
              "chat": {"id": -100, "type": "channel", "title": "V", "username": "velikolaman"}}
    await client.send(OWNER, forward_origin=origin, **content)
    assert kb.NewCb(section="bike").pack() in client.buttons()
    await fill_bike(client)
    await client.press(OWNER, kb.DraftCb(action="save"))
    assert client.db.list_products(10, 0)[0]["video_url"] == "https://t.me/velikolaman/78"


async def test_other_files_do_not_start_adding(client):
    await client.send(OWNER, document=FILE | {"mime_type": "application/pdf"})
    assert "Sotuvchi bo'limi" in client.all_text(OWNER)
