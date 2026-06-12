# Дизайн: переход на single-user витрину

Дата: 2026-06-12
Статус: утверждён к реализации

## Цель

Превратить мультипользовательское приложение Discogs Year Stats в личную витрину
под одного владельца. Убрать форму ввода username и год; имя владельца задаётся
константой в конфиге. Приложение становится «портфолио коллекции» с навигацией из
четырёх вкладок.

## Что НЕ делаем (non-goals)

- Аутентификация/мультиаккаунтность — наоборот, выпиливаем.
- Редизайн дизайн-системы (цвета, шрифты, карточки) — остаётся как есть (dark premium).
- Изменение логики `StatsCalculator`, `discogs_api`, `spotify_api`, моделей БД.
- Пагинация витрины — пока YAGNI (см. «Производительность»).
- `/compare` — прячем (роут и шаблон остаются, но без ссылки в навигации).

## Конфигурация владельца

- `config.py`: новая константа `OWNER_USERNAME = "<твой_discogs_handle>"`.
  (config.py в списке DO NOT TOUCH — правка разрешена явной просьбой пользователя.)
- `app.py`: context-processor инжектит `owner = Config.OWNER_USERNAME` в Jinja
  (рядом с уже существующим `current_year`), чтобы шаблоны не зависели от URL-параметра.
- Все роуты берут владельца из `app.config["OWNER_USERNAME"]`, а не из пути.

## Карта роутов

| Сейчас | Станет | Шаблон | Примечание |
|---|---|---|---|
| `/` (форма) | `/` — витрина | `index.html` (переписан) | новый контент |
| — | `/years` — список лет | `years.html` (новый) | |
| `/stats/<username>/<int:year>` | `/year/<int:year>` | `stats.html` | логика без изменений |
| `/refresh/<username>/<int:year>` | `/year/<int:year>/refresh` | — | redirect на `/year/<year>` |
| `/wishlist/<username>` | `/wishlist` | `wishlist.html` | |
| `/wishlist/<username>/master/<int:master_id>` | `/wishlist/master/<int:master_id>` | `wishlist_master.html` | |
| `/wishlist/<username>/label/<label_name>` | `/wishlist/label/<label_name>` | `label_releases.html` | |
| `/api/wishlist/<username>/sync-status` | `/api/wishlist/sync-status` | — | |
| `/api/wishlist/<username>/data` | `/api/wishlist/data` | — | |
| `/api/wishlist/<username>/colors` | `/api/wishlist/colors` | — | |
| `/compare/<username>` | `/compare` | `compare.html` | без ссылки в навбаре |
| `/api/release/<int:discogs_id>/images` | без изменений | — | по discogs_id |
| `/playlists`, `/playlists/<id>`, `/playlists/<id>/albums/<master_id>`, `/playlists/<id>/label/<label_name>`, `/api/playlists/<id>/...` | без изменений | — | плейлисты не были username-scoped |

## Навигация (base.html)

Навбар: **Главная · Итоги года · Wishlist · Плейлисты** + переключатель языка + тогл темы.
Все ссылки через `url_for` (чистые URL). `/compare` не линкуется.

## Страница 1: главная-витрина (`/`)

**Данные:**
1. `sync_collection(OWNER_USERNAME)` (кеш в БД, rate-limited).
2. Все `UserRelease` владельца за всё время, сортировка `date_added desc` (новые сверху).
3. Счётчики из `StatsCalculator(releases).get_all_stats()`.
4. Обложки через `get_cached_cover_url()` (кеш на диске).

**Лейаут:**
- Герой-шапка: строка из 3 счётчиков-карточек — **Пластинок · Артистов · Жанров**.
- Крупная сетка обложек всей коллекции (`cover-grid`), `loading="lazy"`,
  ховер-тултип «Артист — Альбом».
- Клик по обложке → ленивые изображения релиза (`/api/release/<id>/images`) либо
  ссылка на Discogs (как в текущих шаблонах).
- Без графиков/хитмапов — они живут в «Итогах года».

**Производительность:** обложки кешируются на диск, рендерим все с нативным lazy-load.
Если коллекция > ~300 — добавим пагинацию через существующий `_pagination.html`
(в этой итерации не делаем).

## Страница 2: итоги года (`/years` + `/year/<year>`)

**`/years` → `years.html` (новый):**
- Карточки по каждому году из `year_added` владельца, сортировка по убыванию.
- На карточке: год, число пластинок за год, 3–4 обложки-превью, ссылка на `/year/<year>`.
- Отдельная карточка «Всё время» → `/year/0`.

**`/year/<int:year>` → `stats.html` (существующий):**
- Полный дашборд (графики, хитмапы, палитры). `year=0` = всё время.
- Внутренняя логика (`sync_collection`, цены, страны, `StatsCalculator`,
  доминирующие цвета) не меняется — меняется только сигнатура роута (owner из config).

## Страница 3: Wishlist (`/wishlist`)

Существующий флоу без изменений по сути: фоновая синхронизация wantlist, опрос
`/api/wishlist/sync-status`, данные из `/api/wishlist/data`, цвета из
`/api/wishlist/colors`. Меняются только URL (убран `<username>`) и ссылки в шаблонах
(`wishlist.html`, `wishlist_master.html`, `label_releases.html`).

## Страница 4: Плейлисты (`/playlists`)

Без изменений — плейлисты глобальные, не были привязаны к username.

## i18n

Новые ключи (ru/en) в `translations/{ru,en}.json`:
- `nav_home`, `nav_years`
- метки счётчиков витрины: `stat_records`, `stat_artists`, `stat_genres`
- строки страницы лет: заголовок, «Всё время», «N пластинок»

Старые ключи формы (`btn_show_stats`, `label_username`, `label_year`, `placeholder_username`,
`hero_*`, `option_*`, `alert_enter_username`) становятся неиспользуемыми — удаляем заодно.

## Изменения в шаблонах

- `index.html` — полностью переписан под витрину (удаляется форма и её JS).
- `base.html` — навбар: 4 вкладки через `url_for`, убрана зависимость от `username`.
- `years.html` — новый.
- `wishlist.html`, `wishlist_master.html`, `label_releases.html`, `stats.html`,
  `playlist_*.html`, `compare.html` — заменить username-зависимые ссылки и fetch-URL
  в JS на чистые (`owner` из контекста или просто фиксированные пути).

## Тестирование

- `tests/test_api.py` / `tests/test_stats.py` — обновить под новые сигнатуры роутов.
- Добавить проверки:
  - `/` отдаёт 200 и содержит счётчики + сетку обложек.
  - `/years` отдаёт 200 и карточки лет.
  - `/year/<year>` рендерит дашборд (как раньше `/stats/.../year`).
  - `/wishlist` отдаёт 200.
- `ruff check . && ruff format .` — чисто.

## Открытые вопросы

- `OWNER_USERNAME` — конкретное значение подставит пользователь при реализации
  (в spec — плейсхолдер).
