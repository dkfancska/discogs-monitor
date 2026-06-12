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
