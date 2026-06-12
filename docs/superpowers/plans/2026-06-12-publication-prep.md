# Подготовка к публикации (GitHub + Docker/Caddy) — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Подготовить DiscogsWrapper к публикации в public GitHub-репозиторий и деплою на VPS за Caddy reverse-proxy по образцу `shokran_bot` (uv, Docker Compose, healthcheck).

**Architecture:** Миграция на uv (pyproject + uv.lock, `package = false`). Точечные правки кода под деплой: `OWNER_USERNAME`/`HUEY_DB` из env, гард `DISABLE_HUEY_WORKER`, роут `/health`, `wsgi.py`. Docker Compose из двух сервисов — `discogs-monitor` (gunicorn :8080) и `worker` (huey_consumer) на общем образе и томе `/data`, во внешней сети Caddy. Плюс README/LICENSE/.env.example/.dockerignore.

**Tech Stack:** Python 3.12, uv, Flask, gunicorn, Huey, SQLite, Docker Compose, Caddy.

**Spec:** `docs/superpowers/specs/2026-06-12-publication-prep-design.md`

---

## Соглашения

- Тест-гейты: `python -m pytest tests/ -q` и `ruff check .` (работают в текущем окружении напрямую).
- Коммиты на русском, префиксы по CLAUDE.md.
- Работаем на ветке `feature/publication-prep` (создаётся в Task 0).
- Сервис в compose называется `discogs-monitor`, слушает `:8080`.

## Файловая структура

| Файл | Действие | Ответственность |
|---|---|---|
| `pyproject.toml` | rewrite | deps (uv) + dev-group + `[tool.uv]` + сохранённый `[tool.ruff]` |
| `uv.lock` | create | лок зависимостей |
| `.python-version` | create | `3.12` |
| `requirements.txt` | delete | мигрировано в uv |
| `config.py` | modify | `OWNER_USERNAME` из env |
| `tasks.py` | modify | `HUEY_DB` из env |
| `app.py` | modify | гард `DISABLE_HUEY_WORKER` + роут `/health` |
| `wsgi.py` | create | entrypoint для gunicorn |
| `Dockerfile` | create | образ на uv, non-root, :8080 |
| `.dockerignore` | create | отсечь мусор из контекста |
| `docker-compose.yml` | create | `discogs-monitor` + `worker` |
| `README.md` | create | документация |
| `.env.example` | rewrite | все env-переменные |
| `LICENSE` | create | MIT |
| `.gitignore` | modify | убрать `docs/`, добавить `.venv/` |
| `CLAUDE.md` | modify | команды uv |
| `tests/test_routes.py` | modify | тест `/health` |

---

## Task 0: Ветка

- [ ] **Step 1: Создать рабочую ветку от dev**

```bash
git checkout dev
git checkout -b feature/publication-prep
git branch --show-current   # feature/publication-prep
```

(Без коммита — подготовка.)

---

## Task 1: Код под деплой — `/health`, env-конфиг, гард воркера

**Files:**
- Modify: `config.py` (OWNER_USERNAME), `tasks.py` (HUEY_DB), `app.py` (guard + /health)
- Test: `tests/test_routes.py`

- [ ] **Step 1: Написать падающий тест на `/health`**

Добавить в `tests/test_routes.py`:

```python
def test_health(client):
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.get_json() == {"status": "ok"}
```

- [ ] **Step 2: Запустить — убедиться что падает**

Run: `python -m pytest tests/test_routes.py::test_health -v`
Expected: FAIL (404 — роута нет).

- [ ] **Step 3: Добавить роут `/health` в `app.py`**

В `_register_routes`, сразу после строки `def _register_routes(app):` и её docstring (перед `@app.route("/set-lang/<lang>")`), добавить:

```python
    @app.route("/health")
    def health():
        return jsonify({"status": "ok"})
```

(`jsonify` уже импортирован в app.py.)

- [ ] **Step 4: Заменить гард huey-воркера в `create_app`**

В `app.py` найти строку:
```python
    if not app.config.get("TESTING"):
        _start_huey_worker()
```
Заменить на:
```python
    if not app.config.get("TESTING") and os.environ.get("DISABLE_HUEY_WORKER") != "1":
        _start_huey_worker()
```
(`os` уже импортирован в app.py.)

- [ ] **Step 5: `config.py` — OWNER_USERNAME из env**

Заменить блок:
```python
    # Владелец витрины — единственный пользователь Discogs.
    # Подставь свой Discogs-handle вместо CHANGE_ME.
    OWNER_USERNAME = "CHANGE_ME"
```
на:
```python
    # Владелец витрины — единственный пользователь Discogs (Discogs-handle).
    # Задаётся через переменную окружения OWNER_USERNAME (см. .env.example).
    OWNER_USERNAME = os.environ.get("OWNER_USERNAME", "")
```
(`os` уже импортирован в config.py.)

- [ ] **Step 6: `tasks.py` — HUEY_DB из env**

В `tasks.py` заменить:
```python
from huey import SqliteHuey

huey = SqliteHuey(filename="huey.db")
```
на:
```python
import os

from huey import SqliteHuey

huey = SqliteHuey(filename=os.environ.get("HUEY_DB", "huey.db"))
```
(Добавляется `import os` к существующим импортам — поставить в начало, рядом с `import json` и т.п., чтобы ruff-isort не ругался; если ruff переставит — это норм.)

- [ ] **Step 7: Запустить тесты**

Run: `python -m pytest tests/ -q`
Expected: всё PASS (было 43 → станет 44 с `test_health`).

Пояснение про конфиг-тесты: `tests/conftest.py` `_TestConfig` задаёт `OWNER_USERNAME="testowner"` как атрибут класса — он переопределяет env-чтение базового `Config`, поэтому тесты не зависят от env.

- [ ] **Step 8: Линт + commit**

```bash
ruff check . && ruff format .
git add app.py config.py tasks.py tests/test_routes.py
git commit -m "feat(deploy): /health, OWNER_USERNAME и HUEY_DB из env, гард DISABLE_HUEY_WORKER"
```

---

## Task 2: `wsgi.py` (entrypoint для gunicorn)

**Files:**
- Create: `wsgi.py`
- Test: `tests/test_routes.py`

- [ ] **Step 1: Написать падающий тест**

Добавить в `tests/test_routes.py`:

```python
def test_wsgi_exposes_app():
    import wsgi

    assert wsgi.app is not None
    assert hasattr(wsgi.app, "wsgi_app")
```

- [ ] **Step 2: Запустить — убедиться что падает**

Run: `python -m pytest tests/test_routes.py::test_wsgi_exposes_app -v`
Expected: FAIL (`No module named 'wsgi'`).

- [ ] **Step 3: Создать `wsgi.py`**

```python
"""WSGI entrypoint для gunicorn: gunicorn wsgi:app."""

from app import create_app

app = create_app()
```

- [ ] **Step 4: Запустить тест**

Run: `python -m pytest tests/test_routes.py::test_wsgi_exposes_app -v`
Expected: PASS.

Note: `create_app()` здесь без TESTING. В тестовом окружении `DISABLE_HUEY_WORKER` не выставлен, поэтому `create_app()` попытается форкнуть huey-воркер. Чтобы тест не плодил подпроцесс, выставить env ПЕРЕД импортом. Изменить тест на:

```python
def test_wsgi_exposes_app(monkeypatch):
    monkeypatch.setenv("DISABLE_HUEY_WORKER", "1")
    import wsgi

    assert wsgi.app is not None
    assert hasattr(wsgi.app, "wsgi_app")
```

Перезапустить: `python -m pytest tests/test_routes.py::test_wsgi_exposes_app -v` → PASS. (Если `wsgi` уже импортирован в рамках сессии pytest, монкипатч не поможет — но в отдельном прогоне модуль импортируется впервые, гард сработает.)

- [ ] **Step 5: Полный прогон + commit**

```bash
python -m pytest tests/ -q
ruff check . && ruff format .
git add wsgi.py tests/test_routes.py
git commit -m "feat(deploy): wsgi.py entrypoint для gunicorn"
```

---

## Task 3: Миграция на uv

**Files:**
- Rewrite: `pyproject.toml`
- Create: `uv.lock`, `.python-version`
- Delete: `requirements.txt`

- [ ] **Step 1: Убедиться, что uv установлен**

Run: `uv --version`
Если команды нет: `python -m pip install uv` (или `pipx install uv`), затем повторить `uv --version`.

- [ ] **Step 2: Переписать `pyproject.toml`**

Полностью заменить содержимое на (секция `[tool.ruff]` сохраняется как была):

```toml
[project]
name = "discogs-year-stats"
version = "0.1.0"
description = "Личная витрина музыкальной коллекции Discogs по годам + подбор винила под Spotify-плейлисты"
requires-python = ">=3.11"
dependencies = [
    "flask>=3.1",
    "huey>=2.5",
    "flask-sqlalchemy>=3.1",
    "flask-migrate>=4.1",
    "python-dotenv>=1.0",
    "requests>=2.32",
    "pandas>=2.2",
    "pillow>=11.1",
    "wordcloud>=1.9",
    "gunicorn>=23.0",
]

[dependency-groups]
dev = ["pytest>=8.3", "ruff>=0.6"]

[tool.uv]
package = false

[tool.ruff]
line-length = 100
target-version = "py310"

[tool.ruff.lint]
select = ["E", "F", "I", "N", "W", "UP"]
ignore = ["E501"]

[tool.ruff.format]
quote-style = "double"
indent-style = "space"
```

- [ ] **Step 3: Сгенерировать lock и venv**

Run:
```bash
uv lock
uv sync
```
Expected: создаются `uv.lock` и `.venv/`; `uv sync` завершается без ошибок. (`package = false` → проект как пакет не собирается, ставятся только зависимости + dev-группа.)

- [ ] **Step 4: Прогнать тесты через uv-venv**

Run: `uv run pytest tests/ -q`
Expected: все тесты PASS (44). Также `uv run ruff check .` → clean.

- [ ] **Step 5: Создать `.python-version`**

Файл `.python-version` с единственной строкой:
```
3.12
```

- [ ] **Step 6: Удалить `requirements.txt`**

Run: `git rm requirements.txt`

- [ ] **Step 7: Commit**

```bash
git add pyproject.toml uv.lock .python-version
git commit -m "build: миграция на uv (pyproject + uv.lock), удаление requirements.txt"
```

---

## Task 4: `Dockerfile` + `.dockerignore`

**Files:**
- Create: `Dockerfile`, `.dockerignore`

- [ ] **Step 1: Создать `.dockerignore`**

```
.git
.gitignore
.venv
venv
__pycache__
*.pyc
.env
*.db
*.db-shm
*.db-wal
*.sqlite3
.idea
.vscode
tests
docs
renders
static/cache
.pytest_cache
.ruff_cache
*.pid
*.log
.DS_Store
```

- [ ] **Step 2: Создать `Dockerfile`**

```dockerfile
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
```

- [ ] **Step 3: Проверить сборку (если Docker доступен)**

Run: `docker build -t discogs-monitor:test .`
Expected: образ собирается успешно. Затем быстрый smoke:
```bash
docker run --rm -e DISABLE_HUEY_WORKER=1 -e OWNER_USERNAME=test -e SECRET_KEY=x -e FLASK_DEBUG=1 -p 8080:8080 -d --name dm-test discogs-monitor:test
sleep 5 && curl -fsS http://localhost:8080/health && echo
docker rm -f dm-test
```
Expected: `{"status": "ok"}`.

Если Docker недоступен в окружении — пропустить сборку, отметить в отчёте «Docker недоступен, сборка не проверена» (пользователь проверит при деплое). Файлы всё равно создать.

- [ ] **Step 4: Commit**

```bash
git add Dockerfile .dockerignore
git commit -m "build: Dockerfile (uv, non-root, :8080) + .dockerignore"
```

---

## Task 5: `docker-compose.yml`

**Files:**
- Create: `docker-compose.yml`

- [ ] **Step 1: Создать `docker-compose.yml`**

```yaml
services:
  discogs-monitor:
    build: .
    env_file: .env
    environment:
      DISABLE_HUEY_WORKER: "1"
      DATABASE_URL: sqlite:////data/discogs_cache.db
      HUEY_DB: /data/huey.db
      FLASK_APP: app
    command: >
      sh -c "/srv/app/.venv/bin/flask db upgrade &&
      exec /srv/app/.venv/bin/gunicorn -w 2 -b 0.0.0.0:8080 --timeout 120 wsgi:app"
    volumes:
      - data:/data
      - covercache:/srv/app/static/cache
    restart: unless-stopped
    healthcheck:
      test:
        - CMD
        - python
        - -c
        - "import urllib.request; urllib.request.urlopen('http://localhost:8080/health', timeout=5)"
      interval: 60s
      timeout: 10s
      retries: 3
      start_period: 30s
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
      discogs-monitor:
        condition: service_healthy
    restart: unless-stopped
    networks: [web]

volumes:
  data:
  covercache:

networks:
  web:
    external: true   # сеть, в которой работает Caddy; переименуй под свою
```

- [ ] **Step 2: Валидировать compose (если Docker доступен)**

Run: `docker compose config -q`
Expected: без ошибок (валидный синтаксис). Предупреждение про отсутствующий `.env` при отсутствии файла — ок (на проде он есть).
Если Docker недоступен — пропустить, отметить в отчёте.

- [ ] **Step 3: Commit**

```bash
git add docker-compose.yml
git commit -m "build: docker-compose (discogs-monitor + worker), внешняя сеть Caddy"
```

---

## Task 6: `.env.example` + `.gitignore`

**Files:**
- Rewrite: `.env.example`
- Modify: `.gitignore`

- [ ] **Step 1: Переписать `.env.example`**

```bash
# ── Владелец витрины ────────────────────────────────────────────────
# Твой Discogs-handle (имя пользователя). Обязательно для работы.
OWNER_USERNAME=

# ── Flask ───────────────────────────────────────────────────────────
# Случайная строка. Сгенерировать: python -c "import secrets; print(secrets.token_hex(32))"
SECRET_KEY=change-me-to-random-string
# 1 — режим отладки (только локально). На проде не выставлять.
FLASK_DEBUG=1

# ── База данных ─────────────────────────────────────────────────────
# Локально по умолчанию SQLite в корне проекта. В Docker — на томе /data.
# DATABASE_URL=sqlite:///discogs_cache.db
# Путь к БД фоновых задач (huey). В Docker — /data/huey.db.
# HUEY_DB=huey.db
# В Docker воркер — отдельный сервис; для web-процесса выставляется в 1,
# чтобы не форкать второй huey-воркер.
# DISABLE_HUEY_WORKER=0

# ── Discogs API ─────────────────────────────────────────────────────
# Токен: https://www.discogs.com/settings/developers
DISCOGS_USER_AGENT=DiscogsYearStats/1.0
DISCOGS_PERSONAL_TOKEN=
# Несколько токенов через запятую — round-robin лимитер (60 req/min на каждый)
# DISCOGS_TOKENS=token1,token2,token3

# ── Spotify API (Client Credentials) ────────────────────────────────
# App: https://developer.spotify.com/dashboard
SPOTIFY_CLIENT_ID=
SPOTIFY_CLIENT_SECRET=
```

- [ ] **Step 2: Поправить `.gitignore`**

В `.gitignore`:
1. Удалить строку `docs/` (чтобы спеки/планы версионировались).
2. Под строкой `venv/` добавить `.venv/`.

Итоговые правки — заменить:
```
venv/
env/
```
на:
```
venv/
.venv/
env/
```
и удалить отдельную строку:
```
docs/
```

- [ ] **Step 3: Проверить, что docs теперь трекаются**

Run: `git status --short docs/`
Expected: новые файлы под `docs/` (этот план, спеки) показываются как untracked/добавляемые, а не игнорируются. Добавить ранее закоммиченные через обычный `git add` при необходимости.

- [ ] **Step 4: Commit**

```bash
git add .env.example .gitignore
git commit -m "docs: .env.example под деплой + .gitignore (docs/, .venv/)"
```

---

## Task 7: `README.md` + `LICENSE`

**Files:**
- Create: `README.md`, `LICENSE`

- [ ] **Step 1: Создать `LICENSE` (MIT)**

```
MIT License

Copyright (c) 2026 dkfancska

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

- [ ] **Step 2: Создать `README.md`**

```markdown
# Discogs Year Stats

Личная витрина музыкальной коллекции [Discogs](https://www.discogs.com): сетка
обложек, итоги по годам (интерактивные графики, хитмапы, палитры), wishlist и
подбор виниловых изданий под Spotify-плейлисты. Приложение рассчитано на одного
владельца; данные синхронизируются по расписанию (cron), страницы только читают
кеш.

## Стек

Flask · SQLite · Huey (фоновые задачи) · pandas/Pillow/wordcloud · Tailwind (CDN) ·
Chart.js. Зависимости — через [uv](https://docs.astral.sh/uv/). Деплой — Docker
Compose за Caddy.

## Быстрый старт (Docker + Caddy)

```bash
cp .env.example .env
# заполни OWNER_USERNAME, SECRET_KEY, DISCOGS_PERSONAL_TOKEN (и Spotify при желании)
docker compose up -d --build
```

Сервис `discogs-monitor` слушает `:8080` во внешней сети Caddy (порт наружу не
публикуется). Блок Caddyfile:

```
music.golod.tech {
    reverse_proxy discogs-monitor:8080
}
```

Сеть Caddy в `docker-compose.yml` названа `web` — переименуй под свою, если нужно.

Первое наполнение кеша:

```bash
docker compose exec discogs-monitor flask sync-all
```

## Синхронизация по расписанию (cron)

Данные тянутся из Discogs не на каждый запрос, а пакетно командой `flask sync-all`
(коллекция → wishlist → цены → страны → обложки/цвета, последовательно под
rate-limit). На хосте в crontab — дважды в сутки:

```
0 3,15 * * * cd /path/to/DiscogsWrapper && docker compose exec -T discogs-monitor flask sync-all >> sync.log 2>&1
```

Также есть кнопка «Обновить сейчас» в навбаре (ставит ту же задачу в huey-воркер).

## Локальная разработка

```bash
uv sync                      # создаст .venv с зависимостями + dev-группой
cp .env.example .env         # FLASK_DEBUG=1, OWNER_USERNAME=<твой handle>
uv run python app.py         # http://localhost:5009 (huey-воркер форкается сам)
uv run pytest                # тесты
uv run ruff check . && uv run ruff format .
```

Миграции БД:

```bash
uv run flask db upgrade
```

## Конфигурация (.env)

| Переменная | Назначение |
|---|---|
| `OWNER_USERNAME` | Discogs-handle владельца витрины (обязательно) |
| `SECRET_KEY` | Секрет Flask (обязателен вне debug) |
| `FLASK_DEBUG` | `1` — режим отладки (только локально) |
| `DISCOGS_PERSONAL_TOKEN` / `DISCOGS_TOKENS` | Токен(ы) Discogs API (round-robin лимитер) |
| `DISCOGS_USER_AGENT` | User-Agent для Discogs API |
| `SPOTIFY_CLIENT_ID` / `SPOTIFY_CLIENT_SECRET` | Spotify Client Credentials (для плейлистов) |
| `DATABASE_URL` | URL БД (по умолчанию SQLite; в Docker — `/data`) |
| `HUEY_DB` | Путь к БД фоновых задач (в Docker — `/data/huey.db`) |
| `DISABLE_HUEY_WORKER` | `1` для web-процесса в Docker (воркер — отдельный сервис) |

## Архитектура

- **Single-user, read-only роуты.** `OWNER_USERNAME` из env; `/` — витрина (сетка
  обложек + счётчики), `/years` → `/year/<год>` — дашборды, `/wishlist`, `/playlists`.
  Страницы читают кеш, не ходят в Discogs на запрос.
- **Синхронизация** — `sync_service.run_full_sync()` (последовательный pipeline),
  запуск через `flask sync-all` (cron) или huey-таску (кнопка). Прогресс/время в
  `CachedResult` (sentinel `__sync__`).
- **Двухуровневая модель релизов:** `MasterRelease` (абстрактный альбом, ключ
  дедупликации Discogs/Spotify) ← `Release` (конкретное издание) ← `UserRelease` /
  `WantlistItem` (связь с владельцем).
- **Деплой:** два сервиса Docker Compose на общем образе и томе `/data` —
  `discogs-monitor` (gunicorn) и `worker` (huey_consumer).

## Что хранится

SQLite на томе `/data`: `discogs_cache.db` (коллекция, wishlist, плейлисты, кеш
вычислений) и `huey.db` (очередь фоновых задач). Обложки кешируются на диск в
`static/cache/covers/` (отдельный том). Секреты — только в `.env` (в git не
попадают).

## Лицензия

[MIT](LICENSE).
```

- [ ] **Step 3: Commit**

```bash
git add README.md LICENSE
git commit -m "docs: README + LICENSE (MIT)"
```

---

## Task 8: Интеграция, чистка, обновление CLAUDE.md

**Files:**
- Modify: `CLAUDE.md`
- Verify only

- [ ] **Step 1: Полные гейты**

Run:
```bash
python -m pytest tests/ -q          # 44 passed
ruff check . && ruff format --check .
uv run pytest tests/ -q             # тот же результат через uv-venv
```
Expected: всё зелёное обоими способами.

- [ ] **Step 2: Скан истории и рабочего дерева на секреты**

Run:
```bash
git ls-files | grep -E "\.env$" || echo "no .env tracked (ok)"
git log --all -p -- .env | head -5 || echo "no .env in history (ok)"
git grep -nE "DISCOGS_PERSONAL_TOKEN=|SPOTIFY_CLIENT_SECRET=|SECRET_KEY=[A-Za-z0-9]{16}" -- . ':!.env.example' ':!docs/**' || echo "no inline secrets (ok)"
```
Expected: `.env` не трекается и не в истории; нет захардкоженных секретов (кроме плейсхолдеров в `.env.example`). Если что-то найдено — STOP и сообщить (не пушить).

- [ ] **Step 3: Обновить `CLAUDE.md` (раздел Commands)**

Заменить блок локальных команд (venv/pip/pytest) на uv-эквиваленты. Конкретно: в секции `## Commands` строки про запуск/тесты/линт привести к виду:
```bash
uv sync                             # установка зависимостей (.venv)
uv run python app.py                # запуск (debug, port 5009; автозапуск huey-воркера)
uv run pytest tests/                # тесты
uv run ruff check . && uv run ruff format .   # линт + формат
uv run flask db upgrade             # применить миграции
flask sync-all                      # последовательный синк (cron + кнопка)
```
И в секции `## Stack` заменить упоминание `requirements.txt`/pip на uv (pyproject + uv.lock). Не трогать остальные секции.

- [ ] **Step 4: Commit**

```bash
git add CLAUDE.md
git commit -m "docs: CLAUDE.md — команды uv вместо venv/pip"
```

---

## Task 9: Публикация на GitHub (ГЕЙТ — требует подтверждения пользователя)

> ⚠️ Этот таск НЕ выполняется автоматически субагентом. Это outward-facing действие
> (создание public-репозитория и push). Контроллер выполняет его интерактивно с
> пользователем после merge ветки в `dev`.

- [ ] **Step 1: Merge ветки в dev** (после прохождения Tasks 1–8)

```bash
git checkout dev
git merge --no-ff feature/publication-prep -m "Merge feature/publication-prep в dev"
python -m pytest tests/ -q   # зелёное на результате
git branch -d feature/publication-prep
```

- [ ] **Step 2: Уточнить у пользователя имя репо и видимость**

Спросить: имя GitHub-репозитория (например `discogs-year-stats`), público. Проверить `gh auth status`.

- [ ] **Step 3: Создать репо и запушить (с подтверждением)**

```bash
gh repo create <repo-name> --public --source=. --remote=origin --description "Личная витрина коллекции Discogs"
git push -u origin dev
git push origin main   # если main нужен как дефолтная ветка — синхронизировать
```
Expected: репозиторий создан, ветки запушены. Подтвердить URL пользователю.

---

## Self-Review (выполнено при написании плана)

- **Spec coverage:** uv-миграция + `package=false` (T3) · `.python-version`/удаление requirements (T3) · OWNER_USERNAME/HUEY_DB env + гард + /health (T1) · wsgi (T2) · Dockerfile/.dockerignore (T4) · compose `discogs-monitor`+`worker`, том `/data`, сеть Caddy, миграции на старте (T5) · README c Caddy-блоком/.env.example/LICENSE/.gitignore (T6, T7) · скан секретов + CLAUDE.md (T8) · ветка → dev → gh repo create + push с подтверждением (T0, T9). Все пункты spec покрыты.
- **Placeholder-скан:** имя репо и имя сети Caddy — намеренные параметры пользователя (T9 уточняется, сеть `web` дефолт с пометкой). Прочих TODO нет.
- **Консистентность:** имя сервиса `discogs-monitor` и порт `8080` совпадают в Dockerfile/compose/README/Caddy; `DISABLE_HUEY_WORKER=1` на обоих сервисах; `DATABASE_URL`/`HUEY_DB` указывают на том `/data` в обоих сервисах; `wsgi:app` и `tasks.huey` соответствуют создаваемым `wsgi.py`/существующему `tasks.py`.
