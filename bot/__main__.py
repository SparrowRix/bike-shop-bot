import asyncio
import logging

from bot.app import create_bot, create_dispatcher, set_commands
from bot.config import load_config
from bot.db import Database


async def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    config = load_config()
    db = Database(config.db_path)
    bot = create_bot(config)
    dp = create_dispatcher(config, db)
    try:
        await set_commands(bot, config)
        await dp.start_polling(bot, allowed_updates=dp.resolve_used_update_types())
    finally:
        await bot.session.close()
        db.close()


if __name__ == "__main__":
    asyncio.run(main())
