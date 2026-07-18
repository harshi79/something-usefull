# syntax=docker/dockerfile:1
# YoriGram runs as one async Python process: Telegram long-polling + HTTP health check.
FROM python:3.11-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PORT=8080

WORKDIR /app

# Install dependencies separately so source-only edits reuse the dependency layer.
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app
COPY main.py ./

# Do not run a network-facing process as root.
RUN addgroup --system yorigram \
    && adduser --system --ingroup yorigram --home /app yorigram \
    && chown -R yorigram:yorigram /app
USER yorigram

EXPOSE 8080

CMD ["python", "main.py"]
