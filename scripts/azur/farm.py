"""Explicit Sprout Valley farm. One journal entry per site of the current spawn cycle."""

import math
from io import BytesIO
import time
from datetime import datetime, timedelta
from uuid import uuid4

from azur_cloud import (
    ScreenTimeout,
    field,
    observed_hud,
    open_map,
    open_map_from_combat,
    world,
)
from azur_map import Atlas, NAV
from azur_navigation import NavigationResult, WaypointUnavailable, approach, map_fit, position, travel
from runner import atomic_json
from .farm_combat import (
    BossEncounter,
    fighting,
    target_for_bar,
    engage,
    inspect_scene,
    ordinary,
    prepare_field,
    scan_site,
)
from .flight import flight_mode, land_on_foot
from .state import read, timestamp
from .farm_map import ground_detour
from .farm_vision import save_learned

MAP = "100000"
RESPAWN_SECONDS = 600
COMPLETE = {"cleared", "observed_empty", "boss_skipped"}


def xy(site):
    return site["x"], site["y"]


def ordered(sites, start):
    remaining = list(sites)
    route = []
    while remaining:
        site = min(remaining, key=lambda s: (math.dist(start, xy(s)), s["id"]))
        route.append(site)
        remaining.remove(site)
        start = xy(site)
    return route


def retreat(client, atlas):
    client.release()
    if observed_hud(client.frame())["in_combat"]:
        if not open_map_from_combat(client):
            raise RuntimeError("Could not open the map to leave the farm encounter")
    location, _ = position(client, atlas)
    destination = travel(
        client,
        atlas,
        location,
        allowed_node=lambda n: (
            "星脉节点" in n["Name"]
            and math.dist(location, (n["LandingX"], n["LandingY"])) > 135
        ),
    )
    client.watch.fix(atlas, destination["position"])
    frame = field(client)
    if observed_hud(frame)["in_combat"]:
        raise RuntimeError("Farm retreat landing still in combat")
    return {"status": "unresolved", "reason": "boss_encounter", "landing": destination}


def layer_features(frame):
    import cv2
    import numpy as np

    # Avoid the HUD and the player model. Store only background feature descriptors.
    gray = np.asarray(frame.convert("L").resize((960, 540)))
    mask = np.zeros_like(gray)
    mask[115:360, 115:400] = 255
    mask[115:360, 560:845] = 255
    points, desc = cv2.ORB_create(nfeatures=450).detectAndCompute(gray, mask)
    xy = np.asarray([p.pt for p in points], dtype=np.float32).reshape((-1, 2))
    return xy, desc


def same_layer(path, frame):
    import cv2
    import numpy as np

    if not path.is_file():
        return False
    xy, desc = layer_features(frame)
    if desc is None or len(desc) < 16:
        return False
    with np.load(path, allow_pickle=False) as ref:
        pairs = cv2.BFMatcher(cv2.NORM_HAMMING).knnMatch(ref["desc"], desc, k=2)
        good = [a for a, b in pairs if a.distance < 0.72 * b.distance]
        if len(good) < 16:
            return False
        before = ref["xy"][[m.queryIdx for m in good]]
        after = xy[[m.trainIdx for m in good]]
    transform, inliers = cv2.estimateAffinePartial2D(
        before, after, ransacReprojThreshold=4
    )
    if transform is None or inliers.sum() < 14:
        return False
    span = np.ptp(after[inliers.ravel().astype(bool)], axis=0)
    return bool(span[0] > 140 and span[1] > 55)


def remember_layer(path, frame):
    import numpy as np

    if path.is_file():
        return
    xy, desc = layer_features(frame)
    if desc is not None and len(desc) >= 16:
        buf = BytesIO()
        np.savez_compressed(buf, xy=xy, desc=desc)
        save_learned(path, buf.getvalue())


def farm_position(client, atlas):
    from azur_navigation import minimap_position

    im = client.frame()
    calibration = getattr(client, "farm_calibration", None)
    if calibration and calibration["atlas"] is atlas and world(im):
        near = (
            client.watch.last_fix["atlas_xy"]
            if client.watch.last_fix
            else calibration["position"]
        )
        mini = minimap_position(atlas, im, near)
        if mini is not None and mini[1] >= 12:
            point = [float(x + y) for x, y in zip(mini[0], calibration["offset"])]
            if math.dist(point, near) < 135:
                return point, mini[1]
    if world(im):
        # A tracked map opens centered on the creature. Localize the player using
        # two independently captured, registered minimaps before opening the large map.
        first = minimap_position(atlas, im, None)
        if first is not None and first[1] >= 12:
            again = client.frame()
            second = minimap_position(atlas, again, first[0]) if world(again) else None
            if (
                second is not None
                and second[1] >= 12
                and math.dist(first[0], second[0]) < 12
            ):
                point = list(map(float, second[0]))
                client.farm_calibration = {
                    "atlas": atlas,
                    "position": point,
                    "offset": [0.0, 0.0],
                }
                client.watch.fix(atlas, point)
                return point, second[1]
    # The target coordinate was already captured. When neither minimap can
    # localize the player, an active species drawer is not a valid player fix.
    point, quality = position(client, atlas, end_species_tracking=True)
    im = field(client)
    mini = minimap_position(atlas, im, point)
    if mini is not None and mini[1] >= 12 and math.dist(mini[0], point) < 18:
        client.farm_calibration = {
            "atlas": atlas,
            "position": point,
            "offset": [float(x - y) for x, y in zip(point, mini[0])],
        }
    else:
        client.farm_calibration = None
    client.watch.fix(atlas, point)
    return point, quality


def shared_scan(site, loc, previous, now):
    if (
        not previous
        or site["cave"]
        or site["height"] is None
        or now - previous["time"] >= 60
    ):
        return False
    return (
        abs(previous["height"] - site["height"]) <= 2
        and math.dist(loc, previous["position"]) <= 12
        and math.dist(xy(site), previous["position"]) <= 24
    )


def visit(client, atlas, site, progress, retry):
    native = bool(site.get("native_tracking"))
    loc = None
    if not native:
        loc, _ = farm_position(client, atlas)
        client.watch.fix(atlas, loc)
    previous = getattr(client, "farm_previous_scan", None)
    if not native and shared_scan(site, loc, previous, time.monotonic()):
        frame = client.frame()
        boss, seen, uncertain, _ = inspect_scene(frame, quick=True)
        if (
            not boss
            and not seen
            and not uncertain
            and not observed_hud(frame)["in_combat"]
        ):
            return {
                "status": "observed_empty",
                "kills": [],
                "shared_scan": previous["id"],
            }
    client.farm_previous_scan = None
    destination = site.get("via") or []
    transit_kills = []
    try:

        from .farm_tracking import land_for_farm

        def eligible_on_route(frame, *, coordinate=False, quick=True):
            boss, targets, _, _ = inspect_scene(frame, quick=quick)
            fix = getattr(client, "farm_hud_fix", None)
            if (quick and not boss and not targets and isinstance(fix,tuple)
                    and fix[0]==site.get("native_tracking") and fix[1]<=18
                    and time.monotonic()-fix[2]<3):
                # The cheap badge proposals do not cover every element or plate
                # colour. Re-read the actual scene when the native target is close.
                boss, targets, _, _ = inspect_scene(frame, quick=False)
            if boss:
                raise BossEncounter()
            for target in targets:
                if not ordinary(target, site):
                    return None
                if coordinate:
                    bounds = site["boss_levels"].get(target.name)
                    if bounds and (target.level is None or bounds[0] <= target.level <= bounds[1]):
                        return None
            if targets:
                target = min(targets, key=lambda t: abs(t.x - 960))
                client.farm_enemy = (site["id"], target, time.monotonic())
            return targets

        def coordinate_encounter(frame, loc):
            client.watch.fix(atlas, loc)
            return fighting(frame) or (
                math.dist(loc, xy(site)) <= 100
                and not observed_hud(frame)["is_flying"]
                and bool(eligible_on_route(frame, coordinate=True))
            )

        # A roaming enemy can engage tens of metres before the tracked colony.
        # Keep following the native marker on foot, without attacking that enemy.
        incidental_distance = None
        incidental_stalls = 0

        def pass_incidental(frame):
            nonlocal incidental_distance, incidental_stalls
            from .farm_tracking import hud_range
            from .farm_combat import turn
            name = site.get("native_tracking")
            guide = hud_range(frame, name) if name else None
            if guide:
                x, meters = guide
                delta = (x-960)*.4 if abs(x-960)>110 else 0
            else:
                fix = getattr(client.watch,"last_fix",None)
                if isinstance(fix,dict) and fix.get("map")==atlas.map["Id"]:
                    loc=fix["atlas_xy"]
                elif isinstance(getattr(frame,"size",None),tuple):
                    from azur_navigation import minimap_position
                    current=minimap_position(atlas,frame,near=None)
                    if current is None or current[1]<12:
                        return False
                    loc=current[0].tolist()
                    client.watch.fix(atlas,loc)
                else:
                    return False
                meters=math.dist(loc,xy(site))/3.9
                from azp.minimap import estimate_player_heading
                heading=estimate_player_heading(frame)
                if heading is None:
                    return False
                desired=math.degrees(math.atan2(site["x"]-loc[0],loc[1]-site["y"]))
                delta=((desired-heading+180)%360-180)*5.8
            if meters<=6:
                return False
            if incidental_distance is None and meters <= 14:
                return False
            if incidental_distance is not None and meters >= incidental_distance:
                incidental_stalls += 1
            else:
                incidental_stalls = 0
            incidental_distance = meters
            if incidental_stalls >= 3:
                return False
            if abs(delta)>30:
                turn(client, max(-380, min(380, delta)))
            keys = ["w","d"] if incidental_stalls else ["w"]
            if not client.backend.hold_keys(keys,min(1.4,max(.3,(meters-5)/10)),gw=client.window):
                raise RuntimeError("Farm encounter bypass movement was not delivered")
            return True

        def handle_encounter(*, coordinate=False):
            nonlocal incidental_distance, incidental_stalls
            frame = client.frame()
            if flight_mode(frame) != "on_foot":
                if not land_for_farm(client, site.get("native_tracking")):
                    return "landing_unconfirmed"
                frame = client.frame()
            targets = eligible_on_route(frame, coordinate=coordinate)
            if targets == []:
                targets = eligible_on_route(frame, coordinate=coordinate, quick=False)
            if targets is None:
                return "encounter_unconfirmed"
            if targets:
                target = min(targets, key=lambda t: abs(t.x - 960))
                incidental_distance, incidental_stalls = None, 0
            else:
                if not fighting(frame):
                    # A transient bar or a plate lost while dismounting is not a kill.
                    # Resume the same guide instead of discarding the site as visited.
                    incidental_distance, incidental_stalls = None, 0
                    return None
                if pass_incidental(frame):
                    return None
                target = target_for_bar(client, site)
                if target is None or (incidental_distance is not None and target.level is None):
                    return "encounter_unconfirmed"
            kill = engage(client, target, site, frame)
            if not kill:
                return "defeat_unconfirmed"
            transit_kills.append(kill)
            progress(transit_kills.copy())
            return None

        flight_attempts = set()

        def fly_blocked(waypoint):
            from .farm_tracking import fly_over_blockage

            goal = (waypoint["x"], waypoint["y"])
            if goal in flight_attempts:
                return NavigationResult.BLOCKED
            flight_attempts.add(goal)
            return fly_over_blockage(client, atlas, waypoint)

        hud_arrival = False
        if site.get("native_tracking") and not destination:
            from .farm_tracking import approach_tracked, leave_tracking

            leave_tracking(client)
            while True:
                result = approach_tracked(client, site, eligible_on_route)
                if result is NavigationResult.DISTANT:
                    # Use the registered same-map landing when it saves most of the walk.
                    # Otherwise the flight detour follows the original native destination.
                    guide = getattr(client,"farm_hud_fix",None)
                    nodes=[n for n in atlas.map["Teleports"] if n["ArrivalMapId"]==atlas.map["Id"]]
                    remaining=min((math.dist(xy(site),(n["LandingX"],n["LandingY"]))/3.9 for n in nodes),default=math.inf)
                    if guide and guide[1]-remaining>120:
                        landed=travel(client,atlas,xy(site))
                        client.watch.fix(atlas,landed["position"])
                        field(client)
                    result=fly_blocked(site)
                elif result is NavigationResult.BLOCKED:
                    result = fly_blocked(site)
                if result is NavigationResult.MOVING:
                    break  # Continue via the registered ground position below.
                if result is NavigationResult.LANDING_UNCONFIRMED:
                    return {"status": "unresolved", "reason": result.value}
                if result is NavigationResult.ENCOUNTER:
                    reason = handle_encounter()
                    if reason:
                        return {"status": "unresolved", "reason": reason}
                    continue
                if result is NavigationResult.ABOVE_TARGET:
                    if not land_for_farm(client, site["native_tracking"]):
                        return {"status":"unresolved", "reason":"landing_unconfirmed"}
                    hud_arrival = True
                else:
                    hud_arrival = result is NavigationResult.ARRIVED
                break
        if not hud_arrival and loc is None:
            try:
                loc, _ = farm_position(client, atlas)
            except ScreenTimeout as exc:
                if "centered player arrow" not in str(exc):
                    raise
                # A verified teleport establishes an absolute starting point when
                # the tracked marker holds the map camera away from the player.
                landing=travel(client,atlas,xy(site))
                loc=landing["position"]
                if site["cave"] and not destination and site["height"] is not None:
                    destination=ground_detour(loc,site)
            client.watch.fix(atlas, loc)
        if not hud_arrival:
            distance = math.dist(loc, xy(site))
            landings = [
                (n["LandingX"], n["LandingY"])
                for n in atlas.map["Teleports"]
                if n["ArrivalMapId"] == atlas.map["Id"]
            ]
            closer = min((math.dist(p, xy(site)) for p in landings), default=distance)
            if (closer + 120 < distance) or (retry and site["cave"]):
                landing = travel(
                    client, atlas, xy(destination[0]) if destination else xy(site)
                )
                client.watch.fix(atlas, landing["position"])
                if site["cave"] and not destination and site["height"] is not None:
                    destination = ground_detour(landing["position"], site)

        for waypoint in [] if hud_arrival else [*destination, site]:
            while True:
                outcome = approach(
                    client, atlas, waypoint, follow_symbol=False, ground_only=True,
                    encounter_visible=coordinate_encounter, ground_fix=farm_position,
                    position_radius_px=12 if site["cave"] or waypoint is not site else 22,
                )
                if outcome == NavigationResult.BLOCKED:
                    outcome = fly_blocked(waypoint)
                if outcome == NavigationResult.MOVING:
                    continue
                if outcome != NavigationResult.ENCOUNTER:
                    break
                reason = handle_encounter(coordinate=True)
                if reason:
                    return {"status": "unresolved", "reason": reason, "waypoint": waypoint["id"]}
            if outcome != NavigationResult.ARRIVED:
                return {"status": "unresolved", "reason": outcome, "waypoint": waypoint["id"]}
            loc, _ = farm_position(client, atlas)
            if math.dist(loc, xy(waypoint)) > (
                16 if site["cave"] or waypoint is not site else 26
            ):
                return {"status": "unresolved", "reason": "arrival_unverified"}
            client.watch.fix(atlas, loc)
        frame = field(client)
        if flight_mode(frame) != "on_foot":
            if not land_on_foot(client):
                return {"status": "unresolved", "reason": "ground_layer_unverified"}
        ref = client.watch.root / "state/azur/farm-layers" / (site["id"] + ".npz")
        result = scan_site(
            client,
            site,
            progress=lambda kills: progress(transit_kills + kills),
            known_view=(lambda im: same_layer(ref, im)) if site["cave"] else None,
            remember_view=(lambda im: remember_layer(ref, im))
            if site["cave"]
            else None,
        )
        if (
            result["status"] in ("observed_empty", "cleared")
            and not site["cave"]
            and site["height"] is not None
        ):
            end, _ = farm_position(client, atlas)
            client.farm_previous_scan = {
                "position": end,
                "height": site["height"],
                "id": site["id"],
                "time": time.monotonic(),
            }
        result["kills"] = transit_kills + result["kills"]
        return result
    except BossEncounter:
        return retreat(client, atlas)
    except (ScreenTimeout, WaypointUnavailable) as exc:
        return {"status": "unresolved", "reason": str(exc)}


def new_round():
    return {"id": uuid4().hex, "started": timestamp(), "phase": "sweep", "sites": {}}


def sweep(state, route, inspect, save):
    """Revisit missed sites after the sweep, never credit an interrupted attack."""
    rows = state["sites"]
    for pass_index in range(2):
        for site in route:
            key = site["id"]
            old = rows.get(key, {})
            if old.get("status") in COMPLETE:
                continue
            if pass_index and old.get("reason") in (
                "defeat_unconfirmed",
                "boss_encounter",
            ):
                continue
            previous_kills = old.get("kills", [])
            rows[key] = {"status": "visiting", "kills": previous_kills}
            save()

            def progress(kills):
                rows[key]["kills"] = previous_kills + kills
                save()

            result = inspect(site, progress, bool(old))
            if result.get("kills") is not None:
                result["kills"] = previous_kills + result["kills"]
            else:
                result["kills"] = rows[key]["kills"]
            if (
                old.get("status") == "visiting"
                or old.get("reason") == "defeat_unconfirmed"
            ) and result["status"] == "observed_empty":
                result.update(status="unresolved", reason="defeat_unconfirmed")
            rows[key] = result
            save()
    return all(rows[s["id"]]["status"] in COMPLETE for s in route)


def idle(client, seconds, *, clock=time.monotonic, sleep=time.sleep):
    until = clock() + seconds
    while True:
        frame=client.frame()
        if not world(frame):
            from azur_cloud import CloudDisconnected, entrance, output
            try:
                client.wait(world,timeout=8,description="field HUD during respawn wait")
            except CloudDisconnected:
                output({"farm_idle":"official_1020","action":"reenter_same_session"})
                entrance(client)
                field(client)
        remaining = until - clock()
        if remaining <= 0:
            return
        sleep(min(0.75, remaining))


def follow_native_sites(client, atlas, sites, state, save, *, rechecked=None):
    from .farm_tracking import activate, leave_tracking, tracked_site
    from .farm_combat import FAMILIES
    from azur_cloud import output

    tracking = state.setdefault("tracking", {})
    visited = state.setdefault("native_pass_sites", [])
    new_sites = 0
    seen_this_pass = set()
    rechecked = set() if rechecked is None else rechecked
    rotation = [n for pair in zip(FAMILIES[4:], FAMILIES[:4]) for n in pair]
    for name in rotation:
        output({"farm_map_select": name})
        previous=tracking.get(name)
        result = activate(client, atlas, name)
        site = tracked_site(result, sites, previous)
        tracking[name] = result
        save()
        if not site:
            output({"farm_tracking": result})
            continue
        entry=site.get("cave_entry")
        if entry and getattr(client,"farm_cave_entry",None)!=entry["Name"]:
            from azur_navigation import travel_to_node
            client.farm_cave_entry=entry["Name"]
            prior_entry=state.get("cave_entry",{})
            if prior_entry.get("status") == "pending":
                raise RuntimeError("Prior cave transfer is unresolved; review its landing and terrain layer before travelling again")
            frame = leave_tracking(client)
            if flight_mode(frame) != "on_foot" and not land_on_foot(client):
                tracking[name] = {**result, "status": "needs_recheck", "reason": "cave_entry_requires_on_foot"}
                save()
                return new_sites

            def before_entry():
                state["cave_entry"] = {"node": entry["Name"], "status": "pending", "time": timestamp()}
                save()

            try:
                landing = travel_to_node(client, atlas, entry, named_pin=True, before_submit=before_entry)
            except (WaypointUnavailable, ScreenTimeout) as exc:
                if state.get("cave_entry", {}).get("status") == "pending":
                    raise
                state["cave_entry"] = {"node": entry["Name"], "status": "not_submitted", "reason": str(exc)}
                save()
                field(client)
                landing = None
            if landing:
                client.watch.fix(atlas, landing["position"])
                frame = field(client)
                state["cave_entry"] = {"status": "verified", "landing": landing, "time": timestamp()}
                save()
                if flight_mode(frame) != "on_foot" and not land_on_foot(client):
                    tracking[name] = {**result, "status": "needs_recheck", "reason": "cave_landing_unconfirmed"}
                    save()
                    return new_sites
                # The game's nearest ordinary group may change across the transfer.
                result=activate(client,atlas,name)
                tracking[name]=result
                site=tracked_site(result,sites)
                save()
                if site is None:
                    continue
        key = site["id"]
        output({"farm_tracking": name, "site": key, "position": result["atlas_xy"]})
        old = state["sites"].get(key, {})
        if key in visited:
            complete = old.get("status") in COMPLETE
            if complete or key in seen_this_pass or key in rechecked:
                tracking[name] = {**result, "site":key,
                                  "status":"already_checked_this_round" if complete else "needs_recheck"}
                save()
                continue
            rechecked.add(key)
        seen_this_pass.add(key)
        prior = old.get("kills", [])
        state["sites"][key] = {"status": "visiting", "kills": prior, "tracking": name}
        save()

        def record(kills):
            state["sites"][key]["kills"] = prior + kills
            save()

        leave_tracking(client)
        observed = visit(
            client, atlas, site, record, old.get("reason") == "approach_stalled"
        )
        observed["kills"] = (
            prior + observed["kills"]
            if "kills" in observed
            else state["sites"][key]["kills"]
        )
        if (
            old.get("status") == "visiting" or old.get("reason") == "defeat_unconfirmed"
        ) and observed["status"] == "observed_empty":
            observed.update(status="unresolved", reason="defeat_unconfirmed")
        state["sites"][key] = {**observed, "tracking": name}
        if key not in visited:
            visited.append(key)
        new_sites += 1
        tracking[name] = {
            **result,
            "site": key,
            "status": "covered" if observed["status"] in COMPLETE else "needs_recheck",
        }
        save()

    return new_sites


def outstanding_targets(state):
    """A later species lookup cannot settle an earlier visit or lost transfer."""
    unresolved = {
        name: row for name, row in state.get("tracking", {}).items()
        if row.get("status") not in {"covered", "already_checked_this_round", "game_not_found"}
    }
    unresolved.update({
        key: row for key, row in state["sites"].items()
        if row.get("status") not in COMPLETE
    })
    if state.get("cave_entry", {}).get("status") == "pending":
        unresolved["cave_entry"] = state["cave_entry"]
    return unresolved


def run(client, root, sites):
    path = root / "state/azur/farm.json"
    state = read(path, None) or new_round()
    if state.get("cave_entry", {}).get("status") == "pending" or state["phase"] == "waiting":
        unresolved = outstanding_targets(state)
        if unresolved:
            return {"status":"partial","reason":"unresolved_native_targets","targets":unresolved,"round":state["id"]}
    atlas = Atlas(NAV, MAP)
    initial_map = open_map(client)
    initial_track = None
    from .farm_tracking import drawer, activate

    if not map_fit(atlas, initial_map):
        landing = travel(client, atlas, xy(next(s for s in sites if s["species"])))
        client.watch.fix(atlas, landing["position"])
    elif hasattr(initial_map, "size") and isinstance(initial_map.size, tuple):
        selected = drawer(initial_map)
        if selected and selected[1] in ("取消追踪", "取消跟踪"):
            initial_track = activate(client, atlas, selected[0])
    startup = prepare_field(client, atlas)
    if state["phase"] != "waiting" and initial_track and initial_track.get("status") == "tracking":
        state.setdefault("tracking", {})[initial_track["name"]] = initial_track
    state["startup"] = startup

    def save():
        atomic_json(path, state)

    rechecked=set()
    while True:
        if state["phase"] != "waiting":
            if follow_native_sites(client, atlas, sites, state, save, rechecked=rechecked):
                continue
            unresolved = outstanding_targets(state)
            if unresolved:
                return {"status":"partial","reason":"unresolved_native_targets","targets":unresolved,"round":state["id"]}
            state["wait_reason"] = "no_new_native_tracking_destination_in_pass"
            state["phase"] = "waiting"
            state["next_round_at"] = (
                datetime.fromisoformat(timestamp()) + timedelta(seconds=RESPAWN_SECONDS)
            ).isoformat()
            save()
        field(client)
        remaining = (
            datetime.fromisoformat(state["next_round_at"])
            - datetime.fromisoformat(timestamp())
        ).total_seconds()
        idle(client, max(0, min(RESPAWN_SECONDS, remaining)))
        atomic_json(root / "runs/azur/farm" / (state["id"] + ".json"), state)
        state = new_round()
        rechecked.clear()
        save()
