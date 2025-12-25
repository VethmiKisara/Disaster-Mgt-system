"""Backend configuration loaded from environment variables."""

from __future__ import annotations

import os


class Config:
    HOST: str = os.getenv("HOST", "127.0.0.1")
    PORT: int = int(os.getenv("PORT", "5000"))
    DEBUG: bool = os.getenv("DEBUG", "false").lower() == "true"

    STREAM_PATH: str = os.getenv("STREAM_PATH", os.path.join("..", "data", "sample_stream.json"))
    STREAM_INTERVAL_SECONDS: float = float(os.getenv("STREAM_INTERVAL_SECONDS", "2.5"))
    # Whether the background streamer should run ML inference (text/image/fusion).
    # Default false to keep the demo responsive on CPU-only/offline setups.
    STREAM_USE_ML: bool = os.getenv("STREAM_USE_ML", "false").lower() == "true"
    STREAM_KEYWORDS: tuple[str, ...] = tuple(
        k.strip().lower()
        for k in os.getenv(
            "STREAM_KEYWORDS",
            "fire,wildfire,flood,earthquake,tornado,hurricane,tsunami,landslide,explosion",
        ).split(",")
        if k.strip()
    )

    TEXT_MODEL_NAME: str = os.getenv("TEXT_MODEL_NAME", "cross-encoder/nli-distilroberta-base")
    CRED_MODEL_NAME: str = os.getenv("CRED_MODEL_NAME", "cross-encoder/nli-distilroberta-base")
    NER_MODEL_NAME: str = os.getenv("NER_MODEL_NAME", "dslim/bert-base-NER")

    FUSION_TEXT_WEIGHT: float = float(os.getenv("FUSION_TEXT_WEIGHT", "0.65"))
    FUSION_IMAGE_WEIGHT: float = float(os.getenv("FUSION_IMAGE_WEIGHT", "0.35"))

    CREDIBILITY_MIN: float = float(os.getenv("CREDIBILITY_MIN", "0.05"))
    CREDIBILITY_MAX: float = float(os.getenv("CREDIBILITY_MAX", "0.99"))

    ENABLE_GEOCODE_API: bool = os.getenv("ENABLE_GEOCODE_API", "false").lower() == "true"
    GEOCODE_USER_AGENT: str = os.getenv("GEOCODE_USER_AGENT", "disaster-detection-system")
    GEOCODE_TIMEOUT_SECONDS: float = float(os.getenv("GEOCODE_TIMEOUT_SECONDS", "3.0"))

    # Optional: local GDIS (or any gazetteer-like) dataset mapping place -> lat/lon.
    # Supports CSV or JSON. Disabled by default.
    ENABLE_GDIS_DATASET: bool = os.getenv("ENABLE_GDIS_DATASET", "false").lower() == "true"
    GDIS_DATA_PATH: str = os.getenv("GDIS_DATA_PATH", os.path.join("..", "data", "gdis_locations.csv"))

    # Optional: if your GDIS file only contains a priogrid key (e.g., columns like geo_id,gid)
    # then provide a separate lookup mapping gid -> (lat, lon).
    PRIOGRID_LOOKUP_PATH: str = os.getenv("PRIOGRID_LOOKUP_PATH", os.path.join("..", "data", "priogrid_lookup.csv"))

    # Optional: CrisisMMD dataset export for historical events.
    # Provide a CSV/JSON that includes coordinates and/or location strings.
    ENABLE_CRISIS_MMD_DATASET: bool = os.getenv("ENABLE_CRISIS_MMD_DATASET", "false").lower() == "true"
    CRISIS_MMD_DATA_PATH: str = os.getenv("CRISIS_MMD_DATA_PATH", os.path.join("..", "data", "crisismmd.csv"))
    # If CRISIS_MMD_DATA_PATH points to a .tar.gz/.tgz, optionally select a member file inside.
    # If empty, the loader will try to auto-pick a likely CSV/TSV/JSON member.
    CRISIS_MMD_MEMBER: str = os.getenv("CRISIS_MMD_MEMBER", "")

    # HuggingFace runtime behavior
    # If true, only use already-cached models and avoid network downloads.
    HF_LOCAL_FILES_ONLY: bool = os.getenv("HF_LOCAL_FILES_ONLY", "false").lower() == "true"

    # Optional: X/Twitter ingestion via twitterapi.io
    ENABLE_TWITTERAPI_IO: bool = os.getenv("ENABLE_TWITTERAPI_IO", "false").lower() == "true"
    TWITTERAPI_IO_BASE_URL: str = os.getenv("TWITTERAPI_IO_BASE_URL", "https://api.twitterapi.io")
    TWITTERAPI_IO_API_KEY: str = os.getenv("TWITTERAPI_IO_API_KEY", "")
    # Auth mode varies across examples: 'x-api-key' or 'bearer'
    TWITTERAPI_IO_AUTH_MODE: str = os.getenv("TWITTERAPI_IO_AUTH_MODE", "x-api-key")
    TWITTERAPI_IO_TIMEOUT_SECONDS: float = float(os.getenv("TWITTERAPI_IO_TIMEOUT_SECONDS", "8.0"))

    # Optional: Google Maps JavaScript API key for the frontend dashboard map.
    # This is used client-side (as required by Google Maps JS API).
    GOOGLE_MAPS_API_KEY: str = os.getenv("GOOGLE_MAPS_API_KEY", "")

    # Database
    # Default: a local SQLite DB file created in backend/ as disaster.db
    # Example Postgres: postgresql+psycopg://user:pass@localhost:5432/disaster
    DB_URL: str = os.getenv("DB_URL", "sqlite:///disaster.db")

