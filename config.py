import os


class Config:
    """Конфигурация приложения."""

    SECRET_KEY = os.environ.get("SECRET_KEY", "dev-secret-key-change-in-production")
    SQLALCHEMY_DATABASE_URI = os.environ.get("DATABASE_URL", "sqlite:///discogs_cache.db")
    SQLALCHEMY_TRACK_MODIFICATIONS = False

    # Discogs API
    DISCOGS_USER_AGENT = os.environ.get(
        "DISCOGS_USER_AGENT", "DiscogsYearReview/1.0 +http://localhost:5000"
    )
    DISCOGS_PERSONAL_TOKEN = os.environ.get("DISCOGS_PERSONAL_TOKEN", "")
    DISCOGS_RATE_LIMIT_DELAY = 1.0  # секунды между запросами к API

    # Кеширование
    CACHE_TIMEOUT = 3600  # 1 час в секундах
