import logging

from flask import Flask, flash, redirect, render_template, request, url_for

from config import Config

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
)
logger = logging.getLogger(__name__)


def create_app(config_class=Config):
    """Фабрика приложения Flask."""
    app = Flask(__name__)
    app.config.from_object(config_class)

    # Инициализация БД
    from models import db

    db.init_app(app)
    with app.app_context():
        db.create_all()

    # Регистрация маршрутов
    _register_routes(app)

    logger.info("Приложение запущено")
    return app


def _register_routes(app):
    """Регистрация маршрутов приложения."""

    @app.route("/")
    def index():
        return render_template("index.html")

    @app.route("/stats/<username>/<int:year>")
    def stats(username, year):
        import json

        from achievements import check_achievements
        from discogs_api import sync_collection
        from models import Release, UserGoal
        from stats_calculator import StatsCalculator

        # Проверяем параметр принудительного обновления
        force_refresh = request.args.get("refresh", "0") == "1"
        goal = request.args.get("goal", type=int)

        # Сохраняем цель если передана
        if goal:
            _save_goal(username, year, goal)

        # Синхронизируем коллекцию
        result = sync_collection(username, force_refresh=force_refresh)
        if result is None:
            flash(f"Не удалось загрузить коллекцию для пользователя {username}", "error")
            return redirect(url_for("index"))

        # Получаем релизы за выбранный год
        releases = (
            Release.query.filter_by(username=username, year_added=year)
            .order_by(Release.date_added)
            .all()
        )

        if not releases:
            flash(f"Нет данных за {year} год для пользователя {username}", "warning")
            return redirect(url_for("index"))

        # Вычисляем статистику
        calc = StatsCalculator(releases)
        all_stats = calc.get_all_stats()

        # Проверяем достижения
        achievements = check_achievements(releases, all_stats, username, year)

        # Получаем цель пользователя
        user_goal = UserGoal.query.filter_by(username=username, year=year).first()

        return render_template(
            "stats.html",
            username=username,
            year=year,
            stats=all_stats,
            achievements=achievements,
            heatmap_data=json.dumps(calc.heatmap_data()),
            cover_urls=calc.cover_urls(),
            user_goal=user_goal,
        )

    @app.route("/refresh/<username>/<int:year>")
    def refresh(username, year):
        """Принудительное обновление кеша."""
        return redirect(url_for("stats", username=username, year=year, refresh="1"))

    @app.route("/compare/<username>")
    def compare(username):
        return render_template("compare.html", username=username)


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
    app.run(debug=True)
