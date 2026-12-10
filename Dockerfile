FROM python:3.12-alpine3.23@sha256:9a7b46da82fe49a9118e0aa7e35ac3b831aa53ad4f4ebf3e16654732bc958a62

ARG VCS_REF=unknown
LABEL org.opencontainers.image.title="Night Watch" \
      org.opencontainers.image.revision=${VCS_REF}

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    NIGHT_WATCH_DB=/var/lib/night-watch/night-watch.sqlite3

WORKDIR /app
COPY requirements.lock .
RUN python -m pip install --no-cache-dir --only-binary=:all: --no-deps -r requirements.lock \
    && python -m pip check \
    && python -c 'import sqlite3; assert sqlite3.sqlite_version_info >= (3, 51, 3), sqlite3.sqlite_version' \
    && addgroup -S -g 10001 nightwatch \
    && adduser -S -D -H -u 10001 -G nightwatch nightwatch \
    && mkdir -p /var/lib/night-watch \
    && chown 10001:10001 /var/lib/night-watch
COPY night_watch/*.py ./night_watch/

USER 10001:10001
EXPOSE 8000
HEALTHCHECK --start-period=30s --interval=10s --timeout=3s --retries=3 \
    CMD ["python", "-c", "from urllib.request import urlopen; assert urlopen('http://127.0.0.1:8000/health', timeout=2).status == 200"]
CMD ["python", "-m", "uvicorn", "night_watch.app:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1", "--timeout-graceful-shutdown", "15"]
