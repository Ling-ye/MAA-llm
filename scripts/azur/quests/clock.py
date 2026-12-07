"""Operate the in-game day/night control for a journal objective that requests it."""

import json
import re
import time

from azur_cloud import world
from runner import atomic_json

CLOCK_READER = 5


def requested_window(goal):
    hours = re.search(r"在(\d{1,2})点到(\d{1,2})点继续", goal)
    if hours:
        start, end = map(int, hours.groups())
        if 0 <= start < 24 and 0 <= end <= 24 and start != end:
            return start, end
        return None
    if "清晨" in goal or "早上" in goal:
        return 6, 8
    if "夜晚" in goal:
        return 21, 23
    if "第二天" in goal:
        return 0, 24
    return None


def in_window(hour, window):
    start, end = window
    return start <= hour < end if start < end else hour >= start or hour < end


def tick_matches(goal, window, tick):
    hour, x, _, caption = tick
    if abs(x - 640) > 24 or not in_window(hour, window):
        return False
    return "第二天" not in goal or any(
        day in caption for day in ("次日", "明日", "翌日")
    )


def menu_clock_button(frame):
    import cv2
    import numpy as np

    gray = cv2.resize(np.asarray(frame.convert("L")), (1280, 720))
    # The clock sits in the menu header. Its outer dial remains visible when
    # the world background changes. Only the clock screen enables confirmation.
    circles = cv2.HoughCircles(
        gray[24:80, 404:472],
        cv2.HOUGH_GRADIENT,
        1,
        17,
        param1=100,
        param2=18,
        minRadius=14,
        maxRadius=21,
    )
    if circles is None:
        return None
    buttons = [
        (404 + float(x), 24 + float(y))
        for x, y, _ in circles[0]
        if 24 <= x <= 44 and 17 <= y <= 36
    ]
    return buttons[0] if len(buttons) == 1 else None


def advance_quest_time(client, ocr, directory, goal, already_clock=False):
    import numpy as np
    from azp.vision import mask_uid_image
    from .vision import labels

    window = requested_window(goal)
    log = {"goal": goal, "actions": [], "reader": CLOCK_READER}
    if window is None:
        return log
    receipt = directory / (
        f"quest-clock-{time.strftime('%Y%m%d-%H%M%S')}-{time.time_ns()}.json"
    )

    def sample(label):
        f = client.frame()
        rows = labels(f, (0, 0, 1280, 695), ocr, 1.7)
        path = receipt.with_name(receipt.stem + "-" + label + ".json")
        atomic_json(path, [{"text": t, "at": xy} for t, xy in rows])
        mask_uid_image(f, str(path.with_suffix(".png")))
        print(
            json.dumps(
                {"event": "quest_clock_view", "view": label, "evidence": str(path)}
            ),
            flush=True,
        )
        return f, rows

    def click(x, y):
        client.click((1.5 * x, 1.5 * y))
        time.sleep(0.7)

    def times(rows):
        values = []
        for t, (x, y) in rows:
            m = re.search(r"(?<!\d)([01]?\d|2[0-3])[:：]+([0-5]\d)(?!\d)", t)
            if m:
                values.append((int(m[1]) + int(m[2]) / 60, x, y, t))
        return values

    def menu(rows):
        return (
            sum(
                any(k in t for t, p in rows)
                for k in ("家园中枢", "星临图志", "星源之庭")
            )
            >= 2
        )

    try:
        if already_clock:
            f, rows = sample("tracked-clock")
        else:
            client.wait(world, timeout=10)
            f, rows = sample("tracked-goal")
            if any("前往调整时间" in t for t, _ in rows):
                client.key("v")
            else:
                client.key("esc")
                time.sleep(0.9)
                f, rows = sample("menu")
                if not menu(rows):
                    return log
                button = menu_clock_button(f)
                if button is None:
                    return log
                click(*button)
            log["actions"].append("open_clock")
            time.sleep(1)
            f, rows = sample("opened")
            if not any("拖动调整时间" in t for t, _ in rows):
                return log
        previous_hour = None
        elapsed = 0.0
        target_delta = None
        alternate = False
        last_width = None
        calibration = None
        for index in range(12):
            numeric = times(rows)
            ticks = sorted((p for p in numeric if p[2] > 300), key=lambda p: p[1])
            if not ticks or min(abs(p[1] - 640) for p in ticks) > 24:
                ticks.extend(times(labels(f, (552, 394, 724, 445), ocr, 3)))
                ticks.sort(key=lambda p: p[1])
            if not ticks:
                break
            middle = min(ticks, key=lambda p: abs(p[1] - 640))
            if abs(middle[1] - 640) > 24:
                break
            hour = middle[0]
            if previous_hour is None:
                start = [p[0] for p in numeric if p[2] < 300 and "当前" in p[3]]
                if not start:
                    break
                log["initial_hour"] = start[0]
                lo, hi = window
                if "第二天" not in goal and in_window(start[0], window):
                    log["already_in_window"] = True
                    break
                desired = (lo + ((hi - lo) % 24 or 24) / 2) % 24
                target_delta = (desired - start[0]) % 24
                if "第二天" in goal:
                    target_delta = 24 + desired - start[0]
                if target_delta < 0.1:
                    target_delta = 24
                elapsed = (hour - start[0]) % 24
            else:
                change = (hour - previous_hour + 12) % 24 - 12
                if abs(change) < 0.05 and not alternate:
                    alternate = True
                    right = [
                        p
                        for p in ticks
                        if 1 < (p[0] - hour) % 24 <= 6 and p[1] > middle[1] + 30
                    ]
                    if not right:
                        break
                    tick = max(right, key=lambda p: p[1])
                    click(tick[1], tick[2] - 20)
                    log["actions"].append("select_later_tick")
                    f, rows = sample("tick-" + str(index))
                    continue
                if abs(change) <= 0.05:
                    break
                if last_width is not None:
                    calibration = abs(last_width / change)
                elapsed += change
            if tick_matches(goal, window, middle):
                confirm = [
                    p for t, p in rows if t in ("确认", "确定", "调整", "确认调整")
                ]
                if len(confirm) != 1:
                    break
                click(*confirm[0])
                log["actions"].append("confirm_game_time")
                f, rows = sample("confirmation")
                if not menu(rows) and not world(f):
                    end = time.monotonic() + 12
                    while time.monotonic() < end:
                        time.sleep(0.45)
                        f = client.frame()
                        if world(f):
                            break
                    f, rows = sample("after-transition")
                log.update(selected_hour=hour, advance_hours=round(elapsed, 2))
                break
            spacing = [
                (b[1] - a[1]) / ((b[0] - a[0]) % 24)
                for a, b in zip(ticks, ticks[1:])
                if 0.1 < (b[0] - a[0]) % 24 <= 4
            ]
            if not spacing:
                break
            gap = target_delta - elapsed
            width = min(
                310,
                max(12, (calibration or float(np.median(spacing))) * min(5, abs(gap))),
            ) * (1 if gap >= 0 else -1)
            client.check()
            if not client.backend.drag(
                640 * 1.5,
                (middle[2] - 24) * 1.5,
                (640 - width) * 1.5,
                (middle[2] - 24) * 1.5,
                gw=client.window,
            ):
                break
            log["actions"].append("advance_slider")
            previous_hour = hour
            last_width = width
            time.sleep(0.7)
            f, rows = sample("slider-" + str(index + 1))
    finally:
        atomic_json(receipt, log)
        for _ in range(3):
            f = client.frame()
            if world(f):
                break
            view = labels(f, (0, 0, 1280, 695), ocr, 1.4)
            if not (menu(view) or any("拖动调整时间" in t for t, p in view)):
                break
            client.key("esc")
            time.sleep(1)
    return log
