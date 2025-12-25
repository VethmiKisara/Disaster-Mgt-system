# Real-Time Multimodal Disaster Detection Using Social Media

An academic, research-grade, CPU-friendly system for **real-time multimodal disaster detection** from social posts (mock stream). It combines:

- **Text disaster probability** (HuggingFace Transformers; RoBERTa/BERT family)
- **Image disaster probability** (TorchVision ResNet50 ImageNet-based heuristic)
- **Late fusion** (robust to missing modalities)
- **Credibility / misinformation scoring** (RoBERTa MNLI-style zero-shot stance)
- **Geolocation extraction** (GPS passthrough + NER-based location inference + optional geocoding)
- **Live dashboard** (Leaflet map with auto-refresh markers + popups)

---

## Architecture

```text
                    ┌──────────────────────────────────┐
                    │          Frontend (Leaflet)      │
                    │  - Polls /events every N seconds │
                    │  - Renders markers + popups      │
                    └───────────────┬──────────────────┘
                                    │ HTTP
                                    v
┌─────────────────────────────────────────────────────────────────┐
│                          Flask Backend                           │
│  /stream   (SSE): emits filtered mock posts                      │
│  /predict  (POST): text+image → fusion + credibility weighting   │
│  /credibility (POST): text → credibility score                   │
│  /events   (GET): latest detected disaster events                │
│  /health   (GET): liveness                                       │
└───────────────┬───────────────────────────────┬─────────────────┘
                │                               │
                v                               v
┌──────────────────────────┐          ┌───────────────────────────┐
│ Streaming Service         │          │   ML Inference Modules     │
│ - Reads data/sample_stream│          │  text_model (HF)           │
│ - Emits 1 post / interval │          │  image_model (ResNet50)    │
│ - Keyword pre-filter      │          │  fusion (late fusion)      │
└──────────────────────────┘          │  credibility_model (HF)    │
                                      └───────────────────────────┘
                                                    │
                                                    v
                                      ┌───────────────────────────┐
                                      │ Geolocation Service        │
                                      │ - GPS passthrough          │
                                      │ - NER location extraction  │
                                      │ - Optional geocoding       │
                                      └───────────────────────────┘
```

---

## Tech Stack

- Backend: Python, Flask
- ML/NLP: PyTorch, HuggingFace Transformers (BERT/RoBERTa family)
- Vision: TorchVision ResNet50 (CPU)
- Frontend: HTML/CSS/JS + Leaflet.js
- Streaming: Mock JSON stream (`data/sample_stream.json`)

---

## Setup

### 1) Create environment

```bash
cd disaster-detection-system/backend
py -3.11 -m venv .venv
```

Windows:

```bash
.venv\\Scripts\\activate
```

### 2) Install dependencies

```bash
pip install -r requirements.txt
```

### 3) Run backend

```bash
py -3.11 app.py
```

Then open:

- `http://127.0.0.1:5000/`

### Windows troubleshooting (important)

- If `python` prints “run without arguments to install from the Microsoft Store”, Windows is using the **WindowsApps execution alias**.
  - Preferred: use the launcher: `py -3.11 ...`
  - Or disable the alias: **Settings → Apps → Advanced app settings → App execution aliases → turn off** `python.exe` and `python3.exe`.

### Offline / no-download mode

If you need to run without downloading HuggingFace models (uses offline heuristics for NER + text/credibility):

```bash
set HF_LOCAL_FILES_ONLY=true
py -3.11 app.py
```

## Add GDIS dataset for latitude/longitude

If you have a "GDIS" dataset (or any gazetteer-like file) that maps place names to coordinates, you can plug it into the geolocation pipeline.

1) Put your file at (default):

- `disaster-detection-system/data/gdis_locations.csv`

2) Supported formats:

- CSV (recommended)
- JSON (either list-of-rows or dict mapping)

3) Required CSV columns (case-insensitive):

- `place` (or `name` / `location`)
- `lat` (or `latitude`)
- `lon` (or `lng` / `longitude`)

Notes for official GDIS-style exports:

- If your file has `adm1` / `adm2` / `adm3` columns (like the screenshot you shared), those are also indexed as **aliases** pointing to the same `(latitude, longitude)`.
  - Example: text mentioning `Shkoder` can resolve even if the row’s `location` is `Ana E Mali`.

If your GDIS download is a **priogrid-key** file (e.g. a ZIP/CSV with only `geo_id,gid`):

- That file does **not** include latitude/longitude, so it cannot produce map markers by itself.
- You must also provide a `gid -> (lat,lon)` lookup file and point the backend to it:

PowerShell:

```powershell
$env:ENABLE_GDIS_DATASET='true'
$env:GDIS_DATA_PATH='C:\\Users\\user\\Downloads\\pend-gdis-1960-2018-priogrid-key-csv.zip'
$env:PRIOGRID_LOOKUP_PATH='..\\data\\priogrid_lookup.csv'
py -3.11 app.py
```

Where `priogrid_lookup.csv` contains columns: `gid,lat,lon` (or `gid,latitude,longitude`).

4) Enable it:

PowerShell:

```powershell
$env:ENABLE_GDIS_DATASET='true'
$env:GDIS_DATA_PATH='..\\data\\gdis_locations.csv'
py -3.11 app.py
```

Resolution order:

1) GPS from the post
2) GDIS dataset match
3) Built-in gazetteer
4) Optional free geocoding (if enabled)

Historical locations:

- If your GDIS file contains a `historical` column (typical values `0/1`), the app also exposes `GET /historical`.
- The frontend loads these once on startup and renders them as a background layer of markers.

## Use CrisisMMD for historical data

If you have the CrisisMMD dataset (or an export you created from it), you can use it as an additional source for historical markers.

1) Put your export at (default):

- `disaster-detection-system/data/crisismmd.csv`

You can also point directly to the original CrisisMMD archive (e.g. `CrisisMMD_v2.0.tar.gz`). The backend will try to auto-pick a CSV/TSV/JSON file inside.

2) Supported formats:

- CSV
- JSON (list-of-rows or dict mapping)
- TSV
- TAR archives: `.tar.gz` / `.tgz` (auto-detects a CSV/TSV/JSON member)

3) Recommended columns (case-insensitive; the loader is tolerant):

- Coordinates: `lat`/`latitude` and `lon`/`lng`/`longitude` (or a `coordinates` field)
- Optional: `location` / `place` / `user_location` / `tweet_location`
- Optional: `tweet_id` / `id`, `text` / `tweet_text`, `disaster_type` / `event_type` / `label`, `created_at` / `date` / `year`

4) Enable it:

PowerShell:

```powershell
$env:ENABLE_CRISIS_MMD_DATASET='true'
$env:CRISIS_MMD_DATA_PATH='..\\data\\crisismmd.csv'
py -3.11 app.py
```

If your `CRISIS_MMD_DATA_PATH` is a `.tar.gz` and the auto-detected member isn’t the one you want, specify a file inside the archive:

```powershell
$env:CRISIS_MMD_MEMBER='CrisisMMD_v2.0/some_folder/some_file.tsv'
```

Notes:

- If a CrisisMMD row has no coordinates but does have a location string, the backend will try to resolve it via the GDIS index (if enabled) or the built-in gazetteer.

---

## API Documentation

### `GET /health`

```json
{"status":"ok"}
```

### `GET /stream` (SSE)

Server-Sent Events emitting filtered posts from the mock stream.

### `POST /predict`

Request:

```json
{
  "text": "Massive fire reported near downtown...",
  "image_url": "https://.../photo.jpg",
  "image_path": null,
  "user": {"verified": false, "followers": 120}
}
```

Response (example):

```json
{
  "disaster": {
    "label": "disaster",
    "prob_text": 0.83,
    "prob_image": 0.41,
    "prob_fused": 0.67,
    "prob_weighted": 0.52
  },
  "credibility": {"score": 0.78},
  "geolocation": {"lat": 34.0522, "lon": -118.2437, "source": "ner+gazetteer"}
  ### Database

  The backend uses SQLite by default and creates the database file at:

}
```

### `POST /credibility`

Request:

```json
{"text":"Breaking: ...", "user":{"verified":true,"followers":5000}}
```

Response:

```json
{"score":0.86}
```

### `GET /events`

Returns latest detected events.

---

## X (Twitter) API via twitterapi.io

This project can optionally fetch live posts from X/Twitter using twitterapi.io, then run them through the same detection pipeline used for the mock stream.

### Enable

PowerShell:

```powershell
$env:ENABLE_TWITTERAPI_IO='true'
$env:TWITTERAPI_IO_API_KEY='YOUR_KEY_HERE'
$env:TWITTERAPI_IO_BASE_URL='https://api.twitterapi.io'
$env:TWITTERAPI_IO_AUTH_MODE='x-api-key'  # or 'bearer'
py -3.11 app.py
```

Notes:

- Most twitterapi.io examples use `x-api-key: <key>`.
- Some examples use `Authorization: Bearer <key>`.
- This backend supports both; pick with `TWITTERAPI_IO_AUTH_MODE`.

### Endpoints

#### `GET /x/search?q=...&limit=...`

Fetch recent tweets for a query and return normalized posts.

Example:

- `GET /x/search?q=wildfire%20los%20angeles&limit=50`

#### `POST /x/ingest`

Fetch tweets for a query and ingest them into the in-memory event store (so the dashboard can show them via `/events`).

Body:

```json
{"q":"wildfire los angeles","limit":50,"apply_keyword_filter":true}
```

#### `POST /x/webhook`

Webhook receiver for twitterapi.io “Tweet Filter Rules” pushes.

- Verifies `X-API-Key` header matches your `TWITTERAPI_IO_API_KEY`.
- Expects request JSON to contain a `tweets: [...]` array.

#### `GET /x/user_last_tweets?user_id=...`

Fetch the latest tweets for a single account by numeric userId (recommended by the docs).

Example:

- `GET /x/user_last_tweets?user_id=394778646473732096&include_replies=false`

#### `POST /x/ingest_user_last_tweets`

Fetch the latest tweets for a single account and ingest them into the in-memory event store.

```json
{"user_id":"394778646473732096","include_replies":false,"apply_keyword_filter":true}
```

#### `GET /x/user_info?user_name=...`

Resolve a username (screen name) to user info (including `id`).

Example:

- `GET /x/user_info?user_name=twitterdev`

---

## Evaluation Metrics

- Disaster detection: Accuracy, Precision/Recall/F1, ROC-AUC
- Credibility: F1, AUROC, calibration (ECE)
- Fusion: ablations (text-only vs image-only vs fused)
- Geolocation: distance error (km)
- Streaming: throughput and end-to-end latency

---

## Screenshots

Placeholders (add your own images):

- `docs/screenshots/dashboard.png`
- `docs/screenshots/popup.png`

---

## Future Improvements (A to Z)

- A) Add annotation UI for labels
- B) Build fine-tuned disaster classifier (CrisisNLP/CrisisMMD)
- C) Calibrate probabilities (temperature scaling)
- D) Do event clustering + deduplication
- E) Enrich credibility with propagation/user graph
- F) Fine-tune RoBERTa on PHEME-style rumor data
- G) Geo-disambiguate with context-aware ranking
- H) Handle multilingual posts (XLM-R)
- I) Integrate OCR for text-in-image
- J) Weak supervision from official feeds
- K) Persist events (Postgres/SQLite)
- L) Load shedding and backpressure
- M) Drift monitoring + active learning
- N) Add EfficientNet support
- O) Optimize inference (ONNX Runtime)
- P) Predict disaster types (multi-class)
- Q) Quantize models for CPU
- R) Caching + rate limiting for geocoding
- S) Harden security (auth, stricter CORS, validation)
- T) Store evidence snippets + provenance
- U) Uncertainty estimates
- V) Visual analytics (heatmaps/timeline)
- W) WebSocket push instead of polling
- X) Explainability (saliency maps)
- Y) Human-in-the-loop review for low credibility
- Z) Containerization + reproducible deployments
