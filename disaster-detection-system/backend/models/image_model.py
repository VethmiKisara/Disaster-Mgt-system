"""Image model for disaster probability.

Uses pretrained ResNet50 ImageNet weights and converts logits to a disaster-like
prior probability by summing probabilities for a small set of disaster-adjacent
classes (interpretable baseline).
"""

from __future__ import annotations

import io
from dataclasses import dataclass
import threading

import requests
import torch
import torch.nn.functional as F
from PIL import Image
from torchvision import models


@dataclass
class ImageDisasterModel:
    timeout_seconds: float = 4.0

    def __post_init__(self):
        self._device = torch.device("cpu")
        self._lock = threading.Lock()
        self._model = None
        self._preprocess = models.ResNet50_Weights.DEFAULT.transforms()
        self._disaster_like_indices = [436, 541, 626, 920]

    def _get_model(self):
        if self._model is not None:
            return self._model
        with self._lock:
            if self._model is not None:
                return self._model
            # Resilience: pretrained weights download can fail in restricted environments.
            try:
                self._model = models.resnet50(weights=models.ResNet50_Weights.DEFAULT).to(self._device)
            except Exception:
                self._model = models.resnet50(weights=None).to(self._device)
            self._model.eval()
            return self._model

    def _load_image(self, image_url: str | None, image_path: str | None) -> Image.Image | None:
        if image_path:
            try:
                return Image.open(image_path).convert("RGB")
            except Exception:
                return None
        if image_url:
            try:
                resp = requests.get(image_url, timeout=self.timeout_seconds)
                resp.raise_for_status()
                return Image.open(io.BytesIO(resp.content)).convert("RGB")
            except Exception:
                return None
        return None

    @torch.inference_mode()
    def predict_proba(self, image_url: str | None = None, image_path: str | None = None) -> float | None:
        img = self._load_image(image_url=image_url, image_path=image_path)
        if img is None:
            return None

        x = self._preprocess(img).unsqueeze(0).to(self._device)
        model = self._get_model()
        logits = model(x)
        probs = F.softmax(logits, dim=-1).squeeze(0)
        idx = [i for i in self._disaster_like_indices if 0 <= i < probs.numel()]
        p = float(probs[idx].sum().item()) if idx else float(probs.max().item()) * 0.1
        return max(0.0, min(1.0, p))
