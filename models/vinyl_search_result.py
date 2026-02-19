"""Модель результата поиска винила на Discogs."""

from datetime import datetime, timezone

from models import db


class VinylSearchResult(db.Model):
    """Результат поиска виниловой версии альбома на Discogs."""

    __tablename__ = "vinyl_search_results"

    id = db.Column(db.Integer, primary_key=True)
    album_id = db.Column(db.Integer, db.ForeignKey("spotify_albums.id"), nullable=False)
    discogs_id = db.Column(db.Integer)
    discogs_url = db.Column(db.String(1000))
    title = db.Column(db.String(500))
    format_description = db.Column(db.String(500))
    label = db.Column(db.String(500))
    country = db.Column(db.String(200))
    year = db.Column(db.Integer)
    lowest_price = db.Column(db.Float)
    num_for_sale = db.Column(db.Integer)
    cover_url = db.Column(db.String(1000))
    images_json = db.Column(db.Text)  # JSON — список URL всех изображений
    searched_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))

    album = db.relationship("SpotifyAlbum", back_populates="vinyl_results")

    def __repr__(self):
        return f"<VinylSearchResult {self.title}>"
