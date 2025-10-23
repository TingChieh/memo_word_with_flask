from datetime import date

from werkzeug.security import check_password_hash, generate_password_hash

from app import db, login_manager
from flask_login import UserMixin


class User(UserMixin, db.Model):
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(64), unique=True, nullable=False, index=True)
    email = db.Column(db.String(120), unique=True, index=True)
    password_hash = db.Column(db.String(256), nullable=False)
    created_at = db.Column(db.Date, default=date.today, nullable=False)

    words = db.relationship('Word', back_populates='owner', cascade='all, delete-orphan')

    def set_password(self, password: str) -> None:
        self.password_hash = generate_password_hash(password)

    def check_password(self, password: str) -> bool:
        return check_password_hash(self.password_hash, password)


@login_manager.user_loader
def load_user(user_id: str):
    return User.query.get(int(user_id))


class Word(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    word = db.Column(db.String(128), nullable=False)
    meaning = db.Column(db.Text, nullable=False)
    example = db.Column(db.Text)
    level = db.Column(db.Integer, default=0, nullable=False)
    created_at = db.Column(db.Date, default=date.today, nullable=False)
    last_review = db.Column(db.Date)
    next_review = db.Column(db.Date, default=date.today, nullable=False)

    owner = db.relationship('User', back_populates='words')
    review_logs = db.relationship(
        'ReviewLog',
        back_populates='word',
        order_by='desc(ReviewLog.reviewed_at)',
        cascade='all, delete-orphan',
    )

    __table_args__ = (db.UniqueConstraint('user_id', 'word', name='uq_user_word'),)


class ReviewLog(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    word_id = db.Column(db.Integer, db.ForeignKey('word.id'), nullable=False)
    reviewed_at = db.Column(db.Date, default=date.today, nullable=False)
    result = db.Column(db.String(8), nullable=False)

    word = db.relationship('Word', back_populates='review_logs')
