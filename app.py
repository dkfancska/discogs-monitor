import logging

from flask import Flask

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
        from flask import render_template

        return render_template("index.html")

    @app.route("/stats/<username>/<int:year>")
    def stats(username, year):
        from flask import render_template

        return render_template("stats.html", username=username, year=year)

    @app.route("/compare/<username>")
    def compare(username):
        from flask import render_template

        return render_template("compare.html", username=username)


if __name__ == "__main__":
    app = create_app()
    app.run(debug=True)
