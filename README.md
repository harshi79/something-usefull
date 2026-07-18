# 💀 YoriGram v2

single-process, async **aiogram v3** feedback-bot factory. plug in a bot token,
get a livegram-style feedback machine: customers DM your bot → their messages
land in your DM / group / channel / dedicated forum topic; you reply, they get
it instantly. zero code, zero cap 🚀

```
 customer ──DM──► child bot ──forward──► owner / team / forum topic
    ▲                                                       │
    └───────────── reply (/block /info /r slug) ────────────┘
```

## features at a glance ✨

**core relay**
- private DMs forwarded to the destination; any reply there is copied back to the customer
- media **albums forwarded together** (photos/videos in one burst, buffered ~1.2 s)
- **edit sync** — customer edits land as ✏️ edited notes in the inbox; owner edits forward back
- forum **topic threading** — one thread per customer when destination is a supergroup with topics on
- delivered 👌 reaction on the customer's last message (toggleable per bot)
- auto welcome after the customer's first message (custom or default; toggleable off)

**anti-abuse**
- per-(bot, user) sliding-window rate limiter
- per-bot block list: `/block`, `/unblock`, `/info` inline commands in the destination + engine UI
- **owner admin console** inside each child bot: `/admin` panel + `/ban`, `/unblock`, `/info <id>`
- silent drop of messages from blocked users, counted in metrics

**team tooling**
- add **team admins** (forward any message from them) — they can reply, run /block /info /r, but can't change settings
- **canned replies** — save as `slug | text` in engine UI, fire with `/r slug` while replying to a customer
- per-bot **stats** page: unique customers, total messages, today/7-day in/out
- global **owner panel** (only visible to `OWNER_ID`): global stats + broadcast helpers

**broadcasts** (owner only)
- `/bcast` as a reply → sends to **every engine user AND every child-bot customer** across all active bots (deduplicated, excludes owner)
- `/bcast @botusername` as a reply → sends only to customers of that one bot
- `/stats` → global counts: active bots, engine users, unique customers, relayed messages, last broadcast
- live progress edits every 50 messages
- `@botusername` commands supported everywhere (e.g. `/bcast@YoriGramBot`)

**infra / ops**
- long-polling only — no webhook setup needed, runs anywhere
- optional **Redis FSM** for engine-bot state that survives restarts
- **Alembic migrations** — Docker entrypoint runs `alembic upgrade head` on boot
- Prometheus metrics on `GET /metrics` alongside health at `GET /`
- docker compose with postgres + redis ready to go

## quickstart (docker)

```sh
cp .env.example .env
# edit .env: ENGINE_BOT_TOKEN, OWNER_ID (DATABASE_URL is fine for local compose)
docker compose up --build -d
docker compose logs -f yorigram
curl http://localhost:8080/           # {"status":"ok"}
curl http://localhost:8080/metrics    # prometheus
```

to run against your own db (neon, supabase, rds, …) instead of the bundled postgres:

```sh
docker build -t yorigram .
docker run --rm --env-file .env -p 8080:8080 --name yorigram yorigram
```

## env reference

| var | required | default | what it does |
| --- | --- | --- | --- |
| `ENGINE_BOT_TOKEN` | ✅ | — | BotFather token for the YoriGram engine bot |
| `DATABASE_URL` | ✅ | — | Postgres URL. `postgres://`, `postgresql://`, `postgresql+asyncpg://`, `postgresql+psycopg://` all auto-normalised to async psycopg v3. Add `?sslmode=require` for cloud DBs. |
| `OWNER_ID` | ✅ | — | Numeric Telegram ID that owns the engine (sees 👑 panel, can `/stats` and `/bcast`) |
| `PORT` | — `8080` | HTTP port for `/` and `/metrics` |
| `ENGINE_VIDEO_URL` | — YoriGram branding video | Direct HTTPS link (≤20 MB) for engine `/start`. Set empty for text-only. |
| `REDIS_URL` | — *(unset)* | Redis URL for persistent engine FSM, e.g. `redis://redis:6379/0`. Unset = in-memory. |
| `RATE_LIMIT_PER_MINUTE` | — `20` | Max messages per rolling minute per customer per child bot (anti-spam). |
| `BROADCAST_SLEEP` | — `0.08` | Seconds between broadcast sends. |
| `SKIP_MIGRATIONS` | — *(unset)* | Set to `1` to skip the `alembic upgrade head` on container boot. |

## commands

### in the engine bot (everyone)
- `/start` — home (owners see an extra 👑 panel)
- inline buttons: **how it works**, **connect a bot**, **my bots**

### owner-only (in engine bot)
- `/stats` — global stats + owner keyboard
- `/bcast` (as reply) — broadcast to *everyone* (engine users + all child-bot customers)
- `/bcast @botusername` (as reply) — broadcast only to customers of that bot
- buttons under stats: **📊 global stats**, **📣 broadcast to everyone**, **🎯 broadcast per bot**

### in a child bot's destination chat (owner + added admins)
reply to a customer message (or post inside their forum thread), and send:
- `/block` — block that customer
- `/unblock` — unblock them
- `/info` — show their Telegram id + message count + block status
- `/r <slug>` — send the saved canned reply, e.g. `/r hours`

the **bot owner** also gets a dedicated admin console right inside the child bot:
- `/admin` — opens an inline panel listing blocked users (with one-tap unban)
- `/ban <user_id>` — block a user by id
- `/unban <user_id>` — unblock a user by id
- `/info <user_id>` — look up any user by id

these run *in the child bot* — the engine bot only hosts and manages the bots themselves,
while each owner runs their own user-moderation from their bot's destination chat.

any other text/media/attachment you send while replying to a customer (or inside their thread) gets copied straight to them.

## per-bot settings (engine UI)

- 📍 **destination / topics** — DM vs forwarded group/channel; toggle one-topic-per-customer (forum supergroups; bot needs *manage topics*)
- 🌐 **language** — English / Hindi (used for default /start and welcome)
- ✉️ **/start message** — customise your `/start`. Variables: `{mention}`, `{id}`, `{username}`, `{first_name}`. Send `-` to reset.
- 👋 **welcome after msg** — sent once after the customer's first message. Same variables. Send `-` for default, `off` to disable.
- 👌 **delivered reaction** — toggle the 👌 reaction drop on customer messages
- 🎬 **start video** — imglink.cc direct link (≤20 MB), or clear
- 👥 **team admins** — add/remove (forward their message to add)
- 💬 **canned replies** — add/delete `slug | text` pairs
- 🚫 **blocked users** — view/unblock
- 📊 **bot stats** — unique customers, totals, today, 7-day
- ⏹ / ▶️ **stop / start** — pause or resume polling that bot (no need to fully remove it)
- 🗑 **delete bot** — permanently removes the bot + its admins, blocked users, canned
  replies and stats. this is gated behind a confirmation step so it can't be done by accident.

## deploy notes

- python 3.11+ or the docker image
- exactly **one** yorigram process per engine token (long-polling, not webhooks)
- do NOT enable webhooks on child/engine bots — that breaks long polling
- child bots need to be **admins** in their destination group/channel. For forum topics they also need *manage topics*.
- bot tokens are credentials. lock down DB/Redis, encrypt backups, always TLS.
- to reset a connected bot, stop it from the engine then rotate the token in @BotFather
- `alembic upgrade head` is safe to re-run; docker runs it on boot.

## local dev (no docker)

```sh
python -m venv .venv
. .venv/bin/activate                # windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env                # edit values
set -a && . ./.env && set +a
python main.py
```

## metrics (prometheus)

scrape `GET /metrics`. notable counters/gauges:

| metric | description |
| --- | --- |
| `yorigram_child_bots_active` | gauge of child bots currently polling |
| `yorigram_messages_relayed_total` | counter, label `bot_id` |
| `yorigram_messages_replied_total` | counter, label `bot_id` |
| `yorigram_messages_blocked_total` | counter, label `bot_id` |
| `yorigram_messages_rate_limited_total` | counter, label `bot_id` |
| `yorigram_broadcasts_total` | counter of owner broadcasts run |
| `yorigram_relay_latency_seconds` | histogram of customer→inbox relay time |

## migrations

schema is created automatically on first boot. future changes ship as alembic revisions:

```sh
# manual migration (docker):
docker compose run --rm yorigram alembic upgrade head

# manual migration (local venv):
DATABASE_URL=postgresql://... alembic upgrade head
```

## license

mit — see [LICENSE](LICENSE). go off, it's free.
