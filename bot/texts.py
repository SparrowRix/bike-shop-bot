"""Xabar matnlari. Xaridor yoki sotuvchi yozgan har bir qiymat HTML uchun ekranlanadi."""

import re

from aiogram import html

from bot.catalog import BRAKES, FIELDS, LABELS, SECTIONS, TYPES

quote = html.quote
UNKNOWN = "aniqlanmadi"
SELLER_TELLS = "sotuvchi aytadi"
DELIVERY = {"pickup": "Do'kondan olib ketish", "delivery": "Yetkazib berish"}

SETTINGS = {
    "delivery": "🚚 Yetkazish",
    "warranty": "🛡 Kafolat",
    "installment": "💳 Bo'lib to'lash",
    "hours": "🕒 Ish vaqti",
}

_KEYWORDS = {
    "delivery": r"yetkaz|dostavka|доставк",
    "warranty": r"kafolat|garanti|гаранти",
    "installment": r"bo'?lib to'?la|nasiya|rassroch|muddatli|рассроч",
    "hours": r"ish vaqt|soat nech|nechagacha|nechida och",
}


def price_text(price: int | None) -> str:
    return f"{price:,}".replace(",", " ") + " so'm" if price is not None else SELLER_TELLS


def height_text(product: dict) -> str | None:
    if product.get("height_min") is None:
        return None
    return f"{product['height_min']}-{product['height_max']} sm"


def field_text(product: dict, field: str) -> str | None:
    value = product.get(field)
    if field == "height":
        return height_text(product)
    if value is None:
        return None
    if field == "price":
        return price_text(value)
    if field == "stock":
        return f"{value} dona"
    if field == "type":
        return TYPES[product["section"]].get(value, value)
    if field == "brake":
        return BRAKES[value]
    return quote(str(value))


def product_card(product: dict) -> str:
    """Xaridorga ko'rinadigan karta."""
    lines = [f"<b>{quote(product['name'])}</b>", f"Narxi: <b>{price_text(product['price'])}</b>"]
    for field in ("type", "size", "color", "note"):
        value = field_text(product, field)
        if value:
            lines.append(f"{LABELS[field]}: {value}")
        elif field == "type":
            lines.append(f"{LABELS[field]}: {SELLER_TELLS}")
    if product["section"] == "bike":
        lines.append(f"Mos bo'y: {height_text(product) or SELLER_TELLS}")
        if product["brake"] == "no":
            lines.append("⚠️ Tormozi yo'q")
        elif product["brake"] is None:
            lines.append("⚠️ Tormozi bor-yo'qligi noma'lum, sotuvchidan so'rang")
        else:
            lines.append("Tormozi: bor")
    if product["section"] == "part":
        fits = field_text(product, "fits")
        lines.append(f"Mosligi: {fits}" if fits else "⚠️ Qaysi velosipedga mosligi noma'lum, sotuvchidan so'rang")
    lines.append("✅ Sotuvda bor" if product["stock"] else "⏳ Hozir qolmagan, oldindan buyurtma berish mumkin")
    if product["video_url"]:
        lines.append(f'<a href="{quote(product["video_url"])}">▶️ Videoni ko\'rish</a>')
    return "\n".join(lines)


def review_card(product: dict) -> str:
    """Sotuvchiga ko'rinadigan karta: topilmagan maydonlar ham yoziladi."""
    lines = [f"<b>{SECTIONS[product['section']]}</b>"]
    for field in FIELDS[product["section"]]:
        lines.append(f"{LABELS[field]}: {field_text(product, field) or UNKNOWN}")
    return "\n".join(lines)


def order_card(order: dict) -> str:
    title = "⏳ Oldindan buyurtma" if order["preorder"] else "🛒 Buyurtma"
    lines = [
        f"<b>{title} #{order['id']}</b>",
        f"Mahsulot: {quote(order['product_name'])}",
        f"Narxi: {price_text(order['price'])}",
        f"Olish usuli: {DELIVERY[order['delivery']]}",
        f"Ism: {quote(order['name'])}",
        f"Telefon: {quote(order['phone'])}",
    ]
    if order["height"]:
        lines.append(f"Bo'yi: {order['height']} sm")
    if order["username"]:
        lines.append(f"Telegram: @{quote(order['username'])}")
    return "\n".join(lines)


def order_line(order: dict) -> str:
    return f"#{order['id']} {quote(order['name'])}, {quote(order['phone'])}"


def terms_text(settings: dict[str, str]) -> str:
    return "\n".join(
        f"<b>{label}:</b> {quote(settings.get(key, SELLER_TELLS))}" for key, label in SETTINGS.items()
    )


def match_setting(text: str) -> str | None:
    """Savol aynan bitta shart haqida bo'lsa, uning kalitini qaytaradi."""
    normalized = re.sub(r"[’‘ʻʼ`]", "'", text.lower())
    found = [key for key, pattern in _KEYWORDS.items() if re.search(pattern, normalized)]
    return found[0] if len(found) == 1 else None
