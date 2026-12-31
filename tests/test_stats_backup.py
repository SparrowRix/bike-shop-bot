import sqlite3
from dataclasses import replace
from datetime import datetime

import pytest
from aiogram.exceptions import TelegramBadRequest
from aiogram.methods import GetMe, SendDocument
from aiohttp.test_utils import TestClient, TestServer

from bot import keyboards as kb
from bot.backup import KEEP, SENT_DAY, backup_if_due, send_backup
from bot.db import TASHKENT, Database
from bot.restore import restore
from bot.web.server import create_app
from tests.conftest import ALI, CONFIG, OWNER, VALI
from tests.test_web import signed

NIGHT = datetime(2026, 12, 31, 3, 5, tzinfo=TASHKENT)


# --- hisobot ---

@pytest.fixture
def order(db):
    def _order(product, user=ALI):
        return db.add_order(user_id=user, username=None, name="Ali", phone="+998901234567",
                            product=db.get_product(product), height=None, delivery="pickup")["id"]
    return _order


def test_people_are_counted_once(db, add, order):
    product = add(stock=9)
    for user in (ALI, ALI, VALI, OWNER):
        db.add_visit(user, product)
    db.sell_order(order(product))
    db.sell_order(order(product))
    order(product, VALI)
    db.cancel_deal(1)
    db.sell_order(order(product, OWNER))
    db.sell_product(product)
    stats = db.stats(7, OWNER)
    assert (stats["visitors"], stats["contacts"], stats["orders"]) == (2, 2, 3)
    assert (stats["buyers"], stats["sold"], stats["direct"]) == (1, 1, 1)
    assert stats["top"] == [{"name": "Route", "views": 2, "orders": 3}]


def test_old_days_are_left_out(db, add, order):
    order(add())
    db.conn.execute("UPDATE orders SET created_at = '2020-01-01T00:00:00+00:00'")
    db.conn.execute("INSERT INTO visits VALUES ('2020-01-01', 5)")
    stats = db.stats(30, OWNER)
    assert (stats["visitors"], stats["contacts"], stats["top"], stats["since"]) == (0, 0, [], "2020-01-01")


def test_failed_sale_is_not_counted(db, add):
    assert not db.sell_product(add(stock=0))
    assert db.stats(7, OWNER)["direct"] == 0


async def test_bot_counts_customers_but_not_owner(client, db, add):
    product = add()
    await client.send(ALI, f"/start p{product}")
    await client.press(VALI, kb.MenuCb(action="home"))
    await client.send(OWNER, f"/start p{product}")
    await client.send(OWNER, "/xaridor")
    stats = db.stats(7, OWNER)
    assert stats["visitors"] == 2 and stats["top"][0]["views"] == 1


async def test_mini_app_counts_only_signed_customers(client, db, add, tmp_path):
    product = add()
    async with TestClient(TestServer(create_app(client.bot, db, CONFIG, tmp_path))) as shop:
        for headers in ({}, signed(ALI, token="999:boshqa"), signed(OWNER)):
            await shop.get("/api/catalog", headers=headers)
            assert (await shop.post("/api/view", json={"product": product}, headers=headers)).status == 200
        assert db.stats(7, OWNER)["visitors"] == 0
        await shop.get("/api/catalog", headers=signed(ALI))
        await shop.post("/api/view", json={"product": product}, headers=signed(VALI))
        await shop.post("/api/view", json={"product": 99}, headers=signed(VALI))
        response = await shop.get("/api/seller/stats?days=14", headers=signed(OWNER))
        data = await response.json()
        assert data["visitors"] == 2 and data["top"] == [{"name": "Route", "views": 1, "orders": 0}]
        assert (await shop.get("/api/seller/stats?days=9999999999", headers=signed(OWNER))).status == 400


# --- zaxira nusxa ---

@pytest.fixture
def disk(tmp_path):
    database = Database(str(tmp_path / "shop.db"))
    yield database, replace(CONFIG, db_path=str(tmp_path / "shop.db"))
    database.close()


def add_lock(db, name="Qulf"):
    return db.add_product({"section": "acc", "name": name, "stock": 1})


async def test_backup_is_sent_once_a_day(client, disk, tmp_path):
    db, config = disk
    add_lock(db)
    assert not await backup_if_due(client.bot, db, config, NIGHT.replace(hour=2))
    assert await backup_if_due(client.bot, db, config, NIGHT)
    assert not await backup_if_due(client.bot, db, config, NIGHT.replace(hour=20))
    assert await backup_if_due(client.bot, db, config, NIGHT.replace(year=2027, month=1, day=1))
    documents = [c for c in client.session.calls if isinstance(c, SendDocument)]
    assert [d.chat_id for d in documents] == [OWNER, OWNER] and "Mahsulot: 1 ta" in documents[0].caption
    copy = sqlite3.connect(tmp_path / "backups" / "shop-2026-12-31.db")
    assert copy.execute("SELECT name FROM products").fetchall() == [("Qulf",)]
    copy.close()


async def test_failed_backup_is_retried(client, disk):
    db, config = disk
    client.session.fail_methods[SendDocument] = TelegramBadRequest(method=GetMe(), message="x")
    with pytest.raises(TelegramBadRequest):
        await backup_if_due(client.bot, db, config, NIGHT)
    assert SENT_DAY not in db.get_settings()
    client.session.fail_methods.clear()
    assert await backup_if_due(client.bot, db, config, NIGHT)


async def test_only_last_copies_are_kept(client, disk, tmp_path):
    db, config = disk
    for day in range(1, 11):
        await send_backup(client.bot, db, config, NIGHT.replace(day=day))
    names = sorted(f.name for f in (tmp_path / "backups").iterdir())
    assert len(names) == KEEP and names[0] == "shop-2026-12-04.db"


async def test_restore(client, disk, tmp_path):
    db, config = disk
    add_lock(db)
    await send_backup(client.bot, db, config, NIGHT)
    add_lock(db, "Keyin qo'shilgan")
    db.close()
    content = (tmp_path / "backups" / "shop-2026-12-31.db").read_bytes()
    assert restore(content, config.db_path) == (1, 0)
    restored = Database(config.db_path)
    assert [p["name"] for p in restored.shop_products()] == ["Qulf"]
    restored.close()
    old = Database(f"{config.db_path}.old")
    assert len(old.shop_products()) == 2
    old.close()


@pytest.mark.parametrize("content", [b"", b"bu baza emas" * 500])
def test_bad_copy_changes_nothing(disk, content):
    db, config = disk
    add_lock(db)
    with pytest.raises(SystemExit):
        restore(content, config.db_path)
    assert len(db.shop_products()) == 1


async def test_backup_command_is_only_for_owner(client, disk):
    db, config = disk
    client.dp["db"], client.dp["config"] = db, config
    await client.send(ALI, "/zaxira")
    assert not any(isinstance(c, SendDocument) for c in client.session.calls)
    await client.send(OWNER, "/zaxira")
    assert [c.chat_id for c in client.session.calls if isinstance(c, SendDocument)] == [OWNER]
