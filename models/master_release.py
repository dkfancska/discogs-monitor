"""Модель мастер-релиза Discogs (группировка версий)."""

from models import db


class MasterRelease(db.Model):
    """Мастер-релиз — объединяет разные версии одного альбома."""

    __tablename__ = "master_releases"

    id = db.Column(db.Integer, primary_key=True)
    discogs_master_id = db.Column(db.Integer, unique=True, nullable=True)
    spotify_album_id = db.Column(db.String(100), unique=True, nullable=True, index=True)
    title = db.Column(db.String(500), nullable=False)
    artist = db.Column(db.String(500), nullable=False)
    year = db.Column(db.Integer)  # год оригинального альбома
    image_url = db.Column(db.String(1000), nullable=True)
    album_type = db.Column(db.String(50), nullable=True)
    total_tracks = db.Column(db.Integer, nullable=True)

    releases = db.relationship("Release", back_populates="master_release", lazy="select")
    playlist_masters = db.relationship("PlaylistMaster", back_populates="master", lazy="select")

    def __repr__(self):
        return f"<MasterRelease {self.artist} - {self.title}>"
