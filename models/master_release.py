"""Модель мастер-релиза Discogs (группировка версий)."""

from models import db


class MasterRelease(db.Model):
    """Мастер-релиз — объединяет разные версии одного альбома."""

    __tablename__ = "master_releases"

    id = db.Column(db.Integer, primary_key=True)
    discogs_master_id = db.Column(db.Integer, unique=True, nullable=False)
    title = db.Column(db.String(500), nullable=False)
    artist = db.Column(db.String(500), nullable=False)
    year = db.Column(db.Integer)  # год оригинального альбома

    releases = db.relationship("Release", back_populates="master_release", lazy="select")

    def __repr__(self):
        return f"<MasterRelease {self.artist} - {self.title}>"
