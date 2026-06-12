import os

from dotenv import load_dotenv

# Загружаем .env здесь тоже — чтобы pytest, flask db, huey_consumer
# и любые другие entry points видели переменные без явного вызова load_dotenv.
load_dotenv()


def _required_secret_key() -> str:
    key = os.environ.get("SECRET_KEY")
    if key:
        return key
    if os.environ.get("FLASK_DEBUG") == "1":
        return "dev-secret-key-NOT-FOR-PRODUCTION"
    raise RuntimeError(
        "SECRET_KEY environment variable is required (set in .env or pass to process)"
    )


class Config:
    """Конфигурация приложения."""

    SECRET_KEY = _required_secret_key()
    SQLALCHEMY_DATABASE_URI = os.environ.get("DATABASE_URL", "sqlite:///discogs_cache.db")
    SQLALCHEMY_TRACK_MODIFICATIONS = False

    # Discogs API
    DISCOGS_USER_AGENT = os.environ.get(
        "DISCOGS_USER_AGENT", "DiscogsYearReview/1.0 +http://localhost:5000"
    )
    DISCOGS_PERSONAL_TOKEN = os.environ.get("DISCOGS_PERSONAL_TOKEN", "")
    DISCOGS_RATE_LIMIT_DELAY = 1.0  # оставлено для совместимости
    # Список токенов для round-robin: DISCOGS_TOKENS=t1,t2,t3
    # Без токена — 25 req/min, с токеном — 60 req/min на каждый
    DISCOGS_TOKENS: list[str] = [
        t.strip()
        for t in os.environ.get(
            "DISCOGS_TOKENS", os.environ.get("DISCOGS_PERSONAL_TOKEN", "")
        ).split(",")
        if t.strip()
    ] or [""]  # [""] = без авторизации (25 req/min)

    # Spotify API — Client Credentials Flow
    SPOTIFY_CLIENT_ID = os.environ.get("SPOTIFY_CLIENT_ID", "")
    SPOTIFY_CLIENT_SECRET = os.environ.get("SPOTIFY_CLIENT_SECRET", "")

    # Владелец витрины — единственный пользователь Discogs (Discogs-handle).
    # Задаётся через переменную окружения OWNER_USERNAME (см. .env.example).
    OWNER_USERNAME = os.environ.get("OWNER_USERNAME", "")

    # Кеширование
    CACHE_TIMEOUT = 3600  # 1 час в секундах
