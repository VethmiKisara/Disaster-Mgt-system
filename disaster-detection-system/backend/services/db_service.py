"""DB service for persisting events to the ER-diagram schema."""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import select

from db import get_session
from db_models import Credibility, DataStream, Disaster, Location, Result, SocialMediaPost


def _parse_iso(ts: str | None) -> datetime | None:
    if not ts:
        return None
    s = str(ts).strip()
    if not s:
        return None
    try:
        s = s.replace("Z", "+00:00")
        dt = datetime.fromisoformat(s)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except Exception:
        return None


class DatabaseService:
    def persist_event(self, event: dict, source_post: dict | None = None) -> None:
        """Best-effort persistence. Never raises."""
        try:
            self._persist_event(event, source_post=source_post)
        except Exception:
            return

    def _persist_event(self, event: dict, source_post: dict | None = None) -> None:
        ev = event or {}
        post = source_post or {}

        # Location
        loc_name = (ev.get("location") or post.get("location") or "").strip() or None
        lat = ev.get("lat")
        lon = ev.get("lon")

        with get_session() as s:
            loc = None
            if lat is not None and lon is not None:
                try:
                    lat_f = float(lat)
                    lon_f = float(lon)
                except Exception:
                    lat_f = None
                    lon_f = None
                if lat_f is not None and lon_f is not None:
                    q = select(Location).where(Location.lat == lat_f, Location.lon == lon_f)
                    loc = s.execute(q).scalars().first()
                    if loc is None:
                        loc = Location(name=loc_name, lat=lat_f, lon=lon_f)
                        s.add(loc)
                        s.flush()
            if loc is None and loc_name:
                q = select(Location).where(Location.name == loc_name)
                loc = s.execute(q).scalars().first()
                if loc is None:
                    loc = Location(name=loc_name)
                    s.add(loc)
                    s.flush()

            # Credibility
            verified = None
            u = post.get("user") if isinstance(post.get("user"), dict) else {}
            if isinstance(u, dict):
                verified = u.get("verified")
            src_ver = "verified" if verified else "unverified"
            cred = Credibility(score=float(ev.get("credibility") or 0.0), source_verification_status=src_ver)
            s.add(cred)
            s.flush()

            # Disaster
            disaster_id = str(ev.get("id") or "")
            dt = _parse_iso(ev.get("timestamp"))
            disaster = Disaster(
                disaster_id=disaster_id,
                disaster_type=str(ev.get("disaster_type") or "disaster"),
                confidence_score=float(ev.get("confidence") or 0.0),
                date_time=dt,
                severity=None,
                status="active",
                location_id=loc.location_id if loc else None,
            )
            s.add(disaster)

            # Stream
            platform = (post.get("platform") or post.get("source_platform") or "demo").strip() if isinstance(post, dict) else "demo"
            q = select(DataStream).where(DataStream.source_platform == platform)
            stream = s.execute(q).scalars().first()
            if stream is None:
                stream = DataStream(source_platform=platform, last_update_timestamp=datetime.now(timezone.utc))
                s.add(stream)
                s.flush()
            else:
                stream.last_update_timestamp = datetime.now(timezone.utc)

            # Social Media Post
            post_id = str(ev.get("source_post_id") or post.get("id") or disaster_id)
            existing = s.get(SocialMediaPost, post_id)
            if existing is None:
                smp = SocialMediaPost(
                    post_id=post_id,
                    platform=platform,
                    post_text=str(ev.get("text") or ""),
                    post_image=str(ev.get("image_url") or "") or None,
                    language=str(post.get("language") or "") or None,
                    timestamp=_parse_iso(ev.get("timestamp")),
                    disaster_id=disaster_id,
                    credibility_id=cred.credibility_id,
                    stream_id=stream.stream_id,
                )
                s.add(smp)
            else:
                existing.disaster_id = disaster_id
                existing.credibility_id = cred.credibility_id
                existing.post_image = str(ev.get("image_url") or existing.post_image or "") or None

            # Result
            res = Result(
                disaster_id=disaster_id,
                model_type="fusion",
                disaster_label=str(ev.get("disaster_type") or "disaster"),
                confidence_score=float(ev.get("confidence") or 0.0),
                accuracy=None,
            )
            s.add(res)

            s.commit()

    def fetch_events(self, limit: int = 100, since_dt: datetime | None = None) -> dict:
        """Return the same shape as the existing /events endpoint."""
        try:
            lim = int(limit)
        except Exception:
            lim = 100
        lim = max(1, min(1000, lim))

        with get_session() as s:
            stmt = (
                select(Disaster, Location, SocialMediaPost, Credibility)
                .join(Location, Disaster.location_id == Location.location_id, isouter=True)
                .join(SocialMediaPost, SocialMediaPost.disaster_id == Disaster.disaster_id, isouter=True)
                .join(Credibility, SocialMediaPost.credibility_id == Credibility.credibility_id, isouter=True)
                .order_by(Disaster.date_time.desc().nullslast())
                .limit(lim)
            )
            rows = s.execute(stmt).all()

        events = []
        for d, loc, post, cred in rows:
            dt = d.date_time
            ts = dt.isoformat().replace("+00:00", "Z") if dt else None
            if since_dt is not None and dt is not None and dt < since_dt:
                continue
            events.append(
                {
                    "id": d.disaster_id,
                    "source_post_id": post.post_id if post else None,
                    "timestamp": ts,
                    "text": post.post_text if post else None,
                    "disaster_type": d.disaster_type,
                    "confidence": float(d.confidence_score or 0.0),
                    "credibility": float((cred.score if cred else 0.0) or 0.0),
                    "lat": float(loc.lat) if loc and loc.lat is not None else None,
                    "lon": float(loc.lon) if loc and loc.lon is not None else None,
                    "location": loc.name if loc else None,
                    "image_url": post.post_image if post else None,
                }
            )

        return {"events": events, "count": len(events)}
