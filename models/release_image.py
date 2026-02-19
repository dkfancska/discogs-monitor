"""Модель изображения релиза из Discogs."""

from models import db


class ReleaseImage(db.Model):
    """Изображение релиза (primary/secondary)."""

    __tablename__ = "release_images"

    id = db.Column(db.Integer, primary_key=True)
    release_id = db.Column(db.Integer, db.ForeignKey("releases.id"), nullable=False)
    image_url = db.Column(db.String(1000), nullable=False)
    thumbnail_url = db.Column(db.String(1000))
    image_type = db.Column(db.String(50))  # "primary" / "secondary"
    width = db.Column(db.Integer)
    height = db.Column(db.Integer)
    position = db.Column(db.Integer, default=0)

    release = db.relationship("Release", back_populates="images")

    def __repr__(self):
        return f"<ReleaseImage {self.image_type} for release_id={self.release_id}>"

    def to_dict(self):
        return {
            "id": self.id,
            "image_url": self.image_url,
            "thumbnail_url": self.thumbnail_url,
            "image_type": self.image_type,
            "width": self.width,
            "height": self.height,
            "position": self.position,
        }
