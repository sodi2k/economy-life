import logging
from pathlib import Path
from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.types import BotCommand
from aiogram.fsm.storage.memory import MemoryStorage
from .config import load_config
from .db import Database
from .handlers.user import router as user_router
from .handlers.admin import router as admin_router

class DbMiddleware:
    def __init__(self, database):
        self.database = database
    async def __call__(self, handler, event, data):
        data["session"] = self.database.sessions
        return await handler(event, data)

class ConfigMiddleware:
    def __init__(self, config):
        self.config = config
    async def __call__(self, handler, event, data):
        data["config"] = self.config
        return await handler(event, data)

async def main():
    logging.basicConfig(level=logging.INFO)
    config = load_config()
    Path("data").mkdir(exist_ok=True)
    database = Database(config.database_url)
    await database.init()

    bot = Bot(config.bot_token, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    dp = Dispatcher(storage=MemoryStorage())
    dp.update.middleware(DbMiddleware(database))
    dp.update.middleware(ConfigMiddleware(config))
    dp.include_router(user_router)
    dp.include_router(admin_router)

    await bot.set_my_commands([
        BotCommand(command="start", description="Начать игру"),
        BotCommand(command="menu", description="Открыть главное меню"),
        BotCommand(command="admin", description="Панель администратора"),
    ])
    try:
        await dp.start_polling(bot)
    finally:
        await bot.session.close()
        await database.close()

if __name__ == "__main__":
    import asyncio
    asyncio.run(main())
