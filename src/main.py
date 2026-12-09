from __future__ import annotations

import asyncio
import logging

import aiohttp
from dotenv import load_dotenv
from telethon import TelegramClient

from app.config import Settings
from app.services.weather_service import WeatherService
from infrastructure.api.open_meteo_api import OpenMeteoApiClient
from infrastructure.storage.recent_cities_repo import RecentCitiesRepository
from presentation.bot.inline_weather_bot import InlineWeatherBot

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)


async def run() -> None:
    load_dotenv()
    settings = Settings.from_env()

    client = TelegramClient(
        session="inline_weather_bot",
        api_id=settings.tg_api_id,
        api_hash=settings.tg_api_hash,
    )

    await client.start(bot_token=settings.tg_bot_token)

    async with aiohttp.ClientSession() as session:
        api_client = OpenMeteoApiClient(session=session)
        weather_service = WeatherService(api_client=api_client, max_results=settings.max_inline_results)
        recent_cities_repo = RecentCitiesRepository(db_path=settings.sqlite_db_path)
        bot = InlineWeatherBot(
            client=client,
            service=weather_service,
            settings=settings,
            repo=recent_cities_repo,
        )

        bot.register_handlers()
        await bot.send_startup_help()
        await bot.setup_scoped_commands()

        me = await client.get_me()
        username = getattr(me, "username", None)
        logging.info("Bot is running in inline mode as @%s", username or "unknown")
        logging.info("Use in chats: @%s <city name>", username or "<bot_username>")

        await client.run_until_disconnected()


if __name__ == "__main__":
    try:
        asyncio.run(run())
    except KeyboardInterrupt:
        logging.info("Bot stopped by user.")
