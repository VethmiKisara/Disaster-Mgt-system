"""Streaming endpoint (SSE)."""

from __future__ import annotations

import json
from typing import Iterator

from flask import Blueprint, Response, current_app


stream_bp = Blueprint("stream", __name__)


@stream_bp.get("/stream")
def stream() -> Response:
    streamer = current_app.config["services"]["streamer"]

    def event_stream() -> Iterator[str]:
        for post in streamer.iter_sse_posts():
            payload = json.dumps(post, ensure_ascii=False)
            yield f"event: post\ndata: {payload}\n\n"

    return Response(event_stream(), mimetype="text/event-stream")
