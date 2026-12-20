"""Two-map exploration. Importing or previewing this module never connects to a game."""
from collections import Counter
import math
import os
import time
from uuid import uuid4

from project_paths import runtime_root
from runner import atomic_json, exclusive_lock, game_day
from azur_cloud import (CloudDisconnected, InputPaused, ScreenTimeout,
                        field, open_map, output, panel, read_region_progress, words)
from azur_map import Atlas, NAV
from azur_navigation import (WaypointUnavailable, approach, map_fit, position, travel)
from .explore_daily import daily_state, handoff
from .explore_plan import (MAPS, REGIONS, COUNTERS, UNRESOLVED, candidates, catalog, checkpoint,
                           completed_categories, counts, key, map_full, nearest, prior_puzzles,
                           progress_text, ratio, unresolved_world, xy)
from .state import Journal, check_exploration_pause, exploration_pause_id, frame_file, read, stops, timestamp
from .explore_recovery import challenge_hold, confirm_field, wait_for_motion


def region_progress(image, name):
    import re
    rows = words(image, (1290,12,1908,248))
    values = [r["text"].replace("％","%").strip() for r in rows
              if 1510 <= r["center"][0] <= 1698 and 135 <= r["center"][1] <= 179
              and r.get("score",0) >= .8 and re.fullmatch(r"(?:100|[0-9]{1,2})(?:\.\d+)?[%％]",r["text"].strip())]
    if len(values)==1 and any(r["text"].replace(" ","")==name for r in rows):
        return progress_text(["探索度",values[0]])
    return progress_text([r["text"] for r in rows])


def audit(client, map_id, folder):
    """Read the whole in-game region cycle. Never replace a bad read with a cached one."""
    image, row = panel(client)
    regions = {}
    first = row["region"]
    while row["region"] not in regions:
        name = row["region"]
        if len(regions) >= REGIONS[map_id] or not all(ratio(row.get(k)) for k in COUNTERS.values()):
            raise RuntimeError("Region layout or exploration counts changed")
        current = {k: row[k] for k in COUNTERS.values()}
        progress = region_progress(image, name)
        if progress and progress["full"]:
            proof = client.frame()
            if (read_region_progress(proof) != row
                    or region_progress(proof, name) != progress):
                progress = None
        current["progress"] = progress
        frame_file(image, folder / (str(len(regions)) + ".png"))
        regions[name] = current
        client.click((1862, 110))

        def changed(f):
            r = read_region_progress(f)
            return r.get("ok") and r.get("region") != name

        image = client.wait(changed, description="next exploration region")
        row = read_region_progress(image)
    if row["region"] != first or len(regions) != REGIONS[map_id]:
        raise RuntimeError("Incomplete exploration region cycle")
    atomic_json(folder / "regions.json", regions)
    return regions


def remaining_blockers(inputs, hold):
    return [k for k in inputs if not hold or k != hold["key"]]


def preview(root, points, args):
    day = game_day()
    puzzles = prior_puzzles(root)
    world = read(root / "state/azur/world.json", {})
    selected = getattr(args,"defer_challenge",None)
    hold = challenge_hold(root,points,selected) if selected is not None else None
    inputs = unresolved(root)
    return {"game": "azur", "mode": "preview", "input_sent": False, "maps": list(MAPS),
            "deferred_challenge": hold, "requires_field_check": bool(hold),
            "start_requested": args.start, "locked_trial": args.locked_trial, "limit": args.limit,
            "shared_runtime": bool(os.environ.get("MAA_RUNTIME_ROOT")), "blocking_inputs": inputs,
            "remaining_blockers": remaining_blockers(inputs, hold),
            "pause_id": exploration_pause_id(stops(root)[1]),
            "daily_state": daily_state(root),
            "stopped": any(p.exists() for p in stops(root)), "unresolved_sites": unresolved_world(world),
            "pending_puzzles": [k for k,r in puzzles.items() if k.split("/")[0] in MAPS
                                and r.get("status") in UNRESOLVED],
            "model": "codex" if os.environ.get("AZUR_EXPLORE_REVIEW") == "codex" else "off",
            "catalogue": {m: counts(pts) for m,pts in points.items()},
            "remaining_candidates": {
                m: counts(candidates(pts, day, world, puzzles, read(checkpoint(root,day,m,"sites"),{}),
                                     deferred_kind=hold["kind"] if hold else None))
                for m, pts in points.items()},
            "last_run": read(root / "state/azur/exploration.json", None)}


def locked_state(expected=None):
    from gf2_locked import guest_host_session, process_session
    current = guest_host_session()
    if (current.get("state") != "locked" or current.get("connection_state") != 0
            or current.get("id") != process_session(os.getpid()) or (expected and expected != current)):
        raise InputPaused("locked_trial_requires_same_locked_windows_session")
    return current


def flight_trial(client, atlas, folder):
    from azp.minimap import estimate_player_heading
    from .flight import flight_mode, takeoff
    from .explore_games import safe
    loc,_ = position(client,atlas)
    landed = travel(client,atlas,loc,allowed_node=lambda n: "星脉节点" in n["Name"])
    start = field(client)
    if not safe(start) or not takeoff(client,start):
        raise InputPaused("trial_takeoff_unconfirmed")
    before,_ = position(client,atlas)
    image = field(client)
    heading = estimate_player_heading(image)
    if heading is None or not safe(image) or flight_mode(image) != "flying":
        raise InputPaused("trial_heading_unconfirmed")
    frame_file(image,folder/"before.png")
    if not client.backend.turn_camera(240,0,steps=8,gw=client.window):
        raise InputPaused("trial_turn_failed")
    time.sleep(.45)
    turned = client.frame()
    if not safe(turned) or flight_mode(turned) != "flying":
        raise InputPaused("trial_flight_lost")
    if not client.backend.hold_keys(["w"],.60,gw=client.window):
        raise InputPaused("trial_motion_failed")
    client.release()
    time.sleep(.5)
    image = client.frame()
    current = estimate_player_heading(image)
    if current is None or not safe(image) or flight_mode(image) != "flying":
        raise InputPaused("trial_movement_unconfirmed")
    frame_file(image,folder/"after.png")
    after,_ = position(client,atlas)
    turn = abs((current-heading+180)%360-180)
    if not 10 <= turn <= 95 or not 3 < math.dist(before,after) < 150:
        raise InputPaused("trial_position_or_turn_not_verified")
    return {"teleport": landed["node"], "from": list(map(float,before)),
            "to": list(map(float,after)), "turn_degrees": float(turn), "airborne": True}


def unresolved(root):
    world = read(root / "state/azur/world.json", {})
    daily = read(root / "state/azur" / f"daily-{game_day()}.json", {})
    # The legacy exploration pause may already occupy STOP when Watch latches.
    # A matching old pause ID must never resume past a later sighting.
    event = read(root / "state/azur/latest-sighting.json", {})
    alert_id = event.get("rare_alert_id")
    holds = []
    if alert_id:
        import re
        if not re.fullmatch(r"[0-9a-f]{32}",alert_id):
            raise ValueError("Invalid rare alert reference")
        alert = read(root/"state/azur/rare-alerts"/(alert_id+".json"),{})
        if alert.get("id") != alert_id or alert.get("status") not in ("rejected","delivered"):
            holds.append("rare_review/" + alert_id)
    return (unresolved_world(world) + ["daily/" + k for k,v in daily.items() if v.get("status") in UNRESOLVED]
            + holds
            + (["travel"] if read(root / "state/azur/explore/travel.json", {}).get("status") == "pending" else []))


def run(args):
    from .session import connect, Sighting
    root = runtime_root()
    points = {m: catalog(m) for m in MAPS}
    if not args.execute:
        return preview(root, points, args), 0
    if not os.environ.get("MAA_RUNTIME_ROOT"):
        raise ValueError("Set the shared MAA_RUNTIME_ROOT before exploring")
    with exclusive_lock(root / "state/azur/explore/controller.lock"):
        session = Expedition(root, args, points)
        retries = 0
        while True:
            try:
                check_exploration_pause(root, os.environ.get("AZUR_EXPLORE_RESUME_ID"))
                if pending := session.blockers():
                    return session.end("blocked", "Unresolved inputs: " + ", ".join(pending))
                if session.should_yield():
                    return session.yielded()
                if args.locked_trial:
                    session.report["locked_start"] = locked_state()
                with connect(True, start=args.start, exploration=True,
                             locked_check=session.check_lock if args.locked_trial else None) as client:
                    session.client = client
                    session.report["cold_start"] = client.explore_cold_start
                    if args.locked_trial:
                        session.check_lock()
                    client.quest_travel_observer = session.teleport
                    session.ledger = Journal("world", root)
                    if session.hold:
                        session.report["field_checked"] = confirm_field(
                            client,session.folder/"deferred",session.hold["kind"])
                    if session.blockers():
                        raise InputPaused("unresolved_input_changed")
                    result = session.explore_with_recovery()
                if result == "yielded":
                    return session.yielded()
                return session.end(result)
            except Sighting:
                session.report["sighting"] = read(root/"state/azur/latest-sighting.json", None)
                return session.end("paused", "rare_kibo")
            except InputPaused as exc:
                return session.end("paused", exc.reason)
            except CloudDisconnected as exc:
                if not args.start or retries >= 1 or not session.may_recover():
                    return session.end("partial", str(exc))
                retries += 1
                session.report["reconnections"] = retries
            except (RuntimeError, OSError, ValueError, KeyError, ImportError, KeyboardInterrupt) as exc:
                return session.end("partial", str(exc) or type(exc).__name__)


class Expedition:
    def __init__(self, root, args, points):
        self.root, self.args, self.points = root, args, points
        self.day = game_day()
        self.puzzles = prior_puzzles(root)
        self.report = {"run": uuid4().hex, "status": "running", "started": timestamp(),
                       "day": self.day, "maps": {}, "visits": 0, "verified": {},
                       "locked_trial": args.locked_trial, "previous_pending": self.pending_puzzle()}
        self.folder = root / "runs/azur/explore" / self.report["run"]
        self.path = root / "state/azur/exploration.json"
        self.client = None
        site = getattr(args,"defer_challenge",None)
        self.hold = challenge_hold(root,points,site) if site is not None else None
        if self.hold:
            self.report["deferred_challenge"] = self.hold

    def blockers(self):
        holds = unresolved(self.root)
        if self.hold:
            try:
                original = challenge_hold(self.root,self.points,self.args.defer_challenge)
            except (ValueError,OSError) as exc:
                raise InputPaused("challenge_receipt_changed") from exc
            if original != self.hold:
                raise InputPaused("challenge_receipt_changed")
        return remaining_blockers(holds, self.hold)

    def may_recover(self):
        return (not self.args.locked_trial and not self.blockers()
                and not (set(self.pending_puzzle())-set(self.report["previous_pending"])))

    def explore_with_recovery(self):
        while True:
            try:
                return self.explore()
            except InputPaused as exc:
                if exc.reason != "cloud_frame_unchanged_after_input" or not self.may_recover():
                    raise
                freezes = self.report.setdefault("frame_recovery",[])
                if len(freezes) >= 2:
                    raise
                event = {"at":timestamp(),"site":self.report.get("current")}
                freezes.append(event)
                self.report["status"] = "waiting_for_frames"
                self.save()
                event["restored"] = wait_for_motion(
                    self.client,self.folder/f"resume-{len(freezes)}",self.should_yield)
                if not self.may_recover():
                    raise InputPaused("unresolved_after_freeze")
                self.report["status"] = "running"
                self.ledger = Journal("world", self.root)
                self.puzzles = prior_puzzles(self.root)
                self.save()

    def pending_puzzle(self):
        return [k for k,v in prior_puzzles(self.root).items()
                if k.split("/")[0] in MAPS and v.get("status") in UNRESOLVED]

    def check_lock(self):
        locked_state(self.report["locked_start"])

    def save(self):
        self.report["updated"] = timestamp()
        atomic_json(self.folder/"summary.json", self.report)
        atomic_json(self.path, self.report)

    def end(self, status, reason=None):
        self.report.update(status=status, ended=timestamp())
        if reason:
            self.report["reason"] = reason
        self.save()
        return self.report, (0 if status in ("finished","trial_verified","yielded") else
                             3 if status == "paused" else 2)

    def should_yield(self):
        state = daily_state(self.root)
        if state == "blocked":
            raise InputPaused("scheduled_daily_unresolved")
        return state in ("wait", "due")

    def yielded(self):
        report, code = self.end("yielded", "scheduled_daily")
        if self.args.limit is None:
            handoff(self.root, self.args, report)
        return report, code

    def teleport(self, name, loc=None):
        status = "pending" if loc is None else "verified"
        record = {"run": self.report["run"], "status": status, "node": name, "time": timestamp(),
                  "landing": list(map(float, loc)) if loc is not None else None}
        atomic_json(self.root/"state/azur/explore/travel.json", record)
        if loc is not None:
            self.report["last_landing"] = record

    def boundary(self):
        self.client.check()
        if self.should_yield():
            return "yielded"
        if (self.args.locked_trial and self.report.get("flight_trial")
                and all(self.report["verified"].get(k) for k in ("chest","puzzle"))):
            self.report["locked_end"] = locked_state(self.report["locked_start"])
            return "trial_verified"
        if self.args.limit is not None and self.report["visits"] >= self.args.limit:
            return "limited"

    def enter(self, atlas, points):
        client = self.client
        if map_fit(atlas, open_map(client)) is None:
            client.watch.atlas = None
            client.watch.last_fix = None
            travel(client, atlas, xy(points[0]))
        loc,_ = position(client, atlas)
        client.watch.fix(atlas, loc)
        return loc

    def move_near(self, atlas, loc, point):
        target = xy(point)
        nodes = [n for n in atlas.map["Teleports"] if n["ArrivalMapId"] == atlas.map["Id"]]
        if any(math.dist((n["LandingX"],n["LandingY"]), target)+300 < math.dist(loc,target) for n in nodes):
            try:
                loc = travel(self.client, atlas, target)["position"]
            except WaypointUnavailable:
                field(self.client)
        self.client.watch.fix(atlas, loc)

    def record(self, map_id, site, outcome, *, scan=False):
        # The daily checkpoint includes earlier runs. Count only this run's returned outcomes.
        part = self.report["maps"].setdefault(map_id, {})
        counts = part.setdefault("run_scan" if scan else "run_sites", {}).setdefault(site["task"], {})
        status = outcome["status"]
        counts[status] = counts.get(status, 0) + 1
        self.report["visits"] += 1
        if status == "verified":
            stats = self.report["verified"]
            stats[site["task"]] = stats.get(site["task"],0)+1
        output({"site": site["id"], "task": site["task"], "status": status})
        if status in UNRESOLVED:
            raise InputPaused("unresolved_action:" + site["id"])
        self.report.pop("current", None)
        self.save()

    def visit_map(self, atlas, regions):
        from .explore_actions import visit, receipt
        from .explore_games import safe
        m = atlas.map["Id"]
        part = self.report["maps"][m]
        path = checkpoint(self.root, self.day, m, "sites")
        visited = read(path, {})
        full = completed_categories(m, regions)
        if map_full(m, regions):
            full.add("boss")
        if self.args.locked_trial:
            full.update({"node","boss","star","wumi","photo","book","challenge"})
        while True:
            if stop := self.boundary():
                return stop
            if self.args.locked_trial:
                full.update(self.report["verified"])
            loc,_ = position(self.client, atlas)
            choices = list(candidates(self.points[m], self.day, self.ledger.rows, self.puzzles,
                                      visited, full, deferred_kind=self.hold["kind"] if self.hold else None))
            point = nearest(choices,loc)
            if point and point["task"]=="puzzle":
                from .explore_plan import confirmed_map_site
                pin = confirmed_map_site(self.client,atlas,self.points[m],choices,loc,self.puzzles)
                if pin and math.dist(xy(pin),loc) <= math.dist(xy(point),loc)+350:
                    point = pin
                    if "/live-" in pin["id"]:
                        self.points[m].append(pin)
            if point is None:
                return
            k = key(point,self.day)
            self.report["current"] = k
            self.save()
            self.move_near(atlas,loc,point)
            try:
                # The pass is finite even across the 04:00 reset. Reward keys,
                # unlike the route cursor, must follow the actual submission day.
                actual_day = game_day()
                current_key = key(point,actual_day)
                if self.ledger.rows.get(current_key,{}).get("status") == "verified":
                    result = {"status": "previously_verified"}
                else:
                    result = visit(self.client,atlas,point,self.ledger,actual_day)
            except ScreenTimeout:
                if (self.blockers() or set(self.pending_puzzle())-set(self.report["previous_pending"])
                        or not safe(self.client.frame())):
                    raise
                result = {"status": "unobserved", "reason": "navigation_timeout"}
            if point["task"] == "puzzle":
                self.puzzles = prior_puzzles(self.root)
            visited[k] = {"status": result["status"], "reason": result.get("reason"),
                          "receipt_key": current_key,
                          "kind": point["kind"], "time": timestamp()}
            atomic_json(path,visited)
            part["visited"] = dict(Counter(r["status"] for r in visited.values()))
            part["sites"] = str(path)
            self.record(m,point,result)
            if result["status"] == "verified":
                receipt(self.client)
            if result["status"] == "region_already_full":
                part.setdefault("already_full", []).append(k)

    def sweep(self, atlas):
        from azur_flight_scan import ScanRoute, SCENES
        from .explore_actions import sonar, nearby_puzzle, puzzle
        m = atlas.map["Id"]
        route = ScanRoute(SCENES[m])
        part = self.report["maps"][m]
        path = checkpoint(self.root,self.day,m,"scan")
        cursor = read(path, None)
        if not cursor:
            cursor = route.start(position(self.client,atlas)[0], 1)
        while True:
            if stop := self.boundary():
                return stop
            p = route.current(cursor)
            if p is None:
                if cursor.get("found") and game_day() == self.day:
                    cursor = route.start(position(self.client,atlas)[0], cursor["pass"]+1)
                    atomic_json(path,cursor)
                    continue
                part["scan_complete"] = not cursor["gaps"]
                part["scan_gaps"] = len(cursor["gaps"])
                return
            self.report["current"] = "scan/" + m + "/" + p["id"]
            self.save()
            loc,_ = position(self.client,atlas)
            self.move_near(atlas,loc,p)
            result = approach(self.client,atlas,p,follow_symbol=False,position_radius_px=16)
            task = "chest"
            if result == "arrived" and math.dist((actual:=position(self.client,atlas)[0]),xy(p)) <= 20:
                field(self.client)
                extra = nearby_puzzle(self.client,atlas,actual,self.points[m],self.puzzles)
                if extra is not None:
                    self.report["current"] = extra["id"]
                    self.save()
                    task = "puzzle"
                    outcome = puzzle(self.client,atlas,extra,self.root)
                    self.puzzles = prior_puzzles(self.root)
                else:
                    outcome = sonar(self.client,atlas,self.ledger,game_day())
            else:
                outcome = {"status":"unobserved","reason":"waypoint_unconfirmed"}
            if outcome["status"] == "verified":
                cursor["found"] = cursor.get("found",0)+1
            if outcome["status"] not in UNRESOLVED:
                route.advance(cursor,p,"arrived" if outcome["status"] in ("scanned","verified")
                              else outcome.get("reason","unobserved"))
                atomic_json(path,cursor)
                part.update(scan=str(path), scan_pass=cursor["pass"], scan_gaps=len(cursor["gaps"]))
            self.record(m,extra if task == "puzzle" else {**p,"task":"chest"},outcome,scan=True)

    def explore(self):
        from .explore_games import safe
        from .handoff import close_bound_window
        client = self.client
        self.save()
        order = list(MAPS)
        if map_fit(Atlas(NAV, MAPS[1]), open_map(client)) is not None:
            order.reverse()
        result = None
        for phase in ("sites", "scan"):
            if phase == "scan" and self.args.locked_trial:
                return "partial"
            for m in order:
                if result := self.boundary():
                    break
                atlas = Atlas(NAV,m)
                part = self.report["maps"].setdefault(m,{})
                try:
                    self.enter(atlas,self.points[m])
                except WaypointUnavailable as exc:
                    part["blocked"] = str(exc)
                    continue
                if phase == "sites":
                    if self.args.locked_trial and not self.report.get("flight_trial"):
                        self.report["flight_trial"] = flight_trial(client,atlas,self.folder/"flight")
                        self.save()
                    part["before"] = audit(client,m,self.folder/m/"before")
                    result = self.visit_map(atlas,part["before"])
                else:
                    result = self.sweep(atlas)
                if result:
                    break
                part["after"] = audit(client,m,self.folder/m/phase)
                part["full"] = map_full(m,part["after"])
                part["categories_complete"] = sorted(completed_categories(m,part["after"]))
                self.save()
            if result:
                break
            order.reverse()
        if result == "trial_verified":
            if self.args.start and not self.report["cold_start"]:
                self.report["reason"] = "Existing cloud window verified; cold start still required"
                return "partial"
            return result
        if result == "limited":
            return "partial"
        if not result:
            complete = all(p.get("full") and p.get("scan_complete") and
                           len(p.get("categories_complete", [])) == len(COUNTERS)
                           for p in self.report["maps"].values())
            result = ("finished" if complete and not self.hold and len(self.report["maps"]) == 2
                      and not self.pending_puzzle() else "partial")
        client.release()
        if (not safe(field(client)) or not safe(client.frame()) or self.blockers()):
            raise InputPaused("unsafe_handoff")
        if result != "yielded" or self.args.start:
            self.report["window_close"] = close_bound_window(self.folder/"close.json",client)
            if self.report["window_close"]["status"] != "closed":
                return "partial"
        return result
