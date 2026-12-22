"""Receipts for the new workflows live alongside the existing puzzle ledger."""
from datetime import datetime, timezone
from contextlib import contextmanager
import hashlib
import json
import re
from uuid import uuid4

from project_paths import runtime_root
from runner import atomic_json, game_day


def read(path, default):
    return json.loads(path.read_text("utf-8-sig")) if path.exists() else default


def stops(root):
    return (root / "STOP", root / "state/azur-kibo/STOP")


def exploration_pause_id(path):
    """Identify exactly one existing exploration-only pause, including its write time."""
    if not path.is_file():
        return None
    with path.open("rb") as stream:
        marker = stream.read(128)
    if not re.fullmatch(rb"user-paused-azur-exploration-\d{4}-\d{2}-\d{2}\s*",marker):
        return None
    return hashlib.sha256(marker + str(path.stat().st_mtime_ns).encode()).hexdigest()


def check_exploration_pause(root, resume_id=None):
    from azur_cloud import InputPaused, check_input_pause
    shared, local = stops(root)
    if resume_id and exploration_pause_id(local) != resume_id:
        raise InputPaused("exploration_pause_changed")
    check_input_pause(shared, local, allow_daily_under_exploration_pause=bool(resume_id))


@contextmanager
def patrol_attempt(root, map_id, watch):
    from azur_cloud import InputPaused
    from .session import Sighting
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    path = root / "runs/azur/rare" / map_id / f"{stamp}-{uuid4().hex}.json"
    report = {"map": map_id, "started": timestamp(), "status": "in_progress", "phase": "arrival",
              "attempted": 0, "verified": 0, "confirmed_switches": 0}
    atomic_json(path, report)
    try:
        yield report, path
    except (Exception, KeyboardInterrupt) as exc:
        paused = isinstance(exc, (InputPaused, Sighting, KeyboardInterrupt))
        report.update(status="paused" if paused else "blocked", reason=str(exc) or type(exc).__name__)
        raise
    finally:
        report.update(ended=timestamp(), last_fix=watch.last_fix)
        atomic_json(path, report)


def patrol_status(root):
    from azur_flight_scan import FIELD_MAPS, SCENES, SPACING_M, ScanRoute
    result = {}
    for map_id in FIELD_MAPS:
        cursor = read(root / "state/azur" / f"rare-route-{map_id}-{SPACING_M}m.json", None)
        latest = max((root / "runs/azur/rare" / map_id).glob("*.json"), default=None)
        if cursor is not None or latest is not None:
            result[map_id] = {"pass": cursor["pass"] if cursor else None,
                              "next_waypoint": ScanRoute(SCENES[map_id]).current(cursor),
                              "gap_count": len(cursor["gaps"]) if cursor else 0,
                              "excluded_waypoint_count": len(cursor.get("excluded", [])) if cursor else 0,
                              "last_verified": cursor.get("last_verified") if cursor else None,
                              "last_attempt": read(latest, None) if latest else None,
                              "receipt": str(latest) if latest else None}
    return result


def unresolved_keys(rows):
    return {key for key, row in rows.items() if row.get("status") in {"pending", "unknown"}}


def refill_review(day, rows):
    return {"game_day": day, "ledger": f"daily-{day}.json",
            "shop": rows.get("home-shop", {}).get("status", "not_recorded"),
            "refill": rows.get("home-refill-seeds", {}).get("status", "not_recorded"),
            "unresolved_today": sorted(unresolved_keys(rows))}


def status(root, now=None):
    directory = root / "state/azur"
    day = game_day(now)
    daily = read(directory / f"daily-{day}.json", {})
    ledger = root / "state/azur-kibo"
    puzzles = [read(p, {}) for p in ledger.glob("[0-9]*-*.json")]
    sites = read(directory / "world.json", {})
    return {
        "transport": "cloud", "game_day": day, "runtime_root": str(root),
        "stopped": any(p.exists() for p in stops(root)),
        "game_stop": stops(root)[1].exists(), "daily": daily,
        "refill_review": refill_review(day, daily),
        "full_exploration": read(directory / "exploration.json", None),
        "exploration_wait": read(directory / "explore/awaiting-lock.json", None),
        "latest_sighting": read(directory / "latest-sighting.json", None),
        "rare_routes": patrol_status(root), "farm": read(directory / "farm.json", None),
        "world_sites": {s: sum(r["status"] == s for r in sites.values())
                        for s in sorted({r["status"] for r in sites.values()})},
        "unresolved_sites": [k for k, r in sites.items() if r["status"] in ("pending", "unknown")],
        "verified_sites": sum(r.get("status") == "verified" for r in puzzles),
        "unresolved_attempts": [r["candidate"] for r in puzzles if r.get("status") != "verified"],
        "last_observed_regions": {p.stem.removeprefix("coverage-"): read(p, {})
                                  for p in ledger.glob("coverage-*.json")},
    }


class Journal:
    """Caller holds the shared azur-kibo lock. Persist before a gameplay submission."""

    def __init__(self, name, root=None):
        self.root = root or runtime_root()
        self.path = self.root / "state/azur" / (name + ".json")
        self.rows = read(self.path, {})

    def save(self, key, **values):
        self.rows[key] = values
        atomic_json(self.path, self.rows)
        return values

    def require_resolved(self, key):
        if self.rows.get(key, {}).get("status") in ("pending", "unknown"):
            raise RuntimeError(f"Unresolved submission: {key}; inspect {self.path.name}")

    def observe(self, key, frame, **fields):
        """A no-input page review cannot leave a pending game submission."""
        self.require_resolved(key)
        evidence = self.root / "evidence/azur" / uuid4().hex
        frame_file(frame, evidence / "after.png")
        result = {**fields, "time":timestamp(), "evidence":str(evidence)}
        atomic_json(evidence/"receipt.json", {"task":key, **result})
        return self.save(key, **result)

    def submit(self, key, before, operation, *, intent=None):
        self.require_resolved(key)
        evidence = self.root / "evidence/azur" / uuid4().hex
        evidence.mkdir(parents=True)
        frame_file(before, evidence / "before.png")
        pending = self.save(key, status="pending", evidence=str(evidence), time=timestamp(),
                            **({"intent":intent} if intent is not None else {}))
        receipt = evidence / "receipt.json"
        atomic_json(receipt, {"task": key, **pending})
        # An exception or process exit leaves this receipt pending for review.
        fields, after = operation()
        frame_file(after, evidence / "after.png")
        result = {**pending, **fields}
        atomic_json(receipt, {"task": key, **result})
        return self.save(key, **result)


def timestamp():
    return datetime.now(timezone.utc).isoformat()


def frame_file(frame, path):
    from azp.vision import mask_uid_image
    path.parent.mkdir(parents=True, exist_ok=True)
    mask_uid_image(frame, str(path))
