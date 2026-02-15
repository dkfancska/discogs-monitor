"""Модели базы данных для кеширования данных Discogs."""

from flask_sqlalchemy import SQLAlchemy

db = SQLAlchemy()

from models.cached_result import CachedResult  # noqa: E402
from models.master_release import MasterRelease  # noqa: E402
from models.release import Release  # noqa: E402
from models.user_goal import UserGoal  # noqa: E402
from models.user_release import UserRelease  # noqa: E402
from models.wantlist_item import WantlistItem  # noqa: E402

__all__ = [
    "db",
    "MasterRelease",
    "Release",
    "UserRelease",
    "UserGoal",
    "CachedResult",
    "WantlistItem",
]
