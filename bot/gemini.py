"""Videodan mahsulot ma'lumotini ajratish: Gemini Files API va Interactions API."""

import asyncio
import json
import logging

import aiohttp

from bot.catalog import FIELDS, MAX_TEXT, SECTIONS, TYPES, parse_field

log = logging.getLogger(__name__)
BASE_URL = "https://generativelanguage.googleapis.com"
MAX_PRODUCTS = 10
MAX_SECOND = 7200


class GeminiError(Exception):
    """Qayta urinish foyda bermaydigan xato."""


class GeminiRetry(Exception):
    """Vaqtinchalik xato yoki tugagan limit: keyinroq qayta urinish kerak."""


def _nullable(kind: str, description: str) -> dict:
    return {"type": [kind, "null"], "description": description}


SCHEMA = {
    "type": "object",
    "properties": {
        "products": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "section": {"type": "string", "enum": list(SECTIONS)},
                    "name": _nullable("string", "Brand and model, e.g. 'Java Siluro 3'"),
                    "type": _nullable("string", "One of the type keys listed for the section"),
                    "size": _nullable("string", "Bike frame size in cm as digits only, or the item's size"),
                    "color": _nullable("string", "Main colour, in Uzbek"),
                    "brake": _nullable("string", "Bikes only: yes, no, or null if not clearly visible or stated"),
                    "fits": _nullable("string", "Parts only: which bikes it fits, only if stated"),
                    "price": _nullable("integer", "Full price in Uzbek so'm"),
                    "price_heard": _nullable("string", "The exact words or text the price was taken from"),
                    "stock": _nullable("integer", "Number of units, only if stated"),
                    "best_second": _nullable("number", "Second of the video where the whole product is seen best"),
                    "start_second": _nullable("number", "Second where the part of the video about this product starts"),
                    "end_second": _nullable("number", "Second where that part ends"),
                    "note": _nullable("string", "Other useful stated facts, in Uzbek, under 150 characters"),
                },
                "required": ["section", "name", "type", "size", "color", "brake", "fits",
                             "price", "price_heard", "stock", "best_second", "start_second", "end_second", "note"],
            },
        }
    },
    "required": ["products"],
}

_TYPE_KEYS = "\n".join(
    f"- {section}: " + ", ".join(f"{key} ({label})" for key, label in types.items())
    for section, types in TYPES.items()
)

PROMPT = f"""This video is from a bicycle shop in Uzbekistan. The seller usually speaks Uzbek, sometimes mixed with Russian.
List every product offered for sale: bikes (bike), spare parts (part) and accessories (acc).

Rules:
- Use only what is said, written or clearly visible. Never guess. Use null for anything unknown.
- price is the full price in so'm: "ikki yarim million" and "2,5 mln" are 2500000. If the price is in another currency,
  or only a monthly payment or discount is given, set price to null and describe it in note.
- brake is "no" only when the bike is clearly shown or said to have no brakes.
- Parts mounted on a bike being sold are not separate products.
- The same product shown several times is one product.
- best_second is the moment, in seconds from the start, when the whole product is in the frame, sharp and not
  covered by a hand. It becomes the product's cover picture.
- start_second and end_second bound the part of the video about this product: from the moment the seller turns to it
  until they move on to the next one, including everything said about it, its price too. Parts of different products
  must not overlap. If the product is shown in several places, give the longest part.
- If nothing is for sale (a ride, a greeting, a joke), return an empty list.

Type keys by section:
{_TYPE_KEYS}"""


def clean_product(raw: dict) -> dict | None:
    """Model javobini qo'lda kiritilgan ma'lumot kabi tekshiradi. Yaroqsiz qiymat noma'lum bo'lib qoladi."""
    section = raw.get("section")
    if section not in SECTIONS:
        return None
    product = {"section": section}
    for field in FIELDS[section]:
        if field == "height":  # rama o'lchamidan hisoblanadi
            continue
        product.setdefault(field, None)
        value = raw.get(field)
        if field == "video_url" or value is None:
            continue
        try:
            product |= parse_field(section, field, str(value).strip()[:MAX_TEXT])
        except ValueError:
            log.info("Gemini qaytargan %s maydoni yaroqsiz", field)
    if product["price"] is not None and raw.get("price_heard"):
        product["price_heard"] = str(raw["price_heard"])[:MAX_TEXT]
    second = raw.get("best_second")
    if type(second) in (int, float) and 0 <= second <= MAX_SECOND:
        product["frame_at"] = round(second, 1)
    start, end = raw.get("start_second"), raw.get("end_second")
    if all(type(value) in (int, float) and 0 <= value <= MAX_SECOND for value in (start, end)) and end - start >= 1:
        product |= {"clip_from": round(start, 1), "clip_to": round(end, 1)}
    return product


def read_products(response: dict) -> list[dict]:
    text = "".join(
        part.get("text", "")
        for step in response.get("steps", []) if step.get("type") == "model_output"
        for part in step.get("content", []) if part.get("type") == "text"
    )
    try:
        items = json.loads(text)["products"]
        products = [clean_product(item) for item in items[:MAX_PRODUCTS]]
    except (ValueError, KeyError, TypeError, AttributeError) as error:
        raise GeminiError("Gemini javobini o'qib bo'lmadi") from error
    products = [product for product in products if product]
    if len(products) == 1:  # videoda bitta mahsulot: kesish shart emas
        products[0].pop("clip_from", None)
        products[0].pop("clip_to", None)
    return products


class Gemini:
    def __init__(self, api_key: str, model: str, base_url: str = BASE_URL, poll_seconds: float = 2):
        self.headers = {"x-goog-api-key": api_key}
        self.model = model
        self.base_url = base_url
        self.poll_seconds = poll_seconds

    async def analyze(self, video: bytes, mime_type: str, caption: str | None = None) -> list[dict]:
        timeout = aiohttp.ClientTimeout(total=300)
        try:
            async with aiohttp.ClientSession(headers=self.headers, timeout=timeout) as session:
                file = await self._upload(session, video, mime_type)
                try:
                    file = await self._wait_ready(session, file)
                    return await self._ask(session, file, mime_type, caption)
                finally:
                    await self._delete(session, file)
        except (aiohttp.ClientError, asyncio.TimeoutError) as error:
            raise GeminiRetry(f"Gemini bilan aloqa uzildi ({type(error).__name__}: {error})") from error
        except ValueError as error:
            raise GeminiRetry("Gemini JSON bo'lmagan javob qaytardi") from error

    async def _check(self, response: aiohttp.ClientResponse) -> None:
        if response.status == 429 or response.status >= 500:
            raise GeminiRetry(f"Gemini vaqtincha javob bermadi ({response.status})")
        if response.status in (401, 403):
            raise GeminiError("Gemini API kaliti qabul qilinmadi")
        if response.status >= 400:
            log.error("Gemini %s: %s", response.status, (await response.text())[:500])
            raise GeminiError(f"Gemini so'rovni rad etdi ({response.status})")

    async def _json(self, response: aiohttp.ClientResponse) -> dict:
        await self._check(response)
        return await response.json(content_type=None)

    async def _upload(self, session: aiohttp.ClientSession, video: bytes, mime_type: str) -> dict:
        start = {
            "X-Goog-Upload-Protocol": "resumable",
            "X-Goog-Upload-Command": "start",
            "X-Goog-Upload-Header-Content-Length": str(len(video)),
            "X-Goog-Upload-Header-Content-Type": mime_type,
        }
        url = f"{self.base_url}/upload/v1beta/files"
        async with session.post(url, headers=start, json={"file": {"display_name": "video"}}) as response:
            await self._check(response)  # javob tanasi bo'sh, manzil sarlavhada keladi
            upload_url = response.headers.get("X-Goog-Upload-URL")
        if not upload_url:
            raise GeminiRetry("Gemini yuklash manzilini bermadi")
        finish = {"X-Goog-Upload-Offset": "0", "X-Goog-Upload-Command": "upload, finalize"}
        async with session.post(upload_url, headers=finish, data=video) as response:
            return (await self._json(response))["file"]

    async def _wait_ready(self, session: aiohttp.ClientSession, file: dict) -> dict:
        for _ in range(60):
            if file.get("state") == "ACTIVE":
                return file
            if file.get("state") == "FAILED":
                raise GeminiError("Gemini videoni ocha olmadi")
            await asyncio.sleep(self.poll_seconds)
            async with session.get(f"{self.base_url}/v1beta/{file['name']}") as response:
                file = await self._json(response)
        raise GeminiRetry("Gemini videoni juda uzoq tayyorladi")

    async def _ask(self, session: aiohttp.ClientSession, file: dict, mime_type: str, caption: str | None) -> list[dict]:
        prompt = PROMPT + (f"\n\nCaption under the video:\n{caption}" if caption else "")
        body = {
            "model": self.model,
            "store": False,  # so'rov va javob Google tomonda suhbat sifatida saqlanmasin
            "input": [
                {"type": "video", "uri": file["uri"], "mime_type": mime_type},
                {"type": "text", "text": prompt},
            ],
            "response_format": {"type": "text", "mime_type": "application/json", "schema": SCHEMA},
        }
        async with session.post(f"{self.base_url}/v1beta/interactions", json=body) as response:
            return read_products(await self._json(response))

    async def _delete(self, session: aiohttp.ClientSession, file: dict) -> None:
        """Fayl 48 soatda o'zi ham o'chadi, shuning uchun xato ishni to'xtatmaydi."""
        try:
            async with session.delete(f"{self.base_url}/v1beta/{file['name']}"):
                pass
        except (aiohttp.ClientError, asyncio.TimeoutError):
            log.warning("Gemini'dagi vaqtinchalik fayl o'chmadi")
