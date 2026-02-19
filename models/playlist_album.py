"""Модель связи плейлист — альбом (many-to-many)."""

from models import db


class PlaylistAlbum(db.Model):
    """Связь Spotify-плейлиста с альбомом + список треков."""

    __tablename__ = "playlist_albums"

    id = db.Column(db.Integer, primary_key=True)
    playlist_id = db.Column(db.Integer, db.ForeignKey("spotify_playlists.id"), nullable=False)
    album_id = db.Column(db.Integer, db.ForeignKey("spotify_albums.id"), nullable=False)
    track_names = db.Column(db.Text)  # JSON — список треков из этого альбома

    __table_args__ = (db.UniqueConstraint("playlist_id", "album_id", name="uq_playlist_album"),)

    playlist = db.relationship("SpotifyPlaylist", back_populates="albums")
    album = db.relationship("SpotifyAlbum", back_populates="playlists")

    def __repr__(self):
        return f"<PlaylistAlbum playlist={self.playlist_id} album={self.album_id}>"
