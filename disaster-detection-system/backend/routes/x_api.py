"""X/Twitter ingestion routes using twitterapi.io."""

from __future__ import annotations

from flask import Blueprint, current_app, jsonify, request

from config import Config
from services.twitterapi_io import (
    TwitterApiIoClient,
    TwitterApiIoConfig,
    TwitterApiIoError,
    extract_tweets_list,
    normalize_twitterapi_tweet,
)


x_api_bp = Blueprint("x_api", __name__)


def _client() -> TwitterApiIoClient:
    cfg = TwitterApiIoConfig(
        base_url=Config.TWITTERAPI_IO_BASE_URL,
        api_key=Config.TWITTERAPI_IO_API_KEY,
        auth_mode=Config.TWITTERAPI_IO_AUTH_MODE,
        timeout_seconds=Config.TWITTERAPI_IO_TIMEOUT_SECONDS,
    )
    return TwitterApiIoClient(cfg)


def _enabled_or_error():
    if not Config.ENABLE_TWITTERAPI_IO:
        return jsonify({"error": "twitterapi.io integration disabled", "hint": "Set ENABLE_TWITTERAPI_IO=true"}), 400
    if not (Config.TWITTERAPI_IO_API_KEY or "").strip():
        return (
            jsonify(
                {
                    "error": "missing API key",
                    "hint": "Set TWITTERAPI_IO_API_KEY in your environment/.env",
                }
            ),
            400,
        )
    return None


@x_api_bp.get("/x/search")
def x_search():
    err = _enabled_or_error()
    if err:
        return err

    q = (request.args.get("q") or request.args.get("query") or "").strip()
    if not q:
        return jsonify({"error": "missing query", "usage": "/x/search?q=wildfire%20jakarta&limit=50"}), 400

    try:
        limit = int(request.args.get("limit", "50"))
    except Exception:
        limit = 50

    try:
        payload = _client().search(query=q, limit=limit)
        tweets = extract_tweets_list(payload)
        posts = [normalize_twitterapi_tweet(t) for t in tweets]
        return jsonify({"count": len(posts), "posts": posts, "raw": payload})
    except TwitterApiIoError as e:
        return jsonify({"error": str(e)}), 502
    except Exception as e:
        return jsonify({"error": f"unexpected error: {e}"}), 500


@x_api_bp.post("/x/ingest")
def x_ingest():
    """Fetch tweets for a query and ingest into the event pipeline."""
    err = _enabled_or_error()
    if err:
        return err

    body = request.get_json(silent=True) or {}
    q = (body.get("q") or body.get("query") or request.args.get("q") or "").strip()
    if not q:
        return jsonify({"error": "missing query", "usage": "POST /x/ingest {q: 'wildfire los angeles', limit: 50}"}), 400

    try:
        limit = int(body.get("limit") or request.args.get("limit") or 50)
    except Exception:
        limit = 50

    apply_filter = str(body.get("apply_keyword_filter", True)).lower() not in {"0", "false", "no"}

    streamer = (current_app.config.get("services") or {}).get("streamer")
    if streamer is None:
        return jsonify({"error": "streamer unavailable"}), 500

    try:
        payload = _client().search(query=q, limit=limit)
        tweets = extract_tweets_list(payload)
        posts = [normalize_twitterapi_tweet(t) for t in tweets]
        ingested = streamer.ingest_posts(posts, apply_keyword_filter=apply_filter)
        return jsonify({"fetched": len(posts), "ingested": ingested})
    except TwitterApiIoError as e:
        return jsonify({"error": str(e)}), 502
    except Exception as e:
        return jsonify({"error": f"unexpected error: {e}"}), 500


@x_api_bp.post("/x/webhook")
def x_webhook():
    """Receive webhook pushes from twitterapi.io tweet filter rules.

    Their example sends an API key in headers as `X-API-Key`.
    """
    err = _enabled_or_error()
    if err:
        return err

    received_key = (request.headers.get("X-API-Key") or request.headers.get("x-api-key") or "").strip()
    expected_key = (Config.TWITTERAPI_IO_API_KEY or "").strip()
    if expected_key and received_key != expected_key:
        return jsonify({"error": "unauthorized"}), 401

    body = request.get_json(silent=True) or {}
    tweets = body.get("tweets")
    if not isinstance(tweets, list):
        tweets = []

    streamer = (current_app.config.get("services") or {}).get("streamer")
    if streamer is None:
        return jsonify({"error": "streamer unavailable"}), 500

    posts = [normalize_twitterapi_tweet(t) for t in tweets if isinstance(t, dict)]
    ingested = streamer.ingest_posts(posts, apply_keyword_filter=True)
    return jsonify({"received": len(posts), "ingested": ingested})


@x_api_bp.get("/x/user_last_tweets")
def x_user_last_tweets():
    """Fetch a user's latest tweets by userId (recommended) or userName."""
    err = _enabled_or_error()
    if err:
        return err

    user_id = (request.args.get("user_id") or request.args.get("userId") or "").strip()
    user_name = (request.args.get("user_name") or request.args.get("userName") or "").strip()
    if not user_id and not user_name:
        return (
            jsonify(
                {
                    "error": "missing user_id/user_name",
                    "usage": "/x/user_last_tweets?user_id=123 OR /x/user_last_tweets?user_name=twitterdev",
                }
            ),
            400,
        )

    cursor = request.args.get("cursor")
    include_replies = str(request.args.get("include_replies", "false")).lower() in {"1", "true", "yes", "y"}

    try:
        payload = _client().get_user_last_tweets(
            user_id=user_id or None,
            user_name=user_name or None,
            cursor=cursor,
            include_replies=include_replies,
        )
        tweets = extract_tweets_list(payload)
        # Some responses use 'tweets' at top-level; extract_tweets_list covers that.
        posts = [normalize_twitterapi_tweet(t) for t in tweets]
        return jsonify(
            {
                "count": len(posts),
                "posts": posts,
                "has_next_page": payload.get("has_next_page"),
                "next_cursor": payload.get("next_cursor"),
                "raw": payload,
            }
        )
    except TwitterApiIoError as e:
        return jsonify({"error": str(e)}), 502
    except Exception as e:
        return jsonify({"error": f"unexpected error: {e}"}), 500


@x_api_bp.post("/x/ingest_user_last_tweets")
def x_ingest_user_last_tweets():
    """Fetch a user's latest tweets and ingest them into the event pipeline."""
    err = _enabled_or_error()
    if err:
        return err

    streamer = (current_app.config.get("services") or {}).get("streamer")
    if streamer is None:
        return jsonify({"error": "streamer unavailable"}), 500

    body = request.get_json(silent=True) or {}
    user_id = (body.get("user_id") or body.get("userId") or request.args.get("user_id") or "").strip()
    user_name = (body.get("user_name") or body.get("userName") or request.args.get("user_name") or "").strip()
    if not user_id and not user_name:
        return jsonify({"error": "missing user_id/user_name"}), 400

    cursor = body.get("cursor") or request.args.get("cursor")
    include_replies = str(body.get("include_replies", False)).lower() in {"1", "true", "yes", "y"}
    apply_filter = str(body.get("apply_keyword_filter", True)).lower() not in {"0", "false", "no"}

    try:
        payload = _client().get_user_last_tweets(
            user_id=user_id or None,
            user_name=user_name or None,
            cursor=cursor,
            include_replies=include_replies,
        )
        tweets = extract_tweets_list(payload)
        posts = [normalize_twitterapi_tweet(t) for t in tweets]
        ingested = streamer.ingest_posts(posts, apply_keyword_filter=apply_filter)
        return jsonify(
            {
                "fetched": len(posts),
                "ingested": ingested,
                "has_next_page": payload.get("has_next_page"),
                "next_cursor": payload.get("next_cursor"),
            }
        )
    except TwitterApiIoError as e:
        return jsonify({"error": str(e)}), 502
    except Exception as e:
        return jsonify({"error": f"unexpected error: {e}"}), 500


@x_api_bp.get("/x/user_info")
def x_user_info():
    """Fetch user info by username (screen name) and return the userId."""
    err = _enabled_or_error()
    if err:
        return err

    user_name = (request.args.get("user_name") or request.args.get("userName") or request.args.get("username") or "").strip()
    user_name = user_name.lstrip("@").strip()
    if not user_name:
        return jsonify({"error": "missing user_name", "usage": "/x/user_info?user_name=twitterdev"}), 400

    try:
        payload = _client().get_user_info(user_name=user_name)
        data = payload.get("data") if isinstance(payload, dict) else None
        if isinstance(data, dict):
            return jsonify({"id": data.get("id"), "userName": data.get("userName"), "name": data.get("name"), "raw": payload})
        return jsonify({"raw": payload})
    except TwitterApiIoError as e:
        return jsonify({"error": str(e)}), 502
    except Exception as e:
        return jsonify({"error": f"unexpected error: {e}"}), 500
