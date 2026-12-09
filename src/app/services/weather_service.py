from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

from domain.models import City, WeatherSnapshot
from infrastructure.api.open_meteo_api import OpenMeteoApiClient

WEATHER_CODE_LABELS: dict[int, str] = {
    0: "Sunny",
    1: "Mainly Clear",
    2: "Partly Cloudy",
    3: "Overcast",
    45: "Fog",
    48: "Depositing Rime Fog",
    51: "Light Drizzle",
    53: "Moderate Drizzle",
    55: "Dense Drizzle",
    56: "Light Freezing Drizzle",
    57: "Dense Freezing Drizzle",
    61: "Slight Rain",
    63: "Moderate Rain",
    65: "Heavy Rain",
    66: "Light Freezing Rain",
    67: "Heavy Freezing Rain",
    71: "Slight Snow",
    73: "Moderate Snow",
    75: "Heavy Snow",
    77: "Snow Grains",
    80: "Slight Rain Showers",
    81: "Moderate Rain Showers",
    82: "Violent Rain Showers",
    85: "Slight Snow Showers",
    86: "Heavy Snow Showers",
    95: "Thunderstorm",
    96: "Thunderstorm with Slight Hail",
    99: "Thunderstorm with Heavy Hail",
}


class WeatherService:
    def __init__(self, api_client: OpenMeteoApiClient, max_results: int = 8) -> None:
        self._api_client = api_client
        self._max_results = max_results

    async def find_cities(self, query: str) -> list[City]:
        return await self._api_client.search_cities(query, count=self._max_results)

    async def get_weather(self, city: City) -> WeatherSnapshot:
        return await self._api_client.get_current_weather(city)

    async def get_cities_weather_batch(
        self, cities: list[City] | tuple[City, ...]
    ) -> list[tuple[City, WeatherSnapshot | None]]:
        return await self._api_client.get_batch_current_weather(cities)

    def weather_condition(self, weather_code: int) -> str:
        return WEATHER_CODE_LABELS.get(weather_code, f"Unknown ({weather_code})")

    def format_special_cities_summary(
        self, results: list[tuple[City, WeatherSnapshot | None]]
    ) -> str:
        if not results:
            return "No weather data available."

        # Sort descending by temperature (hottest first); failed fetches placed at the bottom
        sorted_results = sorted(
            results,
            key=lambda item: (
                item[1] is not None,
                item[1].temperature_c if item[1] is not None else float("-inf"),
            ),
            reverse=True,
        )

        table_rows = [
            f"{'City':<11} | {'Temp':>6} | {'Feels':>6}",
            f"{'-' * 11}-+-{'-' * 6}-+-{'-' * 6}",
        ]
        for city, snapshot in sorted_results:
            if snapshot is not None:
                temp_str = f"{snapshot.temperature_c:.1f}°C"
                feels_str = f"{snapshot.apparent_temperature_c:.1f}°C"
            else:
                temp_str = "N/A"
                feels_str = "N/A"
            table_rows.append(f"{city.name:<11} | {temp_str:>6} | {feels_str:>6}")

        table_text = "\n".join(table_rows)
        return f"🍌 **Cities Weather (Hottest to Coldest)**\n\n```{table_text}```"

    def format_weather_message(self, snapshot: WeatherSnapshot) -> str:
        city = snapshot.city
        condition = self.weather_condition(snapshot.weather_code)

        now = self._now_in_timezone(city.timezone)
        last_updated = self._relative_minutes(now, snapshot.observed_at)
        banana_rating = self._banana_rating(snapshot.temperature_c)
        banana_count = self._visibility_to_bananas(snapshot.visibility_km)

        return (
            f"🍌 {city.display_name}\n"
            f"🕒 Time: {snapshot.observed_at.strftime('%Y-%m-%d %H:%M')}\n"
            f"⏰ Freshly picked: {last_updated}\n\n"
            f"🌡️ Peel Temp: {snapshot.temperature_c:.1f}°C\n"
            f"🤗 Feels Like: {snapshot.apparent_temperature_c:.1f}°C\n"
            f"💧 Ripeness: {snapshot.humidity_percent}%\n"
            f"☀️ Condition: {condition}\n"
            f"☁️ Cloud Coverage: {snapshot.cloud_cover_percent}%\n"
            f"🌬️ Breeze Factor: {snapshot.wind_speed_kmh:.1f} km/h\n"
            f"☀️ UV Index: {snapshot.uv_index:.1f}\n"
            f"👀 Visibility: {snapshot.visibility_km:.1f} km\n"
            f"🍌 Banana Distance: ~{banana_count:,} bananas away\n\n"
            f"🍌 Banana Rating: {banana_rating}\n\n"
        )

    @staticmethod
    def _banana_rating(temperature_c: float) -> str:
        if temperature_c > 35:
            return "🔥 1/10 — Overripe! You will turn into banana bread out here."
        if 25 <= temperature_c <= 35:
            return "🍌 10/10 — Golden perfection! Great weather to hang from a tree."
        if 15 <= temperature_c < 25:
            return "🟢 8/10 — Slightly green, but very pleasant."
        if 5 <= temperature_c < 15:
            return "🥶 4/10 — Chilly! Put a peel on."
        return "🧊 0/10 — Frozen banana territory!"

    @staticmethod
    def _visibility_to_bananas(visibility_km: float) -> int:
        return int(max(0.0, visibility_km) / 0.00018)

    @staticmethod
    def _now_in_timezone(timezone_name: str) -> datetime:
        try:
            return datetime.now(ZoneInfo(timezone_name))
        except Exception:
            return datetime.utcnow()

    @staticmethod
    def _relative_minutes(now: datetime, observed_at: datetime) -> str:
        # Open-Meteo may return naive local datetimes while now() can be timezone-aware.
        if (now.tzinfo is None) != (observed_at.tzinfo is None):
            if now.tzinfo is not None:
                now = now.replace(tzinfo=None)
            if observed_at.tzinfo is not None:
                observed_at = observed_at.replace(tzinfo=None)

        delta = now - observed_at
        minutes = max(0, int(delta.total_seconds() // 60))
        if minutes < 1:
            return "just now"
        if minutes == 1:
            return "1 minute ago"
        if minutes < 60:
            return f"{minutes} minutes ago"
        hours = minutes // 60
        if hours == 1:
            return "1 hour ago"
        return f"{hours} hours ago"
