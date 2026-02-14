"""Модели базы данных для кеширования данных Discogs."""

from flask_sqlalchemy import SQLAlchemy

db = SQLAlchemy()

from models.achievement import Achievement  # noqa: E402
from models.cached_result import CachedResult  # noqa: E402
from models.release import Release  # noqa: E402
from models.user_goal import UserGoal  # noqa: E402

__all__ = ["db", "Release", "Achievement", "UserGoal", "CachedResult"]
