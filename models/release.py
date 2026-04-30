"""Модель релиза из коллекции Discogs."""

from models import db


class Release(db.Model):
    """Релиз из коллекции Discogs."""

    __tablename__ = "releases"

    id = db.Column(db.Integer, primary_key=True)
    discogs_id = db.Column(db.Integer, unique=True, nullable=True)
    discogs_url = db.Column(db.String(1000), nullable=True)
    title = db.Column(db.String(500), nullable=False)
    artist = db.Column(db.String(500), nullable=False)

    # Информация о релизе
    release_year = db.Column(db.Integer)
    genres = db.Column(db.Text)  # JSON-строка
    label = db.Column(db.String(500))
    format_type = db.Column(db.String(100))  # Vinyl, CD, Cassette и т.д.
    format_description = db.Column(
        db.String(500)
    )  # "Vinyl, 10", EP, Limited Edition, Black/Gray Marble"
    country = db.Column(db.String(200))

    # Статистика и медиа
    community_have = db.Column(db.Integer)  # кол-во копий в Discogs
    community_want = db.Column(db.Integer)  # кол-во в вишлистах
    lowest_price = db.Column(db.Float)  # минимальная цена на маркетплейсе
    num_for_sale = db.Column(db.Integer)  # кол-во на продаже
    cover_url = db.Column(db.String(1000))

    # Связь с мастер-релизом
    master_release_id = db.Column(db.Integer, db.ForeignKey("master_releases.id"), nullable=True)
    master_release = db.relationship("MasterRelease", back_populates="releases", lazy="joined")

    # Изображения релиза
    images = db.relationship(
        "ReleaseImage", back_populates="release", lazy="select", order_by="ReleaseImage.position"
    )

    # Связь с пользователями
    user_releases = db.relationship("UserRelease", back_populates="release", lazy="select")

    def __repr__(self):
        return f"<Release {self.artist} - {self.title}>"
