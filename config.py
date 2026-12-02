import os
from typing import Any
from dotenv import load_dotenv

load_dotenv()


def _build_database_uri() -> str:
    url = os.environ.get("DATABASE_URL", "").strip()
    if not url:
        if os.environ.get("VERCEL"):
            return "sqlite:////tmp/pricewise.db"
        return "sqlite:///pricewise.db"
    if url.startswith("postgres://"):
        url = url.replace("postgres://", "postgresql+psycopg2://", 1)
    elif url.startswith("postgresql://"):
        url = url.replace("postgresql://", "postgresql+psycopg2://", 1)
    if url.startswith(("postgresql://", "postgresql+")) and "sslmode=" not in url:
        sep = "&" if "?" in url else "?"
        url = f"{url}{sep}sslmode=require"
    return url


class Config:
    # Flask session signing key — change this to anything secret
    SECRET_KEY = os.environ.get("SECRET_KEY", "pricewise_secret_fyp_2026")

    # Database connection (Supabase PostgreSQL via DATABASE_URL in .env, or SQLite fallback)
    SQLALCHEMY_DATABASE_URI = _build_database_uri()
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    SQLALCHEMY_ENGINE_OPTIONS: dict[str, Any] = {
        "pool_pre_ping": True,
        "pool_recycle": 300,
    }

    # Default Serper.dev API key (system-wide fallback)
    # Leave empty "" if every user provides their own key
    DEFAULT_SERPER_KEY = os.environ.get("DEFAULT_SERPER_KEY", "")

    # Disable search result caching so live fluctuating prices are always fetched
    CACHE_MINUTES = 0

    # Number of products per page on Related Products page
    RESULTS_PER_PAGE = 9

    # Stores to include in results (empty list = include ALL stores from Google Shopping)
    ALLOWED_STORES: list[str] = []
