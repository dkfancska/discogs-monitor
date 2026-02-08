"""Модели базы данных для кеширования данных Discogs."""

from datetime import datetime, timezone

from flask_sqlalchemy import SQLAlchemy

db = SQLAlchemy()


class Release(db.Model):
    """Релиз из коллекции Discogs."""

    __tablename__ = "releases"

    id = db.Column(db.Integer, primary_key=True)
    discogs_id = db.Column(db.Integer, nullable=False)
    title = db.Column(db.String(500), nullable=False)
    artist = db.Column(db.String(500), nullable=False)

    # Дата добавления в коллекцию
    date_added = db.Column(db.DateTime, nullable=False)
    year_added = db.Column(db.Integer, nullable=False, index=True)
    month_added = db.Column(db.Integer, nullable=False)
    day_of_week_added = db.Column(db.Integer, nullable=False)  # 0=пн, 6=вс

    # Информация о релизе
    release_year = db.Column(db.Integer)
    genres = db.Column(db.Text)  # JSON-строка
    label = db.Column(db.String(500))
    format_type = db.Column(db.String(100))  # Vinyl, CD, Cassette и т.д.
    country = db.Column(db.String(200))

    # Статистика и медиа
    community_have = db.Column(db.Integer)  # кол-во копий в Discogs
    lowest_price = db.Column(db.Float)
    cover_url = db.Column(db.String(1000))

    # Привязка к пользователю
    username = db.Column(db.String(200), nullable=False, index=True)

    # Уникальность: один релиз на пользователя
    __table_args__ = (db.UniqueConstraint("discogs_id", "username", name="uq_release_user"),)

    def __repr__(self):
        return f"<Release {self.artist} - {self.title}>"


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


class UserGoal(db.Model):
    """Цель пользователя на год."""

    __tablename__ = "user_goals"

    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(200), nullable=False, index=True)
    year = db.Column(db.Integer, nullable=False)
    target_count = db.Column(db.Integer, nullable=False)

    __table_args__ = (db.UniqueConstraint("username", "year", name="uq_user_goal"),)

    def __repr__(self):
        return f"<UserGoal {self.username} {self.year}: {self.target_count}>"
