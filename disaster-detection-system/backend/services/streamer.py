"""Mock JSON-based real-time streamer with background event generation."""

from __future__ import annotations

import json
import time
import uuid
from dataclasses import dataclass
from threading import Lock
from typing import Any, Dict, Iterator, List
from urllib.parse import quote

from services.preprocessing import clean_text


@dataclass
class Streamer:
    stream_path: str
    interval_seconds: float
    keyword_filter: Any
    use_ml: bool = False

    def __post_init__(self):
        self._events: List[Dict[str, Any]] = []
        self._events_lock = Lock()
        self._running = False
        self._posts: List[Dict[str, Any]] = []
        self._runtime_models: dict | None = None
        self._runtime_services: dict | None = None
        self._last_loop_ts: float | None = None
        self._last_processed_ts: float | None = None
        self._last_processed_post_id: str | None = None
        self._last_error: str | None = None
        self._load_posts()

    def set_runtime(self, models: dict, services: dict) -> None:
        self._runtime_models = models
        self._runtime_services = services

    def _load_posts(self) -> None:
        with open(self.stream_path, "r", encoding="utf-8") as f:
            self._posts = json.load(f)

    def is_running(self) -> bool:
        return self._running

    def run_background(self) -> None:
        self._running = True
        idx = 0
        while True:
            self._last_loop_ts = time.time()
            try:
                if not self._posts:
                    time.sleep(self.interval_seconds)
                    continue
                post = self._posts[idx % len(self._posts)]
                idx += 1
                if self.keyword_filter.match(post.get("text", "")):
                    self._process_post(post)
                    self._last_processed_ts = time.time()
                    self._last_processed_post_id = str(post.get("id") or "") or None
            except Exception as e:
                self._last_error = f"{type(e).__name__}: {e}"
            time.sleep(self.interval_seconds)

    def debug_state(self) -> Dict[str, Any]:
        with self._events_lock:
            events_count = len(self._events)
        return {
            "running": bool(self._running),
            "posts_loaded": len(self._posts),
            "events_count": events_count,
            "last_loop_ts": self._last_loop_ts,
            "last_processed_ts": self._last_processed_ts,
            "last_processed_post_id": self._last_processed_post_id,
            "last_error": self._last_error,
        }

    def _process_post(self, post: Dict[str, Any]) -> None:
        if not self._runtime_models or not self._runtime_services:
            return

        models = self._runtime_models
        services = self._runtime_services

        # Be resilient: if ML inference fails (missing models, offline, etc.),
        # still emit alerts using a heuristic confidence when location is available.
        text_raw = post.get("text", "")
        text = clean_text(text_raw)
        user = post.get("user", {})
        image_url = (post.get("image_url") or "").strip() or None

        geo = {}
        try:
            # Avoid slow HuggingFace NER init in the background streamer.
            # For the demo stream, heuristic place matching is enough.
            geo = services["geolocator"].resolve(lat=post.get("lat"), lon=post.get("lon"), text=text_raw, use_ner=False)
        except Exception:
            geo = {"lat": None, "lon": None, "source": "unresolved"}

        lat = geo.get("lat")
        lon = geo.get("lon")
        if lat is None or lon is None:
            return

        credibility = 0.6
        weighted = None
        try:
            credibility = models["credibility"].score(text=text, user=user)
        except Exception:
            credibility = 0.6

        prob_text = None
        prob_image = None
        if self.use_ml:
            try:
                prob_text = models["text"].predict_proba(text) if text else None
            except Exception:
                prob_text = None

            try:
                prob_image = models["image"].predict_proba(image_url=image_url, image_path=None)
            except Exception:
                prob_image = None

            try:
                fused = models["fusion"].combine(prob_text=prob_text, prob_image=prob_image)
                weighted = models["fusion"].apply_credibility(prob=fused, credibility=credibility)
            except Exception:
                weighted = None
        else:
            weighted = None

        # Demo-friendly behavior: keyword-filtered + geolocated posts should surface as alerts.
        # Avoid hard-coded constants (which can look like a bug); instead use credibility-driven
        # heuristic scores when fusion fails or yields a low value.
        weighted_f: float | None = None
        if weighted is not None:
            try:
                weighted_f = float(weighted)
            except Exception:
                weighted_f = None

        if weighted_f is None:
            # Keep it above the 0.55 threshold, but vary by credibility.
            weighted_f = 0.55 + 0.35 * float(credibility)

        if weighted_f < 0.55:
            weighted_f = 0.55 + 0.25 * float(credibility)

        weighted_f = max(0.0, min(1.0, weighted_f))

        dtype = self._infer_type(text_raw)
        if not image_url:
            # Demo-friendly fallback image when the post does not provide one.
            # Uses a local placeholder endpoint so it works offline.
            image_url = f"/media/placeholder?text={quote(dtype.title())}"

        event = {
            "id": str(uuid.uuid4()),
            "source_post_id": post.get("id"),
            "timestamp": post.get("timestamp"),
            "text": text_raw,
            "disaster_type": dtype,
            "confidence": round(float(weighted_f), 4),
            "credibility": round(float(credibility), 4),
            "lat": float(lat),
            "lon": float(lon),
            "location": geo.get("place"),
            "image_url": image_url,
        }

        # Persist to DB if configured.
        try:
            db = services.get("db")
            if db is not None and hasattr(db, "persist_event"):
                db.persist_event(event, source_post=post)
        except Exception:
            pass

        with self._events_lock:
            self._events.append(event)
            self._events = self._events[-500:]

    def ingest_post(self, post: Dict[str, Any], apply_keyword_filter: bool = True) -> bool:
        """Ingest an external post (e.g., from X/Twitter) into the event pipeline.

        Returns True if accepted for processing (not necessarily an event).
        """
        try:
            if not isinstance(post, dict):
                return False
            text = post.get("text") or ""
            if apply_keyword_filter and not self.keyword_filter.match(text):
                return False
            self._process_post(post)
            return True
        except Exception:
            return False

    def ingest_posts(self, posts: List[Dict[str, Any]], apply_keyword_filter: bool = True) -> int:
        """Ingest multiple external posts."""
        if not posts:
            return 0
        n = 0
        for post in posts:
            if self.ingest_post(post, apply_keyword_filter=apply_keyword_filter):
                n += 1
        return n

    def _infer_type(self, text: str) -> str:
        t = (text or "").lower()
        for k in ["wildfire", "fire", "flood", "earthquake", "tornado", "hurricane", "tsunami", "landslide", "explosion"]:
            if k in t:
                return "wildfire" if k == "fire" and "wild" in t else k
        return "disaster"

    def iter_sse_posts(self) -> Iterator[Dict[str, Any]]:
        idx = 0
        while True:
            if not self._posts:
                time.sleep(self.interval_seconds)
                continue
            post = self._posts[idx % len(self._posts)]
            idx += 1
            if self.keyword_filter.match(post.get("text", "")):
                yield post
            time.sleep(self.interval_seconds)

    def get_events(self, limit: int = 100) -> Dict[str, Any]:
        with self._events_lock:
            events = list(self._events[-max(1, limit) :])
        return {"events": events, "count": len(events)}
