from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Optional


@dataclass(slots=True)
class City:
    name: str
    admin1: Optional[str]
    country: str
    latitude: float
    longitude: float
    timezone: str

    @property
    def display_name(self) -> str:
        pieces = [self.name]
        if self.admin1:
            pieces.append(self.admin1)
        pieces.append(self.country)
        return ", ".join(pieces)


@dataclass(slots=True)
class WeatherSnapshot:
    city: City
    observed_at: datetime
    temperature_c: float
    apparent_temperature_c: float
    humidity_percent: int
    weather_code: int
    cloud_cover_percent: int
    wind_speed_kmh: float
    uv_index: float
    visibility_km: float


SPECIAL_CHAT_CITIES: tuple[City, ...] = (
    # add other cities as u like
    City(
        name="Tehran",
        admin1="Tehran",
        country="Iran",
        latitude=35.6944,
        longitude=51.4215,
        timezone="Asia/Tehran",
    ),
)
