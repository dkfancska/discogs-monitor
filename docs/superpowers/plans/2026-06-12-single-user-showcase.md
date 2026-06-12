# Single-user витрина + cron-синхронизация — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Превратить мультипользовательское Flask-приложение в личную витрину одного владельца (Discogs-handle в config), убрать форму ввода и `<username>` из URL, а всю синхронизацию данных вынести в последовательный cron-pipeline (`flask sync-all`), чтобы страницы только читали кеш.

**Architecture:** Владелец задаётся константой `Config.OWNER_USERNAME`, инжектится в Jinja как `owner`. Новый модуль `sync_service.run_full_sync(app)` выполняет шаги синка строго по очереди (collection → wantlist → prices → countries → covers/colors) и пишет отметки `last_synced`/`sync_status` в `CachedResult` (username `__sync__`). Команда `flask sync-all` и huey-таска `trigger_full_sync` (ручная кнопка) переиспользуют одну функцию. Роуты теряют `<username>`, читают `owner` из config и больше не синкают при запросе.

**Tech Stack:** Python 3.11, Flask 3.1, Flask-SQLAlchemy, Huey (SqliteHuey), pytest, Jinja2, Tailwind CDN.

**Spec:** `docs/superpowers/specs/2026-06-12-single-user-showcase-design.md`

---

## Соглашения

- Запуск тестов: `pytest tests/ -v`
- Линт перед каждым коммитом: `ruff check . && ruff format .`
- Имена роутов (для `url_for`): `index` (`/`), `years` (`/years`), `year_stats` (`/year/<int:year>`), `wishlist` (`/wishlist`), `wishlist_master`, `wishlist_label`, `wishlist_data`, `wishlist_colors`, `compare` (`/compare`), `sync_start` (`/api/sync` POST), `sync_status` (`/api/sync/status` GET).
- Удаляются роуты: `stats`, `refresh`, `wishlist_sync_status`.
- `OWNER_USERNAME` — плейсхолдер `"CHANGE_ME"`; реальный handle подставит пользователь.

---

## Файловая структура

| Файл | Действие | Ответственность |
|---|---|---|
| `config.py` | modify | `OWNER_USERNAME` |
| `sync_service.py` | create | `run_full_sync` + статус-хелперы |
| `app.py` | modify | CLI `sync-all`, рефактор роутов, инжект `owner`/`last_synced`, skip-worker-в-тестах |
| `tasks.py` | modify | huey-таска `trigger_full_sync` |
| `tests/conftest.py` | create | app/client фикстуры + сид-хелперы |
| `tests/test_sync_service.py` | create | тесты pipeline |
| `tests/test_routes.py` | create | тесты роутов |
| `translations/ru.json`, `en.json` | modify | i18n-ключи |
| `templates/base.html` | modify | навбар: 4 вкладки + синк |
| `templates/index.html` | rewrite | витрина |
| `templates/years.html` | create | список лет |
| `templates/stats.html`, `wishlist.html`, `wishlist_master.html`, `compare.html` | modify | чистые ссылки |

---

## Task 1: Config — OWNER_USERNAME + skip huey-воркера в тестах

**Files:**
- Modify: `config.py`
- Modify: `app.py:84-131` (create_app), `app.py:92-114` (context-processor)
- Test: `tests/conftest.py`, `tests/test_routes.py`

- [ ] **Step 1: Создать `tests/conftest.py` с фикстурами**

```python
"""Фикстуры pytest: приложение, клиент, сид коллекции/wantlist."""

from datetime import datetime

import pytest

from config import Config


class _TestConfig(Config):
    TESTING = True
    OWNER_USERNAME = "testowner"


@pytest.fixture
def app(tmp_path):
    from app import create_app
    from models import db

    _TestConfig.SQLALCHEMY_DATABASE_URI = f"sqlite:///{tmp_path}/test.db"
    application = create_app(_TestConfig)
    with application.app_context():
        db.create_all()
    yield application


@pytest.fixture
def client(app):
    return app.test_client()


def seed_release(
    *,
    discogs_id,
    title="Album",
    artist="Artist",
    year_added=2024,
    month=6,
    day_of_week=5,
    release_year=2000,
    genres='["Rock"]',
    label="Label",
    country="US",
    cover_url="https://example.com/c.jpg",
    owner="testowner",
    master_year=None,
):
    """Создаёт MasterRelease+Release+UserRelease для owner. Вызывать внутри app_context."""
    from models import MasterRelease, Release, UserRelease, db

    master = MasterRelease(
        discogs_master_id=discogs_id + 100000,
        title=title,
        artist=artist,
        year=master_year,
    )
    db.session.add(master)
    db.session.flush()
    release = Release(
        discogs_id=discogs_id,
        title=title,
        artist=artist,
        release_year=release_year,
        genres=genres,
        label=label,
        format_type="Vinyl",
        country=country,
        community_have=100,
        cover_url=cover_url,
        master_release_id=master.id,
    )
    db.session.add(release)
    db.session.flush()
    ur = UserRelease(
        username=owner,
        release_id=release.id,
        date_added=datetime(year_added, month, 15),
        year_added=year_added,
        month_added=month,
        day_of_week_added=day_of_week,
    )
    db.session.add(ur)
    db.session.commit()
    return release


def seed_wantlist(*, discogs_id, title="Want", artist="WantArtist", owner="testowner"):
    """Создаёт Release+WantlistItem для owner. Вызывать внутри app_context."""
    from models import Release, WantlistItem, db

    release = Release(
        discogs_id=discogs_id,
        title=title,
        artist=artist,
        cover_url="https://example.com/w.jpg",
        genres='["Jazz"]',
        label="WL",
    )
    db.session.add(release)
    db.session.flush()
    wi = WantlistItem(
        username=owner,
        release_id=release.id,
        date_added=datetime(2024, 1, 1),
    )
    db.session.add(wi)
    db.session.commit()
    return wi
```

- [ ] **Step 2: Написать падающий тест на config + skip-воркера**

Добавить в новый файл `tests/test_routes.py`:

```python
"""Тесты роутов single-user витрины."""

from tests.conftest import seed_release, seed_wantlist


def test_owner_in_config(app):
    assert app.config["OWNER_USERNAME"] == "testowner"


def test_index_empty_state(client):
    """Пустой кеш → empty-state с подсказкой про синхронизацию."""
    resp = client.get("/")
    assert resp.status_code == 200
```

- [ ] **Step 3: Запустить — убедиться что падает**

Run: `pytest tests/test_routes.py -v`
Expected: FAIL — `create_app` форкает huey-воркер (или `/` ещё форма), и/или TESTING не отключает воркер.

- [ ] **Step 4: В `config.py` добавить константу**

После блока Spotify (строка 46), перед `# Кеширование`:

```python
    # Владелец витрины — единственный пользователь Discogs.
    # Подставь свой Discogs-handle вместо CHANGE_ME.
    OWNER_USERNAME = "CHANGE_ME"
```

- [ ] **Step 5: В `app.py` не стартовать воркер в тестах**

Заменить строку 128 `_start_huey_worker()` на:

```python
    if not app.config.get("TESTING"):
        _start_huey_worker()
```

- [ ] **Step 6: В `app.py` инжектить `owner` и `last_synced` в контекст**

Заменить тело context-processor `inject_translator` (строки 92-114). Новый возврат:

```python
        return {
            "_": _,
            "current_lang": lang,
            "current_year": _dt.now().year,
            "owner": app.config.get("OWNER_USERNAME", ""),
            "last_synced": _get_last_synced_human(),
        }
```

И добавить модульную функцию `_get_last_synced_human` сразу после `_t` (после строки 160):

```python
def _get_last_synced_human():
    """Человекочитаемое 'N назад' из CachedResult(__sync__/last_synced) или None."""
    from datetime import datetime, timezone

    from models import CachedResult

    rec = CachedResult.query.filter_by(username="__sync__", year=0, key="last_synced").first()
    if not rec:
        return None
    try:
        ts = datetime.fromisoformat(rec.value)
    except ValueError:
        return None
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=timezone.utc)
    delta = datetime.now(timezone.utc) - ts
    mins = int(delta.total_seconds() // 60)
    if mins < 1:
        return "только что"
    if mins < 60:
        return f"{mins} мин назад"
    hours = mins // 60
    if hours < 24:
        return f"{hours} ч назад"
    return f"{hours // 24} дн назад"
```

Note: context-processor выполняется на каждый запрос, включая страницы ошибок. `_get_last_synced_human` обращается к БД — оборачиваем вызов в try в самом процессоре, чтобы ошибка БД не ломала рендер. Заменить строку `"last_synced": _get_last_synced_human(),` на безопасный вызов:

```python
        try:
            _ls = _get_last_synced_human()
        except Exception:
            _ls = None
        return {
            "_": _,
            "current_lang": lang,
            "current_year": _dt.now().year,
            "owner": app.config.get("OWNER_USERNAME", ""),
            "last_synced": _ls,
        }
```

- [ ] **Step 7: Запустить тест `test_owner_in_config`**

Run: `pytest tests/test_routes.py::test_owner_in_config -v`
Expected: PASS. (`test_index_empty_state` пока может падать — `/` обновим в Task 7.)

- [ ] **Step 8: Commit**

```bash
git add config.py app.py tests/conftest.py tests/test_routes.py
git commit -m "feat(config): OWNER_USERNAME + инжект owner/last_synced, skip huey в тестах"
```

---

## Task 2: sync_service — последовательный pipeline

**Files:**
- Create: `sync_service.py`
- Test: `tests/test_sync_service.py`

- [ ] **Step 1: Написать падающий тест**

`tests/test_sync_service.py`:

```python
"""Тесты последовательного pipeline синхронизации."""

import json
from unittest.mock import patch

from tests.conftest import seed_release


def test_run_full_sync_order_and_status(app):
    """Шаги вызываются по порядку; пишутся last_synced и sync_status=done."""
    import sync_service
    from models import CachedResult

    calls = []

    with (
        patch.object(sync_service, "_step_collection", lambda owner: calls.append("collection")),
        patch.object(sync_service, "_step_wantlist", lambda owner: calls.append("wantlist")),
        patch.object(sync_service, "_step_prices", lambda owner: calls.append("prices")),
        patch.object(sync_service, "_step_countries", lambda owner: calls.append("countries")),
        patch.object(sync_service, "_step_covers_colors", lambda owner: calls.append("covers")),
    ):
        sync_service.run_full_sync(app)

    assert calls == ["collection", "wantlist", "prices", "countries", "covers"]

    with app.app_context():
        last = CachedResult.query.filter_by(
            username="__sync__", year=0, key="last_synced"
        ).first()
        status = CachedResult.query.filter_by(
            username="__sync__", year=0, key="sync_status"
        ).first()
        assert last is not None
        assert json.loads(status.value)["state"] == "done"


def test_run_full_sync_step_error_does_not_abort(app):
    """Падение одного шага не валит остальные; финальный статус done."""
    import sync_service
    from models import CachedResult

    calls = []

    def boom(owner):
        raise RuntimeError("API down")

    with (
        patch.object(sync_service, "_step_collection", boom),
        patch.object(sync_service, "_step_wantlist", lambda owner: calls.append("wantlist")),
        patch.object(sync_service, "_step_prices", lambda owner: calls.append("prices")),
        patch.object(sync_service, "_step_countries", lambda owner: calls.append("countries")),
        patch.object(sync_service, "_step_covers_colors", lambda owner: calls.append("covers")),
    ):
        sync_service.run_full_sync(app)

    assert calls == ["wantlist", "prices", "countries", "covers"]
    with app.app_context():
        status = CachedResult.query.filter_by(
            username="__sync__", year=0, key="sync_status"
        ).first()
        assert json.loads(status.value)["state"] == "done"


def test_run_full_sync_guard_skips_when_running(app):
    """Если sync_status=running и свежий — повторный запуск пропускается."""
    import sync_service

    with app.app_context():
        sync_service._set_status(app, "running", "collection")

    called = []
    with patch.object(sync_service, "_step_collection", lambda owner: called.append("c")):
        sync_service.run_full_sync(app)
    assert called == []
```

- [ ] **Step 2: Запустить — убедиться что падает**

Run: `pytest tests/test_sync_service.py -v`
Expected: FAIL — `No module named 'sync_service'`.

- [ ] **Step 3: Создать `sync_service.py`**

```python
"""Последовательный pipeline синхронизации данных владельца (cron + ручной запуск).

Шаги идут строго по очереди — без потоков, чтобы не упираться в rate-limit Discogs.
Статус и время последнего синка пишутся в CachedResult (username="__sync__", year=0).
"""

import json
import logging
from datetime import datetime, timezone

logger = logging.getLogger(__name__)

_SYNC_USERNAME = "__sync__"
_SYNC_YEAR = 0
_STATUS_KEY = "sync_status"
_LAST_KEY = "last_synced"
_STALE_SECONDS = 1800  # 30 мин — после этого "running" считается зависшим


def _upsert(key, value):
    from models import CachedResult, db

    rec = CachedResult.query.filter_by(
        username=_SYNC_USERNAME, year=_SYNC_YEAR, key=key
    ).first()
    if rec:
        rec.value = value
    else:
        db.session.add(
            CachedResult(username=_SYNC_USERNAME, year=_SYNC_YEAR, key=key, value=value)
        )
    db.session.commit()


def _set_status(app, state, step):
    """Записать состояние синка. Вызывать внутри app_context."""
    _upsert(
        _STATUS_KEY,
        json.dumps({"state": state, "step": step, "ts": datetime.now(timezone.utc).isoformat()}),
    )


def get_status():
    """Текущее состояние синка для API. Вызывать внутри app_context."""
    from models import CachedResult

    rec = CachedResult.query.filter_by(
        username=_SYNC_USERNAME, year=_SYNC_YEAR, key=_STATUS_KEY
    ).first()
    return json.loads(rec.value) if rec else {"state": "idle", "step": None}


def _is_running_fresh():
    """True, если синк уже идёт и не протух (guard от наложения)."""
    status = get_status()
    if status.get("state") != "running":
        return False
    try:
        ts = datetime.fromisoformat(status["ts"])
    except (ValueError, KeyError):
        return False
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=timezone.utc)
    return (datetime.now(timezone.utc) - ts).total_seconds() < _STALE_SECONDS


def run_full_sync(app):
    """Полный последовательный синк коллекции/wantlist/цен/стран/обложек.

    Идемпотентно по guard'у: если синк уже идёт — выходит.
    """
    with app.app_context():
        if _is_running_fresh():
            logger.info("Синк уже идёт — пропускаем повторный запуск")
            return

        owner = app.config["OWNER_USERNAME"]
        _set_status(app, "running", "start")

        steps = (
            ("collection", _step_collection),
            ("wantlist", _step_wantlist),
            ("prices", _step_prices),
            ("countries", _step_countries),
            ("covers_colors", _step_covers_colors),
        )
        for name, fn in steps:
            _set_status(app, "running", name)
            try:
                fn(owner)
            except Exception:
                logger.exception("Шаг синка '%s' завершился с ошибкой", name)

        _upsert(_LAST_KEY, datetime.now(timezone.utc).isoformat())
        _set_status(app, "done", "done")
        logger.info("Полный синк завершён")


def _step_collection(owner):
    from discogs_api import sync_collection

    sync_collection(owner, force_refresh=True)


def _step_wantlist(owner):
    from discogs_api import sync_wantlist

    sync_wantlist(owner, force_refresh=True)


def _step_prices(owner):
    from discogs_api import fetch_prices
    from models import UserRelease

    releases = UserRelease.query.filter_by(username=owner).all()
    if releases:
        fetch_prices(releases, limit=len(releases))


def _step_countries(owner):
    from discogs_api import sync_countries
    from models import UserRelease

    releases = UserRelease.query.filter_by(username=owner).all()
    if releases:
        sync_countries(releases, limit=len(releases))


def _step_covers_colors(owner):
    """Кеш обложек на диск + доминирующие цвета по каждому году и year=0."""
    from image_analyzer import cache_covers, get_dominant_colors
    from models import UserRelease

    releases = UserRelease.query.filter_by(username=owner).all()
    if not releases:
        return

    by_year = {0: releases}
    for ur in releases:
        by_year.setdefault(ur.year_added, []).append(ur)

    for year, group in by_year.items():
        cover_urls = [r.cover_url for r in group if r.cover_url]
        if not cover_urls:
            continue
        cache_covers(cover_urls, limit=len(cover_urls))
        colors = get_dominant_colors(cover_urls)
        _upsert_year_colors(owner, year, colors)


def _upsert_year_colors(owner, year, colors):
    from models import CachedResult, db

    rec = CachedResult.query.filter_by(
        username=owner, year=year, key="dominant_colors"
    ).first()
    if rec:
        rec.value = json.dumps(colors)
    else:
        db.session.add(
            CachedResult(
                username=owner, year=year, key="dominant_colors", value=json.dumps(colors)
            )
        )
    db.session.commit()
```

- [ ] **Step 4: Запустить тесты**

Run: `pytest tests/test_sync_service.py -v`
Expected: PASS (3 теста).

- [ ] **Step 5: Линт + Commit**

```bash
ruff check . && ruff format .
git add sync_service.py tests/test_sync_service.py
git commit -m "feat(sync): последовательный pipeline run_full_sync + статус/guard"
```

---

## Task 3: CLI-команда `flask sync-all`

**Files:**
- Modify: `app.py` (внутри `create_app`, после `_register_routes`)
- Test: `tests/test_sync_service.py`

- [ ] **Step 1: Написать падающий тест**

Добавить в `tests/test_sync_service.py`:

```python
def test_cli_sync_all_invokes_pipeline(app):
    """Команда `flask sync-all` вызывает run_full_sync."""
    from unittest.mock import patch

    runner = app.test_cli_runner()
    with patch("sync_service.run_full_sync") as mock_run:
        result = runner.invoke(args=["sync-all"])
    assert result.exit_code == 0
    assert mock_run.called
```

- [ ] **Step 2: Запустить — убедиться что падает**

Run: `pytest tests/test_sync_service.py::test_cli_sync_all_invokes_pipeline -v`
Expected: FAIL — команды `sync-all` нет.

- [ ] **Step 3: Зарегистрировать CLI в `create_app`**

В `app.py` внутри `create_app`, сразу после `_register_routes(app)` (строка 125) добавить:

```python
    _register_cli(app)
```

И добавить модульную функцию `_register_cli` перед `_register_routes` (около строки 162):

```python
def _register_cli(app):
    """CLI-команды приложения."""

    @app.cli.command("sync-all")
    def sync_all():
        """Полный последовательный синк данных владельца (для cron)."""
        from sync_service import run_full_sync

        logger.info("Запуск flask sync-all для %s", app.config.get("OWNER_USERNAME"))
        run_full_sync(app)
        logger.info("flask sync-all завершён")
```

- [ ] **Step 4: Запустить тест**

Run: `pytest tests/test_sync_service.py::test_cli_sync_all_invokes_pipeline -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
ruff check . && ruff format .
git add app.py tests/test_sync_service.py
git commit -m "feat(cli): команда flask sync-all для cron"
```

---

## Task 4: huey-таска + роуты `/api/sync` и `/api/sync/status`

**Files:**
- Modify: `tasks.py` (добавить таску в конец)
- Modify: `app.py` (новые роуты в `_register_routes`)
- Test: `tests/test_routes.py`

- [ ] **Step 1: Написать падающий тест**

Добавить в `tests/test_routes.py`:

```python
def test_sync_status_idle(client):
    resp = client.get("/api/sync/status")
    assert resp.status_code == 200
    assert resp.get_json()["state"] == "idle"


def test_sync_start_enqueues(client):
    from unittest.mock import patch

    with patch("tasks.trigger_full_sync") as mock_task:
        resp = client.post("/api/sync")
    assert resp.status_code == 200
    assert resp.get_json()["status"] == "started"
    assert mock_task.called
```

- [ ] **Step 2: Запустить — убедиться что падает**

Run: `pytest tests/test_routes.py::test_sync_status_idle tests/test_routes.py::test_sync_start_enqueues -v`
Expected: FAIL — 404, роутов нет.

- [ ] **Step 3: Добавить huey-таску в `tasks.py`**

В конец файла `tasks.py`:

```python
@huey.task()
def trigger_full_sync():
    """Ручной запуск полного синка из веб-кнопки (та же логика, что у cron)."""
    from app import create_app
    from sync_service import run_full_sync

    app = create_app()
    run_full_sync(app)
```

- [ ] **Step 4: Добавить роуты в `app.py`**

В `_register_routes`, перед `@app.route("/compare...")` (около строки 910) добавить:

```python
    @app.route("/api/sync", methods=["POST"])
    def sync_start():
        from tasks import trigger_full_sync

        trigger_full_sync()
        return jsonify({"status": "started"})

    @app.route("/api/sync/status")
    def sync_status():
        from sync_service import get_status

        return jsonify(get_status())
```

- [ ] **Step 5: Запустить тесты**

Run: `pytest tests/test_routes.py::test_sync_status_idle tests/test_routes.py::test_sync_start_enqueues -v`
Expected: PASS.

- [ ] **Step 6: Commit**

```bash
ruff check . && ruff format .
git add tasks.py app.py tests/test_routes.py
git commit -m "feat(sync): huey trigger_full_sync + роуты /api/sync и /api/sync/status"
```

---

## Task 5: i18n-ключи (ru/en)

**Files:**
- Modify: `translations/ru.json`, `translations/en.json`

- [ ] **Step 1: Добавить ключи в `translations/ru.json`**

Добавить (внутри корневого объекта; не дублировать существующие):

```json
  "nav_home": "Главная",
  "nav_years": "Итоги года",
  "stat_records": "Пластинок",
  "stat_artists": "Артистов",
  "stat_genres": "Жанров",
  "showcase_subtitle": "Моя коллекция винила",
  "years_title": "Итоги по годам",
  "years_all_time": "Всё время",
  "records_word": "пластинок",
  "sync_now": "Обновить сейчас",
  "sync_synced_ago": "обновлено",
  "sync_running": "Синхронизация…",
  "sync_empty_title": "Данные ещё не синхронизированы",
  "sync_empty_hint": "Запустите синхронизацию, чтобы загрузить коллекцию.",
  "empty_no_releases": "Нет релизов для отображения"
```

- [ ] **Step 2: Добавить те же ключи в `translations/en.json`**

```json
  "nav_home": "Home",
  "nav_years": "Year in review",
  "stat_records": "Records",
  "stat_artists": "Artists",
  "stat_genres": "Genres",
  "showcase_subtitle": "My vinyl collection",
  "years_title": "Year in review",
  "years_all_time": "All time",
  "records_word": "records",
  "sync_now": "Refresh now",
  "sync_synced_ago": "updated",
  "sync_running": "Syncing…",
  "sync_empty_title": "Data not synced yet",
  "sync_empty_hint": "Run a sync to load your collection.",
  "empty_no_releases": "No releases to show"
```

- [ ] **Step 3: Проверить валидность JSON**

Run: `python -c "import json; json.load(open('translations/ru.json')); json.load(open('translations/en.json')); print('OK')"`
Expected: `OK`

- [ ] **Step 4: Commit**

```bash
git add translations/ru.json translations/en.json
git commit -m "i18n: ключи витрины, итогов года и синхронизации (ru/en)"
```

---

## Task 6: Роут `/year/<int:year>` (read-only, без username)

**Files:**
- Modify: `app.py:178-320` (заменить роуты `stats` и `refresh`)
- Modify: `templates/stats.html` (ссылки/заголовки)
- Test: `tests/test_routes.py`

- [ ] **Step 1: Написать падающий тест**

Добавить в `tests/test_routes.py`:

```python
def test_year_stats_renders(client, app):
    with app.app_context():
        seed_release(discogs_id=1, year_added=2024, artist="A")
        seed_release(discogs_id=2, year_added=2024, artist="B")
    resp = client.get("/year/2024")
    assert resp.status_code == 200


def test_year_stats_all_time(client, app):
    with app.app_context():
        seed_release(discogs_id=1, year_added=2023)
        seed_release(discogs_id=2, year_added=2024)
    resp = client.get("/year/0")
    assert resp.status_code == 200


def test_year_stats_empty_redirects(client):
    resp = client.get("/year/1999")
    assert resp.status_code in (302, 303)
```

- [ ] **Step 2: Запустить — убедиться что падает**

Run: `pytest tests/test_routes.py::test_year_stats_renders -v`
Expected: FAIL — роута `/year/<year>` нет.

- [ ] **Step 3: Заменить роуты `stats` и `refresh` в `app.py`**

Удалить целиком блок `@app.route("/stats/<username>/<int:year>")` … конец функции `stats` и блок `@app.route("/refresh/<username>/<int:year>")` … `refresh` (строки 178-320). Вставить вместо них:

```python
    @app.route("/year/<int:year>")
    def year_stats(year):
        from image_analyzer import get_cached_cover_url
        from models import CachedResult, UserRelease
        from stats_calculator import StatsCalculator

        owner = app.config["OWNER_USERNAME"]

        query = UserRelease.query.filter_by(username=owner)
        if year != 0:
            query = query.filter_by(year_added=year)
        releases = query.order_by(UserRelease.date_added).all()

        if not releases:
            return redirect(url_for("index"))

        calc = StatsCalculator(releases)
        all_stats = calc.get_all_stats()

        colors_cache = CachedResult.query.filter_by(
            username=owner, year=year, key="dominant_colors"
        ).first()
        dominant_colors = json.loads(colors_cache.value) if colors_cache else []

        cover_urls = [get_cached_cover_url(url) for url in calc.cover_urls()]

        available_years = sorted(
            {
                r.year_added
                for r in UserRelease.query.filter_by(username=owner)
                .with_entities(UserRelease.year_added)
                .distinct()
            },
            reverse=True,
        )

        return render_template(
            "stats.html",
            year=year,
            stats=all_stats,
            heatmap_data=json.dumps(calc.heatmap_data()),
            cover_urls=cover_urls,
            dominant_colors=dominant_colors,
            available_years=available_years,
        )
```

(`owner` доступен в шаблоне через context-processor — отдельно не передаём.)

- [ ] **Step 4: Поправить `templates/stats.html` — заголовки и ссылки**

Заменить точечно:

1. Строка 3:
```jinja
{% block title %}{{ username }} — {{ _('all_collection') if year == 0 else year }}{% endblock %}
```
→
```jinja
{% block title %}{{ owner }} — {{ _('all_collection') if year == 0 else year }}{% endblock %}
```

2. Строка 9: `{{ username }}'s {{ _('users_year_in_music') }}` →
```jinja
        {{ owner }}'s {{ _('users_year_in_music') }}
```

3. Строка 24: `{{ url_for('stats', username=username, year=0) }}` →
```jinja
    <a href="{{ url_for('year_stats', year=0) }}"
```

4. Строка 34: `{{ url_for('stats', username=username, year=y) }}` →
```jinja
    <a href="{{ url_for('year_stats', year=y) }}"
```

5. Строки 48 (ссылка refresh) — заменить весь тег `<a href="{{ url_for('refresh', ...) }}">…</a>` на ссылку-кнопку синка:
```jinja
    <button onclick="fetch('/api/sync',{method:'POST'}).then(()=>alert('{{ _('sync_running') }}'))"
            class="inline-flex items-center gap-1.5 px-4 py-1.5 rounded-full text-sm font-medium dark:text-amber-400 text-amber-600 dark:bg-amber-500/10 bg-amber-50 border dark:border-amber-500/20 border-amber-200 transition-all duration-200">
        {{ _('sync_now') }}
    </button>
```

6. Строка 56: `{{ url_for('compare', username=username) }}` →
```jinja
    <a href="{{ url_for('compare') }}"
```

- [ ] **Step 5: Запустить тесты**

Run: `pytest tests/test_routes.py -k year_stats -v`
Expected: PASS (3 теста).

- [ ] **Step 6: Commit**

```bash
ruff check . && ruff format .
git add app.py templates/stats.html tests/test_routes.py
git commit -m "refactor(stats): /year/<year> read-only без username, синк ушёл в cron"
```

---

## Task 7: Роут `/` — витрина + `templates/index.html`

**Files:**
- Modify: `app.py` (заменить роут `index`, строки 174-176)
- Rewrite: `templates/index.html`
- Test: `tests/test_routes.py`

- [ ] **Step 1: Написать падающий тест**

Добавить в `tests/test_routes.py`:

```python
def test_index_shows_counters(client, app):
    with app.app_context():
        seed_release(discogs_id=1, artist="A", genres='["Rock"]')
        seed_release(discogs_id=2, artist="B", genres='["Jazz"]')
    resp = client.get("/")
    assert resp.status_code == 200
    body = resp.get_data(as_text=True)
    assert "stat-records" in body  # маркер блока счётчиков
    assert ">2<" in body  # 2 пластинки


def test_index_empty_state_hint(client):
    resp = client.get("/")
    assert resp.status_code == 200
    assert "sync-empty" in resp.get_data(as_text=True)
```

- [ ] **Step 2: Запустить — убедиться что падает**

Run: `pytest tests/test_routes.py -k index -v`
Expected: FAIL — старый `/` рендерит форму без маркеров.

- [ ] **Step 3: Заменить роут `index` в `app.py`**

Заменить строки 174-176:

```python
    @app.route("/")
    def index():
        from collections import Counter

        from image_analyzer import get_cached_cover_url
        from models import UserRelease

        owner = app.config["OWNER_USERNAME"]
        releases = (
            UserRelease.query.filter_by(username=owner)
            .order_by(UserRelease.date_added.desc())
            .all()
        )

        records = len(releases)
        artists = len({r.artist for r in releases if r.artist})
        genre_set = set()
        for r in releases:
            try:
                genre_set.update(json.loads(r.genres) if r.genres else [])
            except (json.JSONDecodeError, TypeError):
                pass
        genres = len(genre_set)

        covers = [
            {
                "discogs_id": r.discogs_id,
                "title": r.title,
                "artist": r.artist,
                "cover_url": get_cached_cover_url(r.cover_url),
            }
            for r in releases
            if r.cover_url
        ]

        return render_template(
            "index.html",
            records=records,
            artists=artists,
            genres=genres,
            covers=covers,
        )
```

- [ ] **Step 4: Переписать `templates/index.html`**

Полностью заменить содержимое файла:

```jinja
{% extends "base.html" %}

{% block title %}{{ owner }} — {{ _('site_title') }}{% endblock %}

{% block content %}
{% if records == 0 %}
<div id="sync-empty" class="max-w-md mx-auto text-center py-24" data-aos="fade-up">
    <h1 class="text-3xl font-extrabold dark:text-white text-gray-900 mb-3">{{ _('sync_empty_title') }}</h1>
    <p class="dark:text-slate-400 text-gray-500 mb-6">{{ _('sync_empty_hint') }}</p>
    <button onclick="fetch('/api/sync',{method:'POST'}).then(()=>alert('{{ _('sync_running') }}'))"
            class="px-6 py-3 rounded-xl font-semibold text-white bg-gradient-to-r from-violet-500 to-cyan-500 hover:opacity-90 shadow-lg shadow-violet-500/20 transition-all">
        {{ _('sync_now') }}
    </button>
</div>
{% else %}
<header class="text-center mb-12" data-aos="fade-up">
    <p class="text-xs uppercase tracking-[0.3em] dark:text-slate-500 text-gray-400 mb-3 font-medium">{{ _('showcase_subtitle') }}</p>
    <h1 class="text-4xl sm:text-5xl font-extrabold bg-gradient-to-r from-violet-500 to-cyan-500 bg-clip-text text-transparent mb-8">
        {{ owner }}
    </h1>
    <div id="stat-records" class="flex items-center justify-center gap-4 sm:gap-6 flex-wrap">
        <div class="dark:bg-white/5 bg-white backdrop-blur border dark:border-white/10 border-gray-200 rounded-2xl px-6 py-4 min-w-[110px]">
            <div class="text-3xl font-extrabold dark:text-white text-gray-900">{{ records }}</div>
            <div class="text-xs uppercase tracking-wider dark:text-slate-500 text-gray-400 mt-1">{{ _('stat_records') }}</div>
        </div>
        <div class="dark:bg-white/5 bg-white backdrop-blur border dark:border-white/10 border-gray-200 rounded-2xl px-6 py-4 min-w-[110px]">
            <div class="text-3xl font-extrabold dark:text-white text-gray-900">{{ artists }}</div>
            <div class="text-xs uppercase tracking-wider dark:text-slate-500 text-gray-400 mt-1">{{ _('stat_artists') }}</div>
        </div>
        <div class="dark:bg-white/5 bg-white backdrop-blur border dark:border-white/10 border-gray-200 rounded-2xl px-6 py-4 min-w-[110px]">
            <div class="text-3xl font-extrabold dark:text-white text-gray-900">{{ genres }}</div>
            <div class="text-xs uppercase tracking-wider dark:text-slate-500 text-gray-400 mt-1">{{ _('stat_genres') }}</div>
        </div>
    </div>
</header>

<div class="grid grid-cols-3 sm:grid-cols-4 md:grid-cols-6 lg:grid-cols-8 gap-3">
    {% for c in covers %}
    <a href="https://www.discogs.com/release/{{ c.discogs_id }}" target="_blank" rel="noopener"
       class="group block aspect-square overflow-hidden rounded-lg dark:bg-white/5 bg-gray-100 border dark:border-white/10 border-gray-200"
       title="{{ c.artist }} — {{ c.title }}">
        <img src="{{ c.cover_url }}" alt="{{ c.artist }} — {{ c.title }}" loading="lazy"
             class="w-full h-full object-cover group-hover:scale-105 transition-transform duration-300">
    </a>
    {% endfor %}
</div>
{% endif %}
{% endblock %}
```

- [ ] **Step 5: Запустить тесты**

Run: `pytest tests/test_routes.py -k index -v`
Expected: PASS (`test_index_shows_counters`, `test_index_empty_state_hint`, `test_index_empty_state`).

- [ ] **Step 6: Commit**

```bash
ruff check . && ruff format .
git add app.py templates/index.html tests/test_routes.py
git commit -m "feat(index): главная-витрина (сетка обложек + счётчики), read-only"
```

---

## Task 8: Роут `/years` + `templates/years.html`

**Files:**
- Modify: `app.py` (новый роут `years` рядом с `index`)
- Create: `templates/years.html`
- Test: `tests/test_routes.py`

- [ ] **Step 1: Написать падающий тест**

```python
def test_years_lists_years(client, app):
    with app.app_context():
        seed_release(discogs_id=1, year_added=2023)
        seed_release(discogs_id=2, year_added=2024)
        seed_release(discogs_id=3, year_added=2024)
    resp = client.get("/years")
    assert resp.status_code == 200
    body = resp.get_data(as_text=True)
    assert "/year/2024" in body
    assert "/year/2023" in body
    assert "/year/0" in body  # карточка "Всё время"
```

- [ ] **Step 2: Запустить — убедиться что падает**

Run: `pytest tests/test_routes.py::test_years_lists_years -v`
Expected: FAIL — 404.

- [ ] **Step 3: Добавить роут `years` в `app.py`**

Сразу после роута `index` (перед `year_stats`):

```python
    @app.route("/years")
    def years():
        from image_analyzer import get_cached_cover_url
        from models import UserRelease

        owner = app.config["OWNER_USERNAME"]
        releases = UserRelease.query.filter_by(username=owner).all()

        by_year = {}
        for r in releases:
            by_year.setdefault(r.year_added, []).append(r)

        year_cards = []
        for y in sorted(by_year, reverse=True):
            group = by_year[y]
            previews = [
                get_cached_cover_url(r.cover_url) for r in group if r.cover_url
            ][:4]
            year_cards.append({"year": y, "count": len(group), "previews": previews})

        return render_template("years.html", year_cards=year_cards, total=len(releases))
```

- [ ] **Step 4: Создать `templates/years.html`**

```jinja
{% extends "base.html" %}

{% block title %}{{ _('years_title') }} — {{ owner }}{% endblock %}

{% block content %}
<header class="text-center mb-10" data-aos="fade-up">
    <h1 class="text-3xl sm:text-4xl font-extrabold bg-gradient-to-r from-violet-500 to-cyan-500 bg-clip-text text-transparent">
        {{ _('years_title') }}
    </h1>
</header>

{% if total == 0 %}
<div id="sync-empty" class="max-w-md mx-auto text-center py-16">
    <p class="dark:text-slate-400 text-gray-500">{{ _('sync_empty_hint') }}</p>
</div>
{% else %}
<div class="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-5">
    <a href="{{ url_for('year_stats', year=0) }}"
       class="dark:bg-white/5 bg-white backdrop-blur border dark:border-white/10 border-gray-200 rounded-2xl p-5 hover:dark:border-violet-500/50 hover:border-violet-300 transition-all">
        <div class="text-2xl font-extrabold dark:text-white text-gray-900">{{ _('years_all_time') }}</div>
        <div class="text-sm dark:text-slate-400 text-gray-500 mt-1">{{ total }} {{ _('records_word') }}</div>
    </a>
    {% for card in year_cards %}
    <a href="{{ url_for('year_stats', year=card.year) }}"
       class="dark:bg-white/5 bg-white backdrop-blur border dark:border-white/10 border-gray-200 rounded-2xl p-5 hover:dark:border-violet-500/50 hover:border-violet-300 transition-all">
        <div class="flex items-center justify-between mb-3">
            <div class="text-2xl font-extrabold dark:text-white text-gray-900">{{ card.year }}</div>
            <div class="text-sm dark:text-slate-400 text-gray-500">{{ card.count }} {{ _('records_word') }}</div>
        </div>
        <div class="flex gap-2">
            {% for cover in card.previews %}
            <img src="{{ cover }}" alt="" loading="lazy"
                 class="w-12 h-12 object-cover rounded-lg dark:bg-white/5 bg-gray-100">
            {% endfor %}
        </div>
    </a>
    {% endfor %}
</div>
{% endif %}
{% endblock %}
```

- [ ] **Step 5: Запустить тест**

Run: `pytest tests/test_routes.py::test_years_lists_years -v`
Expected: PASS.

- [ ] **Step 6: Commit**

```bash
ruff check . && ruff format .
git add app.py templates/years.html tests/test_routes.py
git commit -m "feat(years): список лет с превью → дашборд года"
```

---

## Task 9: Wishlist — read-only, без username

**Files:**
- Modify: `app.py` (роуты `wishlist`, `wishlist_data`, `wishlist_master`, `wishlist_label`, `wishlist_colors`; удалить `wishlist_sync_status`)
- Modify: `templates/wishlist.html`, `templates/wishlist_master.html`
- Test: `tests/test_routes.py`

- [ ] **Step 1: Написать падающий тест**

```python
def test_wishlist_renders(client, app):
    with app.app_context():
        seed_wantlist(discogs_id=10, title="W1")
    resp = client.get("/wishlist")
    assert resp.status_code == 200


def test_wishlist_empty_state(client):
    resp = client.get("/wishlist")
    assert resp.status_code == 200
    assert "sync-empty" in resp.get_data(as_text=True)


def test_wishlist_data_api(client, app):
    with app.app_context():
        seed_wantlist(discogs_id=11)
    resp = client.get("/api/wishlist/data")
    assert resp.status_code == 200
    assert resp.get_json()["total_count"] == 1
```

- [ ] **Step 2: Запустить — убедиться что падает**

Run: `pytest tests/test_routes.py -k wishlist -v`
Expected: FAIL — роуты с `<username>`, `/wishlist` без него → 404.

- [ ] **Step 3: Заменить роут `wishlist` (строки 322-410)**

```python
    @app.route("/wishlist")
    def wishlist():
        from collections import defaultdict

        from models import MasterRelease, WantlistItem

        owner = app.config["OWNER_USERNAME"]

        items = (
            WantlistItem.query.filter_by(username=owner)
            .order_by(WantlistItem.date_added.desc())
            .all()
        )

        if not items:
            return render_template(
                "wishlist.html", master_groups=[], no_master=[], total_count=0
            )

        groups = defaultdict(list)
        no_master = []
        for item in items:
            mid = item.release.master_release_id if item.release else None
            if mid:
                groups[mid].append(item)
            else:
                no_master.append(item)

        master_groups = []
        for mid, group_items in groups.items():
            master = MasterRelease.query.get(mid)
            first = group_items[0]
            master_groups.append(
                {
                    "master_id": mid,
                    "discogs_id": first.discogs_id,
                    "title": master.title if master else first.title,
                    "artist": master.artist if master else first.artist,
                    "cover_url": first.cover_url,
                    "count": len(group_items),
                    "year": master.year if master else None,
                }
            )

        master_groups.sort(key=lambda g: g["title"].lower())

        return render_template(
            "wishlist.html",
            master_groups=master_groups,
            no_master=no_master,
            total_count=len(items),
        )
```

- [ ] **Step 4: Удалить роут `wishlist_sync_status` (строки 412-416)**

Удалить блок:
```python
    @app.route("/api/wishlist/<username>/sync-status")
    def wishlist_sync_status(username):
        from discogs_api import get_sync_progress

        return jsonify(get_sync_progress(username))
```

- [ ] **Step 5: Заменить сигнатуры остальных wishlist-роутов на owner-from-config**

В `wishlist_data` (строка 418): `@app.route("/api/wishlist/data")` и `def wishlist_data():`; первой строкой тела добавить `owner = app.config["OWNER_USERNAME"]`, заменить `username` → `owner` внутри.

В `wishlist_master` (строка 475): `@app.route("/wishlist/master/<int:master_id>")`, `def wishlist_master(master_id):`, добавить `owner = app.config["OWNER_USERNAME"]`, заменить `username` → `owner`; в `render_template(... username=username ...)` убрать `username=username`.

В `wishlist_label` (строка 515): `@app.route("/wishlist/label/<label_name>")`, `def wishlist_label(label_name):`, добавить `owner = ...`, заменить `username` → `owner`; в `url_for("wishlist_master", username=username, master_id=mid)` убрать `username=username`; в `back_url=url_for("wishlist", username=username)` → `back_url=url_for("wishlist")`.

В `wishlist_colors` (строка 617): `@app.route("/api/wishlist/colors")`, `def wishlist_colors():`, добавить `owner = ...`, заменить `username` → `owner`.

- [ ] **Step 6: Поправить `templates/wishlist.html`**

1. Строка 3: `Wishlist — {{ username }}` → `Wishlist — {{ owner }}`.
2. Строка 10: `{{ username }}` → `{{ owner }}`.
3. Удалить весь блок `{% if loading %} … {% else %}` (строки 12-29) и парный `{% endif %}` (строка 41); оставить только содержимое ветки `{% else %}` (строки 30-40), но саму ссылку refresh (строки 33-40) заменить на пустую строку (refresh теперь в навбаре). Если `total_count == 0` — показать empty-state. Итоговый герой-блок (заменить строки 12-41):

```jinja
        {% if total_count == 0 %}
        <div id="sync-empty" class="mt-6">
            <p class="dark:text-slate-400 text-gray-500">{{ _('sync_empty_hint') }}</p>
        </div>
        {% else %}
        <p class="dark:text-slate-400 text-gray-500 text-lg">
            {{ total_count }} {{ _('release_in_wishlist') if total_count == 1 else _('releases_in_wishlist') }}
        </p>
        {% endif %}
```

4. Строки 46-47: убрать обёртку `{% if not loading %}` и парный `{% endif %}` (строка 77) — оставить блок поиска/сортировки всегда (он внутри `{% block content %}`). То есть удалить строки `{% if not loading %}` и соответствующий `{% endif %}`.
5. Строка 118: `url_for('wishlist_master', username=username, master_id=group.master_id)` → `url_for('wishlist_master', master_id=group.master_id)`.
6. JS-блок (строки 188-253): удалить ветку `{% if loading %} … {% else %}` целиком (polling) и парный `{% endif %}`; оставить только тело ветки `{% else %}` (fetch цветов). Заменить `fetch('/api/wishlist/{{ username }}/colors')` → `fetch('/api/wishlist/colors')`.

- [ ] **Step 7: Поправить `templates/wishlist_master.html`**

1. Строка 11: `url_for('wishlist', username=username)` → `url_for('wishlist')`.
2. Строка 65: `url_for('wishlist_label', username=username, label_name=lbl.strip())` → `url_for('wishlist_label', label_name=lbl.strip())`.

- [ ] **Step 8: Запустить тесты**

Run: `pytest tests/test_routes.py -k wishlist -v`
Expected: PASS (3 теста).

- [ ] **Step 9: Commit**

```bash
ruff check . && ruff format .
git add app.py templates/wishlist.html templates/wishlist_master.html tests/test_routes.py
git commit -m "refactor(wishlist): /wishlist read-only без username + empty-state"
```

---

## Task 10: `/compare` — без username (unlinked)

**Files:**
- Modify: `app.py:910-955` (роут `compare`)
- Modify: `templates/compare.html`
- Test: `tests/test_routes.py`

- [ ] **Step 1: Написать падающий тест**

```python
def test_compare_renders(client, app):
    with app.app_context():
        seed_release(discogs_id=1, year_added=2024)
    resp = client.get("/compare")
    assert resp.status_code == 200
```

- [ ] **Step 2: Запустить — убедиться что падает**

Run: `pytest tests/test_routes.py::test_compare_renders -v`
Expected: FAIL — роут с `<username>`.

- [ ] **Step 3: Заменить роут `compare` в `app.py`**

Заменить декоратор и сигнатуру (строки 910-911):
```python
    @app.route("/compare")
    def compare():
```
Первой строкой тела добавить `owner = app.config["OWNER_USERNAME"]`. Внутри заменить все `username` → `owner`. В блоке `if not available_years:` заменить:
```python
            flash(_t(app, "flash_no_user_data").replace("{username}", owner), "warning")
```
В финальном `render_template("compare.html", username=username, ...)` убрать `username=username`.

- [ ] **Step 4: Поправить `templates/compare.html`**

1. Строка 3: `{{ _('compare_title') }} — {{ username }}` → `… — {{ owner }}`.
2. Строка 12: `{{ username }}` → `{{ owner }}`.
3. Строки 154, 158: `url_for('stats', username=username, year=year1)` → `url_for('year_stats', year=year1)`; аналогично `year2`.

- [ ] **Step 5: Запустить тест**

Run: `pytest tests/test_routes.py::test_compare_renders -v`
Expected: PASS.

- [ ] **Step 6: Commit**

```bash
ruff check . && ruff format .
git add app.py templates/compare.html tests/test_routes.py
git commit -m "refactor(compare): /compare без username (скрыт из навигации)"
```

---

## Task 11: Навбар base.html — 4 вкладки + синк

**Files:**
- Modify: `templates/base.html:60-86` (навбар), `templates/base.html:166-169` (promptWishlist)
- Test: `tests/test_routes.py`

- [ ] **Step 1: Написать падающий тест**

```python
def test_navbar_has_tabs(client):
    body = client.get("/").get_data(as_text=True)
    assert "/years" in body
    assert "/wishlist" in body
    assert "/playlists" in body
    assert 'id="navSyncBtn"' in body
```

- [ ] **Step 2: Запустить — убедиться что падает**

Run: `pytest tests/test_routes.py::test_navbar_has_tabs -v`
Expected: FAIL — нет `/years` и `navSyncBtn`.

- [ ] **Step 3: Заменить блок ссылок навбара**

Заменить строки 60-84 (`<div class="flex items-center gap-4"> … </button>` до закрытия) на:

```jinja
            <div class="flex items-center gap-4">
                <a href="{{ url_for('index') }}" class="text-sm font-medium dark:text-slate-400 text-gray-500 dark:hover:text-white hover:text-gray-900 transition-colors">{{ _('nav_home') }}</a>
                <a href="{{ url_for('years') }}" class="text-sm font-medium dark:text-slate-400 text-gray-500 dark:hover:text-white hover:text-gray-900 transition-colors">{{ _('nav_years') }}</a>
                <a href="{{ url_for('wishlist') }}" class="text-sm font-medium dark:text-slate-400 text-gray-500 dark:hover:text-white hover:text-gray-900 transition-colors">{{ _('nav_wishlist') }}</a>
                <a href="{{ url_for('playlists') }}" class="text-sm font-medium dark:text-slate-400 text-gray-500 dark:hover:text-white hover:text-gray-900 transition-colors">{{ _('nav_playlists') }}</a>
                {% if last_synced %}
                <span class="text-xs dark:text-slate-600 text-gray-400 hidden md:inline">{{ _('sync_synced_ago') }} {{ last_synced }}</span>
                {% endif %}
                <button id="navSyncBtn" onclick="navSync()" class="text-sm font-medium dark:text-slate-400 text-gray-500 dark:hover:text-white hover:text-gray-900 transition-colors">{{ _('sync_now') }}</button>
                <a href="/set-lang/{{ 'en' if current_lang == 'ru' else 'ru' }}" class="text-sm font-medium dark:text-slate-400 text-gray-500 dark:hover:text-white hover:text-gray-900 transition-colors">{{ _('lang_switch') }}</a>
                <button onclick="toggleTheme()" id="themeBtn"
                        class="p-2 rounded-lg dark:bg-white/5 bg-gray-100 dark:hover:bg-white/10 hover:bg-gray-200 border dark:border-white/10 border-gray-200 transition-all duration-200"
                        aria-label="Toggle theme">
                    <svg id="themeIconMoon" class="w-5 h-5 dark:text-slate-300 text-gray-600 hidden dark:block" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                        <path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M12 3v1m0 16v1m9-9h-1M4 12H3m15.364 6.364l-.707-.707M6.343 6.343l-.707-.707m12.728 0l-.707.707M6.343 17.657l-.707.707M16 12a4 4 0 11-8 0 4 4 0 018 0z"/>
                    </svg>
                    <svg id="themeIconSun" class="w-5 h-5 dark:text-slate-300 text-gray-600 block dark:hidden" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                        <path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M20.354 15.354A9 9 0 018.646 3.646 9.003 9.003 0 0012 21a9.003 9.003 0 008.354-5.646z"/>
                    </svg>
                </button>
            </div>
```

- [ ] **Step 4: Заменить `promptWishlist` на `navSync` в JS**

Заменить функцию `promptWishlist` (строки 166-169):

```javascript
    function navSync() {
        const btn = document.getElementById('navSyncBtn');
        fetch('/api/sync', { method: 'POST' })
            .then(() => { if (btn) btn.textContent = '{{ _("sync_running") }}'; })
            .catch(() => {});
    }
```

- [ ] **Step 5: Запустить тест**

Run: `pytest tests/test_routes.py::test_navbar_has_tabs -v`
Expected: PASS.

- [ ] **Step 6: Commit**

```bash
ruff check . && ruff format .
git add templates/base.html tests/test_routes.py
git commit -m "feat(nav): 4 вкладки + кнопка синка + метка last_synced"
```

---

## Task 12: Интеграция — полный прогон, чистка, docs

**Files:**
- Modify: `CLAUDE.md` (Data Flow / Commands), `discogs_year_review_prompt.md` не трогаем
- Verify only

- [ ] **Step 1: Прогнать весь тест-сьют**

Run: `pytest tests/ -v`
Expected: все тесты PASS (включая существующие `test_stats.py`, `test_api.py`).

- [ ] **Step 2: Линт всего проекта**

Run: `ruff check . && ruff format --check .`
Expected: без ошибок.

- [ ] **Step 3: Проверить, что мёртвых `url_for('stats'/'refresh'/'wishlist_sync_status')` не осталось**

Run: `grep -rnE "url_for\('(stats|refresh|wishlist_sync_status)'|/api/wishlist/.*sync-status" templates/ app.py`
Expected: пусто (нет совпадений).

- [ ] **Step 4: Smoke-проверка CLI (с реальным OWNER_USERNAME)**

> Перед этим шагом подставить реальный handle в `config.py` (`OWNER_USERNAME`).

Run: `flask sync-all` (или `python -m flask sync-all`)
Expected: лог «Запуск flask sync-all…» → «flask sync-all завершён»; в БД появляются записи `CachedResult(__sync__, 0, last_synced)`.

- [ ] **Step 5: Обновить `CLAUDE.md`**

В разделе `## Commands` добавить строку:
```bash
flask sync-all                      # последовательный синк коллекции/wantlist/цен/стран/обложек (cron)
```
В разделе `## Data Flow` заменить описание request-time синка пометкой, что синк выполняется через `sync_service.run_full_sync` (cron `flask sync-all` дважды в сутки + ручная кнопка → huey `trigger_full_sync`), а роуты `/`, `/years`, `/year/<year>`, `/wishlist` только читают кеш. Добавить пример crontab:
```
0 3,15 * * * cd /path/to/DiscogsWrapper && /path/to/venv/bin/flask sync-all >> sync.log 2>&1
```

- [ ] **Step 6: Финальный commit**

```bash
git add CLAUDE.md
git commit -m "docs: CLAUDE.md — cron-синк sync-all, read-only роуты"
```

---

## Self-Review (выполнено при написании плана)

- **Spec coverage:** config OWNER_USERNAME (T1) · sync_service последовательный + guard + last_synced/sync_status (T2) · CLI sync-all (T3) · huey trigger + /api/sync(/status) (T4) · i18n (T5) · /year read-only (T6) · / витрина + счётчики Пластинок/Артистов/Жанров + сетка new-first (T7) · /years список→дашборд (T8) · wishlist read-only + empty-state (T9) · /compare без username, unlinked (T10) · навбар 4 вкладки + синк + last_synced (T11) · cron дважды в сутки, чистка, docs (T12). Все пункты spec покрыты.
- **Placeholder-скан:** `OWNER_USERNAME="CHANGE_ME"` и время crontab — единственные намеренные плейсхолдеры (значения пользователя), отмечены в spec. Прочих TODO/«добавить обработку» нет.
- **Type/имя-консистентность:** имена роутов (`year_stats`, `years`, `wishlist`, `sync_start`, `sync_status`) и хелперов (`run_full_sync`, `_step_*`, `_set_status`, `get_status`, `_get_last_synced_human`) согласованы между задачами и тестами. Шаги `_step_collection/_wantlist/_prices/_countries/_covers_colors` совпадают в sync_service и в моках тестов.
