# YoriGram

YoriGram is a single-process, async **aiogram v3** feedback-bot builder. The deployed engine bot accepts customer BotFather tokens, polls each enabled child bot, forwards private feedback to the configured owner destination, and routes destination replies back to the sender.

## Deploy on Render

1. Create a Neon Postgres database and copy its connection string.
2. Create a Render **Web Service** from this repository using Python 3.11 or newer.
3. Set the start command to:
   ```sh
   python main.py
   ```
4. Add these environment variables:

   | Name | Description |
   | --- | --- |
   | `ENGINE_BOT_TOKEN` | Token for the deployed YoriGram engine bot |
   | `DATABASE_URL` | Neon async SQLAlchemy URL, e.g. `postgresql+asyncpg://user:pass@host/db?ssl=require` |
   | `OWNER_ID` | Numeric Telegram ID allowed to use `/stats` and `/bcast` |
   | `PORT` | Optional health port (Render supplies this automatically; defaults to `8080`) |

Render sends traffic to `GET /`, which returns `{"status":"ok"}`. Point UptimeRobot at that URL if desired.

## Local run

```sh
python -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
export ENGINE_BOT_TOKEN=... DATABASE_URL='postgresql+asyncpg://...' OWNER_ID=123
python main.py
```

Tables are created automatically on startup. Do not commit bot tokens or `.env` files. Child bots must be added as admins to a selected group/channel so Telegram delivers destination replies to them.

## Operational notes

- The app uses long polling, so do not configure webhooks for the engine or child bots.
- Bot tokens are sensitive and are stored in the database because Telegram requires them to operate child bots. Restrict database access and use Neon TLS.
- `/bcast` is available only to `OWNER_ID`, and must be sent as a reply to the source message.
