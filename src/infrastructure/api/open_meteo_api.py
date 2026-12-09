from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from datetime import datetime
from typing import Any

import aiohttp

from domain.models import City, WeatherSnapshot

logger = logging.getLogger(__name__)

CURRENT_METRICS = [
    "temperature_2m",
    "relative_humidity_2m",
    "apparent_temperature",
    "weather_code",
    "cloud_cover",
    "wind_speed_10m",
    "uv_index",
    "visibility",
]


class OpenMeteoApiError(RuntimeError):
    pass


@dataclass(slots=True)
class OpenMeteoApiClient:
    session: aiohttp.ClientSession

    GEOCODING_BASE_URL = "https://geocoding-api.open-meteo.com/v1/search"
    FORECAST_BASE_URL = "https://api.open-meteo.com/v1/forecast"

    async def search_cities(self, name: str, count: int = 8) -> list[City]:
        params = {"name": name, "count": count, "language": "en", "format": "json"}
        payload = await self._get_json(self.GEOCODING_BASE_URL, params=params)
        raw_results = payload.get("results") or []

        cities: list[City] = []
        for item in raw_results:
            try:
                cities.append(
                    City(
                        name=item["name"],
                        admin1=item.get("admin1"),
                        country=item["country"],
                        latitude=float(item["latitude"]),
                        longitude=float(item["longitude"]),
                        timezone=item["timezone"],
                    )
                )
            except (KeyError, TypeError, ValueError):
                continue
        return cities

    async def get_current_weather(self, city: City) -> WeatherSnapshot:
        params = {
            "latitude": city.latitude,
            "longitude": city.longitude,
            "current": ",".join(CURRENT_METRICS),
            "timezone": city.timezone,
        }
        payload = await self._get_json(self.FORECAST_BASE_URL, params=params)
        snapshot = self._parse_snapshot(city, payload)
        if snapshot is None:
            raise OpenMeteoApiError("Open-Meteo response missing or invalid 'current' data.")
        return snapshot

    async def get_batch_current_weather(
        self,
        cities: list[City] | tuple[City, ...],
        max_retries: int = 3,
    ) -> list[tuple[City, WeatherSnapshot | None]]:
        if not cities:
            return []

        lats = ",".join(str(c.latitude) for c in cities)
        lons = ",".join(str(c.longitude) for c in cities)
        params = {
            "latitude": lats,
            "longitude": lons,
            "current": ",".join(CURRENT_METRICS),
            "timezone": "auto",
        }

        for attempt in range(max_retries):
            try:
                async with self.session.get(self.FORECAST_BASE_URL, params=params, timeout=15) as response:
                    if response.status == 200:
                        raw_data = await response.json()
                        data_list = raw_data if isinstance(raw_data, list) else [raw_data]
                        results: list[tuple[City, WeatherSnapshot | None]] = []
                        for city, item in zip(cities, data_list):
                            snap = self._parse_snapshot(city, item) if isinstance(item, dict) else None
                            results.append((city, snap))
                        return results
                    elif response.status == 429:
                        logger.warning(
                            "Open-Meteo rate limit 429 (attempt %d/%d). Backing off...",
                            attempt + 1,
                            max_retries,
                        )
                        await asyncio.sleep(1.5 * (attempt + 1))
                    else:
                        logger.warning(
                            "Open-Meteo returned status %d (attempt %d/%d). Retrying...",
                            response.status,
                            attempt + 1,
                            max_retries,
                        )
                        await asyncio.sleep(1.0 * (attempt + 1))
            except (aiohttp.ClientError, asyncio.TimeoutError) as exc:
                logger.warning(
                    "Open-Meteo request error: %s (attempt %d/%d). Retrying...",
                    exc,
                    attempt + 1,
                    max_retries,
                )
                await asyncio.sleep(1.0 * (attempt + 1))

        logger.error("Open-Meteo batch request failed after %d attempts.", max_retries)
        return [(c, None) for c in cities]

    def _parse_snapshot(self, city: City, payload: dict[str, Any]) -> WeatherSnapshot | None:
        current = payload.get("current")
        if not isinstance(current, dict):
            return None

        observed_at = self._parse_time(current.get("time"))
        if observed_at is None:
            return None

        visibility_km = float(current.get("visibility", 0.0)) / 1000.0

        return WeatherSnapshot(
            city=city,
            observed_at=observed_at,
            temperature_c=float(current.get("temperature_2m", 0.0)),
            apparent_temperature_c=float(current.get("apparent_temperature", 0.0)),
            humidity_percent=int(current.get("relative_humidity_2m", 0)),
            weather_code=int(current.get("weather_code", -1)),
            cloud_cover_percent=int(current.get("cloud_cover", 0)),
            wind_speed_kmh=float(current.get("wind_speed_10m", 0.0)),
            uv_index=float(current.get("uv_index", 0.0)),
            visibility_km=visibility_km,
        )

    async def _get_json(self, url: str, params: dict[str, Any]) -> dict[str, Any]:
        try:
            async with self.session.get(url, params=params, timeout=15) as response:
                response.raise_for_status()
                return await response.json()
        except aiohttp.ClientError as exc:
            raise OpenMeteoApiError(f"Open-Meteo request failed: {exc}") from exc

    @staticmethod
    def _parse_time(value: Any) -> datetime | None:
        if not isinstance(value, str):
            return None
        try:
            return datetime.fromisoformat(value)
        except ValueError:
            return None

