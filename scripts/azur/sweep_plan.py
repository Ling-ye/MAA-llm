"""Deterministic, map-local decisions. Only measured samples can retire grid cells."""

import math
from datetime import datetime
from statistics import median
from collections import Counter

from .patrol_area import eligible_node

SECTION_M = 200
FLIGHT_MPS = 9.4
TRANSFER_SECONDS = 40
MIN_SAVING_SECONDS = 15


class FlightPlan:
    def __init__(self, survey):
        self.survey = survey
        self.previous = None
        self.bad_landings = set()
        self.used_nodes = set()
        self.claimed = set()
        self.failed = []
        self.fills = []
        self.dry_checks = 0
        self.start_samples = 0
        self.cold = []
        self.zero_end = None
        self.transit_times = []
        self.reservation = None

    def remember(self, event):
        kind = event["event"]
        if kind == "strip_start":
            self.cold = [(p, n - 1) for p, n in self.cold if n > 1]
            self.previous = tuple(event["section"])
            self.claimed.add(self.previous)
            self.dry_checks = 0
            self.start_samples = self.survey.samples
            if len(self.previous) == 3:
                self.fills.append(event["entry"])
        elif kind == "height_check":
            self.dry_checks = 0 if event["stable_pairs"] >= 2 else self.dry_checks + 1
        elif kind == "strip_end":
            if event["gain"]:
                self.zero_end = None
            else:
                point = event["xy"]
                self.failed.append(point)
                if self.zero_end is not None and math.dist(point, self.zero_end) <= 300 * self.survey.scale:
                    self.cold = [(self.zero_end, 4), (point, 4)]
                self.zero_end = point
        elif kind in ("landing_reserved", "landing_used"):
            self.used_nodes.add(event["node"])
            if kind == "landing_reserved":
                self.reservation = event
            elif self.reservation:
                start, self.reservation = self.reservation, None
                if start["node"] == event["node"] and start.get("time") and event.get("time"):
                    elapsed = (
                        datetime.fromisoformat(event["time"]) - datetime.fromisoformat(start["time"])
                    ).total_seconds()
                    if 3 <= elapsed <= 120:
                        self.transit_times.append(elapsed)
        elif kind == "strip_pass_end":
            self.previous = None
            self.fills.clear()
            self.claimed.clear()
            self.failed.clear()
            self.used_nodes.clear()
            self.cold.clear()
            self.zero_end = None

    def target(self, loc, *, skip=()):
        """One ID for both directions. Prefer useful nearby runs and adjacent strips."""
        import numpy as np

        s = self.survey
        if s.scope != "atlas" and s.open.sum() < s.total * 0.10:
            point = s.fill_target(loc, [*self.fills, *skip])
            if point:
                lane, a, b = point
                return (lane, *map(round, a)), a, b
            return None
        sections = int(SECTION_M / (s.axis[1] - s.axis[0]))
        choices = []
        for lane, x in enumerate(s.cols):
            cols = s.strip == lane
            for start in range(0, len(s.axis), sections):
                key = (lane, start // sections)
                if key in self.claimed:
                    continue
                segment = slice(start, start + sections)
                missing = s.open[segment, cols]
                if not missing.any():
                    continue
                rows = np.flatnonzero(missing.any(axis=1)) + start
                habitat = missing & s.habitat_mask[segment, cols]
                groups = int(habitat.sum())
                night = int((habitat & s.night[segment, cols]).sum())
                inset = min(24, (s.axis[rows[-1]] - s.axis[rows[0]]) / 2)
                a = s.approach_point(x, s.axis[rows[0]] + inset, rows[0], lane)
                b = s.approach_point(x, s.axis[rows[-1]] - inset, rows[-1], lane)
                if s.unsafe(a) or s.unsafe(b):
                    continue
                for entry, end in ((a, b), (b, a)):
                    if any(math.dist(p, entry) < 40 * s.scale for p in skip):
                        continue
                    distance = math.dist(loc, entry) / s.scale
                    # Cool down the whole neighbourhood, not just one end of a failed strip.
                    failures = sum(math.dist(p, entry) < 110 * s.scale for p in self.failed)
                    if failures >= 2:
                        continue
                    cost = distance + 300 * failures
                    if self.previous and self.previous[0] == lane and abs(self.previous[1] - key[1]) == 1:
                        cost -= 110
                    cost -= min(180, 6 * groups + 4 * night + 0.32 * int(missing.sum()))
                    delayed = any(
                        min(math.dist(p, entry), math.dist(p, end)) < 250 * s.scale for p, _ in self.cold
                    )
                    choices.append((delayed, cost, key, entry, end))
        if choices:
            _, _, key, a, b = min(choices)
            return key, a, b
        return None

    def stalled(self):
        return self.dry_checks >= 3 and self.survey.samples == self.start_samples

    def allowed(self, node):
        return node["Name"] not in self.used_nodes and self.safe_node(node)

    def safe_node(self, node):
        s = self.survey
        return (
            node["ArrivalMapId"] == s.key
            and node["Name"] not in self.bad_landings
            and eligible_node(s.key, node)
            and not s.unsafe((node["LandingX"], node["LandingY"]), node.get("ArrivalRadius",0))
        )

    def transfer(self, loc, dest, nodes):
        """Do not let a missing waypoint fall back to an uneconomic or previously used one."""
        s = self.survey
        direct = math.dist(loc, dest) / s.scale
        cost = median(self.transit_times[-5:]) + 5 if len(self.transit_times) >= 2 else TRANSFER_SECONDS
        options = []
        for node in nodes:
            if not self.allowed(node):
                continue
            point = node["LandingX"], node["LandingY"]
            walk = (math.dist(point, dest) + node.get("ArrivalRadius", 0)) / s.scale
            saving = (direct - walk) / FLIGHT_MPS - cost
            if saving >= MIN_SAVING_SECONDS:
                options.append((saving, node))
        return max(options, key=lambda p: p[0], default=None)


def probe_reason(survey, loc, prior, failed):
    """Limit measurement work, never extend an altitude proof or count skipped terrain."""
    import numpy as np

    x, y = (v / survey.scale for v in loc)
    if prior is not None:
        distance = math.dist(prior, loc) / survey.scale
        # Proof still expires after 55 m or 12 s. Transit beyond it gets no credit.
        filling = survey.scope != "atlas" and survey.open.sum() < survey.total * .10
        spacing = (44 if failed else 22) if filling else (105 if failed else 75)
        if distance < spacing:
            return "same_site"
    xs = np.flatnonzero(abs(survey.axis - x) <= 80)
    ys = np.flatnonzero(abs(survey.axis - y) <= 80)
    rows, cols = np.nonzero(survey.open[np.ix_(ys, xs)])
    if not len(rows):
        return "covered"
    near = np.hypot(survey.axis[xs[cols]] - x, survey.axis[ys[rows]] - y) <= 80
    if not near.any():
        return "covered"
    return "measure"


def recent_failures(events):
    """Exclude nodes that sent us into two unproductive entries on this map today."""
    counts = Counter()
    active = None
    for e in events:
        if active and e["phase"] in ("alternate_landing", "partial", "interrupted", "locating", "shortcut"):
            key, node, before = active
            after = e.get("maps", {}).get(key, {}).get("remaining")
            if after is not None and 0 <= before - after <= 2:
                counts[key, node] += 1
            active = None
        if e["phase"] in ("trial_stopped", "survey_started", "paused", "finished"):
            active = None
        if e["phase"] in ("formation", "team_reused") and e.get("map") and e.get("node"):
            active = (e["map"], e["node"], e["maps"][e["map"]]["remaining"])
    return {k for k, n in counts.items() if n >= 2}
