from __future__ import annotations

import asyncio
import os
import tempfile
import time
import unittest
from datetime import datetime
from unittest.mock import AsyncMock, MagicMock, patch

from telethon.tl.types import UpdateBotInlineSend

from app.config import Settings
from app.services.weather_service import WeatherService
from domain.models import SPECIAL_CHAT_CITIES, City, WeatherSnapshot
from infrastructure.api.open_meteo_api import OpenMeteoApiClient
from infrastructure.storage.recent_cities_repo import RecentCitiesRepository
from presentation.bot.inline_weather_bot import InlineWeatherBot, _city_result_id


class TestRecentCitiesRepository(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.temp_dir.name, "test_recent.sqlite3")
        self.repo = RecentCitiesRepository(db_path=self.db_path)

        self.city1 = City("Tehran", "Tehran", "Iran", 35.6892, 51.3890, "Asia/Tehran")
        self.city2 = City("Isfahan", "Isfahan", "Iran", 32.6525, 51.6746, "Asia/Tehran")
        self.city3 = City("Shiraz", "Fars", "Iran", 29.6103, 52.5311, "Asia/Tehran")

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def test_save_and_retrieve_recent_cities(self) -> None:
        self.repo.save_sent_city(user_id=101, city=self.city1)
        time.sleep(0.01)
        self.repo.save_sent_city(user_id=101, city=self.city2)

        recents = self.repo.get_recent_cities(user_id=101)
        self.assertEqual(len(recents), 2)
        self.assertEqual(recents[0].name, "Isfahan")
        self.assertEqual(recents[1].name, "Tehran")

    def test_deduplication_and_reorder(self) -> None:
        self.repo.save_sent_city(user_id=101, city=self.city1)
        time.sleep(0.01)
        self.repo.save_sent_city(user_id=101, city=self.city2)
        time.sleep(0.01)
        # Send city1 again -> should move to front
        self.repo.save_sent_city(user_id=101, city=self.city1)

        recents = self.repo.get_recent_cities(user_id=101)
        self.assertEqual(len(recents), 2)
        self.assertEqual(recents[0].name, "Tehran")
        self.assertEqual(recents[1].name, "Isfahan")

    def test_max_limit_five(self) -> None:
        cities = [
            City(f"City{i}", None, "Iran", 30.0 + i, 50.0 + i, "Asia/Tehran")
            for i in range(7)
        ]
        for c in cities:
            time.sleep(0.005)
            self.repo.save_sent_city(user_id=102, city=c)

        recents = self.repo.get_recent_cities(user_id=102, limit=5)
        self.assertEqual(len(recents), 5)
        self.assertEqual(recents[0].name, "City6")
        self.assertEqual(recents[4].name, "City2")

    def test_sqlite_persistence_across_instances(self) -> None:
        self.repo.save_sent_city(user_id=202, city=self.city1)
        time.sleep(0.01)
        self.repo.save_sent_city(user_id=202, city=self.city2)

        # Create brand new repo pointing to same DB
        new_repo = RecentCitiesRepository(db_path=self.db_path)
        recents = new_repo.get_recent_cities(user_id=202)
        self.assertEqual(len(recents), 2)
        self.assertEqual(recents[0].name, "Isfahan")
        self.assertEqual(recents[1].name, "Tehran")

    def test_cache_and_get_result_id(self) -> None:
        result_id = "city:test12345"
        self.repo.cache_result_city(result_id, self.city3)
        resolved = self.repo.get_city_by_result_id(result_id)
        self.assertEqual(resolved, self.city3)

        # Test from fresh instance
        new_repo = RecentCitiesRepository(db_path=self.db_path)
        self.assertEqual(new_repo.get_city_by_result_id(result_id), self.city3)


class TestOpenMeteoApiClient(unittest.IsolatedAsyncioTestCase):
    async def test_get_batch_current_weather(self) -> None:
        city1 = SPECIAL_CHAT_CITIES[0]
        city2 = SPECIAL_CHAT_CITIES[1]

        mock_payload = [
            {
                "current": {
                    "time": "2026-09-09T01:00",
                    "temperature_2m": 22.5,
                    "apparent_temperature": 21.0,
                    "relative_humidity_2m": 40,
                    "weather_code": 1,
                    "cloud_cover": 20,
                    "wind_speed_10m": 12.0,
                    "uv_index": 3.0,
                    "visibility": 10000.0,
                }
            },
            {
                "current": {
                    "time": "2026-09-09T01:00",
                    "temperature_2m": 18.0,
                    "apparent_temperature": 16.5,
                    "relative_humidity_2m": 55,
                    "weather_code": 2,
                    "cloud_cover": 50,
                    "wind_speed_10m": 8.0,
                    "uv_index": 1.0,
                    "visibility": 8000.0,
                }
            },
        ]

        mock_response = AsyncMock()
        mock_response.status = 200
        mock_response.json = AsyncMock(return_value=mock_payload)

        mock_session = MagicMock()
        mock_session.get.return_value.__aenter__.return_value = mock_response

        client = OpenMeteoApiClient(session=mock_session)
        results = await client.get_batch_current_weather([city1, city2])

        self.assertEqual(len(results), 2)
        c1, s1 = results[0]
        c2, s2 = results[1]
        self.assertEqual(c1.name, city1.name)
        self.assertIsNotNone(s1)
        self.assertEqual(s1.temperature_c, 22.5)
        self.assertEqual(c2.name, city2.name)
        self.assertIsNotNone(s2)
        self.assertEqual(s2.temperature_c, 18.0)


class TestWeatherService(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.api_client = MagicMock()
        self.service = WeatherService(api_client=self.api_client)

    async def test_get_cities_weather_batch(self) -> None:
        city1 = SPECIAL_CHAT_CITIES[0]
        city2 = SPECIAL_CHAT_CITIES[1]

        snap1 = WeatherSnapshot(
            city=city1,
            observed_at=datetime.now(),
            temperature_c=25.1,
            apparent_temperature_c=23.6,
            humidity_percent=30,
            weather_code=0,
            cloud_cover_percent=0,
            wind_speed_kmh=10.0,
            uv_index=4.0,
            visibility_km=10.0,
        )

        self.api_client.get_batch_current_weather = AsyncMock(
            return_value=[(city1, snap1), (city2, None)]
        )

        results = await self.service.get_cities_weather_batch([city1, city2])
        self.assertEqual(len(results), 2)
        self.assertEqual(results[0], (city1, snap1))
        self.assertEqual(results[1], (city2, None))
        self.api_client.get_batch_current_weather.assert_called_once_with(
            [city1, city2]
        )

    def test_format_special_cities_summary_sorting_and_table(self) -> None:
        city1 = SPECIAL_CHAT_CITIES[0]
        city2 = SPECIAL_CHAT_CITIES[1]
        city3 = SPECIAL_CHAT_CITIES[2]

        snap_cold = WeatherSnapshot(
            city=city1,
            observed_at=datetime.now(),
            temperature_c=12.4,
            apparent_temperature_c=11.0,
            humidity_percent=50,
            weather_code=0,
            cloud_cover_percent=0,
            wind_speed_kmh=5.0,
            uv_index=2.0,
            visibility_km=10.0,
        )
        snap_hot = WeatherSnapshot(
            city=city2,
            observed_at=datetime.now(),
            temperature_c=34.8,
            apparent_temperature_c=32.1,
            humidity_percent=15,
            weather_code=0,
            cloud_cover_percent=0,
            wind_speed_kmh=8.0,
            uv_index=7.0,
            visibility_km=10.0,
        )

        summary = self.service.format_special_cities_summary(
            [
                (city1, snap_cold),
                (city2, snap_hot),
                (city3, None),
            ]
        )

        self.assertIn("Cities Weather (Hottest to Coldest)", summary)
        # Hot city should appear before cold city, and None city at the end
        pos_hot = summary.find(city2.name)
        pos_cold = summary.find(city1.name)
        pos_none = summary.find(city3.name)

        self.assertTrue(pos_hot < pos_cold < pos_none)
        self.assertIn("34.8°C", summary)
        self.assertIn("12.4°C", summary)
        self.assertIn("N/A", summary)


class TestInlineWeatherBot(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.temp_dir.name, "bot_test.sqlite3")
        self.repo = RecentCitiesRepository(db_path=self.db_path)

        self.settings = Settings(
            tg_api_id=12345,
            tg_api_hash="hash",
            tg_bot_token="token",
            bot_owner_chat_id=None,
            max_inline_results=5,
            special_chat_id=123456789,
            sqlite_db_path=self.db_path,
        )

        self.client = MagicMock()
        self.handlers = []

        def mock_on(event_builder):
            def decorator(func):
                self.handlers.append((event_builder, func))
                return func

            return decorator

        self.client.on = mock_on
        self.weather_service = MagicMock()
        self.bot = InlineWeatherBot(
            client=self.client,
            service=self.weather_service,
            settings=self.settings,
            repo=self.repo,
        )
        self.bot.register_handlers()

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    async def test_inline_query_does_not_save_recent(self) -> None:
        inline_handler = None
        for builder, func in self.handlers:
            if func.__name__ == "handle_inline_query":
                inline_handler = func
                break
        self.assertIsNotNone(inline_handler)

        city = City(
            "Marand", "East Azerbaijan", "Iran", 38.4329, 45.7749, "Asia/Tehran"
        )
        self.weather_service.find_cities = AsyncMock(return_value=[city])
        snap = WeatherSnapshot(
            city=city,
            observed_at=datetime.now(),
            temperature_c=25.0,
            apparent_temperature_c=24.0,
            humidity_percent=20,
            weather_code=0,
            cloud_cover_percent=0,
            wind_speed_kmh=5.0,
            uv_index=3.0,
            visibility_km=10.0,
        )
        self.weather_service.get_weather = AsyncMock(return_value=snap)
        self.weather_service.format_weather_message = MagicMock(
            return_value="Weather card"
        )

        mock_event = MagicMock()
        mock_event.text = "Marand"
        mock_event.sender_id = 999
        mock_event.builder.article = AsyncMock(return_value="mock_article")
        mock_event.answer = AsyncMock()

        await inline_handler(mock_event)

        recents = self.repo.get_recent_cities(999)
        self.assertEqual(len(recents), 0)

        article_id = _city_result_id(city)
        self.assertEqual(self.repo.get_city_by_result_id(article_id), city)

    async def test_update_bot_inline_send_saves_recent(self) -> None:
        send_handler = None
        for builder, func in self.handlers:
            if func.__name__ == "handle_chosen_inline_result":
                send_handler = func
                break
        self.assertIsNotNone(send_handler)

        city = City(
            "Marand", "East Azerbaijan", "Iran", 38.4329, 45.7749, "Asia/Tehran"
        )
        article_id = _city_result_id(city)
        self.repo.cache_result_city(article_id, city)

        update = UpdateBotInlineSend(user_id=999, query="Marand", id=article_id)
        await send_handler(update)

        recents = self.repo.get_recent_cities(999)
        self.assertEqual(len(recents), 1)
        self.assertEqual(recents[0].name, "Marand")

    async def test_special_chat_command_restricts_chat_id(self) -> None:
        special_handler = None
        for builder, func in self.handlers:
            if func.__name__ == "handle_special_chat_command":
                special_handler = func
                break
        self.assertIsNotNone(special_handler)

        self.weather_service.get_cities_weather_batch = AsyncMock(
            return_value=[(c, None) for c in SPECIAL_CHAT_CITIES]
        )
        self.weather_service.format_special_cities_summary = MagicMock(
            return_value="Formatted Cities"
        )

        # 1. Message from wrong chat -> ignored
        wrong_event = MagicMock()
        wrong_event.chat_id = 123456789
        wrong_event.respond = AsyncMock()

        await special_handler(wrong_event)
        wrong_event.respond.assert_not_called()

        # 2. Message from correct chat -> responds placeholder then edits
        status_msg = AsyncMock()
        status_msg.edit = AsyncMock()
        correct_event = MagicMock()
        correct_event.chat_id = 123456789
        correct_event.respond = AsyncMock(return_value=status_msg)

        await special_handler(correct_event)
        correct_event.respond.assert_called_once_with("Getting cities weather...")
        status_msg.edit.assert_called_once_with("Formatted Cities")

    @patch("aiohttp.ClientSession.post")
    async def test_setup_scoped_commands(self, mock_post: MagicMock) -> None:
        mock_response = AsyncMock()
        mock_response.json = AsyncMock(return_value={"ok": True})
        mock_post.return_value.__aenter__.return_value = mock_response

        await self.bot.setup_scoped_commands()
        mock_post.assert_called_once()
        args, kwargs = mock_post.call_args
        self.assertIn("setMyCommands", args[0])
        self.assertEqual(kwargs["json"]["scope"]["chat_id"], 123456789)
        self.assertEqual(kwargs["json"]["commands"][0]["command"], "cities")


if __name__ == "__main__":
    unittest.main()
