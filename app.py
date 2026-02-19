import json
import logging
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed

from dotenv import load_dotenv

load_dotenv()

from flask import (  # noqa: E402
    Flask,
    flash,
    jsonify,
    make_response,
    redirect,
    render_template,
    request,
    url_for,
)

from config import Config  # noqa: E402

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


def create_app(config_class=Config):
    """Фабрика приложения Flask."""
    app = Flask(__name__)
    app.config.from_object(config_class)

    # Загрузка переводов
    app.translations = _load_translations()

    @app.context_processor
    def inject_translator():
        lang = request.cookies.get("lang", "ru")
        if lang not in app.translations:
            lang = "ru"
        strings = app.translations[lang]

        def _(key):
            return strings.get(key, key)

        return {"_": _, "current_lang": lang}

    # Инициализация БД
    from flask_migrate import Migrate

    from models import db

    db.init_app(app)
    Migrate(app, db)

    # Регистрация маршрутов и обработчиков ошибок
    _register_routes(app)
    _register_error_handlers(app)

    logger.info("Приложение запущено")
    return app


def _register_error_handlers(app):
    """Регистрация обработчиков HTTP-ошибок."""

    @app.errorhandler(404)
    def not_found(e):
        return render_template("error.html", code=404, message=_t(app, "error_page_not_found")), 404

    @app.errorhandler(500)
    def internal_error(e):
        return render_template("error.html", code=500, message=_t(app, "error_internal")), 500


def _t(app, key):
    """Получить перевод для текущего языка (для использования в роутах)."""
    lang = request.cookies.get("lang", "ru")
    if lang not in app.translations:
        lang = "ru"
    return app.translations[lang].get(key, key)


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
        from models import PlaylistAlbum, SpotifyPlaylist, VinylSearchResult

        playlist = SpotifyPlaylist.query.get_or_404(playlist_id)
        pa_items = (
            PlaylistAlbum.query.filter_by(playlist_id=playlist.id).order_by(PlaylistAlbum.id).all()
        )

        albums = []
        for pa in pa_items:
            album = pa.album
            track_names = json.loads(pa.track_names) if pa.track_names else []
            vinyl = VinylSearchResult.query.filter_by(album_id=album.id).all()
            albums.append(
                {
                    "album": album,
                    "track_names": track_names,
                    "vinyl_results": vinyl,
                }
            )

        return render_template(
            "playlist_detail.html",
            playlist=playlist,
            albums=albums,
        )

    @app.route("/playlists/<int:playlist_id>/album/<int:album_id>")
    def playlist_album(playlist_id, album_id):
        from models import PlaylistAlbum, SpotifyAlbum, SpotifyPlaylist, VinylSearchResult

        playlist = SpotifyPlaylist.query.get_or_404(playlist_id)
        album = SpotifyAlbum.query.get_or_404(album_id)
        pa = PlaylistAlbum.query.filter_by(playlist_id=playlist.id, album_id=album.id).first()
        track_names = json.loads(pa.track_names) if pa and pa.track_names else []
        vinyl_results = VinylSearchResult.query.filter_by(album_id=album.id).all()

        return render_template(
            "playlist_album.html",
            playlist=playlist,
            album=album,
            track_names=track_names,
            vinyl_results=vinyl_results,
        )

    @app.route("/playlists/<int:playlist_id>/delete", methods=["POST"])
    def playlist_delete(playlist_id):
        from models import SpotifyPlaylist, db

        playlist = SpotifyPlaylist.query.get_or_404(playlist_id)
        db.session.delete(playlist)
        db.session.commit()
        return redirect(url_for("playlists"))

    # Прогресс поиска винилов по playlist_id
    _vinyl_search_progress = {}
    _vinyl_search_db_lock = threading.Lock()

    @app.route("/api/playlists/<int:playlist_id>/search-vinyl", methods=["POST"])
    def search_vinyl_start(playlist_id):
        from models import PlaylistAlbum, SpotifyPlaylist, VinylSearchResult, db

        playlist = SpotifyPlaylist.query.get_or_404(playlist_id)

        if _vinyl_search_progress.get(playlist_id, {}).get("status") == "searching":
            return jsonify({"status": "already_running"})

        _vinyl_search_progress[playlist_id] = {"status": "searching", "current": 0, "total": 0}

        def _search_album(album_id, artist, name):
            """Поиск винилов для одного альбома. Возвращает (album_id, vsr_list)."""
            from discogs_api import DiscogsClient, _build_format_description

            client = DiscogsClient()
            results = client.search_vinyl(artist, name)
            vsr_list = []
            for r in results[:3]:
                rid = r.get("id")
                cover = r.get("cover_image", "")
                if not cover or "spacer" in cover:
                    cover = r.get("thumb", "")
                images_list = []
                lowest_price = None
                num_for_sale = None
                fmt_desc = ", ".join(r.get("format", []))

                if rid:
                    try:
                        details = client.get_release_details(rid)
                        if details:
                            imgs = details.get("images", [])
                            images_list = [
                                img.get("uri", img.get("resource_url", ""))
                                for img in imgs
                                if img.get("uri") or img.get("resource_url")
                            ]
                            if not cover and images_list:
                                cover = images_list[0]
                            num_for_sale = details.get("num_for_sale")
                            lp = details.get("lowest_price")
                            if lp is not None:
                                lowest_price = float(lp)
                            if not fmt_desc:
                                fmt_desc = _build_format_description(details.get("formats", []))
                    except Exception:
                        logger.debug("Не удалось получить детали релиза %s", rid)

                vsr_list.append(
                    VinylSearchResult(
                        album_id=album_id,
                        discogs_id=rid,
                        discogs_url=f"https://www.discogs.com/release/{rid or ''}",
                        title=r.get("title", ""),
                        format_description=fmt_desc,
                        label=", ".join(r.get("label", [])),
                        country=r.get("country", ""),
                        year=int(r["year"]) if r.get("year") else None,
                        cover_url=cover if cover and "spacer" not in cover else "",
                        images_json=json.dumps(images_list) if images_list else None,
                        lowest_price=lowest_price,
                        num_for_sale=num_for_sale,
                    )
                )
            return album_id, vsr_list

        def _bg_search():
            with app.app_context():
                try:
                    pa_items = PlaylistAlbum.query.filter_by(playlist_id=playlist.id).all()
                    to_search = []
                    for pa in pa_items:
                        album = pa.album
                        if not VinylSearchResult.query.filter_by(album_id=album.id).first():
                            to_search.append((album.id, album.artist, album.name))
                    total = len(pa_items)
                    done_count = total - len(to_search)
                    _vinyl_search_progress[playlist_id] = {
                        "status": "searching",
                        "current": done_count,
                        "total": total,
                    }

                    with ThreadPoolExecutor(max_workers=3) as executor:
                        futures = {
                            executor.submit(_search_album, aid, art, nm): aid
                            for aid, art, nm in to_search
                        }
                        for future in as_completed(futures):
                            album_id, vsr_list = future.result()
                            with _vinyl_search_db_lock:
                                for vsr in vsr_list:
                                    db.session.add(vsr)
                                db.session.commit()
                            done_count += 1
                            _vinyl_search_progress[playlist_id] = {
                                "status": "searching",
                                "current": done_count,
                                "total": total,
                            }

                    _vinyl_search_progress[playlist_id] = {"status": "done"}
                except Exception:
                    logger.exception("Ошибка поиска винилов для плейлиста %d", playlist_id)
                    _vinyl_search_progress[playlist_id] = {"status": "error"}

        threading.Thread(target=_bg_search, daemon=True).start()
        return jsonify({"status": "started"})

    @app.route("/api/playlists/<int:playlist_id>/search-status")
    def search_vinyl_status(playlist_id):
        return jsonify(_vinyl_search_progress.get(playlist_id, {"status": "idle"}))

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
