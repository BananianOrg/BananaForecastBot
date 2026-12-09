from __future__ import annotations

import json
import sqlite3
import time
from collections import defaultdict, deque
from contextlib import contextmanager
from pathlib import Path
from typing import Generator, Optional

from domain.models import City


def _city_to_key(city: City) -> str:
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


class RecentCitiesRepository:
    def __init__(self, db_path: str = "recent_cities.sqlite3", max_cached_results: int = 500) -> None:
        self._db_path = db_path
        self._max_cached_results = max_cached_results
        self._mem_user_recents: dict[int, deque[City]] = defaultdict(lambda: deque(maxlen=5))
        self._mem_result_cache: dict[str, City] = {}
        self._mem_result_order: deque[str] = deque(maxlen=max_cached_results)

        self._init_db()
        self._warm_cache()

    @contextmanager
    def _connection(self) -> Generator[sqlite3.Connection, None, None]:
        db_file = Path(self._db_path)
        if db_file.parent != Path("."):
            db_file.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self._db_path, timeout=10.0)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
        finally:
            conn.close()

    def _init_db(self) -> None:
        with self._connection() as conn:
            conn.execute("PRAGMA journal_mode=WAL;")
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS user_recent_cities (
                    user_id INTEGER NOT NULL,
                    city_key TEXT NOT NULL,
                    name TEXT NOT NULL,
                    admin1 TEXT,
                    country TEXT NOT NULL,
                    latitude REAL NOT NULL,
                    longitude REAL NOT NULL,
                    timezone TEXT NOT NULL,
                    last_sent_at REAL NOT NULL,
                    PRIMARY KEY (user_id, city_key)
                );
                """
            )
            conn.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_user_sent
                ON user_recent_cities (user_id, last_sent_at DESC);
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS cached_inline_results (
                    result_id TEXT PRIMARY KEY,
                    city_json TEXT NOT NULL,
                    created_at REAL NOT NULL
                );
                """
            )
            conn.commit()

    def _warm_cache(self) -> None:
        with self._connection() as conn:
            cursor = conn.execute(
                "SELECT result_id, city_json FROM cached_inline_results ORDER BY created_at DESC LIMIT ?",
                (self._max_cached_results,),
            )
            for row in cursor.fetchall():
                try:
                    data = json.loads(row["city_json"])
                    city = City(**data)
                    self._mem_result_cache[row["result_id"]] = city
                    self._mem_result_order.append(row["result_id"])
                except Exception:
                    continue

    def cache_result_city(self, result_id: str, city: City) -> None:
        if len(self._mem_result_order) == self._max_cached_results:
            oldest = self._mem_result_order[0]
            self._mem_result_cache.pop(oldest, None)

        self._mem_result_cache[result_id] = city
        self._mem_result_order.append(result_id)

        city_dict = {
            "name": city.name,
            "admin1": city.admin1,
            "country": city.country,
            "latitude": city.latitude,
            "longitude": city.longitude,
            "timezone": city.timezone,
        }

        now_ts = time.time()
        try:
            with self._connection() as conn:
                conn.execute(
                    """
                    INSERT INTO cached_inline_results (result_id, city_json, created_at)
                    VALUES (?, ?, ?)
                    ON CONFLICT(result_id) DO UPDATE SET
                        city_json = excluded.city_json,
                        created_at = excluded.created_at;
                    """,
                    (result_id, json.dumps(city_dict), now_ts),
                )
                conn.commit()
        except Exception:
            pass

    def get_city_by_result_id(self, result_id: str) -> Optional[City]:
        if result_id in self._mem_result_cache:
            return self._mem_result_cache[result_id]

        try:
            with self._connection() as conn:
                cursor = conn.execute(
                    "SELECT city_json FROM cached_inline_results WHERE result_id = ?",
                    (result_id,),
                )
                row = cursor.fetchone()
                if row:
                    data = json.loads(row["city_json"])
                    city = City(**data)
                    self._mem_result_cache[result_id] = city
                    return city
        except Exception:
            pass

        return None

    def get_city_by_display_name(self, display_name: str) -> Optional[City]:
        clean_name = display_name.strip().lower()
        for city in self._mem_result_cache.values():
            if city.display_name.strip().lower() == clean_name or city.name.strip().lower() == clean_name:
                return city

        try:
            with self._connection() as conn:
                cursor = conn.execute(
                    "SELECT city_json FROM cached_inline_results ORDER BY created_at DESC LIMIT 200"
                )
                for row in cursor.fetchall():
                    data = json.loads(row["city_json"])
                    city = City(**data)
                    if city.display_name.strip().lower() == clean_name or city.name.strip().lower() == clean_name:
                        return city
        except Exception:
            pass

        return None

    def save_sent_city(self, user_id: int, city: City) -> None:
        city_key = _city_to_key(city)
        now_ts = time.time()

        # Update in-memory deque
        user_history = self._mem_user_recents[user_id]
        deduped = [c for c in user_history if _city_to_key(c) != city_key]
        new_history = deque(deduped, maxlen=5)
        new_history.append(city)
        self._mem_user_recents[user_id] = new_history

        # Persist to SQLite
        try:
            with self._connection() as conn:
                conn.execute(
                    """
                    INSERT INTO user_recent_cities (
                        user_id, city_key, name, admin1, country, latitude, longitude, timezone, last_sent_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(user_id, city_key) DO UPDATE SET
                        last_sent_at = excluded.last_sent_at;
                    """,
                    (
                        user_id,
                        city_key,
                        city.name,
                        city.admin1,
                        city.country,
                        city.latitude,
                        city.longitude,
                        city.timezone,
                        now_ts,
                    ),
                )
                # Keep only top 10 recent entries per user in DB to prevent unlimited growth
                conn.execute(
                    """
                    DELETE FROM user_recent_cities
                    WHERE user_id = ? AND city_key NOT IN (
                        SELECT city_key FROM user_recent_cities
                        WHERE user_id = ?
                        ORDER BY last_sent_at DESC
                        LIMIT 10
                    );
                    """,
                    (user_id, user_id),
                )
                conn.commit()
        except Exception:
            pass

    def get_recent_cities(self, user_id: int, limit: int = 5) -> list[City]:
        if user_id in self._mem_user_recents and self._mem_user_recents[user_id]:
            # Reversed so the most recently sent is first
            return list(reversed(list(self._mem_user_recents[user_id])))[:limit]

        # If not yet in memory, fetch from DB
        cities: list[City] = []
        try:
            with self._connection() as conn:
                cursor = conn.execute(
                    """
                    SELECT name, admin1, country, latitude, longitude, timezone
                    FROM user_recent_cities
                    WHERE user_id = ?
                    ORDER BY last_sent_at DESC
                    LIMIT ?;
                    """,
                    (user_id, limit),
                )
                for row in cursor.fetchall():
                    cities.append(
                        City(
                            name=row["name"],
                            admin1=row["admin1"],
                            country=row["country"],
                            latitude=float(row["latitude"]),
                            longitude=float(row["longitude"]),
                            timezone=row["timezone"],
                        )
                    )
        except Exception:
            pass

        if cities:
            # Populate in-memory deque (oldest to newest so reversed gives newest first)
            self._mem_user_recents[user_id] = deque(reversed(cities), maxlen=5)

        return cities
