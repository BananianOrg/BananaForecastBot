# Inline Weather Bot (Telethon + Open-Meteo)

A Telegram inline weather bot built from scratch with a layered design.

## Features

- Inline-only weather bot behavior
- Stored recent inline sent weather per user with suggestions on empty inline queries
- Custom command (`/cities`, `/weather`) for specific chat reporting weather for major cities
- City autocomplete via Open-Meteo Geocoding API
- Current weather retrieval via Open-Meteo Forecast API
- Clean layered architecture:
  - `presentation` (Telegram/Telethon handlers)
  - `app` (service/business logic)
  - `infrastructure` (API gateway/client and SQLite persistence)
  - `domain` (core models)

## Project Structure

```text
src/
  main.py
  presentation/bot/inline_weather_bot.py
  app/config.py
  app/services/weather_service.py
  infrastructure/api/open_meteo_api.py
  infrastructure/storage/recent_cities_repo.py
  domain/models.py
```

## Prerequisites

- Python 3.10+
- Telegram bot created in @BotFather with inline mode enabled (`/setinline`)
- Telegram bot inline feedback set to 100% in @BotFather (`/setinlinefeedback`) to record sent weather cards
- Telegram API credentials from https://my.telegram.org

## Setup

1. Install dependencies:

```bash
pip install -r requirements.txt
```

2. Create your env file:

```bash
cp .env.example .env
```

3. Fill `.env` values:

- `TG_API_ID`
- `TG_API_HASH`
- `TG_BOT_TOKEN`
- optional `BOT_OWNER_CHAT_ID` (receives startup usage message)
- optional `MAX_INLINE_RESULTS`
- optional `SPECIAL_CHAT_ID` (default: `N/A`)
- optional `SQLITE_DB_PATH` (default: `recent_cities.sqlite3`)

## Run

```bash
uv run src/main.py
```

## Run With Docker Compose

1. Make sure your `.env` file exists and includes:

- `TG_API_ID`
- `TG_API_HASH`
- `TG_BOT_TOKEN`

2. Build and start:

```bash
docker compose up --build
```

3. Stop:

```bash
docker compose down
```

## How Users Use the Bot

1. **Inline Weather Search**:
   - Open any Telegram chat.
   - Type `@your_bot_username New York`.
   - Pick a city from inline results.
   - Send the generated weather message.

2. **Recent Cities on Empty Query**:
   - Type `@your_bot_username ` (with a trailing space and no query).
   - The bot displays your last 5 sent cities.

3. **Special Chat Command**:
   - In chat send `/cities` or `/weather`.
   - The bot returns a concurrent summary of selected cities:
     - Format: `city name: temp (feel temp)`

## Notes

- Open-Meteo is free and requires no API key.
- If weather fails for one city result, the bot continues showing other cities.
- Recent sent weather is persisted across restarts via SQLite.
- Remember to configure `/setinlinefeedback` -> 100% in @BotFather so Telegram dispatches chosen inline result updates.
- Tottaly vibe coded. so don't ask questions about this one
