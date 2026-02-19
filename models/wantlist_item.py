"""Модель элемента списка желаний Discogs."""

from sqlalchemy.ext.associationproxy import association_proxy

from models import db


class WantlistItem(db.Model):
    """Элемент списка желаний пользователя."""

    __tablename__ = "wantlist_items"

    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(200), nullable=False, index=True)
    release_id = db.Column(db.Integer, db.ForeignKey("releases.id"), nullable=False)

    date_added = db.Column(db.DateTime, nullable=False)
    rating = db.Column(db.Integer, nullable=True)
    notes = db.Column(db.Text, nullable=True)

    __table_args__ = (db.UniqueConstraint("release_id", "username", name="uq_wantlist_item"),)

    release = db.relationship("Release", lazy="joined")

    # Proxy-свойства к Release
    discogs_id = association_proxy("release", "discogs_id")
    title = association_proxy("release", "title")
    artist = association_proxy("release", "artist")
    cover_url = association_proxy("release", "cover_url")
    genres = association_proxy("release", "genres")
    label = association_proxy("release", "label")
    format_type = association_proxy("release", "format_type")
    format_description = association_proxy("release", "format_description")
    country = association_proxy("release", "country")
    community_have = association_proxy("release", "community_have")
    community_want = association_proxy("release", "community_want")
    lowest_price = association_proxy("release", "lowest_price")
    num_for_sale = association_proxy("release", "num_for_sale")

    @property
    def release_year(self):
        """Год оригинального альбома: мастер-релиз → релиз."""
        mr = self.release.master_release if self.release else None
        if mr and mr.year:
            return mr.year
        return self.release.release_year if self.release else None

    def __repr__(self):
        return f"<WantlistItem {self.username}: {self.release_id}>"
