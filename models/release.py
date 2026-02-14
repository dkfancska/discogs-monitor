"""Модель релиза из коллекции Discogs."""

from models import db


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
    is_manual_price = db.Column(db.Boolean, default=False, nullable=False, server_default="0")
    cover_url = db.Column(db.String(1000))

    # Привязка к пользователю
    username = db.Column(db.String(200), nullable=False, index=True)

    # Уникальность: один релиз на пользователя
    __table_args__ = (db.UniqueConstraint("discogs_id", "username", name="uq_release_user"),)

    def __repr__(self):
        return f"<Release {self.artist} - {self.title}>"
