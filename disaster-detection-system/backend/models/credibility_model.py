"""Credibility scoring model (0–1).

Primary path (recommended when CrisisMMD is available):
- Train a lightweight supervised text classifier from CrisisMMD annotations
    (TSV files under `CrisisMMD_v2.0/annotations/` inside the dataset tar.gz).

Fallback path:
- Use a RoBERTa-family MNLI-style model (zero-shot) plus lightweight user priors.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
import csv
import io
import json
import os
import threading
import tarfile
from typing import Any

from transformers import pipeline

from config import Config


@dataclass
class CredibilityModel:
    model_name: str

    def __post_init__(self):
        self._clf = None
        self._lock = threading.Lock()
        self._trained = None
        self._trained_lock = threading.Lock()

        services_dir = os.path.dirname(__file__)
        backend_dir = os.path.abspath(os.path.join(services_dir, ".."))
        self._cache_dir = os.path.join(backend_dir, "models_cache")
        self._cache_model_path = os.path.join(self._cache_dir, "crisismmd_credibility.joblib")
        self._cache_meta_path = os.path.join(self._cache_dir, "crisismmd_credibility.meta.json")

    def _get_clf(self):
        if self._clf is not None:
            return self._clf
        with self._lock:
            if self._clf is not None:
                return self._clf
            self._clf = pipeline(
                task="zero-shot-classification",
                model=self.model_name,
                device=-1,
                model_kwargs={"local_files_only": Config.HF_LOCAL_FILES_ONLY},
            )
            return self._clf

    def _resolve_dataset_path(self, path: str) -> str | None:
        if not path:
            return None
        if os.path.exists(path):
            return path
        if os.path.isabs(path):
            return None
        services_dir = os.path.dirname(__file__)
        backend_dir = os.path.abspath(os.path.join(services_dir, ".."))
        repo_dir = os.path.abspath(os.path.join(backend_dir, ".."))
        for cand in (
            os.path.abspath(os.path.join(backend_dir, path)),
            os.path.abspath(os.path.join(repo_dir, path)),
        ):
            if os.path.exists(cand):
                return cand
        return None

    def _load_meta(self) -> dict[str, Any] | None:
        try:
            with open(self._cache_meta_path, "r", encoding="utf-8") as f:
                meta = json.load(f)
            return meta if isinstance(meta, dict) else None
        except Exception:
            return None

    def _save_meta(self, meta: dict[str, Any]) -> None:
        try:
            os.makedirs(self._cache_dir, exist_ok=True)
            with open(self._cache_meta_path, "w", encoding="utf-8") as f:
                json.dump(meta, f)
        except Exception:
            return

    def _should_use_cached(self, dataset_path: str) -> bool:
        try:
            if not (os.path.exists(self._cache_model_path) and os.path.exists(self._cache_meta_path)):
                return False
            meta = self._load_meta() or {}
            if meta.get("dataset_path") != dataset_path:
                return False
            ds_mtime = os.path.getmtime(dataset_path)
            if float(meta.get("dataset_mtime", -1)) != float(ds_mtime):
                return False
            return True
        except Exception:
            return False

    def _iter_crisismmd_training_rows_from_tar(self, tar_path: str):
        """Yield (text, label, weight) from CrisisMMD annotations TSVs inside tar.gz."""
        with tarfile.open(tar_path, "r:gz") as tf:
            members = [m for m in tf.getmembers() if m.isfile()]
            tsvs = [
                m for m in members
                if m.name.startswith("CrisisMMD_v2.0/annotations/")
                and m.name.lower().endswith(".tsv")
                and "/._" not in m.name
                and "._" not in os.path.basename(m.name)
            ]
            for m in tsvs:
                f = tf.extractfile(m)
                if f is None:
                    continue
                raw = f.read()
                try:
                    text = raw.decode("utf-8")
                except Exception:
                    text = raw.decode("utf-8", errors="replace")
                reader = csv.DictReader(io.StringIO(text), delimiter="\t")
                for row in reader:
                    if not isinstance(row, dict):
                        continue
                    tweet_text = (row.get("tweet_text") or "").strip()
                    if not tweet_text:
                        continue
                    text_info = (row.get("text_info") or "").strip().lower()
                    # CrisisMMD defines informative vs not_informative.
                    if text_info not in {"informative", "not_informative"}:
                        continue
                    label = 1 if text_info == "informative" else 0
                    w = 1.0
                    conf = (row.get("text_info_conf") or "").strip()
                    if conf:
                        try:
                            w = max(0.05, min(1.0, float(conf)))
                        except Exception:
                            w = 1.0
                    yield tweet_text, label, w

    def _train_from_crisismmd(self, dataset_path: str):
        """Train a text-only credibility model from CrisisMMD annotations.

        Returns an object with predict_proba([text]) -> [[p0, p1]].
        """
        # Import lazily so the server can run without sklearn installed.
        from sklearn.feature_extraction.text import TfidfVectorizer
        from sklearn.linear_model import LogisticRegression
        from sklearn.pipeline import Pipeline
        import joblib

        xs: list[str] = []
        ys: list[int] = []
        ws: list[float] = []
        for text, y, w in self._iter_crisismmd_training_rows_from_tar(dataset_path):
            xs.append(text)
            ys.append(int(y))
            ws.append(float(w))

        if len(xs) < 200:
            raise RuntimeError(f"Not enough CrisisMMD training rows found (n={len(xs)})")

        pipe = Pipeline(
            steps=[
                ("tfidf", TfidfVectorizer(ngram_range=(1, 2), max_features=50000, min_df=2)),
                ("clf", LogisticRegression(max_iter=1000, solver="liblinear")),
            ]
        )
        pipe.fit(xs, ys, clf__sample_weight=ws)

        os.makedirs(self._cache_dir, exist_ok=True)
        joblib.dump(pipe, self._cache_model_path)
        self._save_meta({
            "dataset_path": dataset_path,
            "dataset_mtime": os.path.getmtime(dataset_path),
            "trained_rows": len(xs),
        })
        return pipe

    def _get_trained(self):
        """Get or train the CrisisMMD-supervised credibility model."""
        if self._trained is not None:
            return self._trained

        with self._trained_lock:
            if self._trained is not None:
                return self._trained

            if not Config.ENABLE_CRISIS_MMD_DATASET:
                return None

            dataset_path = self._resolve_dataset_path(Config.CRISIS_MMD_DATA_PATH)
            if dataset_path is None:
                return None

            # Only support tar.gz/tgz for training in this implementation.
            low = dataset_path.lower()
            if not (low.endswith(".tar.gz") or low.endswith(".tgz")):
                return None

            try:
                import joblib

                if self._should_use_cached(dataset_path):
                    self._trained = joblib.load(self._cache_model_path)
                    return self._trained

                self._trained = self._train_from_crisismmd(dataset_path)
                return self._trained
            except Exception:
                # Training is best-effort; fall back to zero-shot.
                self._trained = None
                return None

    def _user_prior(self, user: dict) -> float:
        if not user:
            return 0.0
        verified = bool(user.get("verified", False))
        followers = float(user.get("followers", 0) or 0)
        account_age_days = float(user.get("account_age_days", 0) or 0)

        score = 0.0
        if verified:
            score += 0.15
        score += 0.10 * (1.0 - math.exp(-followers / 5000.0))
        score += 0.05 * (1.0 - math.exp(-account_age_days / 365.0))
        return max(-0.2, min(0.2, score))

    def score(self, text: str, user: dict | None = None) -> float:
        text = (text or "").strip()
        if not text:
            return 0.5

        # Prefer CrisisMMD-trained model when available.
        trained = self._get_trained()
        if trained is not None:
            try:
                proba = trained.predict_proba([text])[0]
                credible = float(proba[1])
                credible = max(0.0, min(1.0, credible + self._user_prior(user or {})))
                return max(Config.CREDIBILITY_MIN, min(Config.CREDIBILITY_MAX, credible))
            except Exception:
                pass

        labels = ["credible report", "rumor or misinformation"]
        try:
            clf = self._get_clf()
            out = clf(text, candidate_labels=labels, multi_label=False)
            scores = dict(zip(out["labels"], out["scores"]))
            credible = float(scores.get("credible report", 0.5))
        except Exception:
            credible = 0.5

        credible = max(0.0, min(1.0, credible + self._user_prior(user or {})))
        return max(Config.CREDIBILITY_MIN, min(Config.CREDIBILITY_MAX, credible))

