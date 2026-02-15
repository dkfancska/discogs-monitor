import json
import logging
import threading

from flask import Flask, flash, jsonify, redirect, render_template, request, url_for

from config import Config

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
)
logger = logging.getLogger(__name__)


def _run_migrations(db):
    """Ручные миграции для существующей БД."""
    from sqlalchemy import inspect, text

    inspector = inspect(db.engine)
    tables = inspector.get_table_names()

    # Миграция: декомпозиция Release → Release + MasterRelease + UserRelease
    if "releases" in tables:
        columns = [c["name"] for c in inspector.get_columns("releases")]

        # Старая схема содержит username — нужна миграция
        if "username" in columns:
            logger.info("Миграция: декомпозиция Release → Release + MasterRelease + UserRelease")

            # db.create_all() мог создать пустые таблицы — удаляем перед миграцией
            for tbl in ("user_releases", "master_releases"):
                if tbl in tables:
                    db.session.execute(text(f"DROP TABLE {tbl}"))

            # 1. Создать таблицу master_releases
            db.session.execute(
                text(
                    """
                    CREATE TABLE IF NOT EXISTS master_releases (
                        id INTEGER PRIMARY KEY,
                        discogs_master_id INTEGER UNIQUE NOT NULL,
                        title VARCHAR(500) NOT NULL,
                        artist VARCHAR(500) NOT NULL
                    )
                """
                )
            )

            # 2. Создать таблицу user_releases из данных старой releases
            db.session.execute(
                text(
                    """
                    CREATE TABLE user_releases (
                        id INTEGER PRIMARY KEY,
                        username VARCHAR(200) NOT NULL,
                        release_id INTEGER,
                        date_added DATETIME NOT NULL,
                        year_added INTEGER NOT NULL,
                        month_added INTEGER NOT NULL,
                        day_of_week_added INTEGER NOT NULL,
                        lowest_price FLOAT,
                        is_manual_price BOOLEAN NOT NULL DEFAULT 0,
                        UNIQUE(release_id, username)
                    )
                """
                )
            )
            db.session.execute(
                text("CREATE INDEX ix_user_releases_username ON user_releases(username)")
            )
            db.session.execute(
                text("CREATE INDEX ix_user_releases_year_added ON user_releases(year_added)")
            )

            # 3. Дедупликация: оставляем MIN(id) для каждого discogs_id
            # Вставляем user_releases с временным release_id = старый id
            has_manual = "is_manual_price" in columns
            if has_manual:
                db.session.execute(
                    text(
                        """
                        INSERT INTO user_releases
                            (username, release_id, date_added, year_added,
                             month_added, day_of_week_added, lowest_price, is_manual_price)
                        SELECT username, id, date_added, year_added,
                               month_added, day_of_week_added, lowest_price, is_manual_price
                        FROM releases
                    """
                    )
                )
            else:
                db.session.execute(
                    text(
                        """
                        INSERT INTO user_releases
                            (username, release_id, date_added, year_added,
                             month_added, day_of_week_added, lowest_price, is_manual_price)
                        SELECT username, id, date_added, year_added,
                               month_added, day_of_week_added, lowest_price, 0
                        FROM releases
                    """
                    )
                )

            # 4. Пересоздать releases без user-полей (SQLite не умеет DROP COLUMN)
            db.session.execute(text("ALTER TABLE releases RENAME TO releases_old"))
            db.session.execute(
                text(
                    """
                    CREATE TABLE releases (
                        id INTEGER PRIMARY KEY,
                        discogs_id INTEGER UNIQUE NOT NULL,
                        title VARCHAR(500) NOT NULL,
                        artist VARCHAR(500) NOT NULL,
                        release_year INTEGER,
                        genres TEXT,
                        label VARCHAR(500),
                        format_type VARCHAR(100),
                        country VARCHAR(200),
                        community_have INTEGER,
                        cover_url VARCHAR(1000),
                        master_release_id INTEGER REFERENCES master_releases(id)
                    )
                """
                )
            )

            # 5. Копируем уникальные релизы (дедупликация по discogs_id)
            db.session.execute(
                text(
                    """
                    INSERT INTO releases
                        (id, discogs_id, title, artist, release_year, genres,
                         label, format_type, country, community_have, cover_url)
                    SELECT MIN(id), discogs_id, title, artist, release_year, genres,
                           label, format_type, country, community_have, cover_url
                    FROM releases_old
                    GROUP BY discogs_id
                """
                )
            )

            # 6. Обновить FK в user_releases: старый id → новый id (MIN)
            db.session.execute(
                text(
                    """
                    UPDATE user_releases
                    SET release_id = (
                        SELECT r.id FROM releases r
                        JOIN releases_old ro ON ro.discogs_id = r.discogs_id
                        WHERE ro.id = user_releases.release_id
                    )
                """
                )
            )

            # 7. Удалить старую таблицу
            db.session.execute(text("DROP TABLE releases_old"))

            db.session.commit()
            logger.info("Миграция завершена")

    # Миграция: добавление year в master_releases
    if "master_releases" in tables:
        mr_columns = [c["name"] for c in inspector.get_columns("master_releases")]
        if "year" not in mr_columns:
            db.session.execute(text("ALTER TABLE master_releases ADD COLUMN year INTEGER"))
            db.session.commit()
            logger.info("Миграция: добавлено поле year в master_releases")

    # Миграция: добавление format_description в releases
    if "releases" in tables:
        rel_columns = [c["name"] for c in inspector.get_columns("releases")]
        if "format_description" not in rel_columns:
            db.session.execute(
                text("ALTER TABLE releases ADD COLUMN format_description VARCHAR(500)")
            )
            db.session.commit()
            logger.info("Миграция: добавлено поле format_description в releases")


def create_app(config_class=Config):
    """Фабрика приложения Flask."""
    app = Flask(__name__)
    app.config.from_object(config_class)

    # Инициализация БД
    from models import db

    db.init_app(app)
    with app.app_context():
        db.create_all()
        _run_migrations(db)

    # Регистрация маршрутов и обработчиков ошибок
    _register_routes(app)
    _register_error_handlers(app)

    logger.info("Приложение запущено")
    return app


def _register_error_handlers(app):
    """Регистрация обработчиков HTTP-ошибок."""

    @app.errorhandler(404)
    def not_found(e):
        return render_template("error.html", code=404, message="Страница не найдена"), 404

    @app.errorhandler(500)
    def internal_error(e):
        return render_template("error.html", code=500, message="Внутренняя ошибка сервера"), 500


def _register_routes(app):
    """Регистрация маршрутов приложения."""

    @app.route("/")
    def index():
        return render_template("index.html")

    @app.route("/stats/<username>/<int:year>")
    def stats(username, year):
        from discogs_api import fetch_prices, sync_collection
        from image_analyzer import cache_covers, get_cached_cover_url, get_dominant_colors
        from models import CachedResult, UserGoal, UserRelease, db
        from stats_calculator import StatsCalculator

        # Проверяем параметр принудительного обновления
        force_refresh = request.args.get("refresh", "0") == "1"
        goal = request.args.get("goal", type=int)

        # Сохраняем цель если передана
        if goal:
            _save_goal(username, year, goal)

        # Синхронизируем коллекцию
        try:
            result = sync_collection(username, force_refresh=force_refresh)
        except Exception:
            logger.exception("Ошибка при синхронизации коллекции %s", username)
            flash("Ошибка при загрузке данных из Discogs API", "error")
            return redirect(url_for("index"))

        if result is None:
            flash(f"Не удалось загрузить коллекцию для пользователя {username}", "error")
            return redirect(url_for("index"))

        # Получаем релизы: year=0 — за всё время, иначе за конкретный год
        query = UserRelease.query.filter_by(username=username)
        if year != 0:
            query = query.filter_by(year_added=year)
        releases = query.order_by(UserRelease.date_added).all()

        if not releases:
            label = "за всё время" if year == 0 else f"за {year} год"
            flash(f"Нет данных {label} для пользователя {username}", "warning")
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

        # Получаем цель пользователя
        user_goal = UserGoal.query.filter_by(username=username, year=year).first()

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
            user_goal=user_goal,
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
                                "message": "Ошибка синхронизации",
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
            flash(f"Wantlist пуст для пользователя {username}", "warning")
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
        from models import MasterRelease, WantlistItem

        master = MasterRelease.query.get_or_404(master_id)

        items = (
            WantlistItem.query.filter_by(username=username)
            .join(WantlistItem.release)
            .filter_by(master_release_id=master_id)
            .order_by(WantlistItem.date_added.desc())
            .all()
        )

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
            flash(
                f"Нет данных для пользователя {username}. Сначала загрузите статистику.", "warning"
            )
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


def _save_goal(username, year, target_count):
    """Сохраняет или обновляет цель пользователя."""
    from models import UserGoal, db

    existing = UserGoal.query.filter_by(username=username, year=year).first()
    if existing:
        existing.target_count = target_count
    else:
        db.session.add(UserGoal(username=username, year=year, target_count=target_count))
    db.session.commit()


if __name__ == "__main__":
    app = create_app()
    app.run(port=5009, debug=True)
