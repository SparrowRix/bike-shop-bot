import asyncio
import logging

from bot.app import create_bot, create_dispatcher, set_commands
from bot.backup import run_backups
from bot.config import load_config
from bot.db import Database
from bot.gemini import Gemini
from bot.publish import run_post_updates
from bot.web.server import start_web
from bot.worker import VideoWorker


async def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    config = load_config()
    db = Database(config.db_path)
    db.move_old_relays(config.owner_id)
    bot = create_bot(config)
    dp = create_dispatcher(config, db)
    web = None
    tasks = [asyncio.create_task(run_backups(bot, db, config)), asyncio.create_task(run_post_updates(bot, db))]
    try:
        await set_commands(bot, config, db)
        if config.gemini_api_key:
            gemini = Gemini(config.gemini_api_key, config.gemini_model)
            tasks.append(asyncio.create_task(VideoWorker(bot, db, config, gemini).run()))
        else:
            logging.warning("GEMINI_API_KEY kiritilmagan: video tahlili o'chiq, ma'lumot qo'lda kiritiladi")
        if config.webapp_url:
            web = await start_web(bot, db, config)
        await dp.start_polling(bot, allowed_updates=dp.resolve_used_update_types())
    finally:
        if web:
            await web.cleanup()
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        await bot.session.close()
        db.close()


if __name__ == "__main__":
    asyncio.run(main())
