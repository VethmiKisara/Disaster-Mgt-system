"""Database models matching the project ER diagram.

SQLite is used by default, but any SQLAlchemy-supported DB URL works.

Notes:
- The ER diagram omits lat/lon for Location, but the app needs coordinates for mapping,
  so Location includes `lat` and `lon`.
- Passwords are stored as hashes (never plain text).
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    pass


class Location(Base):
    __tablename__ = "locations"

    location_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    province: Mapped[str | None] = mapped_column(String(255), nullable=True)
    district: Mapped[str | None] = mapped_column(String(255), nullable=True)

    lat: Mapped[float | None] = mapped_column(Float, nullable=True)
    lon: Mapped[float | None] = mapped_column(Float, nullable=True)

    disasters: Mapped[list["Disaster"]] = relationship(back_populates="location")


class Disaster(Base):
    __tablename__ = "disasters"

    disaster_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    disaster_type: Mapped[str] = mapped_column(String(64), nullable=False)
    confidence_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    date_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    severity: Mapped[str | None] = mapped_column(String(32), nullable=True)
    status: Mapped[str | None] = mapped_column(String(32), nullable=True)

    location_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("locations.location_id"), nullable=True)
    location: Mapped[Location | None] = relationship(back_populates="disasters")

    posts: Mapped[list["SocialMediaPost"]] = relationship(back_populates="disaster")
    results: Mapped[list["Result"]] = relationship(back_populates="disaster")


class Credibility(Base):
    __tablename__ = "credibility"

    credibility_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    score: Mapped[float | None] = mapped_column(Float, nullable=True)
    source_verification_status: Mapped[str | None] = mapped_column(String(32), nullable=True)

    posts: Mapped[list["SocialMediaPost"]] = relationship(back_populates="credibility")


class DataStream(Base):
    __tablename__ = "data_streams"

    stream_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    source_platform: Mapped[str | None] = mapped_column(String(64), nullable=True)
    last_update_timestamp: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    posts: Mapped[list["SocialMediaPost"]] = relationship(back_populates="stream")


class SocialMediaPost(Base):
    __tablename__ = "social_media_posts"

    post_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    platform: Mapped[str | None] = mapped_column(String(64), nullable=True)
    post_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    post_image: Mapped[str | None] = mapped_column(Text, nullable=True)
    language: Mapped[str | None] = mapped_column(String(32), nullable=True)
    timestamp: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    disaster_id: Mapped[str | None] = mapped_column(String(64), ForeignKey("disasters.disaster_id"), nullable=True)
    disaster: Mapped[Disaster | None] = relationship(back_populates="posts")

    credibility_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("credibility.credibility_id"), nullable=True)
    credibility: Mapped[Credibility | None] = relationship(back_populates="posts")

    stream_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("data_streams.stream_id"), nullable=True)
    stream: Mapped[DataStream | None] = relationship(back_populates="posts")


class Result(Base):
    __tablename__ = "results"

    result_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    accuracy: Mapped[float | None] = mapped_column(Float, nullable=True)
    disaster_label: Mapped[str | None] = mapped_column(String(64), nullable=True)
    model_type: Mapped[str | None] = mapped_column(String(64), nullable=True)
    confidence_score: Mapped[float | None] = mapped_column(Float, nullable=True)

    disaster_id: Mapped[str | None] = mapped_column(String(64), ForeignKey("disasters.disaster_id"), nullable=True)
    disaster: Mapped[Disaster | None] = relationship(back_populates="results")


class User(Base):
    __tablename__ = "users"

    user_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    email: Mapped[str | None] = mapped_column(String(255), nullable=True, unique=True)
    password: Mapped[str | None] = mapped_column(String(255), nullable=True)  # stored as hash
    role: Mapped[str | None] = mapped_column(String(64), nullable=True)

    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow)
