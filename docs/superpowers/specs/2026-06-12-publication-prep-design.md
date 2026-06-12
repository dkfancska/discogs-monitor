# Дизайн: подготовка к публикации (GitHub + хостинг, по аналогии с shokran_bot)

Дата: 2026-06-12
Статус: утверждён к реализации

## Цель

Подготовить DiscogsWrapper к публикации в публичный GitHub-репозиторий и деплою
на VPS за Caddy reverse-proxy — по образцу проекта `shokran_bot` (uv, Docker
Compose, healthcheck, внешняя сеть прокси). Итог: `git push` в новый public-репо
+ рабочий `docker compose up` за Caddy на `music.golod.tech`.

## Целевая модель деплоя

- VPS с Docker Compose. Ingress + TLS — внешний **Caddy**, ходит в контейнер по
  имени сервиса. Caddyfile (у пользователя, не в этом репо):
  ```
  music.golod.tech {
      reverse_proxy discogs-monitor:8080
  }
  ```
- Два сервиса в compose на общем образе: **`discogs-monitor`** (web, gunicorn,
  слушает `:8080`) и **`worker`** (huey_consumer). Общий том `/data` (SQLite + huey.db)
  и том для `static/cache` (кеш обложек). Порты наружу НЕ публикуются — только через
  внешнюю сеть Caddy.
- Cron-синк (`flask sync-all`, дважды в сутки) — **host crontab** вызывает
  `docker compose exec -T discogs-monitor flask sync-all`.

## Что НЕ делаем (non-goals)

- GitHub Actions CI — пропускаем (как shokran).
- Kubernetes / managed-PaaS манифесты — только Docker Compose.
- Смена БД с SQLite — остаётся SQLite на томе.
- Изменение бизнес-логики приложения — только то, что нужно для деплоя.

---

## Часть A: зависимости → uv

- Новый `pyproject.toml` (заменяет ruff-only):
  - `[project]`: `name = "discogs-year-stats"`, `version`, `requires-python = ">=3.11"`,
    `dependencies` перенести из `requirements.txt`: Flask, huey, Flask-SQLAlchemy,
    Flask-Migrate, python-dotenv, requests, pandas, Pillow, wordcloud, gunicorn.
  - `[dependency-groups]`: `dev = ["pytest", "ruff"]`.
  - **`[tool.uv]` → `package = false`** — плоский layout (модули в корне, не пакет
    `app/`). uv ставит только зависимости, без сборки wheel; `[build-system]` не нужен.
  - Сохранить существующую секцию `[tool.ruff]`.
- `uv lock` → `uv.lock` (коммитим, не игнорим).
- `.python-version` = `3.12`.
- **Удалить `requirements.txt`** (мигрировано). Обновить команды в `CLAUDE.md`
  (venv/pip → uv).

## Часть B: изменения кода под деплой

- `config.py`: `OWNER_USERNAME = os.environ.get("OWNER_USERNAME", "")` (вместо
  константы `"CHANGE_ME"`).
- `app.py` `create_app`: пропускать auto-fork huey-воркера при `DISABLE_HUEY_WORKER=1`.
  Текущий guard `if not app.config.get("TESTING"): _start_huey_worker()` →
  `if not app.config.get("TESTING") and os.environ.get("DISABLE_HUEY_WORKER") != "1": _start_huey_worker()`.
  (В Docker воркер — отдельный сервис; локально `python app.py` форкает как сейчас.)
- `tasks.py`: `SqliteHuey(filename=os.environ.get("HUEY_DB", "huey.db"))` — путь к
  huey.db конфигурируемый (на томе `/data`).
- Новый роут `/health` в `_register_routes`: `return jsonify({"status": "ok"})` —
  liveness без БД, без i18n.
- Новый `wsgi.py`:
  ```python
  from app import create_app
  app = create_app()
  ```
  Запуск: `gunicorn wsgi:app`. (При `DISABLE_HUEY_WORKER=1` воркер не форкается.)

### Важно: один том на два сервиса
И web, и worker создают app через `create_app()` (worker — внутри huey-тасок),
поэтому **оба** сервиса ставят `DISABLE_HUEY_WORKER=1` (web — отдельный сервис
воркера; worker — чтобы `create_app()` внутри таски не форкал второй consumer).
SQLite приложения и huey.db должны лежать на общем томе `/data`:
- `DATABASE_URL=sqlite:////data/discogs_cache.db`
- `HUEY_DB=/data/huey.db`

## Часть C: Docker

### `Dockerfile`
- База `python:3.12-slim`, uv-бинарь копируется из `ghcr.io/astral-sh/uv` (как shokran).
- `COPY pyproject.toml uv.lock ./` → `uv sync --frozen --no-dev` (только зависимости).
- `COPY . .` (исходники; мусор отсекает `.dockerignore`).
- non-root user (uid 1000), `chown` на `/data` и `/srv/app/static/cache`.
- `EXPOSE 8080`, дефолтный `CMD` = gunicorn (`-w 2 -b 0.0.0.0:8080 --timeout 120 wsgi:app`).

### `.dockerignore`
Исключить: `.git`, `.venv`, `venv`, `__pycache__`, `.env`, `*.db`, `*.db-*`,
`tests`, `docs`, `.idea`, `static/cache`, `renders`, `.pytest_cache`, `.ruff_cache`,
`*.pid`.

### `docker-compose.yml`
```
services:
  discogs-monitor:          # web
    build: .
    env_file: .env
    environment:
      DISABLE_HUEY_WORKER: "1"
      DATABASE_URL: sqlite:////data/discogs_cache.db
      HUEY_DB: /data/huey.db
      FLASK_APP: app
    command: sh -c "/srv/app/.venv/bin/flask db upgrade && exec /srv/app/.venv/bin/gunicorn -w 2 -b 0.0.0.0:8080 --timeout 120 wsgi:app"
    volumes:
      - data:/data
      - covercache:/srv/app/static/cache
    restart: unless-stopped
    healthcheck: <GET /health>
    networks: [web]
  worker:
    build: .
    env_file: .env
    environment:
      DISABLE_HUEY_WORKER: "1"
      DATABASE_URL: sqlite:////data/discogs_cache.db
      HUEY_DB: /data/huey.db
    command: /srv/app/.venv/bin/huey_consumer tasks.huey -w 4
    volumes:
      - data:/data
      - covercache:/srv/app/static/cache
    depends_on:
      discogs-monitor: { condition: service_healthy }
    restart: unless-stopped
    networks: [web]
volumes:
  data:
  covercache:
networks:
  web:
    external: true     # сеть Caddy; имя поправить под свою (у shokran — "web")
```
- Миграции применяет web на старте (`flask db upgrade`), worker стартует после
  healthy.
- Имя внешней сети (`web`) — должно совпадать с сетью, где живёт Caddy; пользователь
  при необходимости переименует.

## Часть D: файлы репозитория

- `README.md` (на русском, по структуре shokran): что это · Быстрый старт (Docker
  Compose + Caddy-блок) · Локальная разработка (uv: `uv sync`, `uv run python app.py`)
  · Конфигурация (таблица переменных `.env`) · CLI `flask sync-all` + пример crontab
  · Архитектура (single-user, read-only роуты, sync-pipeline, двухуровневая модель
  релизов) · Что хранится (SQLite на томе).
- `.env.example`: переписать — `OWNER_USERNAME`, `SECRET_KEY`, `DISCOGS_USER_AGENT`,
  `DISCOGS_TOKENS`/`DISCOGS_PERSONAL_TOKEN`, `SPOTIFY_CLIENT_ID/SECRET`, `DATABASE_URL`,
  `HUEY_DB`, `DISABLE_HUEY_WORKER`, с комментариями и ссылками на получение токенов.
- `LICENSE` — MIT (2026, dkfancska). Упомянуть в README.
- `.gitignore`: убрать строку `docs/` (чтобы спеки/планы версионировались);
  добавить `.venv/`; убедиться, что `uv.lock` НЕ игнорится. Остальное (`.env`, `*.db`,
  `static/cache/`, `.idea/`, `*.pid`) уже на месте.

## Часть E: публикация

1. Проверка истории на секреты: `.env` никогда не трекался (подтверждено); прогнать
   `git log -p` грепом на токены/ключи для уверенности.
2. Работа на ветке `feature/publication-prep` → merge в `dev` (`--no-ff`).
3. `gh repo create <name> --public` + `git push` — **с явным подтверждением
   пользователя перед пушем** (outward-facing). Запушить `dev` (и/или `main`).

## Тестирование / приёмка

- `pytest tests/` — всё зелёное (43 теста; новый `/health` добавит +1 тест-проверку 200).
- `ruff check .` — чисто.
- `uv sync` локально создаёт `.venv` с теми же зависимостями; `uv run pytest` проходит.
- `docker compose build` — образ собирается; `docker compose config` — валиден.
- Smoke вручную (пользователь): `docker compose up -d`, `curl http://discogs-monitor:8080/health`
  через сеть Caddy → `{"status":"ok"}`; `music.golod.tech` отдаёт витрину.

## Открытые вопросы

- Имя GitHub-репозитория — уточнить у пользователя при `gh repo create`.
- Имя внешней Docker-сети Caddy — дефолт `web`, пользователь подтвердит/переименует.
