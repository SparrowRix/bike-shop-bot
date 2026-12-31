import re
import sqlite3

import pytest
from aiogram.exceptions import TelegramBadRequest
from aiogram.methods import CopyMessage, EditMessageReplyMarkup, GetMe, SendMessage
from aiohttp.test_utils import TestClient, TestServer

from bot import keyboards as kb
from bot import staff
from bot.db import Database
from bot.handlers import seller as seller_handlers
from bot.web.seller import ROUTES
from bot.web.server import create_app
from bot.worker import VideoWorker
from tests.conftest import ALI, CONFIG, OWNER, VALI
from tests.test_web import signed

HELPER, SECOND = 300, 400
ERROR = TelegramBadRequest(method=GetMe(), message="blocked")


@pytest.fixture
def hire(db):
    def _hire(user=HELPER, rights="orders products"):
        db.request_seller(user, f"User{user}", None)
        db.activate_seller(user, set(rights.split()))
    return _hire


@pytest.fixture
def order(db, add):
    def _order(user=ALI):
        return db.add_order(user_id=user, username=None, name="Ali", phone="+998901234567",
                            product=db.get_product(add()), height=None, delivery="pickup")
    return _order


@pytest.fixture
async def post(client, db, tmp_path):
    async with TestClient(TestServer(create_app(client.bot, db, CONFIG, tmp_path))) as http:
        async def _post(path, body=None, user=OWNER):
            send = http.post(f"/api/{path}", json=body, headers=signed(user)) if body is not None \
                else http.get(f"/api/{path}", headers=signed(user))
            response = await send
            return response.status, await response.json()
        yield _post


def sent_to(client, kind=SendMessage):
    return [c.chat_id for c in client.session.calls if isinstance(c, kind)]


# --- qo'shish ---

async def make_link(client):
    await client.press(OWNER, kb.InviteCb())
    return re.search(r"\?start=(s_\S+)", client.all_text(OWNER)).group(1)


async def test_invite_needs_owner_approval(client, db):
    token = await make_link(client)
    await client.send(HELPER, f"/start {token}")
    assert "sotuvchi bo'lmoqchi" in client.all_text(OWNER)
    assert staff.rights_of(db, CONFIG, HELPER) is None
    await client.send(HELPER, "/buyurtmalar")
    assert "Bunday buyruq yo'q" in client.all_text(HELPER)

    await client.press(OWNER, kb.TeamCb(action="approve", id=HELPER))
    assert staff.rights_of(db, CONFIG, HELPER) == {"orders", "products"}
    assert "sotuvchi qilib qo'shildingiz" in client.all_text(HELPER)
    await client.send(HELPER, "/buyurtmalar")
    assert "Ochiq buyurtma yo'q" in client.all_text(HELPER)

    await client.send(SECOND, f"/start {token}")
    assert "ishlatilgan" in client.all_text(SECOND) and not db.get_seller(SECOND)


async def test_owner_opening_link_does_not_waste_it(client, db):
    token = await make_link(client)
    await client.send(OWNER, f"/start {token}")
    await client.send(HELPER, f"/start {token}")
    assert db.get_seller(HELPER)["status"] == "pending"


def test_invite_expires(db):
    token = db.add_invite(1000, 60)
    assert not db.use_invite(token, 1061, 60)
    assert not db.use_invite("x" * 22, 1000, 60)


@pytest.mark.parametrize("user", [ALI, HELPER])
async def test_only_owner_manages_sellers(client, db, hire, user):
    hire(HELPER, " ".join(staff.RIGHTS))
    db.request_seller(ALI, "Ali", None)
    await client.send(user, "/sotuvchilar")
    await client.press(user, kb.InviteCb())
    for action, right in (("approve", ""), ("right", "backup"), ("remove_ok", "")):
        await client.press(user, kb.TeamCb(action=action, id=ALI, right=right))
    assert db.get_seller(ALI)["status"] == "pending" and not db._all("SELECT * FROM invites")


async def test_removed_seller_loses_access_at_once(client, db, hire):
    hire()
    await client.press(OWNER, kb.TeamCb(action="remove_ok", id=HELPER))
    assert "sotuvchisi emassiz" in client.all_text(HELPER) and not db.list_sellers()
    await client.send(HELPER, "/mahsulotlar")
    assert "Bunday buyruq yo'q" in client.all_text(HELPER)


# --- imkoniyatlar ---

def test_every_action_has_a_right():
    known = {*staff.RIGHTS, "any"}
    for observer in (seller_handlers.router.message, seller_handlers.router.callback_query):
        for handler in observer.handlers:
            assert handler.flags.get("right") in known, handler.callback.__name__


async def test_rights_are_switched_one_by_one(client, db, hire):
    hire(rights="")
    commands = {"orders": "/buyurtmalar", "products": "/mahsulotlar", "settings": "/sozlamalar"}
    for right, command in commands.items():
        await client.send(HELPER, command)
        assert client.texts(HELPER) == [staff.DENIED]
        await client.press(OWNER, kb.TeamCb(action="right", id=HELPER, right=right))
        await client.send(HELPER, command)
        assert staff.DENIED not in client.texts(HELPER)
        await client.press(OWNER, kb.TeamCb(action="right", id=HELPER, right=right))
        await client.send(HELPER, command)
        assert client.texts(HELPER) == [staff.DENIED]


async def test_unknown_right_is_ignored(client, db, hire):
    hire()
    await client.press(OWNER, kb.TeamCb(action="right", id=HELPER, right="sellers"))
    assert staff.rights_of(db, CONFIG, HELPER) == {"orders", "products"}
    db.set_seller_rights(HELPER, {"sellers"})
    assert staff.rights_of(db, CONFIG, HELPER) == set()


async def test_buttons_check_rights_too(client, db, hire, order):
    hire(rights="stats")
    saved = order()
    await client.press(HELPER, kb.OrderCb(action="confirm", id=saved["id"]))
    await client.press(HELPER, kb.ProductCb(action="hide_ok", id=saved["product_id"]))
    assert client.alerts() == [staff.DENIED]
    assert db.get_order(saved["id"])["status"] == "new" and db.get_product(saved["product_id"])


async def test_right_taken_in_the_middle_stops_editing(client, db, hire):
    hire()
    await client.send(HELPER, "/qoshish")
    await client.press(HELPER, kb.NewCb(section="bike"))
    db.set_seller_rights(HELPER, {"orders"})
    await client.send(HELPER, "Java")
    assert client.texts(HELPER) == [staff.DENIED]


async def test_seller_without_orders_does_not_see_buyers(client, db, hire, order):
    hire(rights="products")
    product = order()["product_id"]
    db.update_product(product, {"stock": 2})
    await client.press(HELPER, kb.ProductCb(action="sold", id=product))
    text = client.all_text(HELPER)
    assert "Sotildi" in text and "Ali" not in text and "998" not in text


async def test_backup_goes_to_helper_and_owner_knows(client, db, hire, tmp_path, monkeypatch):
    hire(rights="backup")
    seen = []

    async def fake(bot, db, config, now, chat_id):
        seen.append(chat_id)
    monkeypatch.setattr(seller_handlers, "send_backup", fake)
    await client.send(HELPER, "/zaxira")
    assert seen == [HELPER] and "zaxira nusxa oldi" in client.all_text(OWNER)


# --- jamoa ---

async def test_everyone_with_orders_gets_the_question(client, db, hire):
    hire(HELPER)
    hire(SECOND, "products")
    await client.send(ALI, "Rangi qanaqa?")
    assert sent_to(client, CopyMessage) == [OWNER, HELPER]
    relay = db._one("SELECT max(message_id) AS id FROM seller_messages WHERE chat_id = ?", (HELPER,))["id"]
    await client.send(HELPER, "Qora", reply_to_message=client._message(HELPER, text="x") | {"message_id": relay})
    assert ALI in sent_to(client, CopyMessage)
    assert "User300 xaridorga javob berdi: Qora" in client.all_text(OWNER)


async def test_same_message_number_in_two_chats(db):
    db.add_relay(OWNER, 5, ALI, "q1")
    db.add_relay(HELPER, 5, VALI, "q2")
    assert db.get_relay(OWNER, 5)["user_id"] == ALI and db.get_relay(HELPER, 5)["user_id"] == VALI


async def test_blocked_helper_does_not_stop_others(client, db, hire):
    hire(HELPER)
    hire(SECOND)
    client.session.fail_for[HELPER] = ERROR
    await client.send(ALI, "Rangi qanaqa?")
    assert sent_to(client, CopyMessage) == [OWNER, SECOND]
    assert "yubordim" in client.all_text(ALI)
    client.session.fail_for |= {OWNER: ERROR, SECOND: ERROR}
    await client.send(ALI, "Rangi qanaqa?")
    assert "yuborib bo'lmadi" in client.all_text(ALI)


async def test_order_is_taken_once(client, db, hire, add, post):
    hire()
    product = add(stock=2)
    status, _ = await post("order", {"product": product, "name": "Ali", "phone": "901234567", "delivery": "pickup"}, ALI)
    assert status == 200 and {OWNER, HELPER} <= set(sent_to(client))
    await client.press(HELPER, kb.OrderCb(action="confirm", id=1))
    assert "User300 tasdiqladi" in client.all_text(OWNER)
    edited = [c for c in client.session.calls if isinstance(c, EditMessageReplyMarkup) and c.chat_id == OWNER]
    assert edited[0].reply_markup.inline_keyboard[0][0].callback_data == kb.OrderCb(action="sold", id=1).pack()
    await client.press(OWNER, kb.OrderCb(action="confirm", id=1))
    assert "allaqachon" in client.alerts()[0] and db.get_product(product)["stock"] == 1


async def test_mini_app_action_is_told_to_team(client, db, hire, order, post):
    hire()
    saved = order()
    status, _ = await post("seller/order", {"id": saved["id"], "action": "reject"}, HELPER)
    assert status == 200 and "rad etdi" in client.all_text(OWNER) and not client.texts(HELPER)


async def test_video_card_goes_to_uploader(client, db, hire):
    hire()
    worker = VideoWorker(client.bot, db, CONFIG, None)

    async def card(added_by):
        video = db.add_video(file_id="f", unique_id="u", mime_type="video/mp4", video_url=None, caption=None,
                             queued=True, added_by=added_by)
        db.finish_video(video, [{"section": "bike", "name": "Java", "price": 1}])
        client.session.calls.clear()
        await worker.send_cards()
        return sent_to(client)
    assert await card(HELPER) == [HELPER]
    assert await card(None) == [OWNER]
    client.session.fail_for[HELPER] = ERROR
    assert await card(HELPER) == [OWNER]
    client.session.fail_for.clear()
    db.set_seller_rights(HELPER, {"orders"})
    assert await card(HELPER) == [OWNER]


def test_sellers_are_not_customers_in_stats(db, hire, order):
    order(HELPER)
    db.add_visit(HELPER)
    assert db.stats(7, OWNER)["contacts"] == 1
    hire()
    stats = db.stats(7, OWNER)
    assert (stats["contacts"], stats["visitors"], stats["top"]) == (0, 0, [])


# --- mini app ---

async def test_panel_sends_only_allowed_parts(db, hire, order, post):
    order()
    video = db.add_video(file_id="f", unique_id="u", mime_type="video/mp4", video_url=None, caption=None, queued=True)
    db.finish_video(video, [{"section": "bike", "name": "Java", "price": 1}])
    parts = {"orders": "orders", "products": "drafts", "settings": "settings"}
    for right in staff.RIGHTS:
        hire(rights=right)
        db.set_seller_rights(HELPER, {right})
        _, state = await post("seller", user=HELPER)
        assert state["rights"] == [right] and state["sellers"] == []
        for other, part in parts.items():
            assert bool(state[part]) is (other == right), (right, part)


async def test_routes_check_rights(db, hire, post):
    hire(rights="")
    for route in ROUTES:
        path = route.path.removeprefix("/api/").replace(r"{draft:\d{1,12}}", "1")
        status, _ = await post(path, {} if route.method == "POST" else None, HELPER)
        assert status == (200 if path == "seller" else 403), path


async def test_owner_manages_in_mini_app(client, db, post):
    _, data = await post("seller/team", {"action": "invite"})
    await client.send(HELPER, f"/start {data['link'].split('start=')[1]}")
    status, data = await post("seller/team", {"action": "approve", "id": HELPER})
    assert status == 200 and data["state"]["sellers"][0]["rights"] == ["orders", "products"]
    _, data = await post("seller/team", {"action": "right", "id": HELPER, "right": "stats", "on": True})
    assert "stats" in data["state"]["sellers"][0]["rights"]
    assert (await post("seller/stats?days=7", user=HELPER))[0] == 200
    for body in ({"action": "right", "id": HELPER, "right": "sellers", "on": True}, {"action": "approve", "id": HELPER},
                 {"action": "remove", "id": 999}):
        assert (await post("seller/team", body))[0] == 409
    for body in ({}, {"action": ["x"]}, {"action": "right", "id": HELPER, "right": [], "on": True}):
        assert (await post("seller/team", body))[0] == 400
    assert (await post("seller/team", {"action": "remove", "id": HELPER}))[0] == 200
    assert (await post("seller", user=HELPER))[0] == 403


def test_old_database_is_upgraded(tmp_path):
    path = tmp_path / "old.db"
    old = sqlite3.connect(path)
    old.executescript("CREATE TABLE relays (owner_message_id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL);"
                      "INSERT INTO relays VALUES (7, 100);")
    old.close()
    for _ in range(2):
        db = Database(str(path))
        db.move_old_relays(OWNER)
        assert db.get_relay(OWNER, 7) == {"user_id": 100, "topic": None}
        db.close()
