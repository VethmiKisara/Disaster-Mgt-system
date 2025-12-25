"""Flask app entrypoint.

Serves the frontend from ../frontend and exposes required API endpoints.
"""

from __future__ import annotations

import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
import tarfile
import io

from dotenv import load_dotenv
from flask import Flask, Response, jsonify, request, send_file, send_from_directory
from flask_cors import CORS

from config import Config
from models.credibility_model import CredibilityModel
from models.fusion import LateFusion
from models.image_model import ImageDisasterModel
from models.text_model import TextDisasterModel
from routes.credibility import credibility_bp
from routes.historical import historical_bp
from routes.predict import predict_bp
from routes.stream import stream_bp
from routes.x_api import x_api_bp
from services.geolocation import GeoLocator
from services.preprocessing import DisasterKeywordFilter
from services.db_service import DatabaseService
from services.streamer import Streamer

from db import init_db


def create_app() -> Flask:
    load_dotenv()
    app = Flask(__name__, static_folder=None)
    CORS(app)

    # Initialize DB early so tables exist.
    init_db()
    db_service = DatabaseService()

    keyword_filter = DisasterKeywordFilter(Config.STREAM_KEYWORDS)
    streamer = Streamer(
        stream_path=Config.STREAM_PATH,
        interval_seconds=Config.STREAM_INTERVAL_SECONDS,
        keyword_filter=keyword_filter,
        use_ml=Config.STREAM_USE_ML,
    )
    geolocator = GeoLocator(
        ner_model_name=Config.NER_MODEL_NAME,
        enable_geocode_api=Config.ENABLE_GEOCODE_API,
        geocode_user_agent=Config.GEOCODE_USER_AGENT,
        geocode_timeout_seconds=Config.GEOCODE_TIMEOUT_SECONDS,
    )

    text_model = TextDisasterModel(model_name=Config.TEXT_MODEL_NAME)
    image_model = ImageDisasterModel()
    fusion = LateFusion(text_weight=Config.FUSION_TEXT_WEIGHT, image_weight=Config.FUSION_IMAGE_WEIGHT)
    credibility_model = CredibilityModel(model_name=Config.CRED_MODEL_NAME)

    app.config["services"] = {"streamer": streamer, "keyword_filter": keyword_filter, "geolocator": geolocator, "db": db_service}
    app.config["models"] = {"text": text_model, "image": image_model, "fusion": fusion, "credibility": credibility_model}

    streamer.set_runtime(models=app.config["models"], services=app.config["services"])

    app.register_blueprint(stream_bp)
    app.register_blueprint(predict_bp)
    app.register_blueprint(credibility_bp)
    app.register_blueprint(historical_bp)
    app.register_blueprint(x_api_bp)

    @app.get("/health")
    def health():
        return jsonify({"status": "ok"})

    @app.get("/events")
    def events():
        try:
            limit = int(request.args.get("limit", "100"))
        except Exception:
            limit = 100

        since_dt = None
        since_iso = (request.args.get("since") or request.args.get("since_iso") or "").strip()
        if since_iso:
            try:
                # Accept ISO8601 with trailing Z.
                s = since_iso.replace("Z", "+00:00")
                since_dt = datetime.fromisoformat(s)
                if since_dt.tzinfo is None:
                    since_dt = since_dt.replace(tzinfo=timezone.utc)
            except Exception:
                since_dt = None

        if since_dt is None:
            since_days_raw = (request.args.get("since_days") or "").strip()
            if since_days_raw:
                try:
                    days = float(since_days_raw)
                    if days >= 0:
                        since_dt = datetime.now(timezone.utc) - timedelta(days=days)
                except Exception:
                    since_dt = None

        # Primary: DB-backed events (matches the ER diagram).
        try:
            payload = db_service.fetch_events(limit=limit, since_dt=since_dt)
            return jsonify(payload)
        except Exception:
            # Fallback: in-memory events (keeps the app usable even if DB is misconfigured)
            payload = streamer.get_events(limit=limit)
            if since_dt is None:
                return jsonify(payload)

            items = payload.get("events") if isinstance(payload, dict) else None
            if not isinstance(items, list):
                return jsonify(payload)

        def _parse_evt_ts(v):
            if v is None:
                return None
            if isinstance(v, (int, float)):
                try:
                    return datetime.fromtimestamp(float(v), tz=timezone.utc)
                except Exception:
                    return None
            if isinstance(v, str):
                s = v.strip()
                if not s:
                    return None
                try:
                    s = s.replace("Z", "+00:00")
                    dt = datetime.fromisoformat(s)
                    if dt.tzinfo is None:
                        dt = dt.replace(tzinfo=timezone.utc)
                    return dt
                except Exception:
                    return None
            return None

        filtered = []
        for evt in items:
            if not isinstance(evt, dict):
                continue
            dt = _parse_evt_ts(evt.get("timestamp"))
            if dt is None:
                # If we can't parse timestamp, keep it (avoids "no alerts" surprises).
                filtered.append(evt)
                continue
            if dt >= since_dt:
                filtered.append(evt)

        return jsonify({"events": filtered, "count": len(filtered)})

    @app.get("/debug/streamer")
    def debug_streamer():
        return jsonify(streamer.debug_state())

    frontend_root = (Path(__file__).resolve().parent.parent / "frontend").resolve()

    @app.get("/")
    def index():
        return send_from_directory(frontend_root, "index.html")

    @app.get("/login")
    @app.get("/login/")
    def login_page():
        return send_from_directory(frontend_root, "login.html")

    @app.get("/signup")
    @app.get("/signup/")
    def signup_page():
        return send_from_directory(frontend_root, "signup.html")

    @app.get("/js/<path:filename>")
    def serve_js(filename: str):
        resp = send_from_directory(frontend_root / "js", filename)
        try:
            resp.headers["Cache-Control"] = "no-store, max-age=0"
        except Exception:
            pass
        return resp

    @app.get("/css/<path:filename>")
    def serve_css(filename: str):
        resp = send_from_directory(frontend_root / "css", filename)
        try:
            resp.headers["Cache-Control"] = "no-store, max-age=0"
        except Exception:
            pass
        return resp

    @app.get("/frontend-config.js")
    def frontend_config_js():
        # Served as JS so the static frontend can access runtime config values
        # without hard-coding secrets into the repository.
        api_key = (Config.GOOGLE_MAPS_API_KEY or "").replace("\\", "\\\\").replace("'", "\\'")
        body = f"window.__DW_CONFIG__ = window.__DW_CONFIG__ || {{}};window.__DW_CONFIG__.googleMapsApiKey = '{api_key}';"
        return Response(body, mimetype="application/javascript")

    @app.get("/media/placeholder")
    def media_placeholder():
        """Simple SVG placeholder for alerts when remote images can't load."""
        text = (request.args.get("text") or "Disaster").strip()
        if len(text) > 40:
            text = text[:40]
        # Basic XML escaping.
        text = (
            text.replace("&", "&amp;")
            .replace("<", "&lt;")
            .replace(">", "&gt;")
            .replace('"', "&quot;")
            .replace("'", "&#039;")
        )
        svg = f"""<svg xmlns='http://www.w3.org/2000/svg' width='640' height='360' viewBox='0 0 640 360'>
  <rect width='640' height='360' fill='#eef7fb'/>
  <rect x='18' y='18' width='604' height='324' rx='18' fill='#ffffff' stroke='#d9e2ec' stroke-width='3'/>
  <text x='320' y='190' text-anchor='middle' font-family='system-ui, -apple-system, Segoe UI, Roboto, Arial, sans-serif' font-size='42' font-weight='800' fill='#1f8bb6'>{text}</text>
  <text x='320' y='236' text-anchor='middle' font-family='system-ui, -apple-system, Segoe UI, Roboto, Arial, sans-serif' font-size='16' fill='#627d98'>Image unavailable</text>
</svg>"""
        return Response(svg, mimetype="image/svg+xml")

    @app.get("/media/crisismmd/<path:member_path>")
    def crisismmd_media(member_path: str):
        """Serve CrisisMMD image files directly from the configured tar.gz.

        This avoids requiring the user to extract the dataset manually.
        """
        if not Config.ENABLE_CRISIS_MMD_DATASET:
            return jsonify({"error": "CrisisMMD dataset disabled"}), 400

        # Basic path safety: only allow known CrisisMMD image folder members.
        mp = (member_path or "").replace("\\", "/")
        if ".." in mp.split("/"):
            return jsonify({"error": "invalid path"}), 400
        if not mp.lower().startswith("crisismmd_v2.0/data_image/"):
            return jsonify({"error": "not found"}), 404

        tar_path = (Config.CRISIS_MMD_DATA_PATH or "").strip()
        if not tar_path.lower().endswith((".tar.gz", ".tgz", ".tar")):
            return jsonify({"error": "CrisisMMD images require CRISIS_MMD_DATA_PATH to point to a .tar.gz/.tgz/.tar"}), 400

        try:
            with tarfile.open(tar_path, "r:*") as tf:
                try:
                    m = tf.getmember(mp)
                except KeyError:
                    return jsonify({"error": "not found"}), 404
                bf = tf.extractfile(m)
                if bf is None:
                    return jsonify({"error": "not found"}), 404
                raw = bf.read()
        except Exception as e:
            return jsonify({"error": f"failed to read CrisisMMD image: {e}"}), 500

        ext = mp.lower().rsplit(".", 1)[-1] if "." in mp else ""
        mimetype = {
            "jpg": "image/jpeg",
            "jpeg": "image/jpeg",
            "png": "image/png",
            "gif": "image/gif",
        }.get(ext, "application/octet-stream")
        return send_file(io.BytesIO(raw), mimetype=mimetype)

    def start_streaming_once() -> None:
        if streamer.is_running():
            return
        t = threading.Thread(target=streamer.run_background, daemon=True)
        t.start()

    @app.before_request
    def _ensure_streaming_started():
        start_streaming_once()

    return app


if __name__ == "__main__":
    app = create_app()
    app.run(host=Config.HOST, port=Config.PORT, debug=Config.DEBUG, threaded=True)
