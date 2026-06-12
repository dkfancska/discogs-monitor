"""Huey-задачи для фонового поиска виниловых изданий."""

import json
import logging
import os
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed

from huey import SqliteHuey

huey = SqliteHuey(filename=os.environ.get("HUEY_DB", "huey.db"))

logger = logging.getLogger(__name__)

_PROGRESS_USERNAME = "__huey__"
_PROGRESS_KEY = "vinyl_search_progress"


def _update_progress(app, playlist_id: int, status: str, current: int = 0, total: int = 0):
    from models import CachedResult, db

    value = json.dumps({"status": status, "current": current, "total": total})
    with app.app_context():
        rec = CachedResult.query.filter_by(
            username=_PROGRESS_USERNAME, year=playlist_id, key=_PROGRESS_KEY
        ).first()
        if rec:
            rec.value = value
        else:
            db.session.add(
                CachedResult(
                    username=_PROGRESS_USERNAME,
                    year=playlist_id,
                    key=_PROGRESS_KEY,
                    value=value,
                )
            )
        db.session.commit()


def _search_one_album(master_release_id: int, artist: str, name: str):
    """Поиск виниловых изданий для одного мастер-релиза. Возвращает (master_release_id, список Release)."""
    from discogs_api import DiscogsClient, build_release_from_search

    client = DiscogsClient()
    results = client.search_vinyl(artist, name)
    releases = []
    for i, r in enumerate(results):
        # Детали только для top-3 (см. build_release_from_search: дозапросит если нет обложки)
        release, images_list = build_release_from_search(
            r, master_release_id, artist, name, client, fetch_details=(i < 3)
        )
        # Изображения добавим после flush, чтобы получить release.id
        release._pending_images = images_list
        releases.append(release)
    return master_release_id, releases


@huey.task()
def search_vinyl_for_playlist(playlist_id: int):
    """Фоновый поиск виниловых изданий для всех альбомов плейлиста."""
    from app import create_app
    from models import PlaylistMaster, Release, ReleaseImage, db

    app = create_app()
    db_lock = threading.Lock()

    try:
        with app.app_context():
            pm_items = PlaylistMaster.query.filter_by(playlist_id=playlist_id).all()
            to_search = [
                (pm.master_release_id, pm.master.artist, pm.master.title)
                for pm in pm_items
                if not Release.query.filter_by(master_release_id=pm.master_release_id).first()
            ]
            total = len(pm_items)
            done_count = total - len(to_search)

        _update_progress(app, playlist_id, "searching", done_count, total)

        with ThreadPoolExecutor(max_workers=5) as executor:
            futures = {
                executor.submit(_search_one_album, mid, art, nm): mid for mid, art, nm in to_search
            }
            for future in as_completed(futures):
                mid, release_list = future.result()
                with db_lock:
                    with app.app_context():
                        for release in release_list:
                            pending_images = getattr(release, "_pending_images", [])
                            # Проверяем дубликат по discogs_id
                            if release.discogs_id:
                                existing = Release.query.filter_by(
                                    discogs_id=release.discogs_id
                                ).first()
                                if existing:
                                    existing.master_release_id = release.master_release_id
                                    db.session.flush()
                                    release = existing
                                else:
                                    db.session.add(release)
                                    db.session.flush()
                            else:
                                db.session.add(release)
                                db.session.flush()

                            for pos, img_url in enumerate(pending_images):
                                if not ReleaseImage.query.filter_by(
                                    release_id=release.id, image_url=img_url
                                ).first():
                                    db.session.add(
                                        ReleaseImage(
                                            release_id=release.id,
                                            image_url=img_url,
                                            position=pos,
                                        )
                                    )
                        db.session.commit()
                done_count += 1
                _update_progress(app, playlist_id, "searching", done_count, total)

        _update_progress(app, playlist_id, "done", total, total)

    except Exception:
        logger.exception("Ошибка поиска винилов для плейлиста %d", playlist_id)
        _update_progress(app, playlist_id, "error", 0, 0)


@huey.task()
def trigger_full_sync():
    """Ручной запуск полного синка из веб-кнопки (та же логика, что у cron)."""
    from app import create_app
    from sync_service import run_full_sync

    app = create_app()
    run_full_sync(app)
