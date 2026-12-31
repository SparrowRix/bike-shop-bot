import json
import secrets
import sqlite3
import time
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path

TASHKENT = timezone(timedelta(hours=5))

SCHEMA = """
CREATE TABLE IF NOT EXISTS products (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    section TEXT NOT NULL,
    name TEXT NOT NULL,
    type TEXT,
    size TEXT,
    height_min INTEGER,
    height_max INTEGER,
    color TEXT,
    brake TEXT,
    fits TEXT,
    price INTEGER,
    stock INTEGER NOT NULL CHECK (stock >= 0),
    note TEXT,
    video_url TEXT,
    active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS orders (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT NOT NULL,
    user_id INTEGER NOT NULL,
    username TEXT,
    name TEXT NOT NULL,
    phone TEXT NOT NULL,
    product_id INTEGER NOT NULL REFERENCES products(id),
    product_name TEXT NOT NULL,
    price INTEGER,
    height INTEGER,
    delivery TEXT NOT NULL,
    preorder INTEGER NOT NULL,
    status TEXT NOT NULL DEFAULT 'new'
);
CREATE INDEX IF NOT EXISTS orders_open ON orders(product_id, status);
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS seller_messages (
    chat_id INTEGER NOT NULL,
    message_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    topic TEXT,
    PRIMARY KEY (chat_id, message_id)
);
CREATE INDEX IF NOT EXISTS seller_messages_topic ON seller_messages(topic);
CREATE TABLE IF NOT EXISTS sellers (
    user_id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    username TEXT,
    rights TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'pending',
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS invites (token TEXT PRIMARY KEY, created_at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS videos (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    file_id TEXT NOT NULL,
    unique_id TEXT NOT NULL,
    mime_type TEXT NOT NULL,
    video_url TEXT,
    caption TEXT,
    status TEXT NOT NULL,
    attempts INTEGER NOT NULL DEFAULT 0,
    next_try_at REAL NOT NULL,
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS videos_queue ON videos(status, next_try_at);
CREATE TABLE IF NOT EXISTS drafts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    video_id INTEGER NOT NULL REFERENCES videos(id),
    data TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'new'
);
CREATE TABLE IF NOT EXISTS visits (
    day TEXT NOT NULL,
    user_id INTEGER NOT NULL,
    PRIMARY KEY (day, user_id)
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS views (
    day TEXT NOT NULL,
    product_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    PRIMARY KEY (day, product_id, user_id)
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS posts (
    product_id INTEGER PRIMARY KEY,
    chat_id INTEGER NOT NULL,
    message_id INTEGER NOT NULL,
    is_text INTEGER NOT NULL,
    shown TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS direct_sales (created_at TEXT NOT NULL, product_id INTEGER NOT NULL);
"""

# Sotuvchilarning o'z sinovlari hisobotga kirmaydi.
CUSTOMERS = "user_id NOT IN (SELECT user_id FROM sellers WHERE status = 'active' UNION SELECT :owner)"

PRODUCT_COLUMNS = (
    "section", "name", "type", "size", "height_min", "height_max", "color",
    "brake", "fits", "price", "stock", "note", "video_url", "frame_at",
    "clip_from", "clip_to",
)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _today() -> str:
    return datetime.now(TASHKENT).date().isoformat()


def check_copy(path: Path) -> tuple[int, int]:
    """Nusxa butunligini tekshirib, mahsulot va buyurtmalar sonini qaytaradi."""
    with closing(sqlite3.connect(path)) as conn:
        if conn.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise sqlite3.DatabaseError("nusxa buzilgan")
        return tuple(conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0] for table in ("products", "orders"))


class Database:
    def __init__(self, path: str):
        if path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        self.conn = sqlite3.connect(path)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA foreign_keys=ON")
        self.conn.executescript(SCHEMA)
        self._add_columns("videos", kind="TEXT NOT NULL DEFAULT 'video'", source_chat_id="INTEGER",
                          published="INTEGER NOT NULL DEFAULT 0", added_by="INTEGER")
        self._add_columns("products", frame_at="REAL", clip_from="REAL", clip_to="REAL")
        self._add_columns("drafts", product_id="INTEGER")
        if self._add_columns("drafts", published="INTEGER NOT NULL DEFAULT 0"):
            with self.conn:  # ilgari videoning hamma mahsuloti bitta postda chiqar edi
                self.conn.execute("UPDATE drafts SET published = 1 WHERE status = 'saved'"
                                  " AND video_id IN (SELECT id FROM videos WHERE published = 1)")

    def _add_columns(self, table: str, **columns: str) -> bool:
        """Eski bazaga keyin qo'shilgan ustunlarni qo'shadi. Yangi ustun qo'shilsa, True."""
        existing = {row["name"] for row in self._all(f"PRAGMA table_info({table})")}
        with self.conn:
            for name, definition in columns.items():
                if name not in existing:
                    self.conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {definition}")
        return not columns.keys() <= existing

    def move_old_relays(self, owner_id: int) -> None:
        """Bitta sotuvchi davridagi xabarlar egasining chatiga tegishli edi."""
        if self._one("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'relays'"):
            with self.conn:
                self.conn.execute(
                    "INSERT OR IGNORE INTO seller_messages SELECT ?, owner_message_id, user_id, NULL FROM relays",
                    (owner_id,))
                self.conn.execute("DROP TABLE relays")

    def close(self) -> None:
        self.conn.close()

    def _one(self, sql: str, args=()) -> dict | None:
        row = self.conn.execute(sql, args).fetchone()
        return dict(row) if row else None

    def _all(self, sql: str, args=()) -> list[dict]:
        return [dict(row) for row in self.conn.execute(sql, args)]

    # --- mahsulotlar ---

    def _insert_product(self, values: dict) -> int:
        columns = [c for c in PRODUCT_COLUMNS if c in values]
        marks = ", ".join("?" for _ in range(len(columns) + 1))
        cursor = self.conn.execute(
            f"INSERT INTO products ({', '.join(columns)}, created_at) VALUES ({marks})",
            [*(values[c] for c in columns), _now()],
        )
        return cursor.lastrowid

    def add_product(self, values: dict) -> int:
        with self.conn:
            return self._insert_product(values)

    def update_product(self, product_id: int, changes: dict) -> None:
        columns = [c for c in PRODUCT_COLUMNS if c in changes]
        if not columns:
            return
        with self.conn:
            self.conn.execute(
                f"UPDATE products SET {', '.join(f'{c} = ?' for c in columns)} WHERE id = ?",
                [*(changes[c] for c in columns), product_id],
            )

    def get_product(self, product_id: int) -> dict | None:
        return self._one("SELECT * FROM products WHERE id = ? AND active = 1", (product_id,))

    def hide_product(self, product_id: int) -> None:
        with self.conn:
            self.conn.execute("UPDATE products SET active = 0 WHERE id = ?", (product_id,))

    def list_products(self, limit: int, offset: int) -> list[dict]:
        return self._all(
            "SELECT * FROM products WHERE active = 1 ORDER BY id DESC LIMIT ? OFFSET ?",
            (limit, offset),
        )

    def shop_products(self) -> list[dict]:
        return self._all("SELECT * FROM products WHERE active = 1 ORDER BY stock > 0 DESC, id DESC")

    def product_videos(self) -> dict[int, dict]:
        """Sotuvdagi mahsulot raqami va uning videosi."""
        rows = self._all(
            "SELECT d.product_id, v.id, v.file_id, v.unique_id, p.frame_at, p.clip_from, p.clip_to FROM drafts d"
            " JOIN videos v ON v.id = d.video_id JOIN products p ON p.id = d.product_id"
            " WHERE d.status = 'saved' AND p.active = 1"
        )
        return {row.pop("product_id"): row for row in rows}

    def used_types(self, section: str) -> list[str]:
        rows = self._all(
            "SELECT DISTINCT type FROM products WHERE active = 1 AND section = ? AND type IS NOT NULL",
            (section,),
        )
        return [row["type"] for row in rows]

    def find_products(
        self, section: str, type_: str | None, height: int | None, limit: int, offset: int
    ) -> list[dict]:
        """Turi yoki bo'yi noma'lum mahsulot ham chiqadi: kartada bu ochiq yoziladi."""
        sql = "SELECT * FROM products WHERE active = 1 AND section = ?"
        args: list = [section]
        if type_:
            sql += " AND (type = ? OR type IS NULL)"
            args.append(type_)
        if height:
            sql += " AND (height_min IS NULL OR ? BETWEEN height_min AND height_max)"
            args.append(height)
        sql += " ORDER BY stock > 0 DESC, height_min IS NULL, type IS NULL, id DESC LIMIT ? OFFSET ?"
        return self._all(sql, (*args, limit, offset))

    def sell_product(self, product_id: int) -> bool:
        with self.conn:
            cursor = self.conn.execute(
                "UPDATE products SET stock = stock - 1 WHERE id = ? AND active = 1 AND stock > 0",
                (product_id,),
            )
            if cursor.rowcount == 1:
                self.conn.execute("INSERT INTO direct_sales VALUES (?, ?)", (_now(), product_id))
        return cursor.rowcount == 1

    # --- hisobot ---

    def add_visit(self, user_id: int, product_id: int | None = None) -> None:
        """Bir odam bir kunda bir marta hisoblanadi."""
        with self.conn:
            self.conn.execute("INSERT OR IGNORE INTO visits VALUES (?, ?)", (_today(), user_id))
            if product_id:
                self.conn.execute("INSERT OR IGNORE INTO views VALUES (?, ?, ?)", (_today(), product_id, user_id))

    def stats(self, days: int, owner_id: int) -> dict:
        """Oxirgi kunlar hisobi. Sotuvchilarning o'z sinovlari qo'shilmaydi."""
        first = datetime.now(TASHKENT).date() - timedelta(days=days - 1)
        start = datetime.combine(first, datetime.min.time(), TASHKENT).astimezone(timezone.utc).isoformat()
        args = {"day": first.isoformat(), "start": start, "owner": owner_id}
        totals = self._one(
            "SELECT count(DISTINCT user_id) AS contacts, count(*) AS orders,"
            " count(DISTINCT CASE WHEN status = 'sold' THEN user_id END) AS buyers,"
            " count(CASE WHEN status = 'sold' THEN 1 END) AS sold"
            f" FROM orders WHERE created_at >= :start AND {CUSTOMERS}", args)
        visitors = self._one(
            f"SELECT count(DISTINCT user_id) AS visitors FROM visits WHERE day >= :day AND {CUSTOMERS}", args)
        direct = self._one("SELECT count(*) AS direct FROM direct_sales WHERE created_at >= :start", args)
        since = self._one("SELECT min(day) AS since FROM visits")
        top = self._all(
            "SELECT p.name, (SELECT count(DISTINCT user_id) FROM views"
            f"  WHERE product_id = p.id AND day >= :day AND {CUSTOMERS}) AS views,"
            " (SELECT count(*) FROM orders"
            f"  WHERE product_id = p.id AND created_at >= :start AND {CUSTOMERS}) AS orders"
            " FROM products p WHERE views > 0 OR orders > 0 ORDER BY views DESC, orders DESC, p.id DESC LIMIT 10", args)
        return totals | visitors | direct | since | {"top": top}

    def backup(self, path: Path) -> tuple[int, int]:
        """Bot ishlab turganida ham butun nusxa oladi. Alohida ulanish: boshqa oqimdan chaqiriladi."""
        with closing(sqlite3.connect(self.path)) as source, closing(sqlite3.connect(path)) as target:
            source.backup(target)
        return check_copy(path)

    # --- buyurtmalar ---

    def add_order(self, *, user_id: int, username: str | None, name: str, phone: str,
                  product: dict, height: int | None, delivery: str) -> dict:
        with self.conn:
            cursor = self.conn.execute(
                "INSERT INTO orders (created_at, user_id, username, name, phone, product_id,"
                " product_name, price, height, delivery, preorder)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (_now(), user_id, username, name, phone, product["id"], product["name"],
                 product["price"], height, delivery, int(product["stock"] == 0)),
            )
        return self.get_order(cursor.lastrowid)

    def get_order(self, order_id: int) -> dict | None:
        return self._one("SELECT * FROM orders WHERE id = ?", (order_id,))

    def open_orders(self, product_id: int | None = None) -> list[dict]:
        """Yangi va tasdiqlangan (hali olib ketilmagan) buyurtmalar."""
        sql = "SELECT * FROM orders WHERE status IN ('new', 'confirmed')"
        if product_id is None:
            return self._all(sql + " ORDER BY id")
        return self._all(sql + " AND product_id = ? ORDER BY id", (product_id,))

    def sold_orders(self, limit: int) -> list[dict]:
        return self._all("SELECT * FROM orders WHERE status = 'sold' ORDER BY id DESC LIMIT ?", (limit,))

    def _close_order(self, order_id: int, status: str, allowed: tuple[str, ...]) -> str:
        with self.conn:
            order = self.get_order(order_id)
            if not order or order["status"] not in allowed:
                return "closed"
            if order["status"] == "new":  # tasdiqlangan buyurtmaga mahsulot allaqachon ajratilgan
                cursor = self.conn.execute(
                    "UPDATE products SET stock = stock - 1 WHERE id = ? AND stock > 0",
                    (order["product_id"],),
                )
                if cursor.rowcount == 0:
                    return "no_stock"
            self.conn.execute("UPDATE orders SET status = ? WHERE id = ?", (status, order_id))
        return "ok"

    def confirm_order(self, order_id: int) -> str:
        """Mahsulotni xaridorga ajratadi. 'ok', 'closed' yoki 'no_stock' qaytaradi."""
        return self._close_order(order_id, "confirmed", ("new",))

    def sell_order(self, order_id: int) -> str:
        """Xaridor mahsulotni oldi. 'ok', 'closed' yoki 'no_stock' qaytaradi."""
        return self._close_order(order_id, "sold", ("new", "confirmed"))

    def cancel_deal(self, order_id: int) -> str | None:
        """Kelishuvni bekor qilib, qoldiqni qaytaradi. Oldingi holatni yoki None qaytaradi."""
        with self.conn:
            order = self.get_order(order_id)
            if not order or order["status"] not in ("confirmed", "sold"):
                return None
            self.conn.execute("UPDATE orders SET status = 'cancelled' WHERE id = ?", (order_id,))
            self.conn.execute("UPDATE products SET stock = stock + 1 WHERE id = ?", (order["product_id"],))
        return order["status"]

    def reject_order(self, order_id: int) -> bool:
        with self.conn:
            cursor = self.conn.execute(
                "UPDATE orders SET status = 'rejected' WHERE id = ? AND status = 'new'", (order_id,)
            )
        return cursor.rowcount == 1

    # --- video navbati va tasdiqlanmagan kartalar ---

    def add_video(self, *, file_id: str, unique_id: str, mime_type: str, video_url: str | None,
                  caption: str | None, queued: bool, kind: str = "video",
                  source_chat_id: int | None = None, added_by: int | None = None) -> int | None:
        """Navbatda turgan video ikkinchi marta qo'shilmaydi: bunda None qaytadi."""
        now = time.time()
        with self.conn:
            if self._one("SELECT id FROM videos WHERE unique_id = ? AND status = 'pending'", (unique_id,)):
                return None
            cursor = self.conn.execute(
                "INSERT INTO videos (file_id, unique_id, mime_type, video_url, caption, status, next_try_at,"
                " created_at, kind, source_chat_id, added_by) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (file_id, unique_id, mime_type, video_url, caption, "pending" if queued else "manual", now, now,
                 kind, source_chat_id, added_by),
            )
        return cursor.lastrowid

    def get_video(self, video_id: int) -> dict | None:
        return self._one("SELECT * FROM videos WHERE id = ?", (video_id,))

    def next_video(self, now: float) -> dict | None:
        return self._one(
            "SELECT * FROM videos WHERE status = 'pending' AND next_try_at <= ? ORDER BY id LIMIT 1", (now,)
        )

    def _set_video(self, video_id: int, status: str) -> bool:
        cursor = self.conn.execute(
            "UPDATE videos SET status = ? WHERE id = ? AND status = 'pending'", (status, video_id)
        )
        return cursor.rowcount == 1

    def fail_video(self, video_id: int) -> bool:
        with self.conn:
            return self._set_video(video_id, "failed")

    def take_video_manually(self, video_id: int) -> None:
        """Navbatdagi videoni tahlildan olib qo'yadi."""
        with self.conn:
            self._set_video(video_id, "manual")

    def delay_video(self, video_id: int, next_try_at: float) -> bool:
        with self.conn:
            cursor = self.conn.execute(
                "UPDATE videos SET attempts = attempts + 1, next_try_at = ? WHERE id = ? AND status = 'pending'",
                (next_try_at, video_id),
            )
        return cursor.rowcount == 1

    def finish_video(self, video_id: int, products: list[dict]) -> bool:
        with self.conn:
            if not self._set_video(video_id, "done"):
                return False
            self.conn.executemany(
                "INSERT INTO drafts (video_id, data) VALUES (?, ?)",
                [(video_id, json.dumps(product, ensure_ascii=False)) for product in products],
            )
        return True

    def unsent_drafts(self) -> list[dict]:
        rows = self._all("SELECT * FROM drafts WHERE status = 'new' ORDER BY id")
        return [row | {"data": json.loads(row["data"])} for row in rows]

    def open_drafts(self) -> list[dict]:
        rows = self._all("SELECT * FROM drafts WHERE status IN ('new', 'open') ORDER BY id DESC")
        return [row | {"data": json.loads(row["data"])} for row in rows]

    def count_pending_videos(self) -> int:
        return self._one("SELECT count(*) AS total FROM videos WHERE status = 'pending'")["total"]

    def mark_draft_sent(self, draft_id: int) -> None:
        with self.conn:
            self.conn.execute("UPDATE drafts SET status = 'open' WHERE id = ? AND status = 'new'", (draft_id,))

    def get_draft(self, draft_id: int) -> dict | None:
        """Hali tasdiqlanmagan yoki bekor qilinmagan karta ma'lumoti."""
        row = self._one("SELECT data FROM drafts WHERE id = ? AND status IN ('new', 'open')", (draft_id,))
        return json.loads(row["data"]) if row else None

    def update_draft(self, draft_id: int, data: dict) -> None:
        with self.conn:
            self.conn.execute(
                "UPDATE drafts SET data = ? WHERE id = ?", (json.dumps(data, ensure_ascii=False), draft_id)
            )

    def _close_draft(self, draft_id: int, status: str) -> bool:
        cursor = self.conn.execute(
            "UPDATE drafts SET status = ? WHERE id = ? AND status IN ('new', 'open')", (status, draft_id)
        )
        return cursor.rowcount == 1

    def save_draft(self, draft_id: int, values: dict) -> int | None:
        """Kartani mahsulotga aylantiradi. Karta yopilgan bo'lsa, None qaytadi."""
        with self.conn:
            if not self._close_draft(draft_id, "saved"):
                return None
            product_id = self._insert_product(values)
            self.conn.execute("UPDATE drafts SET product_id = ? WHERE id = ?", (product_id, draft_id))
        return product_id

    def add_video_product(self, video_id: int, values: dict) -> int:
        """Videoga qo'lda kiritilgan mahsulot."""
        with self.conn:
            product_id = self._insert_product(values)
            self.conn.execute(
                "INSERT INTO drafts (video_id, data, status, product_id) VALUES (?, ?, 'saved', ?)",
                (video_id, json.dumps(values, ensure_ascii=False), product_id),
            )
        return product_id

    def cancel_draft(self, draft_id: int) -> bool:
        with self.conn:
            return self._close_draft(draft_id, "cancelled")

    # --- kanalga chiqarish ---

    def draft_video(self, draft_id: int) -> int:
        return self._one("SELECT video_id FROM drafts WHERE id = ?", (draft_id,))["video_id"]

    def unpublished_products(self, video_id: int) -> list[dict]:
        return self._all(
            "SELECT p.* FROM drafts d JOIN products p ON p.id = d.product_id"
            " WHERE d.video_id = ? AND d.status = 'saved' AND d.published = 0 AND p.active = 1 ORDER BY d.id",
            (video_id,),
        )

    def claim_publication(self, product_id: int) -> bool:
        """Mahsulot kanalga bir marta chiqadi."""
        with self.conn:
            cursor = self.conn.execute(
                "UPDATE drafts SET published = 1 WHERE product_id = ? AND published = 0", (product_id,))
        return cursor.rowcount == 1

    def release_publication(self, product_id: int) -> None:
        with self.conn:
            self.conn.execute("UPDATE drafts SET published = 0 WHERE product_id = ?", (product_id,))

    def save_post(self, product_id: int, chat_id: int, message_id: int, is_text: bool, shown: str) -> None:
        """Mahsulot ma'lumoti kanalning qaysi xabarida turgani va unda hozir nima yozilgani."""
        with self.conn:
            self.conn.execute("INSERT OR REPLACE INTO posts VALUES (?, ?, ?, ?, ?)",
                              (product_id, chat_id, message_id, int(is_text), shown))

    def list_posts(self) -> list[dict]:
        """Kanaldagi postlar mahsulotining hozirgi ma'lumoti bilan. Katalogdan olingani ham kiradi."""
        return self._all("SELECT p.*, chat_id, message_id, is_text, shown FROM posts"
                         " JOIN products p ON p.id = product_id ORDER BY p.id")

    # --- sozlamalar va savollar ---

    def get_settings(self) -> dict[str, str]:
        return {row["key"]: row["value"] for row in self._all("SELECT * FROM settings")}

    def set_setting(self, key: str, value: str | None) -> None:
        with self.conn:
            if value is None:
                self.conn.execute("DELETE FROM settings WHERE key = ?", (key,))
            else:
                self.conn.execute(
                    "INSERT INTO settings VALUES (?, ?)"
                    " ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                    (key, value),
                )

    def add_relay(self, chat_id: int, message_id: int, user_id: int, topic: str) -> None:
        """Sotuvchiga borgan xabar qaysi xaridorniki. Mavzu bir buyurtma yoki savolning nusxalarini bog'laydi."""
        with self.conn:
            self.conn.execute(
                "INSERT OR REPLACE INTO seller_messages VALUES (?, ?, ?, ?)", (chat_id, message_id, user_id, topic))

    def get_relay(self, chat_id: int, message_id: int) -> dict | None:
        return self._one("SELECT user_id, topic FROM seller_messages WHERE chat_id = ? AND message_id = ?",
                         (chat_id, message_id))

    def topic_messages(self, topic: str) -> dict[int, int]:
        """Har bir sotuvchi chatidagi shu mavzuning oxirgi xabari."""
        rows = self._all("SELECT chat_id, max(message_id) AS id FROM seller_messages WHERE topic = ? GROUP BY chat_id",
                         (topic,))
        return {row["chat_id"]: row["id"] for row in rows}

    # --- sotuvchilar ---

    def add_invite(self, now: float, lifetime: int) -> str:
        token = secrets.token_urlsafe(16)
        with self.conn:
            self.conn.execute("DELETE FROM invites WHERE created_at < ?", (now - lifetime,))
            self.conn.execute("INSERT INTO invites VALUES (?, ?)", (token, now))
        return token

    def use_invite(self, token: str, now: float, lifetime: int) -> bool:
        """Havola bir marta ishlaydi."""
        with self.conn:
            cursor = self.conn.execute("DELETE FROM invites WHERE token = ? AND created_at >= ?", (token, now - lifetime))
        return cursor.rowcount == 1

    def request_seller(self, user_id: int, name: str, username: str | None) -> None:
        with self.conn:
            self.conn.execute(
                "INSERT INTO sellers (user_id, name, username, created_at) VALUES (?, ?, ?, ?)"
                " ON CONFLICT(user_id) DO UPDATE SET name = excluded.name, username = excluded.username",
                (user_id, name, username, _now()))

    def list_sellers(self) -> list[dict]:
        rows = self._all("SELECT * FROM sellers ORDER BY created_at, user_id")
        return [row | {"rights": set(row["rights"].split())} for row in rows]

    def get_seller(self, user_id: int) -> dict | None:
        row = self._one("SELECT * FROM sellers WHERE user_id = ?", (user_id,))
        return row | {"rights": set(row["rights"].split())} if row else None

    def activate_seller(self, user_id: int, rights: set[str]) -> bool:
        with self.conn:
            cursor = self.conn.execute(
                "UPDATE sellers SET status = 'active', rights = ? WHERE user_id = ? AND status = 'pending'",
                (" ".join(sorted(rights)), user_id))
        return cursor.rowcount == 1

    def set_seller_rights(self, user_id: int, rights: set[str]) -> None:
        with self.conn:
            self.conn.execute("UPDATE sellers SET rights = ? WHERE user_id = ?", (" ".join(sorted(rights)), user_id))

    def delete_seller(self, user_id: int) -> dict | None:
        seller = self.get_seller(user_id)
        with self.conn:
            self.conn.execute("DELETE FROM sellers WHERE user_id = ?", (user_id,))
        return seller
