"""Historical disaster locations endpoint.

Serves locations derived from the optional GDIS dataset (CSV/JSON) for map overlay.
"""

from __future__ import annotations

from flask import Blueprint, current_app, jsonify, request


historical_bp = Blueprint("historical", __name__)


@historical_bp.get("/historical")
def historical_locations():
    services = (current_app.config.get("services") or {})
    geolocator = services.get("geolocator")

    if geolocator is None:
        return jsonify({"count": 0, "locations": []})

    try:
        limit = int(request.args.get("limit", "2000"))
    except Exception:
        limit = 2000

    locations = geolocator.get_historical_locations(limit=limit)
    return jsonify({"count": len(locations), "locations": locations})
