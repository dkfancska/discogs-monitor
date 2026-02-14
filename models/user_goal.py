"""Модель цели пользователя на год."""

from models import db


class UserGoal(db.Model):
    """Цель пользователя на год."""

    __tablename__ = "user_goals"

    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(200), nullable=False, index=True)
    year = db.Column(db.Integer, nullable=False)
    target_count = db.Column(db.Integer, nullable=False)

    __table_args__ = (db.UniqueConstraint("username", "year", name="uq_user_goal"),)

    def __repr__(self):
        return f"<UserGoal {self.username} {self.year}: {self.target_count}>"
