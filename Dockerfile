# syntax=docker/dockerfile:1
# YoriGram runs as one async Python process: Telegram long-polling + HTTP health/metrics.
FROM python:3.11-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PORT=8080

WORKDIR /app

# Install dependencies separately so source-only edits reuse the dependency layer.
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

# App source + alembic migrations.
COPY app ./app
COPY alembic ./alembic
COPY alembic.ini ./
COPY main.py ./

# Do not run a network-facing process as root.
RUN addgroup --system yorigram \
    && adduser --system --ingroup yorigram --home /app yorigram \
    && chown -R yorigram:yorigram /app
USER yorigram

EXPOSE 8080

# Run migrations on boot (safe if already up to date) then start polling.
# Set SKIP_MIGRATIONS=1 to skip the alembic step.
CMD sh -c "${SKIP_MIGRATIONS:+echo 'skipping migrations (SKIP_MIGRATIONS set)';} \
          ${SKIP_MIGRATIONS:-alembic upgrade head;} \
          exec python main.py"
