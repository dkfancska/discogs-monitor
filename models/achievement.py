"""Модель достижения пользователя."""

from datetime import datetime, timezone

from models import db


class Achievement(db.Model):
    """Достижение пользователя."""

    __tablename__ = "achievements"

    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(200), nullable=False, index=True)
    achievement_type = db.Column(db.String(100), nullable=False)
    unlocked_date = db.Column(
        db.DateTime, nullable=False, default=lambda: datetime.now(timezone.utc)
    )
    year = db.Column(db.Integer, nullable=False)

    __table_args__ = (
        db.UniqueConstraint("username", "achievement_type", "year", name="uq_achievement"),
    )

    def __repr__(self):
        return f"<Achievement {self.username}: {self.achievement_type}>"
