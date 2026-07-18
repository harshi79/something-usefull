<div align="center">

<pre>
███╗   ██╗ ██████╗ ██████╗ ██╗ ██████╗ ██████╗  █████╗ ███╗   ███╗
██╔╝   ██║██╔═══██╗██╔══██╗██║██╔════╝ ██╔══██╗██╔══██╗████╗ ████║
██║ ██╗██║██║   ██║██████╔╝██║██║  ███╗██████╔╝███████║██╔████╔██║
██║ ╚███║██║   ██║██╔══██╗██║██║   ██║██╔══██╗██╔══██║██║╚██╔╝██║
╚██╗██╔╝╚██████╔╝██║  ██║██║╚██████╔╝██║  ██║██║  ██║██║ ╚═╝ ██║
 ╚══╝╚═╝  ╚═════╝ ╚═╝  ╚═╝╚═╝ ╚═════╝ ╚═╝  ╚═╝╚═╝  ╚═╝╚═╝     ╚═╝
</pre>

**A HARD-WORKING TELEGRAM FEEDBACK BOT BUILDER.**<br>
*One engine. Many child bots. Zero decorative nonsense.*

[![Python 3.11+](https://img.shields.io/badge/PYTHON-3.11%2B-111111?style=for-the-badge&logo=python&logoColor=white)](https://www.python.org/)
[![Docker ready](https://img.shields.io/badge/DOCKER-READY-111111?style=for-the-badge&logo=docker&logoColor=white)](Dockerfile)
[![License MIT](https://img.shields.io/badge/LICENSE-MIT-111111?style=for-the-badge)](LICENSE)

</div>

---

> ## WHAT IS THIS?
>
> **YoriGram** is a single-process, asynchronous **aiogram v3** feedback-bot builder.
> The engine bot accepts BotFather tokens, runs each enabled child bot with long polling,
> forwards private feedback to an owner-selected destination, and sends destination replies
> back to the original sender.

```
┌────────────┐     feedback      ┌────────────┐      forward      ┌──────────────┐
│  CUSTOMER  │ ───────────────► │ CHILD BOT  │ ─────────────────► │ OWNER / TEAM │
└────────────┘                  └────────────┘                    └──────────────┘
       ▲                                 │                                  │
       └──────────── reply ─────────────┴──────────────────────────────────┘
                                      YORIGRAM
```

## ▰ THE STACK

| BLOCK | MATERIAL |
| :--- | :--- |
| Runtime | Python 3.11+ · asyncio · aiogram v3 |
| Storage | PostgreSQL · SQLAlchemy async · asyncpg |
| Health | aiohttp · `GET /` → `{"status":"ok"}` |
| Deployment | Docker · Docker Compose · any container platform |

---

## ▰ QUICKSTART — DOCKER

### 1. MAKE YOUR LOCAL SECRETS FILE

```sh
cp .env.example .env
```

Open `.env` and replace the three required placeholders:

```dotenv
ENGINE_BOT_TOKEN=123456789:your_engine_bot_token
DATABASE_URL=postgresql+asyncpg://yorigram:change-me@db:5432/yorigram
OWNER_ID=123456789
PORT=8080
```

> **STOP.** `.env` is intentionally ignored by Git. Bot tokens are secrets — do not paste them into issues, commits, or screenshots.

### 2. START THE WHOLE THING

```sh
docker compose up --build -d
```

This starts YoriGram plus a local PostgreSQL 16 database. Tables are created automatically on boot.

```sh
# Watch the engine wake up
docker compose logs -f yorigram

# Confirm the health endpoint
curl http://localhost:8080/
# {"status": "ok"}

# Shut it down (database data stays in its Docker volume)
docker compose down
```

### BUILD / RUN AGAINST YOUR OWN DATABASE

Use this when your `DATABASE_URL` points to Neon or another reachable PostgreSQL instance:

```sh
docker build -t yorigram .
docker run --rm \
  --env-file .env \
  -p 8080:8080 \
  --name yorigram \
  yorigram
```

> The image runs as an unprivileged `yorigram` user and exposes port `8080`. Set `PORT` if your platform supplies a different health-check port, and map that same port with Docker.

---

## ▰ ENVIRONMENT CONTROL PANEL

Copy **[`.env.example`](.env.example)** to `.env`. The application only reads configuration from the environment.

| VARIABLE | REQUIRED | THE JOB |
| :--- | :---: | :--- |
| `ENGINE_BOT_TOKEN` | **YES** | BotFather token for the deployed YoriGram engine/control bot. |
| `DATABASE_URL` | **YES** | Async SQLAlchemy PostgreSQL URL. `postgres://` and `postgresql://` are converted to the `asyncpg` driver automatically. |
| `OWNER_ID` | **YES** | Numeric Telegram ID authorized to use `/stats` and `/bcast`. |
| `PORT` | no | Health-server port. Default: `8080`. |

**Neon example**

```dotenv
DATABASE_URL=postgresql+asyncpg://user:password@ep-example.us-east-2.aws.neon.tech/neondb?ssl=require
```

---

## ▰ RUN WITHOUT DOCKER

```sh
python -m venv .venv
. .venv/bin/activate              # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env              # then edit the values
set -a && . ./.env && set +a      # bash/zsh: load the file
python main.py
```

---

## ▰ DEPLOYMENT CHECKLIST

- [ ] Use **Python 3.11+** or the supplied Docker image.
- [ ] Provide `ENGINE_BOT_TOKEN`, `DATABASE_URL`, and `OWNER_ID`.
- [ ] Use a PostgreSQL database reachable from the container; use TLS for hosted databases.
- [ ] Route platform health checks to `GET /` on `$PORT`.
- [ ] Keep exactly **one** running instance per engine token — this app uses Telegram long polling.
- [ ] Do **not** configure Telegram webhooks for the engine bot or child bots.
- [ ] Add child bots as admins to the selected group/channel so Telegram delivers destination replies to them.

### Render / any web-service host

Build from the included `Dockerfile`, inject the environment variables above, and expose `$PORT`. The process starts with:

```sh
python main.py
```

Point UptimeRobot or your provider’s health check at `/`.

---

## ▰ OPERATIONS & SAFETY

```
╔══════════════════════════════════════════════════════════════════════╗
║  BOT TOKENS ARE CREDENTIALS.                                         ║
║  Child-bot tokens are stored in the database because Telegram needs  ║
║  them to operate. Restrict database access, encrypt backups, and use ║
║  TLS for hosted PostgreSQL.                                          ║
╚══════════════════════════════════════════════════════════════════════╝
```

- `/bcast` is available only to `OWNER_ID`; send it as a reply to the source message.
- `/stats` is also restricted to `OWNER_ID`.
- A restart clears only short-lived menu workflow state. Database records and active child-bot configuration persist.

---

<div align="center">

## BUILT TO MOVE MESSAGES. NOT TO LOOK BUSY.

**MIT Licensed** · See [LICENSE](LICENSE)

</div>
