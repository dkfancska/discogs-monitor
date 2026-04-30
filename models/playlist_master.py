"""Модель связи плейлист — мастер-релиз (many-to-many)."""

from models import db


class PlaylistMaster(db.Model):
    """Связь Spotify-плейлиста с мастер-релизом + список треков."""

    __tablename__ = "playlist_masters"

    id = db.Column(db.Integer, primary_key=True)
    playlist_id = db.Column(db.Integer, db.ForeignKey("spotify_playlists.id"), nullable=False)
    master_release_id = db.Column(db.Integer, db.ForeignKey("master_releases.id"), nullable=False)
    track_names = db.Column(db.Text)  # JSON — список треков из этого альбома

    __table_args__ = (
        db.UniqueConstraint("playlist_id", "master_release_id", name="uq_playlist_master"),
    )

    playlist = db.relationship("SpotifyPlaylist", back_populates="masters")
    master = db.relationship("MasterRelease", back_populates="playlist_masters")

    def __repr__(self):
        return f"<PlaylistMaster playlist={self.playlist_id} master={self.master_release_id}>"
