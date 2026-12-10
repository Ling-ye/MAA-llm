"""Read the valley difficulty and fight only visible, attributable ordinary targets."""

from dataclasses import dataclass
import math
import re
import time

from azur_cloud import ScreenTimeout, field, observed_hud, output, words, world
from azur_navigation import background_motion, map_fit, select_map
from .daily_tasks import stow_companion_for_daily

FAMILIES = ("小浮蝶", "浮蝶", "幻蝶", "森彩灵蝶", "小夜蝠", "夜蝠", "影蝠", "怯影之翼")
BADGE = (40, 125, 365, 215)
SCENE = (280, 105, 1630, 875)


def badges(rows):
    return [
        r
        for r in rows
        if r["score"] >= 0.7
        and re.search(r"[\u4e00-\u9fff]之星[\u4e00-\u9fff]", r["text"])
    ]


def first_tier(text):
    # The animated badge changes OCR of the last character of 初之星溯.
    return "初之星" in text


def orbit_one(im):
    stats = "".join(r["text"] for r in words(im, (320, 395, 1470, 650)))
    if "敌人等级" not in stats or "奇波平均资质" not in stats:
        return []
    for region in ((55, 115, 365, 345), (0, 85, 770, 379), (0, 85, 1200, 380)):
        labels = words(im, region)
        nodes = [
            r
            for r in labels
            if r["text"].strip() in ("I", "Ⅰ", "1")
            and any(
                re.fullmatch(r"(?i)L[Vv][.．]?50", v["text"].replace(" ", ""))
                and abs(v["center"][0] - r["center"][0]) < 45
                and 20 < r["center"][1] - v["center"][1] < 95
                for v in labels
            )
        ]
        if len(nodes) == 1:
            return nodes
    return []


def set_level_one(client, atlas):
    frame = select_map(client, atlas)
    badge = badges(words(frame, BADGE))
    if len(badge) != 1:
        raise RuntimeError("Valley difficulty badge unreadable")
    if first_tier(badge[0]["text"]):
        return "already_level_one"
    client.click((300, badge[0]["center"][1]))

    def options(im):
        # Exclude the badge itself. Read the option on the opened selection panel.
        named = [
            r
            for r in badges(words(im, (0, 0, 1920, 1040)))
            if first_tier(r["text"])
            and not (
                r["center"][0] < BADGE[2] and BADGE[1] <= r["center"][1] <= BADGE[3]
            )
        ]

        return named or orbit_one(im)

    panel = client.wait(
        lambda im: len(options(im)) == 1, description="valley level I option"
    )
    client.click(options(panel)[0]["center"])

    def applied(im):
        if map_fit(atlas, im) is None:
            return False
        rows = badges(words(im, BADGE))
        return len(rows) == 1 and first_tier(rows[0]["text"])

    def confirm(im):
        rows = words(im, (200, 100, 1890, 1030))
        text = "".join(r["text"] for r in rows)
        if (
            not first_tier(text)
            and not re.search(r"是否.{0,12}(?:切换|调整)(?:当前)?地图难度", text)
            or "全部地图" in text
            or "所有地图" in text
        ):
            return None
        buttons = [
            r["center"]
            for r in rows
            if r["text"].strip()
            in ("确认", "确定", "切换", "调整难度", "确认切换", "启用该难度")
            and r["score"] >= 0.75
        ]
        return buttons[0] if len(buttons) == 1 else None

    panel = client.wait(
        lambda im: applied(im) or confirm(im),
        description="level I confirmation or active badge",
    )
    if not applied(panel):
        client.click(confirm(panel))
    client.wait(applied, description="level I active on the valley map")
    return "level_one_verified"


def prepare_field(client, atlas):
    difficulty = set_level_one(client, atlas)
    field(client)
    companion = stow_companion_for_daily(client)
    if companion["status"] not in ("verified", "nothing_available"):
        raise RuntimeError("Companion recall was not confirmed: " + companion["reason"])
    return {"difficulty": difficulty, "companion": companion}


@dataclass(frozen=True)
class Target:
    name: str
    x: float
    y: float
    hp_width: int
    level: int | None = None


def red_rows(frame, rect):
    """Count the longest contiguous health-coloured run on each scan line."""
    import numpy as np

    w, h = frame.size
    box = tuple(
        round(v * (w / 1920 if i % 2 == 0 else h / 1080)) for i, v in enumerate(rect)
    )
    rgb = np.asarray(frame.convert("RGB").crop(box), dtype=int)
    r, g, b = rgb.transpose(2, 0, 1)
    red = (r > 125) & (r - g > 47) & (r - b > 35)
    lengths = []
    for row in red:
        edges = np.flatnonzero(np.diff(np.r_[False, row, False]))
        if edges.size:
            lengths.append(max(edges[1::2] - edges[::2]))
    return round(max(lengths, default=0) * 1920 / w)


def enemy_level(rows, label):
    x, y = label["center"]
    values = []
    box = label.get("box", (x - 20, y - 10, x + 20, y + 10))
    height = box[3] - box[1]
    for row in rows:
        rx, ry = row["center"]
        if (
            abs(x - rx) > max(24, 1.9 * height)
            or not (-13 <= y - ry <= max(24, 1.7 * height))
            or row["score"] < 0.72
        ):
            continue
        match = re.search(r"Lv[.． ]*(\d{1,3})(?!\d)", row["text"], re.I)
        if match:
            values.append(int(match[1]))
    return values[0] if len(set(values)) == 1 else None


def ordinary(target, site):
    # Same-name boss and regular groups can be within attack range of each other.
    guards = [b["level"] for b in site["bosses"] if b["name"] == target.name]
    if not guards:
        return True
    levels = site["levels"].get(target.name)
    return (
        target.level is not None
        and levels is not None
        and levels[0] <= target.level <= levels[1]
        and all(not low <= target.level <= high for low, high in guards)
    )


def is_boss(frame, rows):
    header = [r["text"] for r in rows if r["center"][1] < 170]
    return (
        any(
            any(tag in t for tag in ("首领", "领主", "幻域兽", "首领挑战"))
            for t in header
        )
        or red_rows(frame, (627, 80, 1200, 119)) >= 165
    )


def inspect_scene(frame, *, quick=False):
    if not world(frame):
        raise RuntimeError("Field HUD unavailable during farm scan")
    from .farm_vision import level_regions, learn_badge, read_level_rows

    rois = level_regions(frame) if quick else None
    rows = (
        words(frame, (230, 25, 1680, 960))
        if rois is None or len(rois) > 12
        else read_level_rows(frame, rois)
    )
    boss = is_boss(frame, rows)
    targets = []
    uncertain = False
    for r in rows:
        text = "".join(r["text"].split())
        x, y = r["center"]
        if not (SCENE[0] < x < SCENE[2] and SCENE[1] < y < SCENE[3]):
            continue
        name = next(
            (
                n
                for n in FAMILIES
                if re.fullmatch(
                    r"(?:[Ll][Vv][.．]?\d+)?" + n + r"(?:[Ll][Vv][.．]?\d+)?", text
                )
            ),
            None,
        )
        if name:
            width = red_rows(frame, (x - 83, y - 33, x + 83, y + 44))
            level = enemy_level(rows, r)
            if r["score"] >= 0.72 and (width >= 5 or level is not None):
                targets.append(Target(name, x, y, width if width >= 5 else 0, level))
            else:
                uncertain = True
    if not quick and targets and hasattr(frame, "size"):
        learn_badge(frame, rows, targets)
    return boss, targets, uncertain, rows


class BossEncounter(Exception):
    pass


class TargetLost(Exception):
    pass


def nearby(target, seen, radius):
    others = [
        t
        for t in seen
        if t.name == target.name
        and (target.level is None or t.level == target.level)
        and math.dist((t.x, t.y), (target.x, target.y)) < radius
    ]
    others.sort(key=lambda t: math.hypot(t.x - target.x, t.y - target.y))
    if len(others) > 1 and (
        math.hypot(others[1].x - target.x, others[1].y - target.y)
        - math.hypot(others[0].x - target.x, others[0].y - target.y)
        < 18
    ):
        return None
    return others[0] if others else None


def turn(client, dx, dy=0):
    client.check()
    if not client.backend.turn_camera(round(dx), round(dy), steps=8, gw=client.window):
        raise RuntimeError("Farm camera turn was not delivered")
    time.sleep(0.25)


def final_attack_check(frame, target):
    import cv2
    import numpy as np

    # Track the actual named plate through normal wing motion between OCR and dispatch.
    x, y = target.x, target.y
    w, h = frame.size

    def box(x1, y1, x2, y2):
        return (
            max(0, round(x1 * w / 1920)),
            max(0, round(y1 * h / 1080)),
            min(w, round(x2 * w / 1920)),
            min(h, round(y2 * h / 1080)),
        )

    label = box(x - 36, y - 11, x + 36, y + 11)
    window = box(x - 185, y - 112, x + 185, y + 112)
    reference = np.asarray(frame.crop(label).convert("L"))

    def verify(im):
        if im.size != frame.size or is_boss(im, []):
            raise TargetLost()
        search = np.asarray(im.crop(window).convert("L"))
        score = cv2.matchTemplate(search, reference, cv2.TM_CCOEFF_NORMED).max()
        if reference.std() < 9 or score < 0.66:
            raise TargetLost()

    return verify


def reward_feedback(rows):
    return {
        r["text"]
        for r in rows
        if re.fullmatch(
            r"(?:获得)?(?:战斗经验|角色经验|奇波经验)[+＋]\d+",
            "".join(r["text"].split()),
        )
    }


def empty_bar(frame, rows, previous):
    # A named plate must still be present alongside an explicitly empty HP readout.
    near = [
        r["text"]
        for r in rows
        if abs(r["center"][0] - previous.x) < 85
        and abs(r["center"][1] - previous.y) < 48
    ]
    return (
        any(previous.name in text for text in near)
        and any(
            re.fullmatch(
                r"(?:HP)?0(?:\.0)?(?:%|/[1-9]\d*)", "".join(text.split()), re.I
            )
            for text in near
        )
        and red_rows(
            frame, (previous.x - 83, previous.y - 33, previous.x + 83, previous.y + 44)
        )
        < 3
    )


def defeat_text(rows, name):
    return any(
        re.fullmatch(
            r"(?:已)?(?:击败|击倒|消灭)[:：]?" + name, "".join(r["text"].split())
        )
        for r in rows
    )


def field_feedback(frame):
    """Wild battles display loot at the left and transient damage/EXP near the character."""
    import numpy as np

    loot = []
    for row in words(frame, (20, 520, 540, 907)):
        t = "".join(row["text"].split())
        if re.fullmatch(r"[\u4e00-\u9fff]{2,12}[xX×]\d+", t):
            loot.append(t)
    exp, hits = [], []
    for row in words(frame, (410, 230, 1530, 880)):
        t = "".join(row["text"].split()).upper()
        if re.fullmatch(r"EXP[+＋]\d+", t):
            exp.append(t)
        elif re.fullmatch(r"\d{2,7}", t):
            coords = [
                round(n * (frame.width / 1920 if i % 2 == 0 else frame.height / 1080))
                for i, n in enumerate(row["box"])
            ]
            rgb = np.asarray(frame.convert("RGB").crop(coords)).astype(int)
            r, g, b = rgb.transpose(2, 0, 1)
            if ((r > 180) & (g > 90) & (r - b > 60) & (g - b > 25)).sum() >= 5:
                hits.append(t)
    return set(loot), set(exp), set(hits)


def ordinary_bars(frame):
    """Enemy plates are horizontal red strips in the field. Exclude party/character HUD."""
    import cv2
    import numpy as np

    rgb = np.asarray(frame.convert("RGB").resize((960, 540)))
    crop = rgb[60:410, 125:815].astype(np.int16)
    red, green, blue = crop.transpose(2, 0, 1)
    mask = (
        (red > 166) & (green < 110) & (red - green > 79) & (red - blue > 66)
    ).astype(np.uint8)
    stripes = cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((1, 15), np.uint8))
    _, _, stats, _ = cv2.connectedComponentsWithStats(stripes)
    return any(
        16 <= w <= 160 and 2 <= h <= 10 and w >= 8 * h and area >= 0.65 * w * h
        for _, _, w, h, area in stats[1:]
    )


def fighting(frame):
    return bool(observed_hud(frame)["in_combat"] or ordinary_bars(frame))


def colony_strike(client, target, site, frame, *, skill, in_battle=False):
    # Normal attacks steer into nearby creatures; no pixel-perfect camera lock is needed.
    if not in_battle:
        dx = target.x - 960
        if abs(dx) > 530:
            turn(client, max(-120, min(120, dx * 0.21)))
        if not client.backend.hold_keys(["w"], 0.40, gw=client.window):
            raise RuntimeError("Farm approach step was not delivered")
    sample_start = time.monotonic()
    samples = []

    def current_world(im):
        if not world(im) or is_boss(im, []):
            raise TargetLost()

    def ensure_world(im):
        current_world(im)
        return current_world

    client.attack_check = ensure_world
    action = "normal"
    try:
        for n in range(3):
            im = client.frame()
            current_world(im)
            samples.append(im)
            client.click((960, 540))
            time.sleep(0.16)
        client.farm_strikes = getattr(client, "farm_strikes", 0) + 1
        check = client.frame()
        combat_seen = in_battle or fighting(check)
        last_bar = time.monotonic()
        while combat_seen and time.monotonic() - sample_start < 7:
            check = client.frame()
            current_world(check)
            if fighting(check):
                last_bar = time.monotonic()
            elif time.monotonic() - last_bar > 0.38:
                break
            samples.append(check)
            client.click((960, 540))
            time.sleep(0.13)
        if skill and not combat_seen:
            check = client.frame()
            boss, visible, _, _ = inspect_scene(check, quick=True)
            if not visible:
                boss, visible, _, _ = inspect_scene(check)
            if boss:
                raise BossEncounter()
            if visible and all(ordinary(t, site) for t in visible):
                cooldown = words(check, (1695, 935, 1794, 1021))
                if not any(
                    re.fullmatch(r"\d{1,2}", r["text"].strip()) for r in cooldown
                ):
                    client.key("e")
                    action = "normal+E"
    except TargetLost:
        return None
    finally:
        client.attack_check = None
    output(
        {
            "farm_attack": target.name,
            "level": target.level,
            "action": action,
            "site": site["id"],
        }
    )
    until = time.monotonic() + 2.7
    while time.monotonic() < until:
        im = client.frame()
        if is_boss(im, []):
            raise BossEncounter()
        samples.append(im)
        time.sleep(0.15)
    # Read impact and settlement first; keep the other sampled frames as a fallback.
    preferred = [len(samples) * i // 10 for i in (5, 7, 3, 9)]
    samples = [samples[i] for i in dict.fromkeys([*preferred, *range(len(samples))])]
    initial = field_feedback(frame)
    loot, exp, hits = set(), set(), set()
    proof_frames = {}
    for im in samples:
        if not world(im):
            continue
        frame_loot, frame_exp, frame_damage = field_feedback(im)
        for key, new, old, out in (
            ("loot", frame_loot, initial[0], loot),
            ("exp", frame_exp, initial[1], exp),
            ("damage", frame_damage, initial[2], hits),
        ):
            if new - old:
                out.update(new - old)
                proof_frames.setdefault(key, im)
        if loot and exp or (hits and (loot or exp)):
            _, visible, _, _ = inspect_scene(client.frame())
            if nearby(target, visible, 120) is not None and not (exp and loot and hits):
                continue
            result = {
                "name": target.name,
                "level": target.level,
                "evidence": "field_combat_reward",
                "at_least": 1,
                "action": action,
                "attack_seconds": round(time.monotonic() - sample_start, 2),
                "damage": sorted(hits),
                "exp": sorted(exp),
                "loot": sorted(loot),
            }
            from .state import frame_file
            from runner import atomic_json
            from uuid import uuid4

            folder = client.watch.root / "evidence/azur/farm-fights" / target.name
            if not (folder / "receipt.json").exists():
                event = folder / uuid4().hex
                frame_file(frame, event / "before.png")
                for name, image in proof_frames.items():
                    frame_file(image, event / (name + ".png"))
                result["evidence_directory"] = str(event)
                atomic_json(folder / "receipt.json", result)
            return result
    return None


def engage(client, target, site, observation=None):
    """Aim, then recheck on each attack. Loss of the nameplate alone is inconclusive."""

    def receipt(evidence):
        return {"name": target.name, "level": target.level, "evidence": evidence}

    if observation is not None:
        client.farm_enemy = (site["id"], target, time.monotonic())
        if fighting(observation):
            return (
                colony_strike(
                    client, target, site, observation, skill=False, in_battle=True
                )
                or False
            )
        if target.level is not None:
            return colony_strike(client, target, site, observation, skill=True) or False

    previous = target
    attempted = False
    prior_feedback = None
    damaged = False
    previous_rewards = set()
    last_hp = target.hp_width
    stagnant = 0
    deadline = time.monotonic() + 45
    while time.monotonic() < deadline:
        frame = client.frame()
        boss, seen, _, rows = inspect_scene(frame)
        if boss:
            raise BossEncounter()
        if attempted and defeat_text(rows, target.name) and not prior_feedback:
            return receipt("named_defeat")
        current = nearby(previous, seen, 180)
        if current is None:
            if (
                attempted
                and damaged
                and not seen
                and reward_feedback(rows) - previous_rewards
            ):
                return receipt("new_combat_experience_after_damage")
            if attempted and empty_bar(frame, rows, previous):
                return receipt("named_zero_hp")
            # A quick kill may only show its attributed feedback after the bar vanishes.
            if attempted:
                try:

                    def defeated(im):
                        boss, _targets, _, labels = inspect_scene(im)
                        if boss:
                            raise BossEncounter()
                        return (
                            (not prior_feedback and defeat_text(labels, target.name))
                            or empty_bar(im, labels, previous)
                            or (
                                damaged
                                and not _targets
                                and bool(reward_feedback(labels) - previous_rewards)
                            )
                        )

                    confirmed = client.wait(
                        defeated, timeout=2, description="target defeat feedback"
                    )
                    _, _, _, labels = inspect_scene(confirmed)
                    if not prior_feedback and defeat_text(labels, target.name):
                        return receipt("named_defeat")
                    if empty_bar(confirmed, labels, previous):
                        return receipt("named_zero_hp")
                    return receipt("new_combat_experience_after_damage")
                except ScreenTimeout:
                    pass
            return False
        if not ordinary(current, site):
            return False
        previous = current
        if current.level is not None and (
            current.hp_width == 0
            or (hasattr(frame, "size") and not observed_hud(frame)["in_combat"])
        ):
            dx = current.x - 960
            if abs(dx) > 300:
                turn(client, max(-115, min(115, dx * 0.22)))
                adjusted = client.frame()
                boss, targets, _, _ = inspect_scene(adjusted)
                if boss:
                    raise BossEncounter()
                choices = [
                    t
                    for t in targets
                    if t.name == current.name
                    and t.level == current.level
                    and ordinary(t, site)
                ]
                if not choices:
                    return False
                previous = min(choices, key=lambda t: abs(t.x - 960))
                continue
            if any(not ordinary(t, site) for t in seen):
                return False
            cooldown = words(frame, (1695, 935, 1794, 1021))
            skill = not any(
                re.fullmatch(r"\d{1,2}", r["text"].strip()) for r in cooldown
            )
            return colony_strike(client, current, site, frame, skill=skill) or False
        dx, dy = current.x - 960, current.y + 45 - 540
        if abs(dx) > 105 or abs(dy) > 140:
            turn(client, max(-135, min(135, dx * 0.25)), max(-85, min(85, dy * 0.24)))
            continue

        if len(seen) == 1 and attempted and current.hp_width < last_hp - 2:
            damaged = True
            deadline = time.monotonic() + 45
        if len(seen) > 1:
            damaged = False
        if attempted and current.hp_width >= last_hp - 2:
            stagnant += 1
        else:
            stagnant = 0
        last_hp = current.hp_width
        if stagnant >= 3:
            # Walk towards the confirmed, centred target if ordinary attacks do not reach it.
            if not client.backend.hold_keys(["w"], 0.28, gw=client.window):
                raise RuntimeError("Could not approach the farm target")
            stagnant = 0
            continue

        def aimed(im):
            boss, visible, _, _ = inspect_scene(im)
            if boss:
                raise BossEncounter()
            same = nearby(current, visible, 70)
            if (
                same is None
                or not ordinary(same, site)
                or abs(same.x - 960) > 115
                or abs(same.y + 45 - 540) > 150
            ):
                raise TargetLost()
            if any(
                not ordinary(t, site) and math.dist((t.x, t.y), (same.x, same.y)) < 140
                for t in visible
            ):
                raise TargetLost()
            return final_attack_check(im, same)

        previous_rewards = reward_feedback(rows)
        prior_feedback = defeat_text(rows, target.name)
        client.attack_check = aimed
        try:
            client.click((960, 540))
        except TargetLost:
            return False
        finally:
            client.attack_check = None
        attempted = True
        time.sleep(0.18)
    return False


def scan_site(client, site, *, progress=None, known_view=None, remember_view=None):
    interior_seen = False
    kills = []
    angles = 0
    lost = None
    skipped_bosses = set()
    pitched = False
    seen_without_alignment = False
    while angles < 12:
        frame = client.frame()
        boss, seen, uncertain, labels = inspect_scene(
            frame, quick=(angles % 3 != 0 and not site["bosses"])
        )
        if boss:
            raise BossEncounter()
        if known_view and not interior_seen:
            interior_seen = known_view(frame)
        if site.get("landmark"):
            interior_seen |= any(
                r["text"].strip() == site["landmark"] and r["score"] >= 0.8
                for r in labels
            )
        eligible = [t for t in seen if ordinary(t, site)]
        if not eligible and fighting(frame):
            prior = getattr(client, "farm_enemy", None)
            fix = getattr(client, "farm_hud_fix", None)
            if (
                (not isinstance(prior, tuple) or prior[0] != site["id"])
                and isinstance(fix, tuple)
                and fix[0] in site["species"]
                and fix[1] <= 14
                and time.monotonic() - fix[2] < 20
                and not site["bosses"]
            ):
                prior = (site["id"], Target(fix[0], 960, 540, 0), time.monotonic())
            if (
                isinstance(prior, tuple)
                and prior[0] == site["id"]
                and time.monotonic() - prior[2] < 45
            ):
                defeated = colony_strike(
                    client, prior[1], site, frame, skill=False, in_battle=True
                )
                if defeated:
                    kills.append(defeated)
                    if progress:
                        progress(kills.copy())
                    angles = 0
                    continue
        if eligible:
            candidates = [t for t in eligible if lost is None or lost == t.name]
            if not candidates:
                return {
                    "status": "unresolved",
                    "reason": "defeat_unconfirmed",
                    "kills": kills,
                }
            target = min(candidates, key=lambda t: math.dist((960, 540), (t.x, t.y)))
            strikes = getattr(client, "farm_strikes", 0)
            defeated = engage(client, target, site, frame)
            if (
                not defeated
                and target.level is not None
                and not observed_hud(frame)["in_combat"]
                and getattr(client, "farm_strikes", 0) == strikes
            ):
                seen_without_alignment = True
                turn(client, 135)
                angles += 1
                continue
            if not defeated:
                if lost:
                    return {
                        "status": "unresolved",
                        "reason": "defeat_unconfirmed",
                        "kills": kills,
                    }
                lost = target.name
                angles = 0
                continue
            lost = None
            seen_without_alignment = False
            if target.name in site["species"] and (
                not site["cave"] or target.name in FAMILIES[4:]
            ):
                if remember_view and not interior_seen:
                    remember_view(frame)
                interior_seen = True
            if pitched:
                turn(client, 0, 130)
                pitched = False
            kills.append(defeated)
            if progress:
                progress(kills.copy())
            # Combat turns the camera. Re-scan the full surroundings from the new bearing.
            angles = 0
            continue
        for t in seen:
            boss_levels = [b["level"] for b in site["bosses"] if b["name"] == t.name]
            if t.level is None or not any(
                low <= t.level <= high for low, high in boss_levels
            ):
                return {
                    "status": "unresolved",
                    "reason": "boss_identity_ambiguous",
                    "kills": kills,
                }
            skipped_bosses.add(t.name)
        if uncertain or observed_hud(frame)["in_combat"]:
            return {
                "status": "unresolved",
                "reason": "unreadable_target_or_combat",
                "kills": kills,
            }
        # Two full sweeps, including an upward view for flying targets.
        pitch = -130 if angles == 5 and not pitched else 0
        turn(client, 348, pitch)
        pitched |= bool(pitch)
        moved = background_motion(frame, client.frame())
        if moved is None or moved < 2:
            return {
                "status": "unresolved",
                "reason": "camera_motion_unverified",
                "kills": kills,
            }
        angles += 1
    if pitched:
        turn(client, 0, 130)
    if lost or seen_without_alignment:
        return {
            "status": "unresolved",
            "reason": "defeat_unconfirmed" if lost else "moving_target_unaligned",
            "kills": kills,
        }
    if site.get("cave") and not interior_seen:
        return {
            "status": "unresolved",
            "reason": "cave_interior_unverified",
            "kills": kills,
        }
    status = (
        "cleared" if kills else "boss_skipped" if skipped_bosses else "observed_empty"
    )
    return {"status": status, "kills": kills, "skipped_bosses": sorted(skipped_bosses)}
