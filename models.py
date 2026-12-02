from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any

from flask_login import UserMixin
from flask_sqlalchemy import SQLAlchemy

db = SQLAlchemy()

if TYPE_CHECKING:
    from flask_sqlalchemy.model import Model as _FSAModel

    class BaseModel(_FSAModel):
        def __init__(self, **kwargs: Any) -> None: ...
else:
    BaseModel = db.Model


def utc_now():
    """Return naive UTC datetime without Python 3.12 deprecation warnings."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


# ─── TABLE 1: users ───────────────────────────────────────────────────────────
class User(UserMixin, BaseModel):
    __tablename__ = "users"

    id            = db.Column(db.Integer, primary_key=True)
    username      = db.Column(db.String(80),  unique=True, nullable=False)
    email         = db.Column(db.String(120), unique=True, nullable=False)
    password_hash = db.Column(db.String(255), nullable=False)

    # User's personal Serper.dev API key (changeable from Profile page)
    serper_key    = db.Column(db.String(255), nullable=True, default=None)

    created_at    = db.Column(db.DateTime, default=utc_now)

    # Relationship to search history and cart
    history       = db.relationship("SearchHistory", backref="user", lazy=True)
    cart_items    = db.relationship("CartItem", backref="user", lazy=True)

    def __repr__(self):
        return f"<User {self.username}>"


# ─── TABLE 2: search_history ─────────────────────────────────────────────────
class SearchHistory(BaseModel):
    __tablename__ = "search_history"

    id           = db.Column(db.Integer, primary_key=True)
    user_id      = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    query        = db.Column(db.String(255), nullable=False)
    result_count = db.Column(db.Integer, default=0)
    searched_at  = db.Column(db.DateTime, default=utc_now)

    def __repr__(self):
        return f"<SearchHistory '{self.query}' by user {self.user_id}>"


# ─── TABLE 3: search_cache ───────────────────────────────────────────────────
class SearchCache(BaseModel):
    __tablename__ = "search_cache"

    id           = db.Column(db.Integer, primary_key=True)
    query        = db.Column(db.String(255), nullable=False, unique=True)
    results_json = db.Column(db.Text, nullable=False)   # JSON string of products
    cached_at    = db.Column(db.DateTime, default=utc_now)
    expires_at   = db.Column(db.DateTime, nullable=False)

    def __repr__(self):
        return f"<SearchCache '{self.query}'>"


# ─── TABLE 4: cart_items ─────────────────────────────────────────────────────
class CartItem(BaseModel):
    __tablename__ = "cart_items"

    id            = db.Column(db.Integer, primary_key=True)
    user_id       = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    name          = db.Column(db.String(255), nullable=False)
    price         = db.Column(db.Float, default=0.0)
    price_display = db.Column(db.String(64), default="₹0")
    store         = db.Column(db.String(100), default="Store")
    url           = db.Column(db.String(1000), default="#")
    image         = db.Column(db.String(1000), default="")
    rating        = db.Column(db.Float, default=0.0)
    quantity      = db.Column(db.Integer, default=1)
    added_at      = db.Column(db.DateTime, default=utc_now)

    def __repr__(self):
        return f"<CartItem '{self.name}' x{self.quantity}>"
