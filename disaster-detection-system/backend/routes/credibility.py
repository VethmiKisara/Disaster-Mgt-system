"""Credibility endpoint."""

from __future__ import annotations

from flask import Blueprint, current_app, jsonify, request
from pydantic import BaseModel, Field

from services.preprocessing import clean_text


credibility_bp = Blueprint("credibility", __name__)


class CredibilityRequest(BaseModel):
    text: str = Field(default="")
    user: dict | None = None


@credibility_bp.post("/credibility")
def credibility():
    body = request.get_json(silent=True) or {}
    req = CredibilityRequest(**body)
    model = current_app.config["models"]["credibility"]
    score = model.score(text=clean_text(req.text or ""), user=req.user or {})
    return jsonify({"score": score})
