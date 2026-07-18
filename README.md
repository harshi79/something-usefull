# 💀 YoriGram

a single-process, async **aiogram v3** feedback-bot builder, no cap. the engine bot
takes your BotFather tokens, runs each enabled child bot on long polling, forwards
private feedback to wherever the owner wants, then ships the owner's reply straight
back to the person who sent it. lowkey useful, highkey clean.

```
customer ──feedback──► child bot ──forward──► owner / team
   ▲                                               │
   └──────────────── reply ────────────────────────┘
```

## the main-character features ✨

- **branded video /start** on the engine bot — the video is *yours* only, child bots never inherit it.
- **child bots get their own movie moment** — owners paste a direct video link (catbox.moe, dropbox, any .mp4 url ≤ 20 mb, we auto-fix dropbox links) in their bot settings and it plays on their /start.
- **cool default start messages** for child bots with the yorigram branding intact.
- gen-z copy throughout, because boring bots are a crime.

## the stack (fr)

- **runtime:** python 3.11+, asyncio, aiogram v3
- **storage:** postgres via sqlalchemy (async) + psycopg
- **health:** aiohttp, `GET /` → `{"status":"ok"}`
- **deploy:** docker, docker compose

## quickstart (docker, obvi)

copy the example env and fill in the three things you actually need:

```sh
cp .env.example .env
```

```dotenv
ENGINE_BOT_TOKEN=123456789:your_engine_bot_token
DATABASE_URL=postgresql://yorigram:change-me@db:5432/yorigram
OWNER_ID=123456789
PORT=8080
```

boot it up with a local postgres 16 (tables auto-create on startup, we don't do manual labor):

```sh
docker compose up --build -d
docker compose logs -f yorigram
curl http://localhost:8080/   # {"status": "ok"}
docker compose down           # db data stays in its volume, it's fine
```

run it against your own db instead (neon gang etc.):

```sh
docker build -t yorigram .
docker run --rm --env-file .env -p 8080:8080 --name yorigram yorigram
```

## run it without docker (if you're built different)

```sh
python -m venv .venv
. .venv/bin/activate              # windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env              # then edit the values
set -a && . ./.env && set +a      # bash/zsh: load the file
python main.py
```

## config (the control panel)

| var | required | what it does |
| --- | --- | --- |
| `ENGINE_BOT_TOKEN` | yes | botfather token for the yorigram engine/control bot |
| `DATABASE_URL` | yes | async sqlalchemy postgres url. `postgres://`, `postgresql://`, and `postgresql+asyncpg://` auto-convert to the psycopg async driver |
| `OWNER_ID` | yes | numeric telegram id allowed to use `/stats` and `/bcast` |
| `PORT` | no | health-server port, default `8080` |
| `ENGINE_VIDEO_URL` | no | direct video link (≤ 20 mb) for the engine bot's /start. defaults to the yorigram branding video, set empty to go text-only. engine bot only — never leaks into child bots |

neon example:

```dotenv
DATABASE_URL=postgres://user:password@ep-example.us-east-2.aws.neon.tech/neondb?sslmode=require
```

## commands

- `/stats` — owner only, period.
- `/bcast` — owner only; send it as a reply to the source message.

## deploy notes (read these or cry later)

- python 3.11+ or the docker image, pick your fighter.
- set `ENGINE_BOT_TOKEN`, `DATABASE_URL`, and `OWNER_ID` or it won't even start.
- reachable postgres only; TLS on if it's hosted.
- point health checks at `GET /` on `$PORT`.
- run **exactly one** instance per engine token (long polling, not webhooks).
- do **not** set up webhooks for the engine or child bots, it'll just break.
- make child bots admins in the destination group/channel so replies actually arrive.
- bot tokens are credentials living in the db. lock down db access, encrypt backups, use TLS. don't be that person.

## license

mit — see [LICENSE](LICENSE). go off, it's free.
