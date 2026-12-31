from aiogram.exceptions import TelegramNetworkError
from aiogram.methods import CopyMessage, GetMe

from bot import keyboards as kb
from tests.conftest import ALI, OWNER, VALI


async def order(client, product, user=ALI, height=172):
    await client.press(user, kb.PickCb(product=product, height=height))
    await client.press(user, kb.DeliveryCb(kind="pickup"))
    await client.send(user, "Ali <b>")
    await client.send(user, "901234567")


async def test_full_bike_order(client, add):
    product = add()
    add(name="Kichik", height_min=150, height_max=160)
    await client.send(ALI, "/start")
    assert kb.SectionCb(section="part").pack() in client.buttons()
    await client.press(ALI, kb.SectionCb(section="bike"))
    await client.press(ALI, kb.TypeCb(section="bike", type="track"))
    await client.send(ALI, "baland")
    assert "santimetrda" in client.all_text(ALI)
    await client.send(ALI, "172")
    assert "Route" in client.all_text(ALI) and "2 500 000 so'm" in client.all_text(ALI)
    assert "Kichik" not in client.all_text(ALI)

    await order(client, product)
    seller = client.all_text(OWNER)
    for part in ("#1", "Route", "2 500 000", "Ali &lt;b&gt;", "+998901234567", "172 sm", "@user100"):
        assert part in seller
    assert "qabul qilindi" in client.all_text(ALI)
    assert client.db.get_product(product)["stock"] == 1


async def test_contact_button_gives_phone(client, add):
    await client.press(ALI, kb.PickCb(product=add(), height=0))
    await client.press(ALI, kb.DeliveryCb(kind="delivery"))
    await client.send(ALI, "Ali")
    await client.send(ALI, contact={"phone_number": "998901112233", "first_name": "Ali"})
    assert client.db.open_orders()[0]["phone"] == "+998901112233"


async def test_second_order_warns_seller(client, add):
    product = add()
    await order(client, product, ALI)
    assert "ochiq buyurtma bor" not in client.all_text(OWNER)
    await order(client, product, VALI)
    assert "yana 1 ta ochiq buyurtma" in client.all_text(OWNER) and "#1" in client.all_text(OWNER)


async def test_same_customer_cannot_order_twice(client, add):
    product = add()
    await order(client, product)
    await client.press(ALI, kb.PickCb(product=product, height=0))
    assert "buyurtmangiz bor" in client.alerts()[0]


async def test_out_of_stock_is_preorder(client, add):
    product = add(stock=0)
    await client.press(ALI, kb.TypeCb(section="bike", type=kb.ANY))
    await client.send(ALI, "170")
    assert "Hozir qolmagan" in client.all_text(ALI)
    await order(client, product)
    assert "Oldindan buyurtma" in client.all_text(OWNER)
    assert client.db.get_order(1)["preorder"] == 1


async def test_missing_facts_are_stated(client, add):
    add(brake="no")
    add(name="Java", brake=None, price=None, height_min=None, height_max=None)
    await client.press(ALI, kb.TypeCb(section="bike", type=kb.ANY))
    await client.send(ALI, "170")
    text = client.all_text(ALI)
    assert "Tormozi yo'q" in text and "noma'lum" in text and "Narxi: <b>sotuvchi aytadi</b>" in text
    assert "aniqlanmadi" not in text


async def test_parts_skip_height_and_show_fit(client, add):
    add(section="part", name="Zanjir", type="chain", fits=None, brake=None, height_min=None, height_max=None)
    await client.press(ALI, kb.SectionCb(section="part"))
    assert kb.TypeCb(section="part", type="chain").pack() in client.buttons()
    assert kb.TypeCb(section="part", type="pedal").pack() not in client.buttons()
    await client.press(ALI, kb.TypeCb(section="part", type="chain"))
    text = client.all_text(ALI)
    assert "Zanjir" in text and "mosligi noma'lum" in text and "Tormozi" not in text


async def test_pagination(client, add):
    for number in range(7):
        add(section="acc", type="lock", name=f"Qulf{number}")
    await client.press(ALI, kb.TypeCb(section="acc", type=kb.ANY))
    more = kb.PageCb(section="acc", type=kb.ANY, height=0, offset=5).pack()
    assert more in client.buttons()
    await client.press(ALI, more)
    assert "Qulf1" in client.all_text(ALI) and "Qulf6" not in client.all_text(ALI)


async def test_question_goes_to_seller_and_back(client):
    await client.send(ALI, "Rangi qanaqa?")
    copy = next(c for c in client.session.calls if isinstance(c, CopyMessage))
    assert (copy.chat_id, copy.from_chat_id) == (OWNER, ALI)
    relay = client.db._one("SELECT MAX(message_id) AS id FROM seller_messages")["id"]
    await client.send(OWNER, "Qora", reply_to_message=client._message(OWNER, text="x") | {"message_id": relay})
    copy = next(c for c in client.session.calls if isinstance(c, CopyMessage))
    assert (copy.chat_id, copy.from_chat_id) == (ALI, OWNER)


async def test_known_terms_are_answered_with_option_to_ask(client):
    await client.send(ALI, "Kafolat bormi?")
    assert "sotuvchi aytadi" in client.all_text(ALI) and client.texts(OWNER)
    client.db.set_setting("warranty", "6 oy")
    await client.send(ALI, "Kafolat bormi?")
    assert "6 oy" in client.all_text(ALI) and not client.texts(OWNER)
    question = client._message(ALI, text="Kafolat bormi?")
    await client.press(ALI, kb.MenuCb(action="ask"), reply_to_message=question)
    assert any(isinstance(c, CopyMessage) and c.message_id == question["message_id"] for c in client.session.calls)


async def test_order_is_kept_when_seller_is_unreachable(client, add):
    client.session.fail_for[OWNER] = TelegramNetworkError(method=GetMe(), message="uzildi")
    await order(client, add())
    assert len(client.db.open_orders()) == 1 and "qabul qilindi" in client.all_text(ALI)
    await client.send(ALI, "Savol")
    assert "yuborib bo'lmadi" in client.all_text(ALI)


async def test_customer_cannot_use_seller_side(client, add):
    product = add()
    for command in ("/qoshish", "/mahsulotlar", "/buyurtmalar", "/sozlamalar"):
        await client.send(ALI, command)
        assert "Bunday buyruq yo'q" in client.all_text(ALI)
    await client.press(ALI, kb.ProductCb(action="hide_ok", id=product))
    await client.press(ALI, kb.ProductCb(action="other", id=product))
    assert client.db.get_product(product)["stock"] == 1


async def test_group_messages_are_ignored(client):
    message = client._message(ALI, text="salom") | {"chat": {"id": -5, "type": "group", "title": "g"}}
    await client._feed(message=message)
    assert client.session.calls == []
