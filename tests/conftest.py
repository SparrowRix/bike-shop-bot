import itertools
import time

import pytest
from aiogram.client.session.base import BaseSession
from aiogram.methods import CopyMessage, GetChat, GetChatMember, GetFile, GetMe, SendDocument, SendMessage, SendVideo, SendVideoNote
from aiogram.types import (
    Chat,
    ChatFullInfo,
    ChatMemberAdministrator,
    ChatMemberLeft,
    ChatMemberOwner,
    File,
    Message,
    MessageId,
    Update,
    User,
)

from bot.app import create_bot, create_dispatcher
from bot.config import Config
from bot.db import Database

OWNER = 1
ALI = 100
VALI = 200
CONFIG = Config(bot_token="999:test", owner_id=OWNER, db_path=":memory:")
_dispatcher = None


def bot_admin(can_post=True):
    required = {name for name, field in ChatMemberAdministrator.model_fields.items() if field.is_required()}
    rights = required - {"status", "user"}
    user = User(id=999, is_bot=True, first_name="Bot")
    return ChatMemberAdministrator(user=user, can_post_messages=can_post, **dict.fromkeys(rights, False))


class FakeSession(BaseSession):
    """Telegram o'rniga so'rovlarni ro'yxatga yozib boradi."""

    def __init__(self):
        super().__init__()
        self.calls = []
        self.ids = itertools.count(1000)
        self.fail_for = {}
        self.owned_channels = {-100}
        self.bot_can_post = True
        self.channel_username = "velikolaman"
        self.fail_methods = {}

    async def make_request(self, bot, method, timeout=None):
        error = self.fail_for.get(getattr(method, "chat_id", None))
        if error:
            raise error
        if type(method) in self.fail_methods:
            raise self.fail_methods[type(method)]
        self.calls.append(method)
        if isinstance(method, (SendMessage, SendVideo, SendVideoNote, SendDocument)):
            chat = Chat(id=method.chat_id, type="private")
            if method.chat_id < 0:
                chat = Chat(id=method.chat_id, type="channel", title="V", username=self.channel_username)
            return Message(message_id=next(self.ids), date=int(time.time()), chat=chat, text="x").as_(bot)
        if isinstance(method, GetMe):
            return User(id=999, is_bot=True, first_name="Bot", username="shop_bot")
        if isinstance(method, GetChat):
            return ChatFullInfo(id=-100, type="channel", title="V", username=self.channel_username,
                                accent_color_id=0, max_reaction_count=1,
                                accepted_gift_types=dict.fromkeys(
                                    ("unlimited_gifts", "limited_gifts", "unique_gifts", "premium_subscription",
                                     "gifts_from_channels"), False))
        if isinstance(method, CopyMessage):
            return MessageId(message_id=next(self.ids))
        if isinstance(method, GetFile):
            return File(file_id=method.file_id, file_unique_id="u", file_path="videos/1.mp4")
        if isinstance(method, GetChatMember):
            user = User(id=method.user_id, is_bot=False, first_name="x")
            if method.user_id == bot.id:
                return bot_admin(self.bot_can_post)
            if method.chat_id in self.owned_channels:
                return ChatMemberOwner(user=user, is_anonymous=False)
            return ChatMemberLeft(user=user)
        return True

    async def stream_content(self, *args, **kwargs):
        yield b"video"

    async def close(self):
        pass


class Client:
    def __init__(self, dp, bot, session, db):
        self.dp, self.bot, self.session, self.db = dp, bot, session, db
        self.ids = itertools.count(1)

    async def _feed(self, **payload):
        self.session.calls.clear()
        update = Update.model_validate({"update_id": next(self.ids), **payload}, context={"bot": self.bot})
        await self.dp.feed_update(self.bot, update)

    def _message(self, user, **content):
        return {
            "message_id": next(self.ids),
            "date": int(time.time()),
            "chat": {"id": user, "type": "private"},
            "from": {"id": user, "is_bot": False, "first_name": f"User{user}", "username": f"user{user}"},
            **content,
        }

    async def send(self, user, text=None, **content):
        if text is not None:
            content["text"] = text
        await self._feed(message=self._message(user, **content))

    async def press(self, user, data, **message):
        data = data if isinstance(data, str) else data.pack()
        await self._feed(callback_query={
            "id": "1", "chat_instance": "1", "data": data,
            "from": {"id": user, "is_bot": False, "first_name": f"User{user}", "username": f"user{user}"},
            "message": self._message(user, text="tugmali xabar", **message),
        })

    def texts(self, user):
        return [c.text for c in self.session.calls if isinstance(c, SendMessage) and c.chat_id == user]

    def all_text(self, user):
        return "\n".join(self.texts(user))

    def alerts(self):
        return [c.text for c in self.session.calls if type(c).__name__ == "AnswerCallbackQuery" and c.text]

    def buttons(self):
        return [
            button.callback_data
            for call in self.session.calls
            for row in getattr(getattr(call, "reply_markup", None), "inline_keyboard", None) or []
            for button in row
        ]


@pytest.fixture
def db():
    database = Database(":memory:")
    yield database
    database.close()


@pytest.fixture
def client(db):
    global _dispatcher
    if _dispatcher is None:  # routerlar faqat bitta dispatcherga ulanadi
        _dispatcher = create_dispatcher(CONFIG, db)
    _dispatcher["db"] = db
    _dispatcher["config"] = CONFIG
    _dispatcher.storage.storage.clear()
    session = FakeSession()
    return Client(_dispatcher, create_bot(CONFIG, session), session, db)


@pytest.fixture
def add(db):
    def _add(**values):
        defaults = {"section": "bike", "name": "Route", "type": "track", "size": "54", "height_min": 167,
                    "height_max": 175, "brake": "yes", "price": 2_500_000, "stock": 1}
        return db.add_product(defaults | values)
    return _add
