# План рефакторинга DiscogsWrapper

> Текущий объём: ~5150 строк (Python + шаблоны). Архитектура работает, но накопила технический долг и точки риска.
> Старый план (оптимизация Discogs API) — **выполнен**, код содержит `TokenPool`, ленивый fetch деталей, `max_workers=5`. См. историю в git.

---

## Сильные стороны

| # | Что                                                                                                                                                                          |
|---|------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| 1 | **Двухуровневая модель `MasterRelease` / `Release`** — нормализована, поддерживает дедупликацию между Discogs/Spotify. `association_proxy` сохраняет обратную совместимость. |
| 2 | **Token pool с per-token rate limiter** (`discogs_api.py:48-104`) — адаптация по `X-Discogs-Ratelimit-*`, round-robin. Промышленное качество.                                |
| 3 | **Трёхуровневое кеширование**: SQLite (сущности) + `CachedResult` (вычисленные метрики) + диск (обложки).                                                                    |
| 4 | **Фоновые задачи через Huey** + `ThreadPoolExecutor` с `db_lock` — корректная синхронизация для записи.                                                                      |
| 5 | **Тесты** для критичной лону гики (`parse_release`, `StatsCalculator`) — покрывают edge-cases.                                                                               |
| 6 | **Flask-Migrate** + версионирование схемы.                                                                                                                                   |
| 7 | **i18n** — простой и работающий механизм (JSON + cookie + `context_processor`).                                                                                              |
| 8 | **Явная фабрика `create_app()`** + регистрация роутов/обработчиков ошибок отдельными функциями.                                                                              |

---

## Слабые стороны (приоритезированы)

### 🔴 Critical (security / correctness)

| # | Проблема | Файл |
|---|---|---|
| C1 | **Spotify creds в репозитории** в открытом виде | `config.py:30-31` |
| C2 | `SECRET_KEY = "dev-secret-key-change-in-production"` дефолт | `config.py:7` |
| C3 | Сломанные тесты: `DiscogsClient(token="test-token")` — конструктор не принимает `token` (после миграции на TokenPool) | `tests/test_api.py:152,174` |
| C4 | Отладочный `print(master.year, master.title)` в проде | `discogs_api.py:571` |
| C5 | Нет CSRF на формах (`/playlists` POST, `/playlists/<id>/delete`) | `app.py`, шаблоны |
| C6 | `_sync_progress` — глобальный dict в памяти процесса, теряется при рестарте, не виден другим воркерам gunicorn | `discogs_api.py:21` |
| C7 | `sync_countries` помечает флаг `countries_fetched="1"` только если `country` заполнен у **всех**, но сам ограничен `limit=100` → для коллекций >100 флаг никогда не ставится → перезапросы каждый раз | `app.py:216-235`, `discogs_api.py:593` |

### 🟠 High (architecture / maintainability)

| # | Проблема | Файл |
|---|---|---|
| H1 | **`app.py` = 983 строки**: 17 роутов в одной функции, бизнес-логика в обработчиках, локальные импорты разбросаны по 30+ местам | `app.py` |
| H2 | **`discogs_api.py` = 657 строк**: HTTP-клиент + парсеры + sync-функции в одном файле | `discogs_api.py` |
| H3 | **Дублирование парсеров**: `parse_release` и `parse_wantlist_item` отличаются только финальным объектом | `discogs_api.py:306,371` |
| H4 | **Дублирование sync-логики**: `refresh_album_vinyl` (`app.py:799`) повторяет ~70% `_search_one_album` (`tasks.py:40`) | оба файла |
| H5 | `tasks.py:108` — `create_app()` внутри huey-таски: каждый запуск пересоздаёт Flask app, перечитывает translations, проверяет PID-файл воркера. Recursive worker spawn risk | `tasks.py` |
| H6 | **2 параллельных механизма фоновых задач**: huey (vinyl search) + raw `threading.Thread` (`/wishlist/<u>`) — расходятся в реализации прогресса | `app.py:320-333`, `tasks.py` |
| H7 | Прогресс хранится в `CachedResult` с `username="__huey__"` — семантический хак, мешает индексам/чистке | `tasks.py:14` |
| H8 | `stats.html` = 764 строки: всё inline (HTML + Chart.js + Alpine-like JS) | `templates/stats.html` |
| H9 | Tailwind через CDN для production — нет purge, нет сборки, blocking | `templates/base.html` |
| H10 | Нет type hints в большинстве функций (есть только в `_TokenBucket`, `TokenPool`) | проект |

### 🟡 Medium (performance / quality)

| # | Проблема | Файл |
|---|---|---|
| M1 | **N+1**: `wishlist_master` синхронно дёргает `get_release_details` + `get_marketplace_stats` для каждого item в request-thread → таймауты на больших группах | `app.py:471-485` |
| M2 | `top_artists_with_covers`: O(n²) — внутренний цикл по всем релизам на каждого артиста | `stats_calculator.py:133-147` |
| M3 | `pandas` в `requirements.txt`, но **не используется** в `stats_calculator.py` (всё на чистых Counter) — для коллекций 1000+ можно ускорить | проект |
| M4 | JSON-поля `Release.genres`, `PlaylistMaster.track_names` — нельзя фильтровать через SQL, нужен SQLite JSON1 или отдельные таблицы | модели |
| M5 | `image_analyzer.download_cover` — без rate-limit, без User-Agent, без retry | `image_analyzer.py:42` |
| M6 | Кеш обложек в `static/cache/covers/<md5>.jpg` сервится Flask static — на 10k+ файлов медленно, нет TTL/чистки | `image_analyzer.py` |
| M7 | Нет общего `errorhandler(Exception)` — необработанные исключения дают дефолтный Flask debug page или плоский 500 без контекста | `app.py:_register_error_handlers` |
| M8 | Нет валидации входных данных (`username` regex, Spotify URL) — на стороне Flask | `app.py` |
| M9 | `wishlist_master` мутирует `release` в обработчике GET-запроса — сторонние эффекты на чтение | `app.py:471-486` |
| M10 | Шаблоны без fallback для отсутствующих ключей i18n в одном из языков | `app.py:_t` |

### 🟢 Low (cosmetic)

| # | Проблема | Файл |
|---|---|---|
| L1 | Дублирующая структура шаблонов `wishlist_master.html` ↔ `playlist_album.html` ↔ `label_releases.html` — нет общего partial | `templates/` |
| L2 | `static/js/charts.js` есть, но `stats.html` не использует — все графики inline | оба |
| L3 | `model/__init__.py` импортирует все модели через `noqa: E402` — можно через явный реэкспорт | `models/__init__.py` |
| L4 | `migrations/versions/__pycache__` под git? проверить `.gitignore` | проект |
| L5 | `MONTH_NAMES`/`DAY_NAMES` захардкожены на русском — не учитывают i18n | `stats_calculator.py:11-34` |

---

## План рефакторинга по модулям

### Этап 0. Срочные правки (1 коммит)

**Цель:** убрать критические security-проблемы и сломанные тесты.

- [ ] `config.py`: вынести `SPOTIFY_CLIENT_ID/SECRET` в env, удалить из репо, **ротировать ключи в Spotify Dashboard** (старые скомпрометированы git-историей)
- [ ] `config.py`: убрать дефолтное значение `SECRET_KEY` — падать при старте если не задан в prod
- [ ] `discogs_api.py:571`: удалить `print(master.year, master.title)`
- [ ] `tests/test_api.py`: исправить `TestDiscogsClient` — убрать `token=` из конструктора, замокать `_get_token_pool`
- [ ] `.env.example`: создать шаблон со всеми ключами
- [ ] `.gitignore`: проверить `huey.db`, `*.pid`, `instance/`, `static/cache/`, `__pycache__/` в `migrations/versions/`

---

### Этап 1. `app.py` → Blueprints (2-3 коммита)

**Цель:** разбить монолитный `_register_routes` на blueprint'ы по доменам.

```
app.py                  — только create_app + регистрация blueprints
blueprints/
    __init__.py
    main.py             — / (index), /set-lang, error handlers
    stats.py            — /stats/<u>/<y>, /compare/<u>, /refresh/...
    wishlist.py         — /wishlist/<u>, /wishlist/<u>/master/...,
                          /wishlist/<u>/label/..., /api/wishlist/...
    playlists.py        — /playlists, /playlists/<id>, /playlists/<id>/albums/...,
                          /playlists/<id>/label/..., /api/playlists/...
    api.py              — /api/release/<id>/images
services/
    stats_service.py    — обёртка вокруг StatsCalculator + кеш цветов
    wishlist_service.py — sync, group_by_master, label filter
    playlist_service.py — sync_playlist, refresh_album_vinyl
```

- [ ] Каждый blueprint регистрируется в `create_app`
- [ ] Локальные импорты внутри view функций заменить на module-level
- [ ] Бизнес-логика из view → в `services/` (view получает данные, рендерит шаблон)
- [ ] `_t(app, key)` → перенести в `utils/i18n.py`, инжектить через Flask `g`

**Метрика готовности:** `app.py` < 100 строк, каждый blueprint < 250 строк.

---

### Этап 2. `discogs_api.py` → пакет (2 коммита)

**Цель:** разделить HTTP-клиент, парсеры и sync-сервис.

```
discogs/
    __init__.py        — реэкспорт публичного API
    client.py          — DiscogsClient, _request, search, get_*
    rate_limit.py      — TokenPool, _TokenBucket, _get_token_pool
    parsers.py         — parse_release, parse_wantlist_item, _build_format_description
    sync.py            — sync_collection, sync_wantlist, sync_countries, fetch_prices
    progress.py        — get_sync_progress, set_sync_progress (через Redis или БД)
```

- [ ] **Унифицировать парсеры:** `_parse_basic_info(item) → ReleaseFields` (dataclass), `parse_release` и `parse_wantlist_item` собирают результат из общих полей
- [ ] **Заменить `_sync_progress` dict на БД** (новая таблица `BackgroundJob` или Redis, см. этап 5) — выживает при рестартах, виден между процессами gunicorn
- [ ] Type hints для всех публичных функций
- [ ] Покрыть `parse_wantlist_item` тестами (сейчас тестируется только `parse_release`)

---

### Этап 3. `tasks.py` + унификация фоновых задач (1-2 коммита)

**Цель:** убрать второй механизм фоновых задач (`threading.Thread`), упростить запуск huey.

- [ ] Перенести wantlist-синхронизацию из `app.py:_bg_sync` в huey-таску `sync_wantlist_task(username, force_refresh)`
- [ ] Создать модель `BackgroundJob` (job_id, type, status, progress_current, progress_total, message, created_at) → заменить `CachedResult["__huey__"]` и `_sync_progress`
- [ ] `tasks.py`: убрать `app = create_app()` внутри таски — использовать standalone Flask app или передавать app через huey context
- [ ] Хелпер `update_progress(job_id, status, current, total)` — единая точка
- [ ] Метрика готовности: `app.py` не импортирует `threading`

---

### Этап 4. `wishlist_master` route (M1) — асинхронная подгрузка (1 коммит)

**Цель:** убрать N+1 синхронных запросов из request-thread.

- [ ] GET `/wishlist/<u>/master/<id>` — рендерит данные **из БД** (без обновления)
- [ ] Кнопка "Обновить цены/доступность" → POST `/api/wishlist/<u>/master/<id>/refresh` → huey-таска
- [ ] JS опрашивает статус, перерендеривает строки

---

### Этап 5. БД (1 коммит)

**Цель:** заменить JSON-поля на нормализованные таблицы там, где нужны фильтры.

- [ ] `Release.genres` (JSON) → таблица `release_genres` (release_id, genre) — позволит SQL `GROUP BY`, фильтр "все рок-релизы"
- [ ] `PlaylistMaster.track_names` оставить JSON (никогда не фильтруется по треку)
- [ ] Добавить таблицу `BackgroundJob` (см. Этап 3)
- [ ] Индекс по `Release.master_release_id`, `UserRelease.username + year_added` (composite)
- [ ] Миграция через `flask db migrate` + ручной backfill из JSON

---

### Этап 6. `stats_calculator.py` (1 коммит)

**Цель:** ускорить на больших коллекциях, убрать O(n²).

- [ ] Перевести агрегации на pandas: `pd.DataFrame.from_records(...)` → `groupby` (≈10× быстрее на 1000+ релизов)
- [ ] Альтернатива: считать в SQL (`func.count`, `group_by`) — переложить на БД, без загрузки всех Release в память
- [ ] **M2:** `top_artists_with_covers` — построить `dict[artist, first_cover]` за один проход
- [ ] Месяцы/дни недели — i18n через переводы (вынести `MONTH_NAMES` в `translations/*.json`)
- [ ] Сервисный слой `StatsService(username, year)` — кеш + StatsCalculator

---

### Этап 7. Frontend (2 коммита)

**Цель:** Tailwind в build-pipeline + переиспользуемые шаблоны/JS.

- [ ] `package.json` + `tailwind.config.js` + `npm run build:css` → `static/css/tailwind.css`
- [ ] Заменить CDN на собранный CSS (purge даст ~50KB вместо ~3MB)
- [ ] **L1:** `templates/_release_grid.html` — partial для wishlist/playlist/label списков
- [ ] **L2:** перенести inline Chart.js из `stats.html` в `static/js/stats-charts.js`, передавать данные через `data-*` атрибуты или JSON-блок
- [ ] AOS/анимации оставить как есть

---

### Этап 8. Качество кода (постоянный)

- [ ] Type hints — поэтапно, начиная с публичного API сервисов
- [ ] `mypy` или `pyright` в pre-commit
- [ ] Расширить тесты:
    - parsers (wantlist)
    - rate_limit (TokenBucket adapt logic)
    - services (wishlist grouping, vinyl refresh)
    - blueprint smoke-tests (Flask test client + in-memory SQLite)
- [ ] Общий `errorhandler(Exception)` с логированием и red flash
- [ ] Валидация input: `marshmallow` или Pydantic schemas для query params/JSON body
- [ ] CSRF: `flask-wtf` для POST-форм

---

## Порядок и оценка

| Этап | Оценка | Риск | Зависимости |
|---|---|---|---|
| 0 — Срочные правки | 1ч | низкий | — |
| 1 — Blueprints | 4-6ч | средний (много правок шаблонов на `url_for`) | 0 |
| 2 — Discogs пакет | 3-4ч | низкий | — |
| 3 — Унификация задач | 3-4ч | средний (миграция БД) | 5 (BackgroundJob) |
| 4 — wishlist N+1 | 2ч | низкий | 1, 3 |
| 5 — БД | 2-3ч | высокий (миграции с данными) | — |
| 6 — Stats оптимизация | 3ч | низкий | 5 |
| 7 — Frontend build | 4-5ч | средний (визуальные регрессии) | — |
| 8 — Качество | постоянный | — | все |

**Рекомендуемый порядок:** 0 → 5 → 2 → 3 → 1 → 4 → 6 → 7 → 8.

> Этап 5 раньше 1, потому что blueprint'ы будут зависеть от `BackgroundJob`. Этап 2 раньше 3, потому что huey-таска wantlist пойдёт в новый sync-модуль.

---

# UX/UI анализ

## Сильные стороны

| # | Что |
|---|---|
| U1 | **Целостная dark-premium эстетика**: единая палитра (violet/cyan/pink/green/yellow), gradient-text заголовки, glow-карточки, `backdrop-blur-xl` navbar — выглядит современно. |
| U2 | **Performance-aware изображения**: `loading="lazy"` + `fetchpriority="high"` для первых 10 обложек на playlist-grid (`playlist_detail.html:89`). |
| U3 | **Прогресс фоновых задач** реально показан пользователю: polling `/api/.../sync-status`, прогресс-бар с градиентом, правильно отображает `searching/done/error` — рестарт страницы во время sync не ломает UX. |
| U4 | **Theme toggle** с persistent localStorage, no FOUC (восстановление до paint в IIFE). |
| U5 | **Staggered AOS-анимации** (`data-aos-delay="{{ loop.index0 % 5 * 50 }}"`) — приятный entrance grid'ов. |
| U6 | **Skeleton + custom scrollbar** + `tabular-nums` для чисел в bars — детали полировки. |
| U7 | **Карусель вариантов релиза** (`_carousel.js`) для master groups в wishlist — нестандартный паттерн, обогащает страницу. |
| U8 | **Динамическая палитра обложек** на /stats и /wishlist — уникальная фича, выделяет приложение. |
| U9 | **Responsive grid breakpoints** во всех списках: `grid-cols-2 sm:3 md:4 lg:5`. |

## Слабые стороны

### 🔴 Critical (блокирующие)

| # | Проблема | Где |
|---|---|---|
| UX1 | **Stats-страница рендерится синхронно** после полной синхронизации коллекции + цен + стран + анализа цветов обложек. Для коллекций 1000+ это **минуты ожидания пустого экрана** без skeleton/progress. Пользователь думает что сайт сломался. | `app.py:158-295` |
| UX2 | **Year dropdown** на главной хардкодит `range(2026, 2022, -1)` — только 4 последних года, **исторические годы недоступны**. Пользователь с коллекцией 2015-2020 не может посмотреть. | `templates/index.html:35` |
| UX3 | **`year=0` = "All time"** — магическое число в URL без семантики. Закладки `/stats/user/0` нечитаемы. | `app.py`, `index.html` |
| UX4 | **Refresh button без подтверждения** (`/refresh/<u>/<y>`) — кликнул случайно → принудительный re-fetch, иногда минуты. Иконка/цвет такие же как обычная навигация. | `templates/stats.html:48-54` |
| UX5 | **Wishlist nav-link на главной** ведёт через `prompt()` JS — на мобильном жёстко прерывает, не интегрировано с темой, нет автокомплита. | `templates/base.html:57-58,153-156` |

### 🟠 High (значимые регрессии)

| # | Проблема | Где |
|---|---|---|
| UX6 | **Stats-страница 16 секций без TOC/sticky-nav** — пользователь скроллит ~5 экранов вертикально, не понимая что впереди и где сейчас. | `templates/stats.html` |
| UX7 | **Hero `text-[10rem]`** на стат-странице — на мобильном overflow и обрезается. `8rem` на `sm:` всё ещё крупно. | `stats.html:11` |
| UX8 | **"Самый редкий релиз"** — `community_have` это "у скольких юзеров есть в коллекции". Низкое значение — не "редкость", а "малопопулярность". Ярлык вводит в заблуждение. | `stats_calculator.py:246`, `stats.html:312` |
| UX9 | **Heatmap-календарь активности и word-cloud артистов вычисляются** (`heatmap_data`, `artist_cloud_data` в `stats_calculator.py:309-317`) **но нигде не отображаются**. Мёртвый код / упущенная возможность. | `stats_calculator.py`, `stats.html` |
| UX10 | **Carousel/grid-нав без свайпа на тач** — `prev/next` кнопки видимы только на `group-hover` (невидимы на мобиле); albums-by-month carousel без `<-` `->` keyboard. | `wishlist.html`, `stats.html:447-457` |
| UX11 | **Sort-buttons в /wishlist** мутируют свой `textContent` для стрелки `↑/↓` — при следующей перекладке стрелка попадает в `dataset.textContent` или ломает i18n; **на мобиле 4 кнопки + label выходят за viewport** (нет horizontal scroll). | `wishlist.html:296-298` |
| UX12 | **Search filter — только клиентский DOM**: для wishlist 1000+ items нет virtual scrolling, нет дебаунса видимости, скрытие через `style.display = 'none'` оставляет все ноды в дереве (lag на мобиле). | `wishlist.html:253-267` |
| UX13 | **CLS (cumulative layout shift)**: `<img>` без `width`/`height` атрибутов на стат-странице (60+ штук) + цветовая палитра в /wishlist подгружается async и появляется через 500-2000ms. | `stats.html`, `wishlist.html` |
| UX14 | **Связь между разделами потеряна**: с `/wishlist/<u>` нельзя перейти к `/stats/<u>` того же юзера и наоборот — нет персонального меню/sidebar. | navbar |
| UX15 | **`/playlists` не имеет фильтров/поиска**, при 20+ плейлистах превращается в стену карточек. | `templates/playlists.html` |
| UX16 | **Refresh = full page reload** — не показывает что обновляется. Нет partial-sync с diff. | все страницы |

### 🟡 Medium (полировка)

| # | Проблема | Где |
|---|---|---|
| UX17 | **Hero на разных страницах**: index — большие h1 формой посередине; stats — гигантский год; wishlist — username gradient; playlist_detail — image+meta horizontal. **5 разных паттернов** — нет узнаваемой системы. | hero блоки |
| UX18 | **"Master vs No Master" разделение в wishlist** — техническая абстракция, неочевидна пользователю. Не объяснено что значит. | `wishlist.html:88,139` |
| UX19 | **Цвет всегда `$`** — формат валюты захардкожен, не учитывает локаль. | `stats.html:367` |
| UX20 | **Даты `%d.%m.%Y`** — европейский формат, для en-locale привычнее `Mar 15, 2024`. | `stats_calculator.py:85,86,242,243` |
| UX21 | **Палитра цветов в /stats** — без подписи "доминирующие цвета обложек". Без копирования hex по клику. | `stats.html:418-431` |
| UX22 | **Decade chart** использует alpha-интенсивность для подсвечивания топа — на маленьких bars нечитаемо (исчезает в фон). | `stats.html:651-654` |
| UX23 | **`monthly_releases` cover columns**: показывают max 3 обложки, но `count` под ними может быть 30 — визуальный диссонанс (видно 3, написано 30). | `stats.html:158-179` |
| UX24 | **Кнопка primary submit** на главной (`btn_show_stats`) — `bg-white/10` (полупрозрачная) — **на тёмном фоне почти не отличается от secondary "Wishlist"**. Нет primary CTA. | `index.html:42` |
| UX25 | **Form `action="/stats" method="get"`** + `e.preventDefault()` + `window.location.href` — `action` бесполезен, может ломать browser autofill / submit на Enter в Safari. | `index.html:17,57-63` |
| UX26 | **Нет sharing** — стат-страница "Year-in-Music" типа Spotify Wrapped, но нет кнопки "Поделиться картинкой/ссылкой". Огромная упущенная возможность retention/виральности. | `stats.html` |
| UX27 | **Empty states**: при 0 элементах часто `flash + redirect` вместо красивой картинки/CTA. Нет страницы "Подключите Spotify-плейлист чтобы начать". | `app.py:175-195`, etc. |
| UX28 | **Toggle "hide no vinyl"** в playlist_detail — preference не сохраняется в localStorage, при reload сбрасывается. | `playlist_detail.html:124-129` |
| UX29 | **Footer пустой** — нет ссылок на About/GitHub/Privacy/Discogs API attribution. Нелепый блок на каждой странице. | `base.html:114-120` |
| UX30 | **Refresh button цвет амбер** среди violet/cyan/pink — выпадает из палитры без особой причины. | `stats.html:49`, `wishlist.html:33` |

### ♿ Accessibility

| # | Проблема | Где |
|---|---|---|
| A1 | **Carousel-кнопки без `aria-label`** — screen reader озвучивает только SVG-стрелку. | `wishlist.html`, `_carousel.js` |
| A2 | **Theme-toggle `aria-label="Toggle theme"`** не меняется в зависимости от состояния (должно быть "Switch to light/dark"). | `base.html:71` |
| A3 | **Прогресс-бары без `role="progressbar"` + `aria-valuenow/min/max`** — невидимы для screen readers. | `wishlist.html:23`, `playlist_detail.html:60` |
| A4 | **Sort-buttons без `aria-pressed`** для активного состояния — нет семантики toggle. | `wishlist.html:57-72` |
| A5 | **Search input без `<label>`** — только placeholder + visually-hidden SVG. | `wishlist.html:52-53` |
| A6 | **Контраст**: `dark:text-slate-500` на `dark:bg-surface (#0a0a0f)` ≈ **3.9:1** — ниже WCAG AA (4.5). Использовано **массово** для подписей "uppercase tracking-wider". | повсеместно |
| A7 | **Hover-only carousel arrows** (`opacity-0 group-hover:opacity-100`) — недоступны клавиатурой и тач-юзерам. | `wishlist.html:106-113` |
| A8 | **Форм submit без `aria-busy`** во время загрузки — пользователь не знает что произошло. | `index.html`, `playlists.html` |
| A9 | **Нет skip-to-content link** перед navbar. | `base.html` |
| A10 | **`<button onclick="...">` inline-handlers** — не focus-visible, не клавиатурой полно. (Tailwind дефолт ring срабатывает только на input/button.) | `wishlist.html`, `playlist_detail.html` |
| A11 | **`gradient-text` через `bg-clip-text`** — некоторые screen readers пропускают; нет `aria-label` на h1 как fallback. | `base.html:53`, `wishlist.html:9` |
| A12 | **Нет focus styles** на карточках-ссылках (`<a class="album-card">`) — клавиатурная навигация невидима. | wishlist/playlists grids |

### 📱 Mobile

| # | Проблема | Где |
|---|---|---|
| M1 | **Hero `text-[8rem]` на sm:`** уже не помещается — нужен `clamp(3rem, 12vw, 8rem)`. | `stats.html:11` |
| M2 | **Album-by-month bars `flex-1 min-w-0`** на iPhone SE: каждая колонка = 24px шириной, обложки нечитаемы. | `stats.html:157-179` |
| M3 | **Sort buttons (×4) + label** на мобильном wrap криво — нужен horizontal scroll или dropdown. | `wishlist.html:55-73` |
| M4 | **Carousel arrows 28×28px** — меньше Apple HIG минимума 44×44 для tap target. | `_carousel.js`/wishlist |
| M5 | **Navbar 64px** + sticky → на мобиле hero на /index теряет 12% viewport-height. | `base.html:52` |
| M6 | **`promptWishlist()`** native `prompt()` диалог — на iOS Safari открывает огромный modal, обрывает flow. | `base.html:153-156` |
| M7 | **Цветовая палитра `w-16 h-16 sm:w-20 sm:h-20`** — на мобиле помещается ~5 цветов в строку, остальное переносится без разделителя. | `stats.html:418-431` |

### 🔌 Performance UX

| # | Проблема | Где |
|---|---|---|
| P1 | **Tailwind Play CDN** загружает **~3MB JS** blocking — first paint >2s на 3G. | `base.html:9` |
| P2 | **Inline Chart.js bootstrap** ~280 строк JS в каждом stats-page — `script-src 'unsafe-inline'` + большой HTML. | `stats.html:481-762` |
| P3 | **AOS init глобально** — наблюдение всех `data-aos` элементов, на длинной /stats странице с 60+ обложками лагает scroll на старых девайсах. | `base.html:126` |
| P4 | **`fetch('/api/wishlist/<u>/colors')`** в /wishlist скачивает **все cover-bytes на сервере**, анализирует Pillow и возвращает hex — занимает 5-30s, всё это время "Палитра" hidden. Нет skeleton. | `wishlist.html:226-250` |
| P5 | **JS-ошибки тихо игнорируются** (`.catch(() => {})`) — fetch упал → polling зависает навсегда без сообщения. | `wishlist.html:221`, `playlist_detail.html:174` |

---

## План UX/UI улучшений

### Этап U1. Критические UX-фиксы (1-2 коммита)
- [ ] **UX1**: stats-страница → асинхронный pattern. GET рендерит skeleton, JS поллит `/api/stats/<u>/<y>/status` пока huey-таска работает
- [ ] **UX2**: years dropdown собирать из `UserRelease.year_added` (после первого sync) или дать `text input` 1900-2030
- [ ] **UX3**: `year=0` → роут `/stats/<u>/all` или query-param `?period=all-time`
- [ ] **UX4**: Refresh button → confirm-modal "Это займёт несколько минут, продолжить?" + кнопка undo
- [ ] **UX5**: убрать `prompt()` — навбар "Wishlist" ведёт на отдельную страницу с form + история юзеров (localStorage)

### Этап U2. Навигация и IA (1 коммит)
- [ ] **UX6**: на /stats добавить sticky TOC справа (desktop) / dropdown jump-to (mobile) для 16 секций
- [ ] **UX14**: персонализированный sub-navbar "username's Music: Stats / Wishlist / Playlists" на любой странице юзера
- [ ] **UX15**: /playlists → search/filter, sort by date/tracks
- [ ] **UX27**: empty states с иллюстрацией и primary CTA для /wishlist, /playlists, /stats без данных
- [ ] **UX29**: footer с links: GitHub repo, Discogs API attribution, About

### Этап U3. Информационная архитектура и контент (1-2 коммита)
- [ ] **UX8**: переименовать "Самый редкий" → "Малопопулярный в Discogs" + объяснение метрики
- [ ] **UX9**: подключить heatmap календарь активности (есть данные!) и artist word cloud
- [ ] **UX17**: design system для hero — единый компонент `_hero.html` с slots (eyebrow, title, meta, actions)
- [ ] **UX18**: подсказка "что такое мастер-релиз" на /wishlist (info-tooltip)
- [ ] **UX21**: палитра цветов с copy-on-click, показ source-обложек в hover
- [ ] **UX26**: добавить кнопку "Share" на /stats — генерация PNG (canvas → blob → download) + OG-теги для preview

### Этап U4. Mobile + Accessibility (2 коммита)
- [ ] **A1-A12**: aria-labels, role=progressbar, контрастные подписи (`text-slate-400` минимум вместо `slate-500`), focus-visible стили на карточках, skip-to-content link
- [ ] **M1-M7**: `clamp()` для hero, dropdown-фильтр на мобиле для sort-buttons, increase tap-targets, заменить `prompt()`
- [ ] **UX10**: tap/swipe для каруселей (touch events) + keyboard arrows
- [ ] **UX11**: фикс sort-buttons (отдельный span для стрелки, `aria-sort`)
- [ ] **UX13**: явные `width`/`height` на `<img>` (брать из API: covers Discogs обычно 600×600)

### Этап U5. Performance (Этап 7 рефакторинга закроет часть)
- [ ] **P1**: Tailwind в build (см. этап 7 рефакторинга)
- [ ] **P2**: вынести Chart.js bootstrap в `static/js/stats-charts.js`, передавать `JSON.parse(document.getElementById('stats-data').textContent)`
- [ ] **P5**: глобальный fetch-wrapper с error handling + toast-уведомлениями
- [ ] **P3**: AOS только на above-the-fold секции, ниже — без анимаций или IntersectionObserver
- [ ] **P4**: палитра /wishlist считается в huey-таске, кешируется

### Этап U6. Микровзаимодействия (полировка)
- [ ] **UX19/UX20**: i18n форматы валют и дат (`Intl.NumberFormat`, `Intl.DateTimeFormat`)
- [ ] **UX22/UX23/UX30**: design tokens для палитры — единая роль для каждого цвета (violet=primary, cyan=info, amber=warning, red=danger, green=success), не мешать роли
- [ ] **UX28**: localStorage для toggle-preferences (hide no-vinyl, sort-order)
- [ ] **UX24**: primary CTA с violet→cyan gradient, secondary — outlined

### Оценка
| Этап | Оценка | Зависимости |
|---|---|---|
| U1 — критичные | 4-6ч | требует Этап 3+5 рефакторинга (BackgroundJob) |
| U2 — навигация/IA | 3ч | — |
| U3 — контент | 4ч | — |
| U4 — Mobile/A11y | 4-5ч | — |
| U5 — Performance | 3ч | пересекается с этапом 7 рефакторинга |
| U6 — полировка | 2-3ч | — |
