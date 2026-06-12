# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

# Response Rules (ALWAYS FOLLOW)
- Отвечай кратко, сразу код
- Не повторяй задание обратно
- Без вступлений ("Конечно!", "Давайте...", "Отличный вопрос!")
- Комментарии в коде — только где неочевидная логика
- Не предлагай улучшения/рефакторинг если не просили
- Не читай файлы которые не указаны в задаче
- Не трогай соседний код при фиксе бага
- Коммиты и комментарии на русском

# Project: Discogs Year Stats
Flask-приложение для анализа музыкальной коллекции Discogs по годам + интеграция Spotify-плейлистов с поиском виниловых изданий. Пользователь вводит username + год → интерактивные графики, хитмапы, инфографика; либо URL Spotify-плейлиста → подбор винилов на Discogs.

## Stack
- Python 3.11+, Flask 3.1, Flask-SQLAlchemy 3.1, Flask-Migrate 4.1, SQLite
- Зависимости: uv + pyproject.toml + uv.lock (venv в `.venv/`)
- Huey 2.5 (SqliteHuey) — фоновые задачи (поиск винилов для плейлистов)
- pandas, Pillow, wordcloud, requests
- Frontend: Tailwind CDN (не Bootstrap), Chart.js v4.4.7, AOS v2.3.4, Google Fonts (Inter)
- Тёмная тема по умолчанию (`class="dark"` на `<html>`); тогл переключает `dark` + `data-theme` + localStorage
- Lint: ruff (pyproject.toml: line-length=100, target py310, rules E/F/I/N/W/UP, ignore E501)

## Commands
```bash
uv sync                             # установка зависимостей (.venv)
uv run python app.py                # запуск (debug, port 5009; автозапуск huey-воркера)
uv run pytest tests/                # тесты
uv run pytest tests/test_stats.py::test_X  # один тест
uv run ruff check . && uv run ruff format .   # линт + формат
uv run flask db migrate -m "описание"   # новая миграция
uv run flask db upgrade             # применить миграции
flask sync-all                      # последовательный синк коллекции/wantlist/цен/стран/обложек (cron + кнопка)
huey_consumer tasks.huey            # ручной запуск воркера (обычно из app.py / отдельный сервис в Docker)
```

## Архитектура (нетривиальные моменты)

### Двухуровневая модель релизов
- `MasterRelease` — абстрактный альбом (поля: `discogs_master_id`, `spotify_album_id`, `image_url`, `album_type`, `total_tracks`). Ключ дедупликации между Discogs/Spotify.
- `Release` — конкретное физическое издание; `discogs_id` nullable (есть искусственные релизы из Spotify). Связь `master_release_id`.
- `UserRelease` / `WantlistItem` — связи "пользователь ↔ Release" с метаданными (дата добавления, цены, рейтинг). Используют `association_proxy` к Release для обратной совместимости.
- `SpotifyPlaylist` ←m2m через `PlaylistMaster`→ `MasterRelease` (с `track_names` JSON).
- `CachedResult` — универсальный key-value кеш (по `username`/`year`/`key`). Спецзначения: `username="__huey__"` для прогресса фоновых задач; `username="__sync__"` для статуса/времени глобального синка; `year=0` для агрегатов "всё время".
- `ReleaseImage` — все изображения релиза (lazy-load через `/api/release/<id>/images`).

### Discogs API клиент (`discogs_api.py`)
- **Token pool**: round-robin по списку токенов из `DISCOGS_TOKENS` (CSV). Каждый токен — независимый `_TokenBucket` с собственным rate limiter. Адаптируется по заголовкам `X-Discogs-Ratelimit-Remaining` / `X-Discogs-Ratelimit`. Без токена — 25 req/min, с токеном — 60.
- `sync_collection(username)` — кеширует коллекцию в `UserRelease`+`Release`+`MasterRelease`.
- `sync_wantlist(username)` — wantlist.
- `sync_countries()` — отдельный проход т.к. `country` нет в basic_information, нужен `/releases/{id}`.
- `_clean_title_for_search` — режет (Deluxe/Special/Remastered/...) для матчинга.

### Spotify API (`spotify_api.py`)
- Client Credentials Flow с автообновлением токена (нет user auth).
- `sync_playlist(url)` парсит плейлист → группирует треки по альбомам → создаёт `MasterRelease` (по `spotify_album_id`) + `PlaylistMaster`.
- Credentials читаются из env через `config.py` (`SPOTIFY_CLIENT_ID`/`SPOTIFY_CLIENT_SECRET`).

### Фоновый поиск винилов (`tasks.py`)
- Запуск через POST `/api/playlists/<id>/search-vinyl` → ставит huey-таску `search_vinyl_for_playlist`.
- ThreadPoolExecutor (5 воркеров) внутри таски, под `db_lock` + `app_context`.
- Прогресс в `CachedResult` (`username="__huey__"`, `year=playlist_id`, `key="vinyl_search_progress"`). Состояния: `idle`/`searching`/`done`/`error`.
- Перед стартом сразу пишется `searching`, чтобы перезагрузка страницы показала корректное состояние до первого `_update_progress`.
- Оптимизация: детальные данные (images/lowest_price/num_for_sale) подгружаются только для top-3 результатов или при отсутствии обложки. Ручное обновление одного альбома (`/refresh-vinyl`) тянет детали для всех.

### Кеширование (3 уровня)
1. SQLite (`models/`) — основной кеш сущностей.
2. `CachedResult` — вычисленные результаты (доминирующие цвета, флаги "цены загружены" и т.п.).
3. Диск — обложки в `static/cache/covers/<md5>.jpg` через `image_analyzer.cache_covers()`. Шаблоны используют `get_cached_cover_url()`.
- `?refresh=1` параметр на роутах — принудительное обновление.

### Huey-воркер
- `app.py:_start_huey_worker` форкает `huey_consumer tasks.huey` как subprocess при `create_app()`. PID-файл `.huey_worker.pid` предотвращает дубли. В Flask debug-режиме воркер стартует только в reloader-child (`WERKZEUG_RUN_MAIN=true`).

### i18n
- Простая система: `translations/{ru,en}.json` загружаются в `app.translations`. Функция `_(key)` инжектится в Jinja через `context_processor`. Язык — cookie `lang` (default ru).
- В роутах используется хелпер `_t(app, key)`.

## Data Flow

### Витрина (single-user, read-only)
- Владелец задаётся `Config.OWNER_USERNAME`; роуты без username, только читают кеш.
- `/` — витрина (сетка обложек + счётчики), `/years` — список лет, `/year/<year>` — дашборд (year=0 = всё время), `/wishlist`, `/compare` (скрыт из навигации).
- На каждом роуте: `StatsCalculator(releases).get_all_stats()` → метрики; `image_analyzer.get_dominant_colors()` → цвета (кеш в `CachedResult`); рендер шаблона. Синхронизация с Discogs на запрос **не происходит**.

### Периодическая синхронизация (cron)
- `sync_service.run_full_sync(app)` — последовательный pipeline: collection → wantlist → prices → countries → covers/colors. Каждый шаг изолирован (ошибка не прерывает остальные). Guard-флаг предотвращает перекрывающиеся запуски (застрявший синк старше 2 ч считается упавшим и сбрасывается).
- Запуск по cron: `flask sync-all` (дважды в сутки рекомендуется). Или вручную через кнопку навбара → POST `/api/sync`; статус GET `/api/sync/status`.
- Отметки `last_synced` / `sync_status` хранятся в `CachedResult` (username=`"__sync__"`, year=0).

Пример crontab:
```
0 3,15 * * * cd /path/to/DiscogsWrapper && uv run flask sync-all >> sync.log 2>&1
```

### Spotify playlist → vinyl
1. POST `/playlists` с URL → `spotify_api.sync_playlist` → `MasterRelease` + `PlaylistMaster`
2. Юзер кликает "Search vinyl" → POST `/api/playlists/<id>/search-vinyl` → huey-таска
3. JS опрашивает `/api/playlists/<id>/search-status` (читает `CachedResult`)
4. Завершено → перезагрузка страницы показывает `Release` записи на каждый `MasterRelease`

## Common Patterns

### Новый роут со статистикой:
1. Роут в `app.py` (внутри `_register_routes`)
2. Логика в `stats_calculator.py` (или новый сервис-модуль)
3. Шаблон в `templates/`
4. Тест в `tests/`

### Новая фоновая задача:
1. `@huey.task()` в `tasks.py`
2. Прогресс через `_update_progress(app, ...)` в `CachedResult`
3. API-роут запуска + API-роут статуса в `app.py`

## Дизайн-система (Tailwind, dark premium)
- Backgrounds: `#0a0a0f` (surface), `#12121a` (card), `#1a1a2e` (raised)
- Акценты: `#8b5cf6` violet, `#06b6d4` cyan, `#f472b6` pink, `#34d399` green, `#fbbf24` yellow
- Gradient text: `bg-gradient-to-r from-violet-500 to-cyan-500 bg-clip-text text-transparent`
- Карточки: `dark:bg-white/5 bg-white backdrop-blur border dark:border-white/10 border-gray-200 rounded-2xl`
- Chart.js палитра: `['#8b5cf6','#06b6d4','#f472b6','#34d399','#fbbf24','#f87171','#a78bfa','#22d3ee','#fb923c','#818cf8']`
- `static/css/style.css` минимальный — только `cover-grid`, `glow-card`, `skeleton`, scrollbar.

## DO NOT TOUCH (без явной просьбы)
- `config.py`
- `migrations/`
- `.github/`
- `.pre-commit-config.yaml`

## Git
- `main` → stable, `dev` → integration
- Ветки: `feature/*`, `bugfix/*`, `hotfix/*`
- Merge в `dev` с `--no-ff`
- Префиксы: `feat:`, `fix:`, `refactor:`, `style:`, `docs:`, `test:`, `chore:`
