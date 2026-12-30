import sqlite3
from datetime import datetime, timezone
from pathlib import Path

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
CREATE TABLE IF NOT EXISTS relays (
    owner_message_id INTEGER PRIMARY KEY,
    user_id INTEGER NOT NULL
);
"""

PRODUCT_COLUMNS = (
    "section", "name", "type", "size", "height_min", "height_max", "color",
    "brake", "fits", "price", "stock", "note", "video_url",
)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Database:
    def __init__(self, path: str):
        if path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(path)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA foreign_keys=ON")
        self.conn.executescript(SCHEMA)

    def close(self) -> None:
        self.conn.close()

    def _one(self, sql: str, args=()) -> dict | None:
        row = self.conn.execute(sql, args).fetchone()
        return dict(row) if row else None

    def _all(self, sql: str, args=()) -> list[dict]:
        return [dict(row) for row in self.conn.execute(sql, args)]

    # --- mahsulotlar ---

    def add_product(self, values: dict) -> int:
        columns = [c for c in PRODUCT_COLUMNS if c in values]
        marks = ", ".join("?" for _ in range(len(columns) + 1))
        with self.conn:
            cursor = self.conn.execute(
                f"INSERT INTO products ({', '.join(columns)}, created_at) VALUES ({marks})",
                [*(values[c] for c in columns), _now()],
            )
        return cursor.lastrowid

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
        return cursor.rowcount == 1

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

    def add_relay(self, owner_message_id: int, user_id: int) -> None:
        with self.conn:
            self.conn.execute(
                "INSERT OR REPLACE INTO relays VALUES (?, ?)", (owner_message_id, user_id)
            )

    def relay_user(self, owner_message_id: int) -> int | None:
        row = self._one("SELECT user_id FROM relays WHERE owner_message_id = ?", (owner_message_id,))
        return row["user_id"] if row else None
