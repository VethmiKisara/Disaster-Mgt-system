"""twitterapi.io (X/Twitter) API client.

This project uses twitterapi.io as a third-party data provider. Documentation/examples
show multiple auth styles and endpoint paths, so this client supports:

- Header auth via: x-api-key: <key>
- Header auth via: Authorization: Bearer <key>

Endpoints observed in examples:
- https://api.twitterapi.io/twitter/tweet/advanced_search?query=... (x-api-key)
- https://api.twitterapi.io/v1/tweets/search?query=...&limit=... (bearer)

We try the configured auth mode first, and can fall back across endpoint variants.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import requests


@dataclass(frozen=True)
class TwitterApiIoConfig:
    base_url: str
    api_key: str
    auth_mode: str = "x-api-key"  # 'x-api-key' | 'bearer'
    timeout_seconds: float = 8.0


class TwitterApiIoError(RuntimeError):
    pass


class TwitterApiIoDiscontinued(TwitterApiIoError):
    """Changing auth or trying a different search path cannot restore the service."""


class TwitterApiIoClient:
    def __init__(self, cfg: TwitterApiIoConfig):
        self._cfg = cfg

    def _headers_for_mode(self, mode: str) -> dict[str, str]:
        mode = (mode or "").strip().lower()
        if mode in {"x-api-key", "x_api_key", "xapikey", "api-key"}:
            return {"x-api-key": self._cfg.api_key}
        if mode in {"bearer", "authorization", "auth"}:
            return {"Authorization": f"Bearer {self._cfg.api_key}"}
        # Default to x-api-key.
        return {"x-api-key": self._cfg.api_key}

    def _get_json(self, url: str, params: dict[str, Any], auth_mode: str) -> dict[str, Any]:
        headers = self._headers_for_mode(auth_mode)
        headers.setdefault("Content-Type", "application/json")
        resp = requests.get(url, headers=headers, params=params, timeout=self._cfg.timeout_seconds)
        # twitterapi.io returns JSON on success; on errors may return text.
        if resp.status_code == 410:
            try:
                error = resp.json()
            except ValueError:
                error = None
            if isinstance(error, dict) and error.get("code") == "service_discontinued":
                raise TwitterApiIoDiscontinued("HTTP 410: service_discontinued")
        if resp.status_code >= 400:
            raise TwitterApiIoError(f"twitterapi.io HTTP {resp.status_code}: {resp.text[:500]}")
        try:
            data = resp.json()
        except Exception as e:
            raise TwitterApiIoError(f"twitterapi.io invalid JSON: {e}") from e
        if not isinstance(data, dict):
            raise TwitterApiIoError("twitterapi.io returned non-object JSON")
        return data

    def search(self, query: str, limit: int = 50) -> dict[str, Any]:
        """Search tweets using known endpoint variants.

        Returns the provider's JSON response.
        """
        q = (query or "").strip()
        if not q:
            raise ValueError("query must be non-empty")

        try:
            limit_i = int(limit)
        except Exception:
            limit_i = 50
        limit_i = max(1, min(200, limit_i))

        base = (self._cfg.base_url or "").rstrip("/")

        # Primary: advanced_search (commonly shown with x-api-key)
        advanced_url = f"{base}/twitter/tweet/advanced_search"
        advanced_params = {"query": q}

        # Some endpoints support limit; harmless if ignored.
        advanced_params["limit"] = str(limit_i)

        modes_to_try = [self._cfg.auth_mode]
        if self._cfg.auth_mode.strip().lower() != "x-api-key":
            modes_to_try.append("x-api-key")
        if self._cfg.auth_mode.strip().lower() != "bearer":
            modes_to_try.append("bearer")

        last_err: Exception | None = None
        for mode in modes_to_try:
            try:
                return self._get_json(advanced_url, params=advanced_params, auth_mode=mode)
            except TwitterApiIoDiscontinued:
                raise
            except Exception as e:
                last_err = e

        # Fallback: /v1/tweets/search (commonly shown with Authorization: Bearer)
        v1_url = f"{base}/v1/tweets/search"
        v1_params = {"query": q, "limit": str(limit_i)}
        for mode in modes_to_try:
            try:
                return self._get_json(v1_url, params=v1_params, auth_mode=mode)
            except TwitterApiIoDiscontinued:
                raise
            except Exception as e:
                last_err = e

        raise TwitterApiIoError(str(last_err) if last_err else "twitterapi.io search failed")

    def get_user_info(self, user_name: str) -> dict[str, Any]:
        user_name = (user_name or "").strip().lstrip("@")
        if not user_name:
            raise ValueError("user_name must be non-empty")
        base = (self._cfg.base_url or "").rstrip("/")
        url = f"{base}/twitter/user/info"
        return self._get_json(url, params={"userName": user_name}, auth_mode=self._cfg.auth_mode)

    def get_user_last_tweets(
        self,
        *,
        user_id: str | None = None,
        user_name: str | None = None,
        cursor: str | None = None,
        include_replies: bool = False,
    ) -> dict[str, Any]:
        """Fetch most recent tweets from a user.

        Docs: GET https://api.twitterapi.io/twitter/user/last_tweets
        Auth: X-API-Key header
        Params: userId OR userName, cursor, includeReplies
        """
        uid = (user_id or "").strip()
        uname = (user_name or "").strip().lstrip("@")
        if not uid and not uname:
            raise ValueError("user_id or user_name must be provided")

        base = (self._cfg.base_url or "").rstrip("/")
        url = f"{base}/twitter/user/last_tweets"
        params: dict[str, Any] = {"includeReplies": bool(include_replies)}
        if cursor is not None:
            params["cursor"] = cursor
        if uid:
            params["userId"] = uid
        else:
            params["userName"] = uname
        return self._get_json(url, params=params, auth_mode=self._cfg.auth_mode)


def normalize_twitterapi_tweet(tweet: dict[str, Any]) -> dict[str, Any]:
    """Best-effort normalization into this project's post schema."""
    tid = tweet.get("id") or tweet.get("tweetId") or tweet.get("tweet_id")
    text = tweet.get("text") or tweet.get("fullText") or tweet.get("full_text") or ""

    author = tweet.get("author") or tweet.get("user") or {}
    user = {
        "verified": bool(author.get("verified", False)),
        "followers": author.get("followersCount") or author.get("followers") or 0,
        # Not typically available; keep 0.
        "account_age_days": 0,
    }

    # Timestamp fields vary.
    ts = tweet.get("created_at") or tweet.get("createdAt") or tweet.get("created")

    # Media (optional)
    image_url = None
    entities = tweet.get("entities") or {}
    media = entities.get("media") or tweet.get("media") or []
    if isinstance(media, list) and media:
        # pick first photo-like url
        m0 = media[0] if isinstance(media[0], dict) else None
        if m0:
            image_url = m0.get("media_url_https") or m0.get("media_url") or m0.get("url")

    # Coordinates are often not available. If present, keep them.
    lat = None
    lon = None
    geo = tweet.get("geo") or tweet.get("coordinates") or {}
    if isinstance(geo, dict):
        # Support common patterns.
        lat = geo.get("lat") or geo.get("latitude")
        lon = geo.get("lon") or geo.get("lng") or geo.get("longitude")
        # Some APIs use {"coordinates": [lon, lat]}
        coords = geo.get("coordinates")
        if (lat is None or lon is None) and isinstance(coords, (list, tuple)) and len(coords) >= 2:
            lon = coords[0]
            lat = coords[1]

    def _to_float(v: Any) -> float | None:
        try:
            if v is None:
                return None
            return float(v)
        except Exception:
            return None

    return {
        "id": str(tid) if tid is not None else None,
        "timestamp": str(ts) if ts is not None else None,
        "text": str(text or ""),
        "image_url": str(image_url) if image_url else "",
        "lat": _to_float(lat),
        "lon": _to_float(lon),
        "user": user,
        "source": "twitterapi.io",
    }


def extract_tweets_list(payload: dict[str, Any]) -> list[dict[str, Any]]:
    """Extract tweets list from various twitterapi.io responses."""
    for key in ("tweets", "data", "results"):
        v = payload.get(key)
        if isinstance(v, list):
            return [t for t in v if isinstance(t, dict)]
    # Some responses are a single tweet.
    if "id" in payload and "text" in payload:
        return [payload]
    return []
