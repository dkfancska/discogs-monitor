"""Модель Spotify-плейлиста."""

from datetime import datetime, timezone

from models import db


class SpotifyPlaylist(db.Model):
    """Плейлист из Spotify."""

    __tablename__ = "spotify_playlists"

    id = db.Column(db.Integer, primary_key=True)
    spotify_id = db.Column(db.String(100), unique=True, nullable=False)
    name = db.Column(db.String(500), nullable=False)
    description = db.Column(db.Text)
    image_url = db.Column(db.String(1000))
    owner_name = db.Column(db.String(200))
    total_tracks = db.Column(db.Integer, default=0)
    created_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))
    updated_at = db.Column(
        db.DateTime,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )

    masters = db.relationship(
        "PlaylistMaster", back_populates="playlist", lazy="select", cascade="all, delete-orphan"
    )

    def __repr__(self):
        return f"<SpotifyPlaylist {self.name}>"
