"""Database engine/session helpers."""

from __future__ import annotations

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from config import Config
from db_models import Base


def create_engine_from_config():
    url = (Config.DB_URL or "").strip()
    if url.startswith("sqlite:"):
        return create_engine(url, future=True, connect_args={"check_same_thread": False})
    return create_engine(url, future=True)


_ENGINE = None
_SessionLocal = None


def init_db() -> None:
    global _ENGINE, _SessionLocal
    if _ENGINE is not None and _SessionLocal is not None:
        return
    _ENGINE = create_engine_from_config()
    _SessionLocal = sessionmaker(bind=_ENGINE, autoflush=False, autocommit=False, future=True)
    Base.metadata.create_all(bind=_ENGINE)


def get_session():
    if _SessionLocal is None:
        init_db()
    return _SessionLocal()
