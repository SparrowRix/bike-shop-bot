import pytest

from bot.catalog import height_for_size, parse_field, parse_height, parse_phone, parse_price
from bot.texts import match_setting


@pytest.mark.parametrize("raw, expected", [
    ("2 500 000", 2_500_000),
    ("2.500.000 so'm", 2_500_000),
    ("2500000 so’m", 2_500_000),
    ("2,5 mln", 2_500_000),
    ("3.5 mln so'm", 3_500_000),
    ("450 ming", 450_000),
])
def test_price(raw, expected):
    assert parse_price(raw) == expected


@pytest.mark.parametrize("raw", ["", "2,5", "arzon", "-5000", "100", "2 mln yoki 3 mln", "99999999999"])
def test_bad_price(raw):
    with pytest.raises(ValueError):
        parse_price(raw)


@pytest.mark.parametrize("size, expected", [
    ("54", (167, 175)), ("54 sm", (167, 175)), ("44", (150, 160)), ("64", (188, 200)),
    ("43", None), ("65", None), ("M", None), (None, None), ("540", None),
])
def test_height_for_size(size, expected):
    assert height_for_size(size) == expected


def test_height_table_has_no_gaps():
    assert all(height_for_size(str(size)) for size in range(44, 65))


@pytest.mark.parametrize("raw, expected", [
    ("901234567", "+998901234567"), ("+998 90 123-45-67", "+998901234567"), ("998901234567", "+998901234567"),
    ("+7 912 345 67 89", "+79123456789"),
])
def test_phone(raw, expected):
    assert parse_phone(raw) == expected


@pytest.mark.parametrize("raw", ["", "12345", "telefonim yo'q", "+99890123456"])
def test_bad_phone(raw):
    with pytest.raises(ValueError):
        parse_phone(raw)


def test_customer_height():
    assert parse_height("172 sm") == 172
    for raw in ("1.72", "50", "300", ""):
        with pytest.raises(ValueError):
            parse_height(raw)


def test_changing_size_recalculates_height():
    assert parse_field("bike", "size", "58") == {"size": "58", "height_min": 181, "height_max": 190}
    assert parse_field("bike", "size", "XL")["height_min"] is None
    assert parse_field("part", "size", "54") == {"size": "54"}


def test_settings_keywords():
    assert match_setting("Yetkazib berasizmi?") == "delivery"
    assert match_setting("Bo’lib to’lasa bo’ladimi") == "installment"
    assert match_setting("Kafolat va dostavka bormi") is None
    assert match_setting("Rangi qanaqa?") is None
