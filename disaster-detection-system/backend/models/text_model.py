"""Text model for disaster probability.

Uses a RoBERTa/BERT-family MNLI-style model in a zero-shot setup.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
import threading

from transformers import pipeline


@dataclass
class TextDisasterModel:
    model_name: str

    def __post_init__(self):
        self._clf = None
        self._lock = threading.Lock()

    def _get_clf(self):
        if self._clf is not None:
            return self._clf
        with self._lock:
            if self._clf is not None:
                return self._clf
            from config import Config

            self._clf = pipeline(
                task="zero-shot-classification",
                model=self.model_name,
                device=-1,
                model_kwargs={"local_files_only": Config.HF_LOCAL_FILES_ONLY},
            )
            return self._clf

    def predict_proba(self, text: str) -> float:
        text = (text or "").strip()
        if not text:
            return 0.0

        labels = ["disaster", "not disaster"]
        try:
            clf = self._get_clf()
            out = clf(text, candidate_labels=labels, multi_label=False)
            scores = dict(zip(out["labels"], out["scores"]))
            return float(max(0.0, min(1.0, scores.get("disaster", 0.0))))
        except Exception:
            lowered = text.lower()
            hits = sum(k in lowered for k in ["fire", "wildfire", "flood", "earthquake", "tornado", "hurricane", "tsunami", "explosion", "landslide"])
            return 1.0 / (1.0 + math.exp(-(hits - 1.0)))

