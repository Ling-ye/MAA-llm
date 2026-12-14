"""Avoid challenge sites and leave an incidental challenge during a rare patrol."""

import math
import time

from azur_cloud import field, map_title, observed_hud, words
from azur_navigation import position, travel
from runner import atomic_json
from .state import timestamp


def challenge_locations(records):
    return [
        (r["x"], r["y"])
        for r in records
        if (r["t"], r["sub"]) == (7, 1) and (r["n"] in ("奇波群落", "解救奇波") or r["n"].endswith("挑战"))
    ]


def panel(frame):
    return "".join(r["text"] for r in words(frame, (5, 270, 490, 525))).replace(" ", "")


def prompt_hint(frame):
    """Cheap screen-space gate for the cyan underlined restart control."""
    import numpy as np

    w, h = frame.size
    roi = frame.crop(
        (round(40 * w / 1280), round(220 * h / 720), round(160 * w / 1280), round(345 * h / 720))
    )
    r, g, b = np.asarray(roi.convert("RGB").resize((120, 125)), dtype=np.int16).transpose(2, 0, 1)
    cyan = (b > 155) & (g > 153) & (g - r > 28) & (b - r > 37) & (abs(g - b) < 33)
    return cyan.sum(axis=1).max() >= 18 and cyan.sum() >= 70


def active(frame):
    labels = panel(frame)
    return "挑战目标" in labels and any(
        s in labels for s in ("重新挑战", "带奇波到安全处", "解救奇波", "清理群落")
    )


class ChallengeEntered(Exception):
    """Unwind held movement and descent keys before opening the map."""


class ChallengeWatch:
    def __init__(self, client, ledger):
        self.client = client
        self.ledger = ledger
        self.next_check = 0

    def __call__(self, frame, *, force=False):
        if self.ledger.get("pending_quest_travel") or self.ledger.get("pending_challenge_exit"):
            return
        now = time.monotonic()
        if not force and (now < self.next_check or not prompt_hint(frame)):
            return
        self.next_check = now + 1.0
        if active(frame):
            self.client.release()
            raise ChallengeEntered()


def playable(frame):
    hud = observed_hud(frame)
    if hud["loading"] or hud["confirm_dialog"] or not active(frame):
        return False
    if not hud["in_world_hud"]:
        # Low HP can hide the normal field HUD even when riding controls remain.
        controls = "".join(r["text"] for r in words(frame, (1480, 490, 1918, 860)))
        if "降低高度" not in controls or "退出骑乘" not in controls:
            return False
    overlay = "".join(r["text"] for r in words(frame, (450, 220, 1470, 1030)))
    return not any(t in overlay for t in ("复活", "重新开始", "全员倒下", "挑战失败", "确认退出"))


def clear_landing(frame):
    hud = observed_hud(frame)
    if not hud["in_world_hud"] or any(
        hud[k] for k in ("in_combat", "hazard_vignette", "confirm_dialog", "loading")
    ):
        return False
    labels = panel(frame)
    if "挑战目标" in labels or "重新挑战" in labels:
        return False
    # The combat flag can be absent on mounted elite encounters.
    overlay = "".join(r["text"] for r in words(frame, (250, 140, 1680, 1010))).upper()
    return not any(t in overlay for t in ("ELITE", "复活", "挑战失败", "COMBO", "DAMAGE"))


def escape(client, atlas, survey, transit, ledger, report):
    """Only one submitted travel. Keep unresolved travel and post-landing checks latched."""
    from .quests.completion import pending_effects

    client.release()
    if pending_effects(ledger) or ledger.get("pending_challenge_exit"):
        raise RuntimeError("Unresolved travel before challenge exit")
    if not playable(client.frame()):
        raise RuntimeError("Challenge control unavailable or challenge no longer confirmed")
    client.key("m")
    client.wait(map_title, description="challenge retreat map")
    loc, inliers = position(client, atlas)
    if atlas.map["Id"] != survey.key or inliers < 8:
        raise RuntimeError("Challenge location unconfirmed")
    loc = list(map(float, loc))
    entry = dict(map=survey.key, xy=loc, time=timestamp(), inliers=int(inliers))
    ledger.setdefault("challenge_zones", []).append(entry)
    atomic_json(transit, ledger)
    survey.add_challenge(loc)
    survey.append(dict(event="obstacle", reason="challenge_entered", xy=loc))
    report("challenge_retreat", map=survey.key, xy=loc)

    def safe(node):
        dest = node["LandingX"], node["LandingY"]
        return (
            node["Name"].endswith(("星脉节点", "简易节点"))
            and math.dist(loc, dest) > 110 * survey.scale + node.get("ArrivalRadius", 0)
            and survey.plan.safe_node(node)
        )

    # Emergency travel may reuse a previously safe node, but never relax geography.
    normal = client.survey_node_allowed
    observer = client.quest_travel_observer

    def track_exit(node, point=None):
        # Write both kinds of pending state in the same waypoint transaction.
        if point is None:
            ledger["pending_challenge_exit"] = dict(entry, node=node)
        else:
            ledger["pending_challenge_exit"]["landed"] = point
        observer(node, point)

    client.quest_travel_observer = track_exit
    client.survey_node_allowed = safe
    try:
        result = travel(client, atlas, loc, allowed_node=safe)
    finally:
        client.survey_node_allowed = normal
        client.quest_travel_observer = observer
    landed = result["position"]
    receipt = ledger.get("pending_challenge_exit", {})
    if receipt.get("node") != result["node"] or receipt.get("landed") != landed or pending_effects(ledger):
        raise RuntimeError("Missing challenge travel receipt")
    if survey.unsafe(landed) or math.dist(loc, landed) <= 110 * survey.scale:
        raise RuntimeError("Challenge landing too close to danger")
    client.watch.fix(atlas, landed)
    first = field(client)
    if not clear_landing(first):
        raise RuntimeError("Challenge or combat still visible after travel")
    time.sleep(0.4)
    second = client.frame()
    if first.tobytes() == second.tobytes() or not clear_landing(second):
        raise RuntimeError("No fresh second observation of safe challenge exit")
    checked = ledger.pop("pending_challenge_exit")
    ledger.setdefault("challenge_exits", []).append(dict(checked, verified=timestamp()))
    atomic_json(transit, ledger)
    report("challenge_escaped", map=survey.key, xy=landed, node=result["node"])
    return result
