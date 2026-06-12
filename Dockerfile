FROM python:3.12-slim

COPY --from=ghcr.io/astral-sh/uv:0.6.14 /uv /uvx /bin/

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never

WORKDIR /srv/app

# Сначала только манифесты — кешируемый слой зависимостей
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev

# Затем исходники (мусор отсекает .dockerignore)
COPY . .

# non-root + директории под том /data и кеш обложек
RUN useradd -m -u 1000 appuser \
    && mkdir -p /data /srv/app/static/cache \
    && chown -R appuser:appuser /data /srv/app

USER appuser
EXPOSE 8080

CMD ["/srv/app/.venv/bin/gunicorn", "-w", "2", "-b", "0.0.0.0:8080", "--timeout", "120", "wsgi:app"]
