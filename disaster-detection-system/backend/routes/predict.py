"""Multimodal prediction endpoint."""

from __future__ import annotations

from flask import Blueprint, current_app, jsonify, request
from pydantic import BaseModel, Field

from services.preprocessing import clean_text


predict_bp = Blueprint("predict", __name__)


class PredictRequest(BaseModel):
    text: str = Field(default="")
    image_url: str | None = None
    image_path: str | None = None
    user: dict | None = None
    lat: float | None = None
    lon: float | None = None


@predict_bp.post("/predict")
def predict():
    body = request.get_json(silent=True) or {}
    req = PredictRequest(**body)

    models = current_app.config["models"]
    services = current_app.config["services"]

    text = clean_text(req.text or "")
    prob_text = models["text"].predict_proba(text) if text else None
    prob_image = models["image"].predict_proba(image_url=req.image_url, image_path=req.image_path)
    credibility = models["credibility"].score(text=text, user=req.user or {})

    fused = models["fusion"].combine(prob_text=prob_text, prob_image=prob_image)
    weighted = models["fusion"].apply_credibility(prob=fused, credibility=credibility)
    geo = services["geolocator"].resolve(lat=req.lat, lon=req.lon, text=req.text or "")

    return jsonify(
        {
            "disaster": {
                "label": "disaster",
                "prob_text": prob_text,
                "prob_image": prob_image,
                "prob_fused": fused,
                "prob_weighted": weighted,
            },
            "credibility": {"score": credibility},
            "geolocation": geo,
        }
    )
