"""Bo'limlar, mahsulot maydonlari va kiritilgan qiymatlarni tekshirish."""

import re

SECTIONS = {
    "bike": "🚲 Velosiped",
    "part": "⚙️ Ehtiyot qism",
    "acc": "🪖 Aksessuar",
}

TYPES = {
    "bike": {"track": "Trek/fix", "road": "Shosse", "other": "Boshqa"},
    "part": {
        "wheel": "G'ildirak",
        "tire": "Shina va kamera",
        "chain": "Zanjir va yulduzcha",
        "pedal": "Pedal",
        "brake": "Tormoz",
        "bar": "Rul",
        "saddle": "Egar",
        "other": "Boshqa",
    },
    "acc": {
        "helmet": "Dubulg'a",
        "light": "Chiroq",
        "lock": "Qulf",
        "pump": "Nasos",
        "bag": "Sumka",
        "wear": "Kiyim",
        "other": "Boshqa",
    },
}

BRAKES = {"yes": "Bor", "no": "Yo'q"}

# "height" bazada height_min va height_max ustunlariga yoziladi.
FIELDS = {
    "bike": ["name", "type", "size", "height", "color", "brake", "price", "stock", "note", "video_url"],
    "part": ["name", "type", "fits", "size", "color", "price", "stock", "note", "video_url"],
    "acc": ["name", "type", "size", "color", "price", "stock", "note", "video_url"],
}

LABELS = {
    "name": "Nomi",
    "type": "Turi",
    "size": "O'lchami",
    "height": "Mos bo'y",
    "color": "Rangi",
    "brake": "Tormozi",
    "fits": "Mosligi",
    "price": "Narxi",
    "stock": "Qoldig'i",
    "note": "Izoh",
    "video_url": "Video",
}

PROMPTS = {
    "name": "Mahsulot nomini yozing.",
    "type": "Turini tanlang.",
    "size": "O'lchamini yozing. Velosiped uchun rama o'lchami, masalan: 54",
    "height": "Mos bo'y oralig'ini yozing, masalan: 167-175",
    "color": "Rangini yozing.",
    "brake": "Tormozi bormi?",
    "fits": "Qaysi velosipedga mos kelishini yozing.",
    "price": "Narxini so'mda yozing, masalan: 2 500 000 yoki 2,5 mln",
    "stock": "Nechta bor? Son yozing.",
    "note": "Izoh yozing.",
    "video_url": "Kanaldagi video havolasini yuboring, masalan: https://t.me/kanal/12",
}

REQUIRED = {"name", "stock"}
MAX_TEXT = 200
MIN_HEIGHT, MAX_HEIGHT = 120, 220

# Rama o'lchami (sm) -> mos bo'y (sm). Taxminiy jadval: natijani sotuvchi tasdiqlaydi.
HEIGHT_TABLE = [
    (44, 48, 150, 160),
    (49, 51, 160, 168),
    (52, 54, 167, 175),
    (55, 57, 174, 182),
    (58, 60, 181, 190),
    (61, 64, 188, 200),
]


def height_for_size(size: str | None) -> tuple[int, int] | None:
    match = re.fullmatch(r"\s*(\d{2})(?:[.,]\d+)?\s*(?:sm|cm|см)?\s*", size or "", re.IGNORECASE)
    if not match:
        return None
    frame = int(match.group(1))
    for low, high, height_min, height_max in HEIGHT_TABLE:
        if low <= frame <= high:
            return height_min, height_max
    return None


def parse_price(text: str) -> int:
    error = ValueError("Narxni tushunmadim. Masalan: 2 500 000 yoki 2,5 mln")
    value = text.lower().replace("\u00a0", " ").strip()
    value = re.sub(r"\s*(so['’‘ʻ`]?m|sum|сум)\.?$", "", value).strip()
    match = re.fullmatch(r"(\d+(?:[.,]\d+)?)\s*(mln|million|млн|ming|минг)", value)
    if match:
        unit = 1_000 if match.group(2) in ("ming", "минг") else 1_000_000
        price = round(float(match.group(1).replace(",", ".")) * unit)
    elif re.fullmatch(r"\d+|\d{1,3}(?:[ .,]\d{3})+", value):
        price = int(re.sub(r"\D", "", value))
    else:
        raise error
    if not 1_000 <= price <= 1_000_000_000:
        raise error
    return price


def parse_height(text: str) -> int:
    match = re.fullmatch(r"\s*(\d{3})\s*(?:sm|cm|см)?\s*", text, re.IGNORECASE)
    if not match or not MIN_HEIGHT <= int(match.group(1)) <= MAX_HEIGHT:
        raise ValueError("Bo'yingizni santimetrda yozing, masalan: 172")
    return int(match.group(1))


def parse_phone(text: str) -> str:
    error = ValueError("Telefon raqamini to'liq yozing, masalan: +998 90 123 45 67")
    if not re.fullmatch(r"\+?[\d\s()\-]+", text.strip()):
        raise error
    digits = re.sub(r"\D", "", text)
    if len(digits) == 9:
        digits = "998" + digits
    if not 11 <= len(digits) <= 15 or (digits.startswith("998") and len(digits) != 12):
        raise error
    return "+" + digits


def parse_field(section: str, field: str, raw: str) -> dict:
    """Bitta maydon qiymatini tekshiradi va bazaga yoziladigan ustunlarni qaytaradi."""
    text = raw.strip()
    if field == "type":
        if text not in TYPES[section]:
            raise ValueError("Turini tugmadan tanlang.")
        return {"type": text}
    if field == "brake":
        if text not in BRAKES:
            raise ValueError("Tugmadan tanlang.")
        return {"brake": text}
    if field == "price":
        return {"price": parse_price(text)}
    if field == "stock":
        if not re.fullmatch(r"[0-9]{1,4}", text):
            raise ValueError("Qoldiqni son bilan yozing, masalan: 1")
        return {"stock": int(text)}
    if field == "height":
        match = re.fullmatch(r"(\d{3})\s*[-–—]\s*(\d{3})", text)
        if not match or not 100 <= int(match.group(1)) <= int(match.group(2)) <= 220:
            raise ValueError("Oraliqni shunday yozing: 167-175")
        return {"height_min": int(match.group(1)), "height_max": int(match.group(2))}
    if field == "video_url":
        if not re.fullmatch(r"https://t\.me/[\w/]+(?:\?single)?", text):
            raise ValueError("Havola https://t.me/ bilan boshlanishi kerak.")
        return {"video_url": text}
    if not text or len(text) > MAX_TEXT:
        raise ValueError(f"Matn 1 dan {MAX_TEXT} belgigacha bo'lsin.")
    if field == "size" and section == "bike":
        height = height_for_size(text)
        return {
            "size": text,
            "height_min": height[0] if height else None,
            "height_max": height[1] if height else None,
        }
    return {field: text}


def empty_field(field: str) -> dict:
    if field == "height":
        return {"height_min": None, "height_max": None}
    if field == "size":
        return {"size": None, "height_min": None, "height_max": None}
    return {field: None}
