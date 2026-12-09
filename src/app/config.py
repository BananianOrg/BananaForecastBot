from __future__ import annotations

import os
from dataclasses import dataclass


@dataclass(slots=True)
class Settings:
    tg_api_id: int
    tg_api_hash: str
    tg_bot_token: str
    bot_owner_chat_id: int | None
    max_inline_results: int
    special_chat_id: int = 1234556789
    sqlite_db_path: str = "recent_cities.sqlite3"

    @classmethod
    def from_env(cls) -> "Settings":
        api_id_raw = os.getenv("TG_API_ID", "").strip()
        api_hash = os.getenv("TG_API_HASH", "").strip()
        bot_token = os.getenv("TG_BOT_TOKEN", "").strip()
        owner_chat_id_raw = os.getenv("BOT_OWNER_CHAT_ID", "").strip()
        max_results_raw = os.getenv("MAX_INLINE_RESULTS", "8").strip()
        special_chat_id_raw = os.getenv("SPECIAL_CHAT_ID", None).strip()
        sqlite_db_path = os.getenv("SQLITE_DB_PATH", "recent_cities.sqlite3").strip()

        if not api_id_raw or not api_hash or not bot_token:
            raise ValueError(
                "TG_API_ID, TG_API_HASH, and TG_BOT_TOKEN must be set in environment variables."
            )

        try:
            api_id = int(api_id_raw)
        except ValueError as exc:
            raise ValueError("TG_API_ID must be an integer.") from exc

        owner_chat_id: int | None = None
        if owner_chat_id_raw:
            try:
                owner_chat_id = int(owner_chat_id_raw)
            except ValueError as exc:
                raise ValueError(
                    "BOT_OWNER_CHAT_ID must be an integer if set."
                ) from exc

        try:
            max_inline_results = int(max_results_raw)
        except ValueError as exc:
            raise ValueError("MAX_INLINE_RESULTS must be an integer.") from exc

        max_inline_results = max(1, min(max_inline_results, 20))

        try:
            special_chat_id = int(special_chat_id_raw)
        except ValueError as exc:
            raise ValueError("SPECIAL_CHAT_ID must be an integer.") from exc

        return cls(
            tg_api_id=api_id,
            tg_api_hash=api_hash,
            tg_bot_token=bot_token,
            bot_owner_chat_id=owner_chat_id,
            max_inline_results=max_inline_results,
            special_chat_id=special_chat_id,
            sqlite_db_path=sqlite_db_path,
        )
