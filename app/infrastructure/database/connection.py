"""Conexión a MySQL · crea el motor de SQLAlchemy con DATABASE_URL."""

from sqlalchemy import create_engine

from app.core.config import get_settings

settings = get_settings()

engine = create_engine(
    settings.database_url,
    pool_pre_ping=True,
    pool_recycle=3600,
)