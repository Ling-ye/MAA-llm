"""Read-only rare Chibo review queue shared by active CloudShell workflows."""
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import re
from time import monotonic
from uuid import uuid4

from runner import atomic_json, exclusive_lock
from .state import frame_file, read


SOURCES = {"field_exclamation", "community_minimap_candidate", "field_special_marker"}
ALERTS = "state/azur/rare-alerts"
SAMPLE_SECONDS = 0.75
SAME_MARK_SECONDS = 4


def _time():
    return datetime.now(timezone.utc)


def _box(hit, size):
    values = hit.get("bbox", [])
    if hit.get("source") not in SOURCES or len(values) != 4 or any(type(n) is not int for n in values):
        return None
    left, top, right, bottom = values
    w, h = size
    if 0 <= left < right <= w and 0 <= top < bottom <= h:
        return tuple(values)


def _overlaps(a, b):
    x1, y1, x2, y2 = a
    u1, v1, u2, v2 = b
    overlap = max(0, min(x2, u2) - max(x1, u1)) * max(0, min(y2, v2) - max(y1, v1))
    smallest = min((x2-x1)*(y2-y1), (u2-u1)*(v2-v1))
    return overlap >= .5 * smallest


def _annotate(frame, bbox):
    # Copy and highlight the detector region, never the inferred position of the creature.
    from PIL import ImageDraw
    marked = frame.convert("RGB")
    draw = ImageDraw.Draw(marked)
    left, top, right, bottom = bbox
    pad = max(3, round(.004 * frame.height))
    draw.rectangle((max(0, left-pad), max(0, top-pad), min(frame.width-1, right+pad),
                    min(frame.height-1, bottom+pad)), outline="#ffdf00", width=pad)
    draw.rectangle((0, round(.94 * frame.height), round(.20 * frame.width),
                    frame.height-1), fill="black")
    return marked


def _rows(root):
    for path in (root / ALERTS).glob("*.json"):
        if re.fullmatch(r"[0-9a-f]{32}", path.stem):
            row = read(path, {})
            if row.get("id") == path.stem:
                yield row


def _image(root, alert):
    return root / "evidence/azur/rare-alerts" / alert["id"] / "marked.png"


def _ready(root, row):
    path = _image(root, row)
    return (row.get("marked_image") == str(path) and path.is_file()
            and sha256(path.read_bytes()).hexdigest() == row.get("image_sha256"))


def record(root, frame, hit, *, stage, now=None, event_id=None):
    """Queue one privacy-masked image per new highlight; candidates are never automatic facts."""
    if event_id is not None and not re.fullmatch(r"[0-9a-f]{32}", event_id):
        raise ValueError("Expected a sighting receipt ID")
    bbox = _box(hit, frame.size)
    if bbox is None:
        return None
    now = now or _time()
    digest = sha256(frame.convert("RGB").tobytes()).hexdigest()
    with exclusive_lock(root / ALERTS / "write.lock"):
        for prev in (() if event_id else _rows(root)):
            if prev.get("source") != hit["source"] or prev.get("frame_size") != list(frame.size):
                continue
            age = now - datetime.fromisoformat(prev["time"])
            if prev["frame_sha256"] == digest or (
                timedelta() <= age <= timedelta(seconds=SAME_MARK_SECONDS)
                and _overlaps(prev["bbox"], bbox)
            ):
                # If the artifact was lost, preserve the previous receipt and let fresh evidence through.
                if _ready(root, prev):
                    return None
        event = {"id": event_id or uuid4().hex, "status": "candidate", "time": now.isoformat(),
                 "stage": stage, "source": hit["source"], "bbox": list(bbox),
                 "frame_size": list(frame.size), "frame_sha256": digest, "score": hit.get("score")}
        path = _image(root, event)
        # The existing platform UID mask is applied last, including where an annotation crosses it.
        frame_file(_annotate(frame, bbox), path)
        event["marked_image"] = str(path)
        event["image_sha256"] = sha256(path.read_bytes()).hexdigest()
        atomic_json(root / ALERTS / (event["id"] + ".json"), event)
        return event


class EncounterAlerts:
    def __init__(self, root, stage, detector=None):
        self.root = root
        self.stage = stage
        self.detector = detector
        self.last_sample = -float("inf")
        self.error = None
        self.visible = {}

    def observe(self, frame):
        # No extra frame, gameplay input, forced pause, or live dependency fetch.
        stamp = monotonic()
        if stamp - self.last_sample < SAMPLE_SECONDS:
            return None
        self.last_sample = stamp
        from azur_cloud import world
        try:
            import numpy as np
            if self.detector is None:
                from azur_flight_scan import FlightIcons
                self.detector = FlightIcons()
            hit = self.detector.find(np.asarray(frame.convert("RGB")))
            if hit is not None and world(frame):
                bbox = _box(hit, frame.size)
                if bbox is None:
                    return None
                source = hit["source"]
                previous = self.visible.get(source)
                same = (previous is not None and previous[2] == frame.size
                        and stamp - previous[0] <= SAME_MARK_SECONDS
                        and _overlaps(previous[1], bbox))
                if same:
                    self.visible[source] = stamp, bbox, frame.size
                    return None
                event = record(self.root, frame, hit, stage=self.stage)
                self.visible[source] = stamp, bbox, frame.size
                return event
        except (ImportError, OSError, RuntimeError, KeyError, ValueError) as exc:
            # A missing matcher/receipt never gives this observer ownership of gameplay.
            message = str(exc)
            if self.error != message:
                import sys
                print(f"Azur rare alert unavailable: {message}", file=sys.stderr)
                self.error = message
        return None


def alerts(root):
    return [row for row in sorted(_rows(root), key=lambda row: row["time"])
            if row["status"] in ("candidate", "confirmed") and _ready(root, row)]


def review(root, event_id, decision, label=None, message_id=None):
    if not re.fullmatch(r"[0-9a-f]{32}", event_id):
        raise ValueError("Expected a rare-alert ID")
    if decision not in ("confirmed", "rejected", "delivered"):
        raise ValueError("Unknown rare-alert decision")
    path = root / ALERTS / (event_id + ".json")
    with exclusive_lock(root / ALERTS / "write.lock"):
        row = read(path, {})
        expected = "confirmed" if decision == "delivered" else "candidate"
        farm_delivery = decision == "delivered" and row.get("stage") == "farm" and row.get("status") == "candidate"
        if row.get("id") != event_id or (row.get("status") != expected and not farm_delivery) or not _ready(root, row):
            raise ValueError("Wrong alert state or missing/changed marked image")
        if decision == "confirmed" and not (label and label.strip()):
            raise ValueError("Label the visually confirmed evidence")
        if decision == "delivered" and not (message_id and message_id.strip()):
            raise ValueError("Record the actual chat send receipt ID")
        if decision in ("confirmed","rejected") and label and label.strip():
            row["label"] = label.strip()
        if decision == "delivered":
            row["message_id"] = message_id.strip()
        row.update(status=decision, status_at=_time().isoformat())
        atomic_json(path, row)
        return row
