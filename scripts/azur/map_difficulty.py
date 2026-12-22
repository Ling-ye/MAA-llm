"""Read and change the current map's difficulty using the native selector."""

import re

from azur_cloud import map_title, open_map, words
from azur_navigation import map_fit, select_map

BADGE = (40, 125, 365, 215)
LEVEL_NAME = re.compile(r"[\u4e00-\u9fff]之星[\u4e00-\u9fff]")
LAST_TIER = "恒之星渊"


def mentions_all_maps(text):
    return "全部地图" in text or "所有地图" in text


def badges(rows):
    return [r for r in rows if r["score"] >= 0.7 and LEVEL_NAME.search(r["text"])]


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
        lambda im: selector(im) or len(options(im)) == 1, description="valley level I option"
    )
    card = selector(panel)
    if card:
        seen = set()
        while not first_tier(card[0]):
            title = card[0]
            lower = next_badge(panel, center_x=520)
            if title in seen or not lower or lower[0] != "preview":
                raise RuntimeError("Cannot identify a lower unlocked difficulty")
            seen.add(title)
            client.click(lower[1])
            panel = client.wait(lambda f: (entry := selector(f)) and entry[0] != title,
                                description="previous difficulty card")
            card = selector(panel)
    else:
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
            or mentions_all_maps(text)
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


def text_rows(frame, box):
    return [
        (re.sub(r"\s+", "", r["text"]), r["center"])
        for r in words(frame, box)
        if r["score"] >= 0.70
    ]


def level_name(frame, box):
    names = {
        name
        for row in badges(words(frame, box))
        for name in LEVEL_NAME.findall(row["text"])
    }
    # The moving tier-I map badge reads 星潮 on some frames; the static selector reads 星溯.
    aliases = {"初之星潮":"初之星溯"}
    # Tier IV's glowing selector can turn 河 into 洄. Keep the map badge
    # independent and continue checking the current-tier action and padlock.
    if box == (840, 290, 1090, 410):
        aliases["莹之星洄"] = "莹之星河"
    names = {aliases.get(n,n) for n in names}
    return names.pop() if len(names) == 1 else None


def map_level(frame):
    return level_name(frame, BADGE) if map_title(frame) else None


def selector(frame):
    title = level_name(frame, (840, 290, 1090, 410))
    if title:
        actions = [
            (t, xy)
            for t, xy in text_rows(frame, (710, 775, 1210, 942))
            if t in ("当前地图等级", "启用该难度")
        ]
        if len(actions) == 1:
            action, point = actions[0]
            return title, action, point


def next_badge(frame, *, center_x=1400):
    """The adjacent difficulty circle is either a tier numeral or a padlock."""
    import cv2
    import numpy as np
    from PIL import Image

    gray = np.asarray(frame.convert("L").resize((1920, 1080), Image.Resampling.BICUBIC))
    left_edge = center_x - 68
    region = gray[110:320, left_edge:left_edge+138]
    rings = cv2.HoughCircles(
        region,
        cv2.HOUGH_GRADIENT,
        1.2,
        48,
        param1=90,
        param2=26,
        minRadius=36,
        maxRadius=56,
    )
    centers = (
        []
        if rings is None
        else [
            (left_edge + round(x), 110 + round(y))
            for x, y, _ in rings[0]
            if abs(x - 68) < 12 and 60 < y < 160
        ]
    )
    if len(centers) != 1:
        return None
    x, y = centers[0]
    glyph = (gray[y - 20 : y + 22, x - 19 : x + 20] > 160).astype("uint8")
    contours, hierarchy = cv2.findContours(
        glyph, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE
    )
    for i, c in enumerate(contours):
        left, top, w, h = cv2.boundingRect(c)
        if (
            14 <= w <= 25
            and 21 <= h <= 33
            and abs(left + w / 2 - 19) < 5
            and abs(top + h / 2 - 20) < 7
            and sum(row[3] == i for row in hierarchy[0]) >= 2
        ):
            return "locked", (x, y)
    return "preview", (x, y)


def highest_level(client, atlas, before_apply):
    screen = open_map(client)
    before = map_level(screen)
    if not before or map_fit(atlas, screen) is None:
        raise RuntimeError("Cannot read current Sprout Valley map difficulty")
    # The switch icon is immediately right of the identified difficulty badge.
    client.click((300, 171))
    screen = client.wait(
        lambda f: bool(selector(f)), description="map difficulty selector"
    )
    title, action, button = selector(screen)
    if title != before or action != "当前地图等级":
        raise RuntimeError("Map badge and current difficulty disagree")
    seen = {title}
    while True:
        badge = next_badge(screen)
        if badge is None:
            if title == LAST_TIER:
                break
            # The tier carousel animates horizontally before the next ring settles.
            screen = client.wait(
                lambda f: (s := selector(f)) and s[0] == title and next_badge(f),
                timeout=4,
                description="next difficulty badge",
            )
            badge = next_badge(screen)
            if badge is None:
                raise RuntimeError("Next difficulty is unreadable")
        state, point = badge
        if state == "locked":
            break
        client.click(point)
        screen = client.wait(
            lambda f: (s := selector(f)) and s[0] != title,
            description="next selectable difficulty",
        )
        title, action, button = selector(screen)
        if title in seen:
            raise RuntimeError("Difficulty selector did not advance")
        seen.add(title)
    if action == "启用该难度":
        if mentions_all_maps(
            "".join(t for t, _ in text_rows(screen, (180, 325, 1835, 1010)))
        ):
            raise RuntimeError("Current-map-only difficulty selection is not confirmed")
        before_apply(title)
        client.click(button)
    else:
        client.key("esc")
    # Re-read the map badge after the game applies the setting. A selected
    # carousel card is only a preview, and does not prove the change was saved.
    screen = client.wait(
        lambda f: map_level(f) == title,
        timeout=18,
        description="applied map difficulty",
    )
    if map_fit(atlas, screen) is None:
        raise RuntimeError("Difficulty receipt belongs to a different map")
    return before, title
