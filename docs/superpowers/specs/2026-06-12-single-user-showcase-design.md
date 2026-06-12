# Дизайн: переход на single-user витрину + cron-синхронизация

Дата: 2026-06-12
Статус: утверждён к реализации

## Цель

Превратить мультипользовательское приложение Discogs Year Stats в личную витрину
под одного владельца:
1. Убрать форму ввода username/год; владелец задаётся константой в конфиге.
2. Навигация из четырёх вкладок: Главная (витрина) · Итоги года · Wishlist · Плейлисты.
3. Вынести всю синхронизацию данных (коллекция, wishlist, цены, страны, обложки,
   цвета) из request-time в периодическую задачу по OS-crontab. Страницы только
   читают кеш — это и есть выигрыш в производительности.

## Что НЕ делаем (non-goals)

- Аутентификация/мультиаккаунтность — наоборот, выпиливаем.
- Редизайн дизайн-системы (цвета, шрифты, карточки) — остаётся dark premium.
- Изменение логики `StatsCalculator`, `discogs_api`, `spotify_api`, моделей БД
  (кроме переноса вызовов синка из роутов в pipeline).
- Пагинация витрины — пока YAGNI.
- `/compare` — прячем (роут и шаблон остаются, без ссылки в навигации).
- Параллельный синк — намеренно НЕТ: шаги идут последовательно (rate-limit).

## Конфигурация владельца

- `config.py`: новая константа `OWNER_USERNAME = "<твой_discogs_handle>"`.
  (config.py в DO NOT TOUCH — правка разрешена явной просьбой пользователя.)
- `app.py`: context-processor инжектит `owner = Config.OWNER_USERNAME` и
  `last_synced` (см. ниже) в Jinja.
- Все роуты и pipeline берут владельца из `app.config["OWNER_USERNAME"]`.

---

## Часть A: периодическая синхронизация (cron)

### Механизм

OS crontab вызывает Flask CLI-команду **`flask sync-all`** по расписанию.
Команда запускает единый последовательный pipeline (без потоков), чтобы не
упираться в rate-limit Discogs.

### Pipeline (новый модуль `sync_service.py`)

`run_full_sync(app)` — выполняет шаги строго по очереди, owner из config:
1. `sync_collection(owner)` — коллекция.
2. `sync_wantlist(owner)` — wishlist.
3. `fetch_prices(...)` — цены (лоуэст/marketplace) для релизов.
4. `sync_countries()` — страны.
5. `cache_covers(...)` + `get_dominant_colors(...)` — обложки на диск + палитры.

Каждый шаг логируется; ошибка одного шага не валит остальные (try/except на шаг,
итоговый статус агрегируется). По завершении пишется отметка времени.

### Состояние синка (в `CachedResult`)

- `username="__sync__"`, `key="last_synced"`, `value=<ISO-таймстамп>` — когда
  последний раз успешно отработал pipeline (для метки «обновлено N назад»).
- `username="__sync__"`, `key="sync_status"`, `value=JSON {state, step, started_at}` —
  состояния `idle`/`running`/`done`/`error`; используется для блокировки повторного
  запуска и для опроса с фронта.
- Guard: если `state=="running"` и `started_at` свежий (< таймаут, напр. 30 мин) —
  новый запуск пропускается (защита от наложения cron + ручной кнопки).

### Запуск

- **Cron:** дважды в сутки (пример строки crontab — 03:00 и 15:00), вызывает
  `flask sync-all`. Точное расписание правит пользователь.
- **Ручной:** кнопка «Обновить сейчас» → POST `/api/sync` ставит huey-таску
  `trigger_full_sync` (та же `run_full_sync`, чтобы веб-процесс оставался лёгким).
  Опрос `/api/sync/status` читает `sync_status` (паттерн как у vinyl-search progress).
- `flask sync-all` и huey-таска переиспользуют один `run_full_sync` — логика в одном
  месте.

### Поведение страниц

- Страницы **только читают** БД/кеш — никаких `sync_*` в обработчиках запроса.
- Метка «обновлено N назад» из `last_synced` (Jinja-хелпер humanize) — в навбаре/футере.
- Cold-start (пустой кеш до первого синка): страница показывает empty-state
  «Данные ещё не синхронизированы» + кнопку «Обновить сейчас».

---

## Часть B: single-user UI

### Карта роутов

| Сейчас | Станет | Шаблон | Примечание |
|---|---|---|---|
| `/` (форма) | `/` — витрина | `index.html` (переписан) | только чтение |
| — | `/years` — список лет | `years.html` (новый) | только чтение |
| `/stats/<username>/<int:year>` | `/year/<int:year>` | `stats.html` | только чтение |
| `/refresh/<username>/<int:year>` | удалён | — | синк ушёл в cron/кнопку |
| `/wishlist/<username>` | `/wishlist` | `wishlist.html` | только чтение |
| `/wishlist/<username>/master/<int:master_id>` | `/wishlist/master/<int:master_id>` | `wishlist_master.html` | |
| `/wishlist/<username>/label/<label_name>` | `/wishlist/label/<label_name>` | `label_releases.html` | |
| `/api/wishlist/<username>/sync-status` | удалён | — | заменён на `/api/sync/status` |
| `/api/wishlist/<username>/data` | `/api/wishlist/data` | — | только чтение |
| `/api/wishlist/<username>/colors` | `/api/wishlist/colors` | — | читает кеш цветов |
| — | `/api/sync` (POST) | — | ставит `trigger_full_sync` |
| — | `/api/sync/status` (GET) | — | состояние синка |
| `/compare/<username>` | `/compare` | `compare.html` | без ссылки в навбаре |
| `/api/release/<int:discogs_id>/images` | без изменений | — | по discogs_id |
| `/playlists`, `/playlists/<id>`, `/playlists/<id>/albums/<master_id>`, `/playlists/<id>/label/<label_name>`, `/api/playlists/<id>/...` | без изменений | — | не были username-scoped |

Примечание: фоновый поиск винилов для плейлистов (`tasks.py`,
`search_vinyl_for_playlist`) остаётся как есть — это отдельный on-demand флоу,
не часть cron-pipeline.

### Навигация (base.html)

Навбар: **Главная · Итоги года · Wishlist · Плейлисты** + «обновлено N назад» +
кнопка «Обновить сейчас» + переключатель языка + тогл темы. Все ссылки через
`url_for`. `/compare` не линкуется.

### Страница 1: главная-витрина (`/`)

**Данные (только чтение):** все `UserRelease` владельца за всё время,
сортировка `date_added desc` (новые сверху). Счётчики из
`StatsCalculator(releases).get_all_stats()`. Обложки через `get_cached_cover_url()`.

**Лейаут:**
- Герой-шапка: 3 счётчика-карточки — **Пластинок · Артистов · Жанров**.
- Крупная сетка обложек всей коллекции (`cover-grid`), `loading="lazy"`,
  ховер-тултип «Артист — Альбом».
- Клик по обложке → ленивые изображения релиза (`/api/release/<id>/images`) либо
  ссылка на Discogs.
- Без графиков — они в «Итогах года».

**Производительность:** обложки кешируются на диск (cron), рендерим все с нативным
lazy-load. При коллекции > ~300 — пагинация через `_pagination.html` (не сейчас).

### Страница 2: итоги года (`/years` + `/year/<year>`)

- `/years` → **`years.html`** (новый): карточки по каждому году из `year_added`,
  сортировка по убыванию. На карточке — год, число пластинок за год, 3–4 обложки-
  превью, ссылка на `/year/<year>`. Отдельная карточка «Всё время» → `/year/0`.
- `/year/<int:year>` → существующий **`stats.html`** дашборд (графики/хитмапы/
  палитры), `year=0` = всё время. Внутренняя логика считалки не меняется, только
  убирается request-time синк (данные уже в кеше).

### Страница 3: Wishlist (`/wishlist`)

Только чтение из кеша: данные из `/api/wishlist/data`, цвета из
`/api/wishlist/colors`. Фоновая синхронизация wantlist ушла в cron-pipeline.
Меняются URL (убран `<username>`) и ссылки в шаблонах (`wishlist.html`,
`wishlist_master.html`, `label_releases.html`).

### Страница 4: Плейлисты (`/playlists`)

Без изменений.

### i18n

Новые ключи (ru/en) в `translations/{ru,en}.json`:
- `nav_home`, `nav_years`
- метки счётчиков: `stat_records`, `stat_artists`, `stat_genres`
- страница лет: заголовок, «Всё время», «N пластинок»
- синк: `sync_now`, `synced_ago`, `sync_running`, `sync_empty_state`

Старые ключи формы (`btn_show_stats`, `label_username`, `label_year`,
`placeholder_username`, `hero_*`, `option_*`, `alert_enter_username`) — удаляем.

### Изменения в шаблонах

- `index.html` — переписан под витрину (форма и её JS удаляются).
- `base.html` — навбар: 4 вкладки + метка/кнопка синка; убрана зависимость от `username`.
- `years.html` — новый.
- `wishlist*.html`, `label_releases.html`, `stats.html`, `playlist_*.html`,
  `compare.html` — заменить username-зависимые ссылки и fetch-URL в JS на чистые.

---

## Изменения в коде (сводка)

- `config.py` — `OWNER_USERNAME`.
- `sync_service.py` (новый) — `run_full_sync(app)` (последовательный pipeline + guard +
  отметки в `CachedResult`).
- `app.py` — CLI `flask sync-all`; роуты переименованы/очищены от username; роуты
  `/`, `/years`, `/year/<year>` только читают; `/api/sync`, `/api/sync/status`;
  context-processor `owner` + `last_synced`; удалён request-time синк.
- `tasks.py` — huey-таска `trigger_full_sync` → `run_full_sync` (для кнопки).
- Шаблоны + i18n — см. выше.

## Тестирование

- `tests/test_api.py` / `tests/test_stats.py` — обновить под новые сигнатуры роутов.
- Добавить:
  - `/` → 200, есть счётчики + сетка обложек (на засеянном кеше).
  - `/` на пустом кеше → empty-state.
  - `/years` → 200, карточки лет.
  - `/year/<year>` → дашборд (как раньше `/stats/.../year`), без сетевых вызовов.
  - `/wishlist` → 200.
  - `run_full_sync` — шаги вызываются по порядку; ошибка шага не валит pipeline;
    `last_synced`/`sync_status` пишутся (моки discogs/spotify).
  - guard: повторный запуск при `state=running` пропускается.
- `ruff check . && ruff format .` — чисто.

## Открытые вопросы

- `OWNER_USERNAME` — конкретное значение подставит пользователь при реализации.
- Точное время cron (строка crontab) — задаёт пользователь; в spec пример 03:00/15:00.
