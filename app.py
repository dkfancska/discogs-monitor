import json
import logging

from flask import Flask, flash, redirect, render_template, request, url_for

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
    columns = [c["name"] for c in inspector.get_columns("releases")]
    if "is_manual_price" not in columns:
        db.session.execute(
            text("ALTER TABLE releases ADD COLUMN is_manual_price BOOLEAN NOT NULL DEFAULT 0")
        )
        db.session.commit()
        logger.info("Миграция: добавлено поле is_manual_price в releases")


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
        from achievements import check_achievements
        from discogs_api import fetch_prices, sync_collection
        from image_analyzer import cache_covers, get_cached_cover_url, get_dominant_colors
        from models import CachedResult, Release, UserGoal, db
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
        query = Release.query.filter_by(username=username)
        if year != 0:
            query = query.filter_by(year_added=year)
        releases = query.order_by(Release.date_added).all()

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

        # Проверяем достижения
        achievements = check_achievements(releases, all_stats, username, year)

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
                for r in Release.query.filter_by(username=username)
                .with_entities(Release.year_added)
                .distinct()
            },
            reverse=True,
        )

        return render_template(
            "stats.html",
            username=username,
            year=year,
            stats=all_stats,
            achievements=achievements,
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

    @app.route("/compare/<username>")
    def compare(username):
        from models import Release
        from stats_calculator import StatsCalculator

        # Получаем параметры — годы для сравнения
        year1 = request.args.get("year1", type=int)
        year2 = request.args.get("year2", type=int)

        # Список доступных годов
        available_years = sorted(
            {
                r.year_added
                for r in Release.query.filter_by(username=username)
                .with_entities(Release.year_added)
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
            releases1 = Release.query.filter_by(username=username, year_added=year1).all()
            if releases1:
                stats1 = StatsCalculator(releases1).get_all_stats()

        if year2:
            releases2 = Release.query.filter_by(username=username, year_added=year2).all()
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
