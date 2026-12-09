from __future__ import annotations

import hashlib
import json
import logging

import aiohttp
from telethon import TelegramClient, events
from telethon.tl.custom import InlineBuilder
from telethon.tl.types import UpdateBotInlineSend

from app.config import Settings
from app.services.weather_service import WeatherService
from domain.models import City, SPECIAL_CHAT_CITIES
from infrastructure.storage.recent_cities_repo import RecentCitiesRepository

logger = logging.getLogger(__name__)

HELP_TEXT = (
    "Hello! I am Banana weather, an inline weather bot.\n\n"
    "How to use:\n"
    "1) Go to any chat in Telegram.\n"
    "2) Type: @BananaForecastBot city name\n"
    "3) Choose one of the suggested cities.\n"
    "4) Send the weather card.\n\n"
    "Tip: Type @BananaForecastBot with no city to see your last 5 cities.\n\n"
    "Note: I only work through Telegram inline mode."
)


class InlineWeatherBot:
    def __init__(
        self,
        client: TelegramClient,
        service: WeatherService,
        settings: Settings,
        repo: RecentCitiesRepository,
    ) -> None:
        self._client = client
        self._service = service
        self._settings = settings
        self._repo = repo
        self._bot_id: int | None = None

    def register_handlers(self) -> None:
        @self._client.on(events.NewMessage(pattern=r"^/start(?:@\w+)?(?:\s.*)?$"))
        async def handle_start_command(event: events.NewMessage.Event) -> None:
            await event.respond(HELP_TEXT)

        @self._client.on(events.NewMessage(pattern=r"^/(?:cities|weather|iran)(?:@\w+)?(?:\s.*)?$"))
        async def handle_special_chat_command(event: events.NewMessage.Event) -> None:
            if event.chat_id != self._settings.special_chat_id:
                return

            logger.info("Executing special cities weather command for chat %s", event.chat_id)
            status_msg = await event.respond("Getting cities weather...")
            results = await self._service.get_cities_weather_batch(SPECIAL_CHAT_CITIES)
            summary_message = self._service.format_special_cities_summary(results)
            try:
                await status_msg.edit(summary_message)
            except Exception as exc:
                logger.warning("Failed to edit status message: %s", exc)
                await event.respond(summary_message)

        @self._client.on(events.InlineQuery)
        async def handle_inline_query(event: events.InlineQuery.Event) -> None:
            query = (event.text or "").strip()
            user_id = _extract_inline_user_id(event)

            if not query:
                history = self._repo.get_recent_cities(user_id, limit=5) if user_id else []
                if history:
                    results = []
                    for city in history:
                        try:
                            snapshot = await self._service.get_weather(city)
                            message = self._service.format_weather_message(snapshot)
                            article_id = _city_result_id(city)
                            results.append(
                                await _build_weather_article(
                                    builder=event.builder,
                                    city=city,
                                    weather_text=message,
                                    article_id=article_id,
                                )
                            )
                            self._repo.cache_result_city(article_id, city)
                        except Exception as exc:
                            logger.warning("Weather fetch failed for history city %s: %s", city.display_name, exc)
                            continue

                    if not results:
                        prompt_result = await event.builder.article(
                            title="Unable to load recent city weather",
                            description="Please search a city again.",
                            text="Could not fetch weather for your recent cities right now.",
                        )
                        await event.answer([prompt_result], cache_time=0, private=True)
                        return

                    await event.answer(results, cache_time=0, private=True)
                    return

                prompt_result = await event.builder.article(
                    title="No recent cities yet",
                    description="Start typing a city name, for example: New York",
                    text="No recent cities yet. Search and send a city weather card first.",
                )
                await event.answer(
                    [prompt_result],
                    cache_time=0,
                    private=True,
                )
                return

            if len(query) < 2:
                prompt_result = await event.builder.article(
                    title="Type at least 2 characters",
                    description="Example: New York",
                    text="Please type at least 2 characters to search cities.",
                )
                await event.answer(
                    [prompt_result],
                    cache_time=0,
                    private=True,
                )
                return

            cities = await self._service.find_cities(query)
            if not cities:
                not_found_result = await event.builder.article(
                    title="No city found",
                    description=f"No results for '{query}'",
                    text=f"No cities found for '{query}'. Try another spelling.",
                )
                await event.answer(
                    [not_found_result],
                    cache_time=0,
                    private=True,
                )
                return

            results = []
            for city in cities[: self._settings.max_inline_results]:
                try:
                    snapshot = await self._service.get_weather(city)
                    message = self._service.format_weather_message(snapshot)
                except Exception as exc:
                    logger.warning("Weather fetch failed for %s: %s", city.display_name, exc)
                    continue

                article_id = _city_result_id(city)
                results.append(
                    await _build_weather_article(
                        builder=event.builder,
                        city=city,
                        weather_text=message,
                        article_id=article_id,
                    )
                )
                # Cache the city lookup by article_id without prematurely recording it as sent
                self._repo.cache_result_city(article_id, city)

            if not results:
                error_result = await event.builder.article(
                    title="Unable to fetch weather",
                    description="Open-Meteo data is temporarily unavailable.",
                    text="Could not fetch weather right now. Please try again in a moment.",
                )
                results = [error_result]

            await event.answer(results, cache_time=0, private=True)

        @self._client.on(events.Raw(UpdateBotInlineSend))
        async def handle_chosen_inline_result(update: UpdateBotInlineSend) -> None:
            user_id = update.user_id
            result_id = update.id
            logger.info("User %s sent inline result %s", user_id, result_id)
            city = self._repo.get_city_by_result_id(result_id)
            if city:
                self._repo.save_sent_city(user_id, city)
                logger.info("Saved recent sent city for user %s: %s", user_id, city.display_name)
            else:
                logger.warning("Could not resolve city for result_id %s sent by user %s", result_id, user_id)

        @self._client.on(events.NewMessage)
        async def handle_via_bot_fallback(event: events.NewMessage.Event) -> None:
            # Fallback in case inline feedback is delayed/unavailable in BotFather
            message = event.message
            if not message:
                return

            via_bot_id = getattr(message, "via_bot_id", None)
            if not via_bot_id:
                return

            if self._bot_id is None:
                me = await self._client.get_me()
                self._bot_id = getattr(me, "id", None)

            if via_bot_id == self._bot_id and message.text and message.text.startswith("🍌 "):
                sender_id = event.sender_id
                if sender_id:
                    first_line = message.text.split("\n", 1)[0]
                    display_name = first_line.removeprefix("🍌 ").strip()
                    city = self._repo.get_city_by_display_name(display_name)
                    if city:
                        self._repo.save_sent_city(sender_id, city)
                        logger.info("Fallback saved recent sent city for user %s: %s", sender_id, city.display_name)

    async def send_startup_help(self) -> None:
        if self._settings.bot_owner_chat_id is None:
            logger.info("BOT_OWNER_CHAT_ID is not set; startup help message will only be logged.")
            logger.info("Startup help: %s", HELP_TEXT.replace("\n", " | "))
            return

        try:
            await self._client.send_message(self._settings.bot_owner_chat_id, HELP_TEXT)
            logger.info("Startup help message sent to chat id %s", self._settings.bot_owner_chat_id)
        except Exception as exc:
            logger.warning("Could not send startup help message: %s", exc)

    async def setup_scoped_commands(self) -> None:
        chat_id = self._settings.special_chat_id
        if not chat_id:
            return

        url = f"https://api.telegram.org/bot{self._settings.tg_bot_token}/setMyCommands"
        payload = {
            "commands": [
                {
                    "command": "cities",
                    "description": "Weather forecast for selected cities",
                }
            ],
            "scope": {
                "type": "chat",
                "chat_id": chat_id,
            },
        }

        try:
            async with aiohttp.ClientSession() as session:
                async with session.post(url, json=payload, timeout=10) as response:
                    data = await response.json()
                    if data.get("ok"):
                        logger.info("Successfully registered scoped /cities command for chat %s", chat_id)
                    else:
                        logger.warning("Failed to set scoped commands via Bot API: %s", data)
        except Exception as exc:
            logger.warning("Could not set scoped commands: %s", exc)


async def _build_weather_article(
    builder: InlineBuilder,
    city: City,
    weather_text: str,
    article_id: str,
):
    return await builder.article(
        id=article_id,
        title=city.display_name,
        description="Send current weather",
        text=weather_text,
    )


def _city_key(city: City) -> str:
    return json.dumps(
        {
            "name": city.name,
            "admin1": city.admin1,
            "country": city.country,
            "lat": round(city.latitude, 4),
            "lon": round(city.longitude, 4),
            "tz": city.timezone,
        },
        sort_keys=True,
        separators=(",", ":"),
    )


def _city_result_id(city: City) -> str:
    city_digest = hashlib.sha1(_city_key(city).encode("utf-8")).hexdigest()
    return f"city:{city_digest}"


def _extract_inline_user_id(event: events.InlineQuery.Event) -> int | None:
    sender_id = getattr(event, "sender_id", None)
    if isinstance(sender_id, int):
        return sender_id

    query = getattr(event, "query", None)
    query_user_id = getattr(query, "user_id", None)
    if isinstance(query_user_id, int):
        return query_user_id

    return None
