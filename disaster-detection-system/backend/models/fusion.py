"""Multimodal late fusion."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class LateFusion:
    text_weight: float = 0.65
    image_weight: float = 0.35

    def combine(self, prob_text: float | None, prob_image: float | None) -> float:
        if prob_text is None and prob_image is None:
            return 0.0
        if prob_text is None:
            return float(prob_image)
        if prob_image is None:
            return float(prob_text)

        tw = max(0.0, float(self.text_weight))
        iw = max(0.0, float(self.image_weight))
        denom = tw + iw
        if denom <= 0:
            return 0.5 * float(prob_text) + 0.5 * float(prob_image)
        return (tw * float(prob_text) + iw * float(prob_image)) / denom

    def apply_credibility(self, prob: float, credibility: float) -> float:
        p = max(0.0, min(1.0, float(prob)))
        c = max(0.0, min(1.0, float(credibility)))
        return max(0.0, min(1.0, p * (0.25 + 0.75 * c)))
