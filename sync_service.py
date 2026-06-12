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

    rec = CachedResult.query.filter_by(username=_SYNC_USERNAME, year=_SYNC_YEAR, key=key).first()
    if rec:
        rec.value = value
    else:
        db.session.add(CachedResult(username=_SYNC_USERNAME, year=_SYNC_YEAR, key=key, value=value))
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

    rec = CachedResult.query.filter_by(username=owner, year=year, key="dominant_colors").first()
    if rec:
        rec.value = json.dumps(colors)
    else:
        db.session.add(
            CachedResult(username=owner, year=year, key="dominant_colors", value=json.dumps(colors))
        )
    db.session.commit()
