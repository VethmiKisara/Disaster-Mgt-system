"""Geolocation extraction and inference (GPS + NER + optional geocoding).

Optionally integrates a local GDIS dataset (CSV/JSON) as a gazetteer to map
extracted place names to latitude/longitude.
"""

from __future__ import annotations

from dataclasses import dataclass
import csv
import json
import os
import threading
import re
import zipfile
import io
import tarfile
from urllib.parse import urlparse
from urllib.parse import quote

from transformers import pipeline

from config import Config


KNOWN_LOCATIONS: dict[str, tuple[float, float]] = {
    "los angeles": (34.0522, -118.2437),
    "jakarta": (-6.2088, 106.8456),
    "oklahoma city": (35.4676, -97.5164),
    "tokyo": (35.6762, 139.6503),
    "new york": (40.7128, -74.0060),
    "london": (51.5072, -0.1276)
}


@dataclass
class GeoLocator:
    ner_model_name: str
    enable_geocode_api: bool = False
    geocode_user_agent: str = "disaster-detection-system"
    geocode_timeout_seconds: float = 3.0

    def __post_init__(self):
        self._ner = None
        self._ner_lock = threading.Lock()
        self._gdis_lock = threading.Lock()
        self._gdis_index: dict[str, tuple[float, float]] | None = None
        self._gdis_historical: list[dict] | None = None
        self._crisis_lock = threading.Lock()
        self._crisismmd_historical: list[dict] | None = None
        self._crisismmd_image_bank: dict[tuple[str, int | None], list[str]] | None = None
        self._priogrid_lock = threading.Lock()
        self._priogrid_index: dict[int, tuple[float, float]] | None = None
        self._geocoder = None
        if self.enable_geocode_api:
            try:
                from geopy.geocoders import Nominatim

                self._geocoder = Nominatim(user_agent=self.geocode_user_agent, timeout=self.geocode_timeout_seconds)
            except Exception:
                self._geocoder = None

    def _norm_place(self, name: str) -> str:
        return " ".join((name or "").lower().strip().split())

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

    def _to_float(self, v: object) -> float | None:
        if v is None:
            return None
        if isinstance(v, (int, float)):
            try:
                return float(v)
            except Exception:
                return None
        s = str(v).strip()
        if not s:
            return None
        try:
            return float(s)
        except Exception:
            return None

    def _get_priogrid_index(self) -> dict[int, tuple[float, float]]:
        """Load optional priogrid gid -> (lat, lon) lookup used for some GDIS exports."""
        if self._priogrid_index is not None:
            return self._priogrid_index

        with self._priogrid_lock:
            if self._priogrid_index is not None:
                return self._priogrid_index

            self._priogrid_index = {}
            path = self._resolve_dataset_path(Config.PRIOGRID_LOOKUP_PATH)
            if path is None:
                return self._priogrid_index

            try:
                if path.lower().endswith(".json"):
                    with open(path, "r", encoding="utf-8") as f:
                        data = json.load(f)
                    rows = data.values() if isinstance(data, dict) else data
                    if not isinstance(rows, list):
                        return self._priogrid_index
                    for row in rows:
                        if not isinstance(row, dict):
                            continue
                        gid = row.get("gid") or row.get("id")
                        lat = self._to_float(row.get("lat") or row.get("latitude"))
                        lon = self._to_float(row.get("lon") or row.get("lng") or row.get("longitude"))
                        if gid is None or lat is None or lon is None:
                            continue
                        try:
                            gid_i = int(float(str(gid).strip()))
                        except Exception:
                            continue
                        self._priogrid_index[gid_i] = (float(lat), float(lon))
                    return self._priogrid_index

                with open(path, "r", encoding="utf-8", newline="") as f:
                    reader = csv.DictReader(f)
                    if not reader.fieldnames:
                        return self._priogrid_index
                    fields = {c.strip().lower(): c for c in reader.fieldnames}
                    gid_col = fields.get("gid") or fields.get("id")
                    lat_col = fields.get("lat") or fields.get("latitude")
                    lon_col = fields.get("lon") or fields.get("lng") or fields.get("longitude")
                    if not gid_col or not lat_col or not lon_col:
                        return self._priogrid_index
                    for row in reader:
                        gid_s = (row.get(gid_col) or "").strip()
                        lat_s = (row.get(lat_col) or "").strip()
                        lon_s = (row.get(lon_col) or "").strip()
                        if not gid_s or not lat_s or not lon_s:
                            continue
                        try:
                            gid_i = int(float(gid_s))
                            lat_f = float(lat_s)
                            lon_f = float(lon_s)
                        except Exception:
                            continue
                        self._priogrid_index[gid_i] = (lat_f, lon_f)
                return self._priogrid_index
            except Exception:
                return self._priogrid_index

    def _extract_year_from_any(self, row: dict) -> int | None:
        for k in ("year", "created_at", "date", "timestamp", "time"):
            v = row.get(k)
            if v is None:
                continue
            s = str(v)
            m = re.search(r"\b(19\d{2}|20\d{2})\b", s)
            if m:
                try:
                    return int(m.group(1))
                except Exception:
                    return None
        return None

    def _quick_resolve_place(self, place: str | None) -> tuple[float | None, float | None, str]:
        """Resolve a place string without NER (fast path for datasets)."""
        if not place:
            return None, None, "unresolved"
        place = str(place).strip()
        if not place:
            return None, None, "unresolved"

        # Try direct and comma-separated segments.
        parts = [p.strip() for p in place.split(",") if p.strip()]
        if not parts:
            parts = [place]

        gdis = self._get_gdis_index()
        if gdis:
            for p in parts:
                key = self._norm_place(p)
                if key in gdis:
                    lat, lon = gdis[key]
                    return lat, lon, "gdis"

        for p in parts:
            key = self._norm_place(p)
            if key in KNOWN_LOCATIONS:
                lat, lon = KNOWN_LOCATIONS[key]
                return lat, lon, "gazetteer"

        if self._geocoder is not None:
            for p in parts[:2]:
                try:
                    loc = self._geocoder.geocode(p)
                    if loc is not None:
                        return float(loc.latitude), float(loc.longitude), "geocode"
                except Exception:
                    continue

        return None, None, "unresolved"

    def _get_gdis_index(self) -> dict[str, tuple[float, float]]:
        """Lazy-load local GDIS dataset into {normalized_place: (lat, lon)}."""
        if not Config.ENABLE_GDIS_DATASET:
            return {}
        if self._gdis_index is not None:
            return self._gdis_index

        with self._gdis_lock:
            if self._gdis_index is not None:
                return self._gdis_index
            self._gdis_index = {}
            self._gdis_historical = []
            path = Config.GDIS_DATA_PATH

            def _index_names(row: dict, lat_val: float, lon_val: float) -> None:
                keys: list[str] = []

                def _push(v: object) -> None:
                    if v is None:
                        return
                    s = str(v).strip()
                    if not s:
                        return
                    keys.append(s)

                _push(row.get("place") or row.get("name") or row.get("location"))
                for k in ("adm1", "adm2", "adm3", "admin1", "admin2", "admin3"):
                    _push(row.get(k))
                for k, v in row.items():
                    lk = str(k).strip().lower()
                    if lk.startswith("adm") or lk.startswith("admin"):
                        _push(v)
                    if lk.startswith("geoloc"):
                        _push(v)

                for name in keys:
                    normed = self._norm_place(name)
                    if not normed:
                        continue
                    self._gdis_index.setdefault(normed, (lat_val, lon_val))

            def _is_truthy(v: object) -> bool:
                if v is None:
                    return False
                s = str(v).strip().lower()
                return s in {"1", "true", "t", "yes", "y"}

            def _should_mark_historical(row: dict) -> bool:
                # GDIS datasets are inherently historical. If no explicit column exists,
                # treat rows as historical by default.
                if "historical" not in {str(k).strip().lower() for k in row.keys()}:
                    return True
                return _is_truthy(row.get("historical"))

            def _to_int(v: object) -> int | None:
                if v is None:
                    return None
                s = str(v).strip()
                if not s:
                    return None
                try:
                    return int(float(s))
                except Exception:
                    return None

            try:
                if not path:
                    return self._gdis_index

                resolved = self._resolve_dataset_path(path)
                if resolved is None:
                    return self._gdis_index
                path = resolved

                if path.lower().endswith(".json"):
                    with open(path, "r", encoding="utf-8") as f:
                        data = json.load(f)

                    # Accept either list-of-rows or dict mapping.
                    if isinstance(data, dict):
                        for k, v in data.items():
                            if not isinstance(v, dict):
                                continue
                            lat = v.get("lat", v.get("latitude"))
                            lon = v.get("lon", v.get("lng", v.get("longitude")))
                            if lat is None or lon is None:
                                continue
                            try:
                                lat_f = float(lat)
                                lon_f = float(lon)
                            except Exception:
                                continue
                            self._gdis_index[self._norm_place(str(k))] = (lat_f, lon_f)
                        return self._gdis_index

                    if isinstance(data, list):
                        for row in data:
                            if not isinstance(row, dict):
                                continue
                            lat = row.get("lat", row.get("latitude"))
                            lon = row.get("lon", row.get("lng", row.get("longitude")))
                            if lat is None or lon is None:
                                continue
                            try:
                                lat_f = float(lat)
                                lon_f = float(lon)
                            except Exception:
                                continue
                            _index_names(row, lat_f, lon_f)

                            if _should_mark_historical(row):
                                rec = {
                                    "id": row.get("geo_id") or row.get("id") or row.get("disasterno") or row.get("disaster_no"),
                                    "location": row.get("location") or row.get("place") or row.get("name"),
                                    "adm1": row.get("adm1"),
                                    "adm2": row.get("adm2"),
                                    "adm3": row.get("adm3"),
                                    "country": row.get("country"),
                                    "iso3": row.get("iso3"),
                                    "year": _to_int(row.get("year")),
                                    "disaster_type": row.get("disastertype") or row.get("disaster_type"),
                                    "lat": lat_f,
                                    "lon": lon_f,
                                    "source": "gdis",
                                    "historical": True,
                                }
                                self._gdis_historical.append(rec)
                        return self._gdis_index

                    return self._gdis_index

                def _process_csv_reader(reader: csv.DictReader) -> None:
                    if not reader.fieldnames:
                        return

                    fields = {c.strip().lower(): c for c in reader.fieldnames}
                    name_col = fields.get("place") or fields.get("name") or fields.get("location")
                    lat_col = fields.get("lat") or fields.get("latitude")
                    lon_col = fields.get("lon") or fields.get("lng") or fields.get("longitude")
                    gid_col = fields.get("gid")

                    # Some GDIS exports (e.g. priogrid-key) have no lat/lon; join via gid.
                    if (not lat_col or not lon_col) and gid_col:
                        priogrid = self._get_priogrid_index()
                        if not priogrid:
                            return
                        for row in reader:
                            gid_s = (row.get(gid_col) or "").strip()
                            if not gid_s:
                                continue
                            try:
                                gid_i = int(float(gid_s))
                            except Exception:
                                continue
                            coords = priogrid.get(gid_i)
                            if not coords:
                                continue
                            lat_f, lon_f = coords

                            row_norm: dict[str, object] = {}
                            for k, v in row.items():
                                row_norm[str(k).strip().lower()] = v
                            row_norm.setdefault("location", f"priogrid:{gid_i}")
                            _index_names(row_norm, float(lat_f), float(lon_f))

                            if _should_mark_historical(row_norm):
                                rec = {
                                    "id": row_norm.get("geo_id") or row_norm.get("id") or row_norm.get("disasterno") or row_norm.get("disaster_no") or gid_i,
                                    "location": row_norm.get("location"),
                                    "country": row_norm.get("country"),
                                    "iso3": row_norm.get("iso3"),
                                    "year": _to_int(row_norm.get("year")),
                                    "disaster_type": row_norm.get("disastertype") or row_norm.get("disaster_type"),
                                    "lat": float(lat_f),
                                    "lon": float(lon_f),
                                    "source": "gdis+priogrid",
                                    "historical": True,
                                }
                                self._gdis_historical.append(rec)
                        return

                    # Name column is optional for historical markers.
                    if not lat_col or not lon_col:
                        return

                    for row in reader:
                        lat = (row.get(lat_col) or "").strip()
                        lon = (row.get(lon_col) or "").strip()
                        if not lat or not lon:
                            continue
                        try:
                            lat_f = float(lat)
                            lon_f = float(lon)
                        except Exception:
                            continue
                        # Build a uniform dict for indexing using column names.
                        row_norm: dict[str, object] = {}
                        for k, v in row.items():
                            row_norm[str(k).strip().lower()] = v
                        # Ensure primary name is present under 'location' key.
                        if name_col:
                            primary = (row.get(name_col) or "").strip()
                            row_norm.setdefault("location", primary)
                        _index_names(row_norm, lat_f, lon_f)

                        if _should_mark_historical(row_norm):
                            rec = {
                                "id": row_norm.get("geo_id") or row_norm.get("id") or row_norm.get("disasterno") or row_norm.get("disaster_no"),
                                "location": row_norm.get("location"),
                                "adm1": row_norm.get("adm1"),
                                "adm2": row_norm.get("adm2"),
                                "adm3": row_norm.get("adm3"),
                                "country": row_norm.get("country"),
                                "iso3": row_norm.get("iso3"),
                                "year": _to_int(row_norm.get("year")),
                                "disaster_type": row_norm.get("disastertype") or row_norm.get("disaster_type"),
                                "lat": lat_f,
                                "lon": lon_f,
                                "source": "gdis",
                                "historical": True,
                            }
                            self._gdis_historical.append(rec)

                # CSV (plain or zipped)
                if path.lower().endswith(".zip"):
                    with zipfile.ZipFile(path, "r") as zf:
                        csv_names = [n for n in zf.namelist() if n.lower().endswith(".csv")]
                        if not csv_names:
                            return self._gdis_index
                        # Prefer likely primary file names if there are multiple.
                        def _score(n: str) -> int:
                            nl = n.lower()
                            score = 0
                            if "gdis" in nl:
                                score += 3
                            if "pend" in nl:
                                score += 2
                            if "priogrid" in nl:
                                score += 1
                            if "key" in nl:
                                score += 1
                            return score

                        csv_names.sort(key=_score, reverse=True)
                        chosen = csv_names[0]
                        with zf.open(chosen, "r") as bf:
                            tf = io.TextIOWrapper(bf, encoding="utf-8", errors="replace", newline="")
                            reader = csv.DictReader(tf)
                            _process_csv_reader(reader)
                    return self._gdis_index

                with open(path, "r", encoding="utf-8", newline="") as f:
                    reader = csv.DictReader(f)
                    _process_csv_reader(reader)
                return self._gdis_index
            except Exception:
                return self._gdis_index

    def get_historical_locations(self, limit: int = 2000) -> list[dict]:
        """Return historical disaster locations from datasets (GDIS and/or CrisisMMD)."""
        self._get_gdis_index()

        def _norm_dtype(v: object) -> str:
            s = ("" if v is None else str(v)).strip().lower()
            return " ".join(s.split())

        def _to_year(v: object) -> int | None:
            if v is None:
                return None
            try:
                y = int(float(str(v).strip()))
            except Exception:
                return None
            if 1800 <= y <= 2100:
                return y
            return None

        def _coord_key(v: object) -> float | None:
            try:
                if v is None:
                    return None
                return round(float(v), 2)
            except Exception:
                return None

        def _key(row: dict) -> tuple:
            return (
                _norm_dtype(row.get("disaster_type")),
                _to_year(row.get("year")),
                _coord_key(row.get("lat")),
                _coord_key(row.get("lon")),
            )

        def _as_list(row: dict) -> list[str]:
            imgs = row.get("image_urls")
            if isinstance(imgs, list):
                out: list[str] = []
                for v in imgs:
                    if not v:
                        continue
                    s = str(v).strip()
                    if s:
                        out.append(s)
                return out
            one = row.get("image_url")
            if one:
                s = str(one).strip()
                return [s] if s else []
            return []

        def _bank_pick(dtype: str, year: int | None) -> list[str]:
            bank = self._crisismmd_image_bank or {}
            if not dtype:
                return []
            # Try exact (dtype, year), then (dtype, None)
            for key in ((dtype, year), (dtype, None)):
                imgs = bank.get(key)
                if imgs:
                    return imgs[:3]
            return []

        merged: dict[tuple, dict] = {}
        rows_in: list[dict] = []
        if self._gdis_historical:
            rows_in.extend(self._gdis_historical)
        rows_in.extend(self._get_crisismmd_historical())

        for row in rows_in:
            if not isinstance(row, dict):
                continue
            k = _key(row)
            if k not in merged:
                base = dict(row)
                imgs = _as_list(base)
                if imgs:
                    base["image_urls"] = imgs
                    base["image_url"] = imgs[0]
                merged[k] = base
                continue

            cur = merged[k]
            cur_imgs = _as_list(cur)
            new_imgs = _as_list(row)
            if new_imgs:
                union = list(dict.fromkeys([*cur_imgs, *new_imgs]))
                cur["image_urls"] = union
                cur["image_url"] = union[0]

            # Prefer non-empty descriptive fields.
            for fld in ("location", "adm1", "adm2", "adm3", "country", "iso3", "text"):
                if not cur.get(fld) and row.get(fld):
                    cur[fld] = row.get(fld)
            # Mark merged sources.
            if cur.get("source") and row.get("source") and row.get("source") not in str(cur.get("source")):
                cur["source"] = f"{cur.get('source')}+{row.get('source')}"

        # If a merged historical row has no image, try borrowing one from CrisisMMD's image bank
        # based on (disaster_type, year). This is a coarse match but satisfies the UI requirement.
        for cur in merged.values():
            cur_imgs = _as_list(cur)
            if cur_imgs:
                continue
            dtype = _norm_dtype(cur.get("disaster_type"))
            year = _to_year(cur.get("year"))
            imgs = _bank_pick(dtype, year)
            if imgs:
                cur["image_urls"] = imgs
                cur["image_url"] = imgs[0]

        rows = list(merged.values())
        try:
            limit_i = int(limit)
        except Exception:
            limit_i = 2000
        if limit_i <= 0:
            return []
        return rows[:limit_i]

    def _get_crisismmd_historical(self) -> list[dict]:
        if not Config.ENABLE_CRISIS_MMD_DATASET:
            return []
        if self._crisismmd_historical is not None:
            return self._crisismmd_historical

        with self._crisis_lock:
            if self._crisismmd_historical is not None:
                return self._crisismmd_historical

            self._crisismmd_historical = []
            path = self._resolve_dataset_path(Config.CRISIS_MMD_DATA_PATH)
            if path is None:
                return self._crisismmd_historical

            def _row_norm_from_csv_row(row: dict) -> dict[str, object]:
                out: dict[str, object] = {}
                for k, v in row.items():
                    out[str(k).strip().lower()] = v
                return out

            def _append_from_row(row: dict[str, object]) -> None:
                def _is_http_url(v: object) -> bool:
                    if v is None:
                        return False
                    s = str(v).strip()
                    if not s:
                        return False
                    try:
                        p = urlparse(s)
                    except Exception:
                        return False
                    return (p.scheme in {"http", "https"}) and bool(p.netloc)

                def _extract_image_urls(r: dict[str, object]) -> list[str]:
                    keys = [
                        "image_url",
                        "image",
                        "imageurl",
                        "img_url",
                        "photo_url",
                        "media_url",
                        "mediaurl",
                        "image_link",
                        "imageuri",
                    ]
                    out: list[str] = []
                    for k in keys:
                        v = r.get(k)
                        if isinstance(v, list):
                            for item in v:
                                if _is_http_url(item):
                                    out.append(str(item).strip())
                            continue
                        if _is_http_url(v):
                            out.append(str(v).strip())
                    # de-dupe, preserve order
                    return list(dict.fromkeys(out))

                def _extract_tweet_id(r: dict[str, object]) -> str | None:
                    for k in ("id_str", "tweet_id", "id"):
                        v = r.get(k)
                        if v is None:
                            continue
                        s = str(v).strip()
                        if s:
                            return s
                    return None

                # Coordinates (various common names)
                lat = self._to_float(row.get("lat") or row.get("latitude") or row.get("tweet_latitude") or row.get("geo_lat"))
                lon = self._to_float(
                    row.get("lon")
                    or row.get("lng")
                    or row.get("longitude")
                    or row.get("tweet_longitude")
                    or row.get("geo_lon")
                    or row.get("geo_lng")
                )

                # Some exports store coordinates as "[lon, lat]" or "lat,lon".
                coords = row.get("coordinates") or row.get("coord")
                if (lat is None or lon is None) and coords is not None:
                    s = str(coords).strip()
                    m = re.findall(r"-?\d+\.?\d*", s)
                    if len(m) >= 2:
                        a = self._to_float(m[0])
                        b = self._to_float(m[1])
                        # Heuristic: if first looks like lon range, treat as [lon,lat]
                        if a is not None and b is not None:
                            if abs(a) <= 180 and abs(b) <= 90:
                                lon = a
                                lat = b
                            elif abs(a) <= 90 and abs(b) <= 180:
                                lat = a
                                lon = b

                place = (
                    row.get("location")
                    or row.get("place")
                    or row.get("user_location")
                    or row.get("tweet_location")
                    or row.get("geo_location")
                    or row.get("adm1")
                    or row.get("adm2")
                    or row.get("adm3")
                )

                source = "crisismmd"
                if lat is None or lon is None:
                    lat2, lon2, how = self._quick_resolve_place(str(place) if place is not None else None)
                    lat = lat if lat is not None else lat2
                    lon = lon if lon is not None else lon2
                    if how != "unresolved":
                        source = f"crisismmd+{how}"

                if lat is None or lon is None:
                    return

                rid = row.get("tweet_id") or row.get("id") or row.get("post_id") or row.get("image_id")
                text = row.get("text") or row.get("tweet_text")
                dtype = row.get("disaster_type") or row.get("event_type") or row.get("category") or row.get("label")

                image_urls = _extract_image_urls(row)

                # If CrisisMMD provides no image URLs in JSON, try mapping tweet_id -> images inside the tar.
                # CrisisMMD image files are named like: <tweet_id>_<idx>.jpg under CrisisMMD_v2.0/data_image/...
                if not image_urls and isinstance(path, str) and path.lower().endswith((".tar.gz", ".tgz", ".tar")):
                    tid = _extract_tweet_id(row)
                    if tid:
                        members = (image_index or {}).get(tid)
                        if members:
                            image_urls = [f"/media/crisismmd/{quote(m, safe='/') }" for m in members[:3]]

                rec = {
                    "id": rid,
                    "location": place,
                    "year": self._extract_year_from_any(row),
                    "disaster_type": dtype,
                    "text": text,
                    "lat": float(lat),
                    "lon": float(lon),
                    "source": source,
                    "historical": True,
                }
                if image_urls:
                    rec["image_urls"] = image_urls
                    rec["image_url"] = image_urls[0]
                self._crisismmd_historical.append(rec)

            def _row_norm_from_dict(obj: dict) -> dict[str, object]:
                out: dict[str, object] = {}
                for k, v in obj.items():
                    out[str(k).strip().lower()] = v
                return out

            def _append_from_json_payload(payload: object) -> None:
                if isinstance(payload, list):
                    for v in payload:
                        if isinstance(v, dict):
                            _append_from_row(_row_norm_from_dict(v))
                    return
                if isinstance(payload, dict):
                    # Common shapes: {"tweets": [...]} or {id: row}
                    for key in ("tweets", "data", "results", "items"):
                        v = payload.get(key)
                        if isinstance(v, list):
                            for item in v:
                                if isinstance(item, dict):
                                    _append_from_row(_row_norm_from_dict(item))
                            return
                    for _, v in payload.items():
                        if isinstance(v, dict):
                            _append_from_row(_row_norm_from_dict(v))
                    return

            def _load_json_bytes(raw: bytes) -> None:
                try:
                    data = json.loads(raw)
                    _append_from_json_payload(data)
                    return
                except json.JSONDecodeError:
                    # CrisisMMD "*.json" is commonly JSONL (one object per line).
                    pass
                for line in raw.splitlines():
                    s = line.strip()
                    if not s:
                        continue
                    try:
                        obj = json.loads(s)
                    except json.JSONDecodeError:
                        continue
                    _append_from_json_payload(obj)

            def _load_archive_member(tf: tarfile.TarFile, member: tarfile.TarInfo) -> None:
                bf = tf.extractfile(member)
                if bf is None:
                    return
                name_l = member.name.lower()
                if name_l.endswith(".json"):
                    raw = bf.read()
                    _load_json_bytes(raw)
                    return
                # CSV/TSV
                text = io.TextIOWrapper(bf, encoding="utf-8", errors="replace", newline="")
                dialect = "excel-tab" if name_l.endswith(".tsv") else "excel"
                reader = csv.DictReader(text, dialect=dialect)
                if not reader.fieldnames:
                    return
                for row in reader:
                    _append_from_row(_row_norm_from_csv_row(row))

            try:
                # Support CrisisMMD archives (.tar.gz/.tgz) by extracting a likely data file.
                lower_path = path.lower()
                if lower_path.endswith((".tar.gz", ".tgz", ".tar")):
                    member_hint = (Config.CRISIS_MMD_MEMBER or "").strip()

                    # Build a fast index: tweet_id -> list of image member paths
                    image_index: dict[str, list[str]] = {}

                    # Also build a coarse image bank keyed by (disaster_type, year) so we can
                    # attach images to GDIS historical rows even when CrisisMMD tweets lack coords.
                    image_bank: dict[tuple[str, int | None], list[str]] = {}

                    def _infer_dtype_from_event(name: str) -> str | None:
                        nl = (name or "").lower()
                        if "wildfire" in nl or ("fire" in nl and "wild" in nl):
                            return "wildfire"
                        if "fire" in nl:
                            return "fire"
                        if "flood" in nl:
                            return "flood"
                        if "earthquake" in nl or "quake" in nl:
                            return "earthquake"
                        if "hurricane" in nl:
                            return "hurricane"
                        if "tornado" in nl:
                            return "tornado"
                        if "tsunami" in nl:
                            return "tsunami"
                        if "landslide" in nl:
                            return "landslide"
                        if "explosion" in nl or "blast" in nl:
                            return "explosion"
                        return None

                    def _infer_year_from_path(name: str) -> int | None:
                        m = re.search(r"\b(19\d{2}|20\d{2})\b", name)
                        if not m:
                            return None
                        try:
                            return int(m.group(1))
                        except Exception:
                            return None

                    def _push_bank(dtype: str | None, year: int | None, member_name: str) -> None:
                        if not dtype:
                            return
                        key = (dtype, year)
                        lst = image_bank.setdefault(key, [])
                        if len(lst) < 60:
                            lst.append(member_name)

                    def _maybe_index_image_member(name: str) -> None:
                        nl = name.lower().replace("\\", "/")
                        if not nl.startswith("crisismmd_v2.0/data_image/"):
                            return
                        if not nl.endswith((".jpg", ".jpeg", ".png", ".gif")):
                            return
                        base = os.path.basename(nl)
                        # e.g. 870528490184908800_0.jpg
                        if "_" not in base:
                            return
                        tid = base.split("_", 1)[0].strip()
                        if not tid:
                            return
                        image_index.setdefault(tid, []).append(name)

                        # Coarse bank by event folder and year in path
                        parts = nl.split("/")
                        # CrisisMMD_v2.0/data_image/<event>/<date>/file.jpg
                        event = parts[2] if len(parts) > 2 else ""
                        dtype = _infer_dtype_from_event(event)
                        year = _infer_year_from_path(nl)
                        _push_bank(dtype, year, name)
                        _push_bank(dtype, None, name)

                    def _score_member(name: str) -> int:
                        nl = name.lower()
                        score = 0
                        if nl.endswith(".json"):
                            score += 3
                        if nl.endswith(".csv"):
                            score += 3
                        if nl.endswith(".tsv"):
                            score += 2
                        if "crisismmd" in nl:
                            score += 2
                        if "tweet" in nl:
                            score += 2
                        if "annotation" in nl:
                            score += 1
                        # avoid obvious non-data
                        if any(x in nl for x in ("readme", "license", "md")):
                            score -= 5
                        return score

                    with tarfile.open(path, "r:*") as tf:
                        members = [m for m in tf.getmembers() if m.isfile()]
                        # Skip AppleDouble files on macOS archives ("._*")
                        members = [m for m in members if not os.path.basename(m.name).startswith("._")]

                        for m in members:
                            _maybe_index_image_member(m.name)

                        # Keep deterministic order for each tweet's images
                        for k in list(image_index.keys()):
                            image_index[k].sort()

                        # Save the bank for later (GDIS fallback attachment)
                        self._crisismmd_image_bank = {
                            k: [f"/media/crisismmd/{quote(v, safe='/')}" for v in vals]
                            for k, vals in image_bank.items()
                        }

                        chosen_members: list[tarfile.TarInfo] = []
                        if member_hint:
                            for m in members:
                                if m.name == member_hint or m.name.endswith(member_hint):
                                    chosen_members = [m]
                                    break

                        if not chosen_members:
                            # Prefer loading the complete CrisisMMD v2 JSONL event files.
                            final_json = [
                                m
                                for m in members
                                if m.name.lower().endswith("_final_data.json")
                                and "/json/" in m.name.lower().replace("\\", "/")
                            ]
                            if final_json:
                                final_json.sort(key=lambda m: m.name)
                                chosen_members = final_json

                        if not chosen_members:
                            candidates = [m for m in members if m.name.lower().endswith((".json", ".csv", ".tsv"))]
                            candidates.sort(key=lambda m: _score_member(m.name), reverse=True)
                            chosen_members = candidates[:1] if candidates else []

                        if not chosen_members:
                            return self._crisismmd_historical

                        for m in chosen_members:
                            _load_archive_member(tf, m)

                        return self._crisismmd_historical

                if path.lower().endswith(".json"):
                    with open(path, "r", encoding="utf-8") as f:
                        raw = f.read().encode("utf-8", errors="replace")
                    _load_json_bytes(raw)
                    return self._crisismmd_historical

                if path.lower().endswith(".tsv"):
                    with open(path, "r", encoding="utf-8", newline="") as f:
                        reader = csv.DictReader(f, dialect="excel-tab")
                        if not reader.fieldnames:
                            return self._crisismmd_historical
                        for row in reader:
                            _append_from_row(_row_norm_from_csv_row(row))
                    return self._crisismmd_historical

                with open(path, "r", encoding="utf-8", newline="") as f:
                    reader = csv.DictReader(f)
                    if not reader.fieldnames:
                        return self._crisismmd_historical
                    for row in reader:
                        _append_from_row(_row_norm_from_csv_row(row))
                return self._crisismmd_historical
            except Exception:
                return self._crisismmd_historical

    def _get_ner(self):
        if self._ner is not None:
            return self._ner
        with self._ner_lock:
            if self._ner is not None:
                return self._ner
            try:
                from config import Config

                self._ner = pipeline(
                    task="ner",
                    model=self.ner_model_name,
                    aggregation_strategy="simple",
                    device=-1,
                    model_kwargs={"local_files_only": Config.HF_LOCAL_FILES_ONLY},
                )
            except Exception:
                self._ner = None
            return self._ner

    def resolve(self, lat: float | None, lon: float | None, text: str, *, use_ner: bool = True) -> dict:
        if lat is not None and lon is not None:
            return {"lat": float(lat), "lon": float(lon), "source": "gps"}

        candidates = self._extract_locations(text, use_ner=use_ner)

        gdis = self._get_gdis_index()
        if gdis:
            for cand in candidates:
                key = self._norm_place(cand)
                if key in gdis:
                    c = gdis[key]
                    return {"lat": c[0], "lon": c[1], "source": "gdis", "place": cand}

        for cand in candidates:
            key = cand.lower().strip()
            if key in KNOWN_LOCATIONS:
                c = KNOWN_LOCATIONS[key]
                return {"lat": c[0], "lon": c[1], "source": "ner+gazetteer", "place": cand}

        if self._geocoder is not None:
            for cand in candidates[:2]:
                try:
                    loc = self._geocoder.geocode(cand)
                    if loc is not None:
                        return {"lat": float(loc.latitude), "lon": float(loc.longitude), "source": "ner+geocode", "place": cand}
                except Exception:
                    continue

        return {"lat": None, "lon": None, "source": "unresolved"}

    def _extract_locations(self, text: str, *, use_ner: bool = True) -> list[str]:
        text = (text or "").strip()
        if not text:
            return []
        ner = self._get_ner() if use_ner else None
        if ner is None:
            # Offline fallback: scan for known location keys
            lowered = text.lower()
            hits = []
            gdis = self._get_gdis_index()
            for name in (gdis.keys() if gdis else []):
                if name in lowered:
                    hits.append(name)
            for name in KNOWN_LOCATIONS.keys():
                if name in lowered:
                    hits.append(name)
            return hits

        try:
            ents = ner(text)
        except Exception:
            return []

        out: list[str] = []
        for e in ents:
            label = (e.get("entity_group") or "").upper()
            word = (e.get("word") or "").strip()
            if not word:
                continue
            if label in {"LOC", "GPE"}:
                out.append(word)

        seen = set()
        uniq: list[str] = []
        for w in out:
            k = w.lower()
            if k not in seen:
                seen.add(k)
                uniq.append(w)
        return uniq

