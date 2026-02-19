"""Модель альбома из Spotify."""

from models import db


class SpotifyAlbum(db.Model):
    """Альбом, извлечённый из Spotify-плейлиста."""

    __tablename__ = "spotify_albums"

    id = db.Column(db.Integer, primary_key=True)
    spotify_album_id = db.Column(db.String(100), unique=True, nullable=False)
    name = db.Column(db.String(500), nullable=False)
    artist = db.Column(db.String(500), nullable=False)
    release_year = db.Column(db.Integer)
    image_url = db.Column(db.String(1000))
    album_type = db.Column(db.String(50))
    total_tracks = db.Column(db.Integer)

    playlists = db.relationship("PlaylistAlbum", back_populates="album", lazy="select")
    vinyl_results = db.relationship(
        "VinylSearchResult", back_populates="album", lazy="select", cascade="all, delete-orphan"
    )

    def __repr__(self):
        return f"<SpotifyAlbum {self.artist} - {self.name}>"
