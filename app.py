import atexit
import json
import logging
import os
import subprocess
import sys
import threading

from flask import (
    Flask,
    flash,
    jsonify,
    make_response,
    redirect,
    render_template,
    request,
    url_for,
)

# config.py при импорте сам вызывает load_dotenv(), поэтому переменные
# окружения из .env доступны во всех точках входа: python app.py, pytest,
# flask db, huey_consumer.
from config import Config

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
)
logger = logging.getLogger(__name__)


def _load_translations():
    """Загрузка JSON-словарей переводов."""
    import os

    translations = {}
    trans_dir = os.path.join(os.path.dirname(__file__), "translations")
    for lang in ("ru", "en"):
        path = os.path.join(trans_dir, f"{lang}.json")
        with open(path, encoding="utf-8") as f:
            translations[lang] = json.load(f)
    return translations


_BASE_DIR = os.path.dirname(os.path.abspath(__file__))
_WORKER_PID_FILE = os.path.join(_BASE_DIR, ".huey_worker.pid")


def _start_huey_worker():
    """Запускает huey_consumer как дочерний процесс (один экземпляр)."""
    # В debug-режиме Flask reloader запускает create_app дважды;
    # воркер стартуем только в дочернем процессе (WERKZEUG_RUN_MAIN=true) или вне debug.
    if os.environ.get("FLASK_DEBUG") == "1" and os.environ.get("WERKZEUG_RUN_MAIN") != "true":
        return

    # Проверяем существующий воркер по PID-файлу
    if os.path.exists(_WORKER_PID_FILE):
        try:
            with open(_WORKER_PID_FILE) as f:
                pid = int(f.read().strip())
            os.kill(pid, 0)  # Процесс жив?
            logger.info("Huey-воркер уже запущен (PID %d)", pid)
            return
        except (OSError, ValueError):
            os.unlink(_WORKER_PID_FILE)

    consumer = os.path.join(os.path.dirname(sys.executable), "huey_consumer")
    proc = subprocess.Popen([consumer, "tasks.huey"], cwd=_BASE_DIR)

    with open(_WORKER_PID_FILE, "w") as f:
        f.write(str(proc.pid))

    def _cleanup():
        proc.terminate()
        try:
            os.unlink(_WORKER_PID_FILE)
        except OSError:
            pass

    atexit.register(_cleanup)
    logger.info("Huey-воркер запущен (PID %d)", proc.pid)


def create_app(config_class=Config):
    """Фабрика приложения Flask."""
    app = Flask(__name__)
    app.config.from_object(config_class)

    # Загрузка переводов
    app.translations = _load_translations()

    @app.context_processor
    def inject_translator():
        from datetime import datetime as _dt

        lang = request.cookies.get("lang", "ru")
        if lang not in app.translations:
            lang = "ru"
        strings = app.translations[lang]
        fallback = app.translations.get("ru", {})

        def _(key):
            val = strings.get(key)
            if val is not None:
                return val
            # Пробуем ru как fallback, если ключ отсутствует в текущем языке
            fb = fallback.get(key)
            if fb is not None:
                logger.warning("Missing i18n key '%s' in lang='%s', using ru fallback", key, lang)
                return fb
            logger.warning("Missing i18n key '%s' (no fallback)", key)
            return key

        try:
            _ls = _get_last_synced_human()
        except Exception:
            logger.debug("Не удалось получить last_synced", exc_info=True)
            _ls = None
        return {
            "_": _,
            "current_lang": lang,
            "current_year": _dt.now().year,
            "owner": app.config.get("OWNER_USERNAME", ""),
            "last_synced": _ls,
        }

    # Инициализация БД
    from flask_migrate import Migrate

    from models import db

    db.init_app(app)
    Migrate(app, db)

    # Регистрация маршрутов и обработчиков ошибок
    _register_cli(app)
    _register_routes(app)
    _register_error_handlers(app)

    if not app.config.get("TESTING"):
        _start_huey_worker()

    logger.info("Приложение запущено")
    return app


def _register_error_handlers(app):
    """Регистрация обработчиков HTTP-ошибок."""
    from werkzeug.exceptions import HTTPException

    @app.errorhandler(404)
    def not_found(e):
        return render_template("error.html", code=404, message=_t(app, "error_page_not_found")), 404

    @app.errorhandler(500)
    def internal_error(e):
        return render_template("error.html", code=500, message=_t(app, "error_internal")), 500

    @app.errorhandler(Exception)
    def unhandled_exception(e):
        # HTTP-исключения отдаём своим обработчикам (404/500/etc.)
        if isinstance(e, HTTPException):
            return e
        logger.exception("Необработанная ошибка в обработчике запроса")
        return render_template("error.html", code=500, message=_t(app, "error_internal")), 500


def _t(app, key):
    """Получить перевод для текущего языка (для использования в роутах)."""
    lang = request.cookies.get("lang", "ru")
    if lang not in app.translations:
        lang = "ru"
    return app.translations[lang].get(key, key)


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


def _register_cli(app):
    """CLI-команды приложения."""

    @app.cli.command("sync-all")
    def sync_all():
        """Полный последовательный синк данных владельца (для cron)."""
        from sync_service import run_full_sync

        logger.info("Запуск flask sync-all для %s", app.config.get("OWNER_USERNAME"))
        run_full_sync(app)
        logger.info("flask sync-all завершён")


def _register_routes(app):
    """Регистрация маршрутов приложения."""

    @app.route("/set-lang/<lang>")
    def set_lang(lang):
        if lang not in ("ru", "en"):
            lang = "ru"
        resp = make_response(redirect(request.referrer or url_for("index")))
        resp.set_cookie("lang", lang, max_age=365 * 24 * 3600)
        return resp

    @app.route("/")
    def index():
        return render_template("index.html")

    @app.route("/stats/<username>/<int:year>")
    def stats(username, year):
        from discogs_api import fetch_prices, sync_collection
        from image_analyzer import cache_covers, get_cached_cover_url, get_dominant_colors
        from models import CachedResult, UserRelease, db
        from stats_calculator import StatsCalculator

        # Проверяем параметр принудительного обновления
        force_refresh = request.args.get("refresh", "0") == "1"
        # Синхронизируем коллекцию
        try:
            result = sync_collection(username, force_refresh=force_refresh)
        except Exception:
            logger.exception("Ошибка при синхронизации коллекции %s", username)
            flash(_t(app, "flash_error_loading"), "error")
            return redirect(url_for("index"))

        if result is None:
            flash(f"{_t(app, 'flash_no_collection')} {username}", "error")
            return redirect(url_for("index"))

        # Получаем релизы: year=0 — за всё время, иначе за конкретный год
        query = UserRelease.query.filter_by(username=username)
        if year != 0:
            query = query.filter_by(year_added=year)
        releases = query.order_by(UserRelease.date_added).all()

        if not releases:
            label = (
                _t(app, "flash_no_data_all_time")
                if year == 0
                else f"{_t(app, 'flash_no_data_for_year').replace('{year}', str(year))}"
            )
            flash(
                f"{_t(app, 'flash_no_data_for_period')} {label} {_t(app, 'flash_no_data_for_user')} {username}",
                "warning",
            )
            return redirect(url_for("index"))

        # Подгружаем цены — только если ещё не пытались для этого юзера/года
        prices_cached = CachedResult.query.filter_by(
            username=username, year=year, key="prices_fetched"
        ).first()
        if not prices_cached:
            try:
                fetch_prices(releases, limit=50)
                db.session.add(
                    CachedResult(username=username, year=year, key="prices_fetched", value="1")
                )
                db.session.commit()
            except Exception:
                db.session.rollback()
                logger.debug("Не удалось загрузить цены")

        # Загружаем страны — country нет в basic_information коллекции, нужен /releases/{id}
        countries_cached = CachedResult.query.filter_by(
            username=username, year=0, key="countries_fetched"
        ).first()
        if not countries_cached or force_refresh:
            try:
                from discogs_api import sync_countries

                all_ur = UserRelease.query.filter_by(username=username).all()
                sync_countries(all_ur)
                # Помечаем как выполненное только если у всех заполнено
                if not any(not ur.release.country for ur in all_ur):
                    if countries_cached:
                        countries_cached.value = "1"
                    else:
                        db.session.add(
                            CachedResult(
                                username=username, year=0, key="countries_fetched", value="1"
                            )
                        )
                    db.session.commit()
            except Exception:
                db.session.rollback()
                logger.debug("Не удалось загрузить страны")

        # Вычисляем статистику
        calc = StatsCalculator(releases)
        all_stats = calc.get_all_stats()

        # Анализ цветов — кешируем результат в БД
        dominant_colors = []
        colors_cache = CachedResult.query.filter_by(
            username=username, year=year, key="dominant_colors"
        ).first()
        if colors_cache and not force_refresh:
            dominant_colors = json.loads(colors_cache.value)
        else:
            try:
                cover_list = calc.cover_urls()
                if cover_list:
                    # Кешируем обложки на диск
                    cache_covers(cover_list)
                    dominant_colors = get_dominant_colors(cover_list)
                    # Сохраняем результат в БД
                    if colors_cache:
                        colors_cache.value = json.dumps(dominant_colors)
                    else:
                        db.session.add(
                            CachedResult(
                                username=username,
                                year=year,
                                key="dominant_colors",
                                value=json.dumps(dominant_colors),
                            )
                        )
                    db.session.commit()
            except Exception:
                db.session.rollback()
                logger.debug("Не удалось проанализировать цвета обложек")

        # Локальные URL обложек (из кеша на диске)
        cover_urls = [get_cached_cover_url(url) for url in calc.cover_urls()]

        # Список годов, за которые есть данные (для навигации)
        available_years = sorted(
            {
                r.year_added
                for r in UserRelease.query.filter_by(username=username)
                .with_entities(UserRelease.year_added)
                .distinct()
            },
            reverse=True,
        )

        return render_template(
            "stats.html",
            username=username,
            year=year,
            stats=all_stats,
            heatmap_data=json.dumps(calc.heatmap_data()),
            cover_urls=cover_urls,
            dominant_colors=dominant_colors,
            available_years=available_years,
        )

    @app.route("/refresh/<username>/<int:year>")
    def refresh(username, year):
        """Принудительное обновление кеша."""
        return redirect(url_for("stats", username=username, year=year, refresh="1"))

    @app.route("/wishlist/<username>")
    def wishlist(username):
        from collections import defaultdict

        from discogs_api import get_sync_progress, sync_wantlist
        from models import MasterRelease, WantlistItem

        force_refresh = request.args.get("refresh", "0") == "1"

        has_cache = WantlistItem.query.filter_by(username=username).count() > 0

        # Если нет кеша или force_refresh — запускаем фоновую синхронизацию
        if not has_cache or force_refresh:
            progress = get_sync_progress(username)
            already_running = progress.get("status") == "syncing"

            if not already_running:

                def _bg_sync():
                    with app.app_context():
                        try:
                            sync_wantlist(username, force_refresh=force_refresh)
                        except Exception:
                            from discogs_api import _sync_progress

                            _sync_progress[username] = {
                                "status": "error",
                                "message": _t(app, "sync_error"),
                            }
                            logger.exception("Ошибка фоновой синхронизации wantlist %s", username)

                threading.Thread(target=_bg_sync, daemon=True).start()

            return render_template(
                "wishlist.html",
                username=username,
                master_groups=[],
                no_master=[],
                total_count=0,
                loading=True,
            )

        # Есть кеш — показываем данные
        items = (
            WantlistItem.query.filter_by(username=username)
            .order_by(WantlistItem.date_added.desc())
            .all()
        )

        if not items:
            flash(f"{_t(app, 'flash_wantlist_empty')} {username}", "warning")
            return redirect(url_for("index"))

        # Группировка по master_release_id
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
            username=username,
            master_groups=master_groups,
            no_master=no_master,
            total_count=len(items),
            loading=False,
        )

    @app.route("/api/wishlist/<username>/sync-status")
    def wishlist_sync_status(username):
        from discogs_api import get_sync_progress

        return jsonify(get_sync_progress(username))

    @app.route("/api/wishlist/<username>/data")
    def wishlist_data(username):
        from collections import defaultdict

        from models import MasterRelease, WantlistItem

        items = (
            WantlistItem.query.filter_by(username=username)
            .order_by(WantlistItem.date_added.desc())
            .all()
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
                    "title": master.title if master else first.title,
                    "artist": master.artist if master else first.artist,
                    "cover_url": first.cover_url,
                    "count": len(group_items),
                    "year": master.year if master else None,
                }
            )

        master_groups.sort(key=lambda g: g["title"].lower())

        no_master_list = []
        for item in no_master:
            no_master_list.append(
                {
                    "title": item.title,
                    "artist": item.artist,
                    "cover_url": item.cover_url,
                    "format_description": item.format_description or item.format_type or "",
                }
            )

        return jsonify(
            {
                "master_groups": master_groups,
                "no_master": no_master_list,
                "total_count": len(items),
            }
        )

    @app.route("/wishlist/<username>/master/<int:master_id>")
    def wishlist_master(username, master_id):
        from discogs_api import DiscogsClient
        from models import MasterRelease, WantlistItem, db

        master = MasterRelease.query.get_or_404(master_id)

        items = (
            WantlistItem.query.filter_by(username=username)
            .join(WantlistItem.release)
            .filter_by(master_release_id=master_id)
            .order_by(WantlistItem.date_added.desc())
            .all()
        )

        # Обновляем community stats + marketplace + condition stats
        client = DiscogsClient()
        for item in items:
            rel = item.release
            try:
                details = client.get_release_details(rel.discogs_id)
                if details:
                    community = details.get("community", {})
                    rel.community_have = community.get("have")
                    rel.community_want = community.get("want")
                market = client.get_marketplace_stats(rel.discogs_id)
                if market:
                    rel.lowest_price = market.get("lowest_price", {}).get("value")
                    rel.num_for_sale = market.get("num_for_sale")
            except Exception:
                pass
        db.session.commit()

        return render_template(
            "wishlist_master.html",
            username=username,
            master=master,
            items=items,
        )

    @app.route("/wishlist/<username>/label/<label_name>")
    def wishlist_label(username, label_name):
        from collections import defaultdict

        from models import MasterRelease, Release, WantlistItem

        items = (
            WantlistItem.query.filter_by(username=username)
            .join(WantlistItem.release)
            .filter(Release.label.contains(label_name))
            .order_by(WantlistItem.date_added.desc())
            .all()
        )

        # Группировка по master_release_id
        groups = defaultdict(list)
        no_master = []
        for item in items:
            mid = item.release.master_release_id if item.release else None
            if mid:
                groups[mid].append(item)
            else:
                no_master.append(item)

        releases = []
        for mid, group_items in groups.items():
            master = MasterRelease.query.get(mid)
            first = group_items[0]
            releases.append(
                {
                    "title": master.title if master else first.title,
                    "artist": master.artist if master else first.artist,
                    "cover_url": first.cover_url,
                    "count": len(group_items),
                    "year": master.year if master else None,
                    "url": url_for("wishlist_master", username=username, master_id=mid),
                    "discogs_id": first.discogs_id,
                }
            )
        for item in no_master:
            releases.append(
                {
                    "title": item.title,
                    "artist": item.artist,
                    "cover_url": item.cover_url,
                    "count": 1,
                    "year": item.release.release_year if item.release else None,
                    "url": None,
                    "discogs_id": item.discogs_id,
                }
            )

        releases.sort(key=lambda r: r["title"].lower())

        return render_template(
            "label_releases.html",
            label_name=label_name,
            items=releases,
            back_url=url_for("wishlist", username=username),
            back_text=_t(app, "back_to_list"),
        )

    @app.route("/playlists/<int:playlist_id>/label/<label_name>")
    def playlist_label(playlist_id, label_name):
        from models import MasterRelease, PlaylistMaster, Release, SpotifyPlaylist

        SpotifyPlaylist.query.get_or_404(playlist_id)

        results = (
            Release.query.join(MasterRelease)
            .join(MasterRelease.playlist_masters)
            .filter(
                PlaylistMaster.playlist_id == playlist_id,
                Release.label.contains(label_name),
            )
            .all()
        )

        releases = []
        for r in results:
            releases.append(
                {
                    "title": r.title,
                    "artist": r.master_release.artist if r.master_release else r.artist,
                    "cover_url": r.cover_url,
                    "count": 1,
                    "year": r.release_year,
                    "url": r.discogs_url,
                    "images_json": "[]",
                }
            )

        releases.sort(key=lambda r: r["title"].lower())

        return render_template(
            "label_releases.html",
            label_name=label_name,
            items=releases,
            back_url=url_for("playlist_detail", playlist_id=playlist_id),
            back_text=_t(app, "playlist_back"),
        )

    @app.route("/api/wishlist/<username>/colors")
    def wishlist_colors(username):
        """Фоновая загрузка обложек + анализ цветов для wantlist."""
        from image_analyzer import cache_covers, get_cached_cover_url, get_dominant_colors
        from models import CachedResult, WantlistItem, db

        force_refresh = request.args.get("refresh", "0") == "1"

        # Проверяем кеш
        colors_cache = CachedResult.query.filter_by(
            username=username, year=0, key="wishlist_colors"
        ).first()
        if colors_cache and not force_refresh:
            cached = json.loads(colors_cache.value)
            return jsonify(cached)

        # Собираем URL обложек
        items = WantlistItem.query.filter_by(username=username).all()
        cover_urls = [item.cover_url for item in items if item.cover_url]

        if not cover_urls:
            return jsonify({"colors": [], "covers": []})

        # Кешируем обложки на диск и анализируем цвета
        cache_covers(cover_urls)
        dominant_colors = get_dominant_colors(cover_urls)
        local_covers = [get_cached_cover_url(url) for url in cover_urls]

        result = {"colors": dominant_colors, "covers": local_covers}

        # Сохраняем в БД-кеш
        if colors_cache:
            colors_cache.value = json.dumps(result)
        else:
            db.session.add(
                CachedResult(
                    username=username, year=0, key="wishlist_colors", value=json.dumps(result)
                )
            )
        db.session.commit()

        return jsonify(result)

    @app.route("/api/release/<int:discogs_id>/images")
    def release_images(discogs_id):
        """Ленивая подгрузка изображений релиза."""
        from models import Release, ReleaseImage, db

        release = Release.query.filter_by(discogs_id=discogs_id).first()
        if not release:
            return jsonify({"error": "Release not found"}), 404

        existing = (
            ReleaseImage.query.filter_by(release_id=release.id)
            .order_by(ReleaseImage.position)
            .all()
        )
        if existing:
            return jsonify([img.to_dict() for img in existing])

        # Ленивая загрузка через API
        from discogs_api import DiscogsClient, _save_release_images

        client = DiscogsClient()
        try:
            data = client.get_release_details(discogs_id)
            if data and data.get("images"):
                _save_release_images(release, data["images"])
                db.session.commit()
                images = (
                    ReleaseImage.query.filter_by(release_id=release.id)
                    .order_by(ReleaseImage.position)
                    .all()
                )
                return jsonify([img.to_dict() for img in images])
        except Exception:
            logger.debug("Не удалось загрузить изображения для релиза %d", discogs_id)

        return jsonify([])

    @app.route("/playlists")
    def playlists():
        from models import SpotifyPlaylist

        items = SpotifyPlaylist.query.order_by(SpotifyPlaylist.created_at.desc()).all()
        return render_template("playlists.html", playlists=items)

    @app.route("/playlists", methods=["POST"])
    def playlists_add():
        from spotify_api import sync_playlist

        url = request.form.get("url", "").strip()
        if not url:
            flash(_t(app, "playlist_enter_url"), "error")
            return redirect(url_for("playlists"))

        try:
            playlist = sync_playlist(url)
        except Exception:
            logger.exception("Ошибка при синхронизации плейлиста")
            flash(_t(app, "playlist_sync_error"), "error")
            return redirect(url_for("playlists"))

        if playlist is None:
            flash(_t(app, "playlist_invalid_url"), "error")
            return redirect(url_for("playlists"))

        return redirect(url_for("playlist_detail", playlist_id=playlist.id))

    @app.route("/playlists/<int:playlist_id>")
    def playlist_detail(playlist_id):
        from models import CachedResult, PlaylistMaster, Release, SpotifyPlaylist

        playlist = SpotifyPlaylist.query.get_or_404(playlist_id)

        per_page = 40
        page = request.args.get("page", 1, type=int)

        pm_query = PlaylistMaster.query.filter_by(playlist_id=playlist.id).order_by(
            PlaylistMaster.id
        )
        total_count = pm_query.count()
        pm_items = pm_query.all()

        # Статистика по всем альбомам
        all_albums = []
        for pm in pm_items:
            master = pm.master
            releases = Release.query.filter_by(master_release_id=master.id).all()
            all_albums.append(
                {
                    "master": master,
                    "track_names": json.loads(pm.track_names) if pm.track_names else [],
                    "releases": releases,
                }
            )

        # Пагинация
        total_pages = max(1, (total_count + per_page - 1) // per_page)
        page = min(page, total_pages)
        start = (page - 1) * per_page
        albums_page = all_albums[start : start + per_page]

        # Статус поиска из БД — чтобы сразу рендерить правильное состояние кнопки
        progress_rec = CachedResult.query.filter_by(
            username="__huey__", year=playlist_id, key="vinyl_search_progress"
        ).first()
        search_status = json.loads(progress_rec.value) if progress_rec else {"status": "idle"}

        return render_template(
            "playlist_detail.html",
            playlist=playlist,
            albums=albums_page,
            all_albums=all_albums,
            page=page,
            total_pages=total_pages,
            search_status=search_status,
        )

    @app.route("/playlists/<int:playlist_id>/albums/<int:master_id>")
    def playlist_album(playlist_id, master_id):
        from models import MasterRelease, PlaylistMaster, Release, SpotifyPlaylist

        per_page = 24
        page = request.args.get("page", 1, type=int)

        playlist = SpotifyPlaylist.query.get_or_404(playlist_id)
        master = MasterRelease.query.get_or_404(master_id)
        pm = PlaylistMaster.query.filter_by(
            playlist_id=playlist.id, master_release_id=master.id
        ).first()
        track_names = json.loads(pm.track_names) if pm and pm.track_names else []

        release_query = Release.query.filter_by(master_release_id=master.id)
        total_releases = release_query.count()
        total_pages = max(1, (total_releases + per_page - 1) // per_page)
        page = min(page, total_pages)
        releases = release_query.offset((page - 1) * per_page).limit(per_page).all()

        return render_template(
            "playlist_album.html",
            playlist=playlist,
            master=master,
            track_names=track_names,
            releases=releases,
            page=page,
            total_pages=total_pages,
            total_releases=total_releases,
        )

    @app.route("/playlists/<int:playlist_id>/delete", methods=["POST"])
    def playlist_delete(playlist_id):
        from models import SpotifyPlaylist, db

        playlist = SpotifyPlaylist.query.get_or_404(playlist_id)
        db.session.delete(playlist)
        db.session.commit()
        return redirect(url_for("playlists"))

    @app.route(
        "/api/playlists/<int:playlist_id>/albums/<int:master_id>/refresh-vinyl", methods=["POST"]
    )
    def refresh_album_vinyl(playlist_id, master_id):
        from discogs_api import DiscogsClient, build_release_from_search
        from models import MasterRelease, Release, ReleaseImage, SpotifyPlaylist, db

        SpotifyPlaylist.query.get_or_404(playlist_id)
        master = MasterRelease.query.get_or_404(master_id)

        # Удаляем старые результаты поиска (только с discogs_id, чтобы не трогать ручные)
        Release.query.filter_by(master_release_id=master_id).filter(
            Release.discogs_id.isnot(None)
        ).delete(synchronize_session=False)
        db.session.commit()

        try:
            client = DiscogsClient()
            results = client.search_vinyl(master.artist, master.title, max_results=None)
            added = 0
            for r in results:
                # Ручное обновление — детали для всех результатов
                release, images_list = build_release_from_search(
                    r, master_id, master.artist, master.title, client, fetch_details=True
                )
                # Проверяем дубликат
                if (
                    release.discogs_id
                    and Release.query.filter_by(discogs_id=release.discogs_id).first()
                ):
                    continue
                db.session.add(release)
                db.session.flush()
                for pos, img_url in enumerate(images_list):
                    db.session.add(
                        ReleaseImage(release_id=release.id, image_url=img_url, position=pos)
                    )
                added += 1
            db.session.commit()
            return jsonify({"status": "success", "count": added})
        except Exception as e:
            logger.exception("Ошибка обновления винилов для мастер-релиза %d", master_id)
            return jsonify({"status": "error", "message": str(e)}), 500

    @app.route("/api/playlists/<int:playlist_id>/search-vinyl", methods=["POST"])
    def search_vinyl_start(playlist_id):
        import json

        from models import CachedResult, SpotifyPlaylist, db
        from tasks import search_vinyl_for_playlist

        SpotifyPlaylist.query.get_or_404(playlist_id)

        # Не запускаем повторно если уже идёт поиск
        progress = CachedResult.query.filter_by(
            username="__huey__", year=playlist_id, key="vinyl_search_progress"
        ).first()
        if progress:
            data = json.loads(progress.value)
            if data.get("status") == "searching":
                return jsonify({"status": "already_running"})

        # Сразу пишем "searching" — страница при перезагрузке покажет правильное состояние
        # до того как воркер успеет сделать первый _update_progress
        searching_value = json.dumps({"status": "searching", "current": 0, "total": 0})
        if progress:
            progress.value = searching_value
        else:
            db.session.add(
                CachedResult(
                    username="__huey__",
                    year=playlist_id,
                    key="vinyl_search_progress",
                    value=searching_value,
                )
            )
        db.session.commit()

        search_vinyl_for_playlist(playlist_id)
        return jsonify({"status": "started"})

    @app.route("/api/playlists/<int:playlist_id>/search-status")
    def search_vinyl_status(playlist_id):
        import json

        from models import CachedResult

        rec = CachedResult.query.filter_by(
            username="__huey__", year=playlist_id, key="vinyl_search_progress"
        ).first()
        if rec:
            return jsonify(json.loads(rec.value))
        return jsonify({"status": "idle"})

    @app.route("/api/sync", methods=["POST"])
    def sync_start():
        from tasks import trigger_full_sync

        trigger_full_sync()
        return jsonify({"status": "started"})

    @app.route("/api/sync/status")
    def sync_status():
        from sync_service import get_status

        return jsonify(get_status())

    @app.route("/compare/<username>")
    def compare(username):
        from models import UserRelease
        from stats_calculator import StatsCalculator

        # Получаем параметры — годы для сравнения
        year1 = request.args.get("year1", type=int)
        year2 = request.args.get("year2", type=int)

        # Список доступных годов
        available_years = sorted(
            {
                r.year_added
                for r in UserRelease.query.filter_by(username=username)
                .with_entities(UserRelease.year_added)
                .distinct()
            },
            reverse=True,
        )

        if not available_years:
            flash(_t(app, "flash_no_user_data").replace("{username}", username), "warning")
            return redirect(url_for("index"))

        stats1 = None
        stats2 = None

        if year1:
            releases1 = UserRelease.query.filter_by(username=username, year_added=year1).all()
            if releases1:
                stats1 = StatsCalculator(releases1).get_all_stats()

        if year2:
            releases2 = UserRelease.query.filter_by(username=username, year_added=year2).all()
            if releases2:
                stats2 = StatsCalculator(releases2).get_all_stats()

        return render_template(
            "compare.html",
            username=username,
            available_years=available_years,
            year1=year1,
            year2=year2,
            stats1=stats1,
            stats2=stats2,
        )


if __name__ == "__main__":
    app = create_app()
    app.run(port=5009, debug=True)
