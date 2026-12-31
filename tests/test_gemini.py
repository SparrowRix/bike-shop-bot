import json

import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer

from bot.gemini import Gemini, GeminiError, GeminiRetry, clean_product, read_products

BIKE = {"section": "bike", "name": "Java", "type": "road", "size": "54", "color": "Qora", "brake": "yes",
        "fits": None, "price": 6_000_000, "price_heard": "olti million", "stock": None, "note": None}


def reply(products):
    text = json.dumps({"products": products})
    return {"steps": [{"type": "thought", "summary": [{"type": "text", "text": "..."}]},
                      {"type": "model_output", "content": [{"type": "text", "text": text}]}]}


def test_clean_product_checks_values_and_computes_height():
    product = clean_product(BIKE)
    assert (product["price"], product["height_min"], product["stock"]) == (6_000_000, 167, None)
    assert product["price_heard"] == "olti million"


def test_parts_of_the_video_are_read():
    parts = [(0, 4.5), (9, 9.5), (20, 10), ("1", 5), (None, 5), (-1, 5), (True, 5), (4.5, 1e9)]
    products = read_products(reply([BIKE | {"start_second": start, "end_second": end} for start, end in parts]))
    assert (products[0]["clip_from"], products[0]["clip_to"]) == (0, 4.5)
    assert not any("clip_from" in product for product in products[1:])
    (single,) = read_products(reply([BIKE | {"start_second": 0, "end_second": 5}]))
    assert "clip_from" not in single  # bitta mahsulotli video kesilmaydi


def test_invalid_values_become_unknown():
    product = clean_product(BIKE | {"type": "helmet", "brake": "maybe", "price": 5, "stock": -1, "size": "XL"})
    assert [product[f] for f in ("type", "brake", "price", "stock", "height_min")] == [None] * 5
    assert product["size"] == "XL" and "price_heard" not in product
    assert clean_product({"section": "car"}) is None


def test_part_ignores_bike_fields():
    product = clean_product(BIKE | {"section": "part", "type": "chain", "fits": "Shimano 8s"})
    assert product["fits"] == "Shimano 8s" and "brake" not in product and "height_min" not in product


@pytest.mark.parametrize("response", [{}, {"steps": []}, reply("x"), {"steps": [
    {"type": "model_output", "content": [{"type": "text", "text": "salom"}]}]}])
def test_unreadable_answer(response):
    with pytest.raises(GeminiError):
        read_products(response)


@pytest.fixture
async def server():
    state = {"calls": [], "status": 200, "products": [BIKE], "states": ["PROCESSING", "ACTIVE"]}

    def file():
        current = state["states"][0] if len(state["states"]) == 1 else state["states"].pop(0)
        return {"name": "files/abc", "uri": "https://files/abc", "state": current}

    async def handler(request):
        state["calls"].append((request.method, request.path))
        assert request.headers["x-goog-api-key"] == "secret"
        if request.path == "/upload/v1beta/files":
            assert request.headers["X-Goog-Upload-Header-Content-Length"] == "5"
            return web.Response(text="", headers={"X-Goog-Upload-URL": str(request.url.with_path("/put"))})  # haqiqiy API kabi JSON emas
        if request.path == "/put":
            assert await request.read() == b"video"
            return web.json_response({"file": file()})
        if request.path == "/v1beta/interactions":
            state["body"] = await request.json()
            return web.json_response(reply(state["products"]), status=state["status"])
        if request.method == "GET":
            return web.json_response(file())
        return web.json_response({})

    app = web.Application()
    app.router.add_route("*", "/{path:.*}", handler)
    async with TestServer(app) as test_server:
        state["client"] = Gemini("secret", "gemini-helium", str(test_server.make_url("")).rstrip("/"), poll_seconds=0)
        yield state


async def test_full_exchange(server):
    products = await server["client"].analyze(b"video", "video/mp4", "Java sotiladi")
    assert products[0]["name"] == "Java"
    body = server["body"]
    assert body["store"] is False and body["model"] == "gemini-helium"
    assert body["input"][0] == {"type": "video", "uri": "https://files/abc", "mime_type": "video/mp4"}
    assert "Java sotiladi" in body["input"][1]["text"]
    assert server["calls"][-1] == ("DELETE", "/v1beta/files/abc")


@pytest.mark.parametrize("status, error", [
    (429, GeminiRetry), (503, GeminiRetry), (400, GeminiError), (403, GeminiError)])
async def test_errors_and_cleanup(server, status, error):
    server["status"] = status
    with pytest.raises(error):
        await server["client"].analyze(b"video", "video/mp4")
    assert server["calls"][-1][0] == "DELETE"


async def test_broken_video(server):
    server["states"] = ["FAILED"]
    with pytest.raises(GeminiError):
        await server["client"].analyze(b"video", "video/mp4")


async def test_no_connection():
    with pytest.raises(GeminiRetry):
        await Gemini("secret", "m", "http://127.0.0.1:9").analyze(b"video", "video/mp4")
