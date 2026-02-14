"""Модель кеша вычисленных результатов."""

from datetime import datetime, timezone

from models import db


class CachedResult(db.Model):
    """Кеш вычисленных результатов (цвета, статистика и т.д.)."""

    __tablename__ = "cached_results"

    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(200), nullable=False, index=True)
    year = db.Column(db.Integer, nullable=False)
    key = db.Column(db.String(100), nullable=False)  # "dominant_colors", "prices_fetched" и т.д.
    value = db.Column(db.Text, nullable=False)  # JSON
    created_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))

    __table_args__ = (db.UniqueConstraint("username", "year", "key", name="uq_cached_result"),)
