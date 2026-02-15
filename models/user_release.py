"""Модель привязки релиза к пользователю."""

from sqlalchemy.ext.associationproxy import association_proxy

from models import db


class UserRelease(db.Model):
    """Привязка релиза к пользователю с датой добавления и ценой."""

    __tablename__ = "user_releases"

    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(200), nullable=False, index=True)
    release_id = db.Column(db.Integer, db.ForeignKey("releases.id"), nullable=False)

    # Дата добавления в коллекцию
    date_added = db.Column(db.DateTime, nullable=False)
    year_added = db.Column(db.Integer, nullable=False, index=True)
    month_added = db.Column(db.Integer, nullable=False)
    day_of_week_added = db.Column(db.Integer, nullable=False)  # 0=пн, 6=вс

    # Цена
    lowest_price = db.Column(db.Float)
    is_manual_price = db.Column(db.Boolean, default=False, nullable=False, server_default="0")

    __table_args__ = (db.UniqueConstraint("release_id", "username", name="uq_user_release"),)

    release = db.relationship("Release", back_populates="user_releases", lazy="joined")

    # association_proxy для обратной совместимости
    discogs_id = association_proxy("release", "discogs_id")
    title = association_proxy("release", "title")
    artist = association_proxy("release", "artist")

    @property
    def release_year(self):
        """Год оригинального альбома: мастер-релиз → релиз."""
        mr = self.release.master_release if self.release else None
        if mr and mr.year:
            return mr.year
        return self.release.release_year if self.release else None

    genres = association_proxy("release", "genres")
    label = association_proxy("release", "label")
    format_type = association_proxy("release", "format_type")
    country = association_proxy("release", "country")
    community_have = association_proxy("release", "community_have")
    cover_url = association_proxy("release", "cover_url")

    def __repr__(self):
        return f"<UserRelease {self.username}: {self.release_id}>"
