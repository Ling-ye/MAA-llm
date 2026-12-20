"""Bounded CloudWeb operations for exploration. No framework imports at module load."""

from contextlib import ExitStack
from dataclasses import dataclass
import datetime as dt
import json
import math
import os
from pathlib import Path
import re
import subprocess
import sys
import time
import uuid

from endfield_atlas import Atlas, BASE, read
from endfield_extras import EXPENSE, explore_prompt
from endfield_explore import (
    CN,
    HELD,
    Journal,
    account_id,
    daily_complete,
    digest,
    handoff_time,
    receipt,
    state_dir,
    stop,
    sweep,
)
from maa_source import PINS, catalog, definition, verify
from project_paths import require_execution, settings
from runner import atomic_json, exclusive_lock, game_day, now


@dataclass
class View:
    world: bool
    combat: bool
    prompts: list
    result: str
    dialog: str
    location: dict
    puzzle: bool = False
    in_map: bool = False
    identity: str = ""

    @property
    def cost(self):
        return bool(EXPENSE.search(self.dialog + "".join(self.prompts)))

    @property
    def danger(self):
        return bool(
            re.search(
                r"登录失效|重新登录|验证码|网络异常|断开连接|掉线|时长不足|继续排队|购买时长|是否退出|用户协议|重新连接|游戏即将结束|连接服务器超时|重试连接",
                self.dialog,
            )
        )

    def intent(self, kind):
        return explore_prompt(kind, self.prompts, self.dialog)


def dialogue_action(story, arrow, choice, speaker, line, overlay):
    if (
        choice
        or overlay
        or EXPENSE.search(speaker + line)
        or re.search(
            r"接取任务|接受任务|接取委托|任务接取|是否接受|是否接取|请选择|交付物品|确认提交|消耗资源",
            speaker + line,
        )
    ):
        return "hold"
    return "next" if story and arrow and speaker and len(line) >= 2 else "wait"


def circuit_stage(title, notice, button):
    match = re.fullmatch(r"源石电路模块([1-9])/([1-9])", re.sub(r"\s+", "", title))
    if not match or match[1] > match[2]:
        return None
    completed = notice == "模块已修复" and button.strip("-—·") == "点击任意处继续"
    return int(match[1]), int(match[2]), completed


def cloud_seconds(text):
    if "正在使用畅玩卡" in text or "畅玩卡生效中" in text:
        return None
    free = re.search(r"免费时长(\d+)分钟", text)
    if not free or int(free[1]) <= 5:
        raise RuntimeError("Cannot verify enough free CloudWeb time")
    return 60 * (int(free[1]) - 5)


def visible_aurylene(frame):
    """Locate a single close white core with a gold halo. Only a movement hint."""
    centre = orb_at_scale(frame)
    if centre is not None:
        return centre
    # A nearby orb fills more pixels. Require two agreeing, independently resized views.
    from PIL import Image
    import numpy as np

    if frame.shape[:2] != (720, 1280):
        return None
    positions = []
    for scale in (0.74, 0.64):
        w, h = round(1280 * scale), round(720 * scale)
        x, y = round(640 * (1 - scale)), round(360 * (1 - scale))
        small = np.zeros_like(frame[:, :, :3])
        small[y : y + h, x : x + w] = np.asarray(Image.fromarray(frame[:, :, :3]).resize((w, h)))
        result = orb_at_scale(small)
        if not result:
            return None
        positions.append((round((result[0] - x) / scale), round((result[1] - y) / scale)))
    if math.dist(*positions) <= 30 and all(480 <= x <= 800 and 145 <= y <= 425 for x, y in positions):
        return positions[0]
    return None


def orb_at_scale(frame):
    import numpy as np

    area = frame[100:550:2, 200:1080:2, :3].astype(np.int16)
    b, g, r = area.transpose(2, 0, 1)
    yellow = (r > 215) & (g > 190) & (r - b > 40) & (g - b > 22)
    white = (r > 243) & (g > 233) & (b > 180)
    if yellow.sum() < 45 or white.sum() < 14:
        return None
    y, x = np.nonzero(white)
    cells, counts = np.unique(np.column_stack((y // 6, x // 6)), axis=0, return_counts=True)
    centre = None
    dy, dx = np.ogrid[-32:33, -32:33]
    radius = dy * dy + dx * dx
    for i in np.argsort(-counts)[:32]:
        if counts[i] < 9:
            break
        cy, cx = cells[i] * 6 + 3
        if min(cx, cy, area.shape[1] - cx, area.shape[0] - cy) < 32:
            continue
        box = np.s_[cy - 32 : cy + 33, cx - 32 : cx + 33]
        ring = yellow[box]
        light = g[box]
        if (
            light[radius < 25].mean() < 225
            or light[radius > 26**2].mean() > 150
            or b[box][radius <= 100].mean() < 155
            or ring[radius > 24**2].mean() > 0.065
            or ring[(radius > 25) & (radius < 15**2)].sum() < 100
        ):
            continue
        if light[:, 0:6].mean(axis=1).max() > 202 and light[:, -6:].mean(axis=1).max() > 202:
            continue
        if any(
            ring[(radius < 20**2) & (radius > 100) & (dx * sx > 0) & (dy * sy > 0)].sum() < 5
            for sx in (-1, 1)
            for sy in (-1, 1)
        ):
            continue
        candidate = (int(cx * 2 + 200), int(cy * 2 + 100))
        if centre and math.dist(candidate, centre) > 55:
            return None
        centre = centre or candidate
    return centre


def crystal_icon(frame):
    """Check for the small white core and separated radial shards around it."""
    import numpy as np

    bright = frame[150:475:2, 255:1010:2, :3].min(axis=2) > 236
    if not 70 <= bright.sum() <= 8500:
        return False
    ys, xs = np.nonzero(bright)
    remaining = set(zip(xs.tolist(), ys.tolist()))
    parts = []
    while remaining:
        pixels = [remaining.pop()]
        for x, y in pixels:
            for point in ((x + 1, y), (x - 1, y), (x, y - 1), (x, y + 1)):
                if point in remaining:
                    remaining.remove(point)
                    pixels.append(point)
        if 9 <= len(pixels) <= 500:
            points = np.asarray(pixels)
            w, h = np.ptp(points, axis=0) + 1
            parts.append((len(pixels), w, h, points.mean(axis=0)))
    for size, w, h, centre in parts:
        if not (4 <= w <= 20 and 0.65 <= w / h <= 1.45 and size >= 12):
            continue
        radii = [
            c - centre
            for n, x, y, c in parts
            if 1.45 * size <= n <= 7 * size
            and max(x, y) >= 1.4 * max(w, h)
            and 1.2 * w < np.linalg.norm(c - centre) < 4.5 * w
        ]
        if any(np.dot(a, b) < 0 for a in radii for b in radii):
            return True
    return False


def gold_chest(frame):
    """Amber corner lamps, white edge highlights and dark panels must share a local window."""
    import numpy as np

    if frame.ndim != 3 or frame.shape[:2] != (720, 1280) or frame.shape[2] < 3:
        return False
    b, g, r = frame[295:690, 135:1100, :3].astype(np.int16).transpose(2, 0, 1)
    amber = (r >= 228) & (g >= 126) & (g <= 238) & (r - b >= 85) & (g - b >= 44)
    metal = (r >= 82) & (r >= g + 14) & (g >= b + 25) & (g >= 52) & (b < 105)
    white = (r > 201) & (g > 201) & (b > 201)
    black = (r < 60) & (g < 60) & (b < 60)
    # Alluvium effects also have gold edges, but their centres have a blue bloom.
    bloom = (b >= 162) & (b > r + 36) & (b >= g + 8)
    if bloom[:, 275:665].sum() > 1400:
        return False

    def counts(mask):
        mask[165:212, 669:] = False
        integral = np.pad(mask, ((1, 0), (1, 0))).cumsum(0, dtype=np.int32).cumsum(1, dtype=np.int32)
        h, w = 120, 180
        return (
            integral[h::12, w::12]
            - integral[:-h:12, w::12]
            - integral[h::12, :-w:12]
            + integral[:-h:12, :-w:12]
        )

    lamps = counts(amber)
    if lamps.max() < 65:
        return False
    edge = counts(white)
    return bool(
        (
            (lamps >= 65)
            & (counts(bloom) < 180)
            & (counts(metal) >= 155)
            & (edge >= 140)
            & (edge < 2500)
            & (counts(black) > 1000)
        ).any()
    )


def chest_stands(box, actual):
    if not actual or actual[0] != box.zone or math.dist(actual[1], box.xy) > 1.3:
        return []
    x, y = box.xy
    dx, dy = actual[1][0] - x, actual[1][1] - y
    # Step along the lid instead of pushing into the centre of the hitbox.
    if abs(dy) >= abs(dx):
        return [(x + side, y - math.copysign(0.1, dy)) for side in (1.85, -1.85)]
    return [(x - math.copysign(0.1, dx), y + side) for side in (1.85, -1.85)]


def blue_chest(frame):
    import numpy as np

    # Slanted blue boxes have bright trim above and below the cyan body.
    b, g, r = frame[260:705, 110:1090, :3].astype(np.int16).transpose(2, 0, 1)
    cyan = (b > 100) & (g > 60) & (b * 10 > g * 11) & (g > r * 2) & (b > r * 2)
    white = (b > 215) & (g > 215) & (r > 215)
    white[160:273, 694:] = False
    body = cyan.sum(axis=0)
    framed = (body > 15) & (white.sum(axis=0) >= 3)
    if framed.sum() < 40:
        return False
    ys, xs = np.nonzero(cyan & framed)
    cx, cy = int(np.median(xs)), int(np.median(ys))
    segment = slice(max(0, cx - 140), cx + 141)
    return (
        cyan[max(0, cy - 65) : cy + 66, segment].sum() > 3000
        and white[max(0, cy - 110) : cy, segment].sum() > 170
        and white[cy : cy + 110, segment].sum() > 170
    )


def stagnant_minimap(samples, frame):
    import numpy as np

    # Ignore the heading arrow and UI outside the circular minimap.
    y, x = np.ogrid[-52:52, -52:52]
    radius = x * x + y * y
    ring = frame[57:161, 57:161, :3][(radius >= 24**2) & (radius <= 50**2)].astype(np.int16)
    samples.append(ring)
    del samples[:-8]
    return len(samples) == 8 and sum(np.abs(old - ring).mean() < 7 for old in samples[:-1]) >= 5


def idle_notice(text):
    return (
        "知道了" in text
        and bool(re.search("长时间未操作|本次游戏已自动结束", text))
        and not re.search("重连|登录失效|账号异常|验证码|排队中", text)
    )


def incident_panel(ocr):
    # The challenge title starts left of the generic OCR crop (x=90 at 720p).
    lines = ocr([12, 155, 275, 118])
    text = "".join(t for t, _ in lines)
    if "暂存能量淤积点" in text and ("击败" in text or "中止挑战" in text):
        return text
    return ""


def navigation_params(zone, path):
    # The preview otherwise uses the last saved zipline account, not necessarily the active one.
    return {"path": [{"action": "ZONE", "zone_id": zone}, *path], "zip": False}


def movement_overrides(node):
    # Native recovery calls this subtask on a blocked path. It may relocate/delete equipment.
    return {
        "ExploreMove": node,
        "MapNavigatorObstacleDevice": {"action": "DoNothing", "next": []},
        "__MapNavigatorObstacleDevice_Interact": {"enabled": False},
        "__MapNavigatorObstacleDevice_DeleteDevice": {"enabled": False},
        "__MapNavigatorObstacleDevice_MoveDevice": {"enabled": False},
        "__MapNavigatorObstacleDevice_MoveAICCore": {"enabled": False},
    }


def route_origin(zone, origin, live, planes):
    # MapNavmeshQuery normalizes the raw tier and retains its floor. Anchor estimates
    # have no live tier and are already expressed in base coordinates.
    located = position(live, planes)
    if located and located[0] == zone and math.dist(located[1], origin) < 0.001:
        return live["mapName"], [float(live["x"]), float(live["y"])]
    return zone, list(origin)


def stand_height(result, p):
    """A collectible can float. A chest or terminal must sit on the local floor."""
    if not isinstance(result, dict) or result.get("ok") is not True:
        return None
    limit = 4.0 if p.kind in {"醚质", "塔晶"} else 1.6
    levels = [
        d["height"]
        for d in result.get("decks", [])
        if d.get("on_surface") is True
        and d.get("thin") is False
        and isinstance(d.get("height"), (float, int))
        and -0.65 <= p.height - d["height"] <= limit
    ]
    return levels[0] if len(levels) == 1 else None


def nearby_stands(p, origin):
    # Probe the near side first, then the diagonals missed by a four-axis search.
    bearing = math.atan2(origin[1] - p.xy[1], origin[0] - p.xy[0])
    yield p.xy
    for i in (0, 1, -1, 2, -2, 3, -3, 4):
        angle = bearing + i * math.pi / 4
        yield (round(p.xy[0] + 1.65 * math.cos(angle), 3), round(p.xy[1] + 1.65 * math.sin(angle), 3))


def flat_approach(result, origin, target, height):
    """Never walk a straight keyboard step across a turn, ledge or layer transition."""
    if not result.get("ok") or result.get("rope_segments") or result.get("zipline_segments"):
        return False
    legs = result.get("diagnostics") or []
    path = legs[0].get("planned_points") if len(legs) == 1 else None
    if (
        not path
        or len(path) < 2
        or any(
            len(q) != 3 or not all(isinstance(x, (float, int)) and math.isfinite(x) for x in q) for q in path
        )
    ):
        return False
    levels = [q[2] for q in path]
    return (
        math.dist(path[0][:2], origin) <= 0.55
        and math.dist(path[-1][:2], target) <= 0.55
        and max(levels) - min(levels) <= 0.65
        and abs(height - levels[-1]) <= 1.6
        and sum(math.dist(x[:2], y[:2]) for x, y in zip(path, path[1:])) <= math.dist(origin, target) + 0.35
    )


def pickup_floor(result, p):
    """The item may float above the reachable floor. Reject different decks."""
    diagnostics = result.get("diagnostics") or []
    if result.get("ok") is not True or not diagnostics:
        return False
    path = diagnostics[-1].get("planned_points") or diagnostics[-1].get("topology_cells") or []
    return bool(
        path
        and len(path[-1]) == 3
        and math.dist(path[-1][:2], p.xy) < 2
        and -0.6 <= p.height - path[-1][2] <= 4
    )


def pickup_step(p, first, second, planes, *, visible=False):
    if p.kind not in {"醚质", "塔晶"} or p.path:
        return None
    return short_step(p.zone, p.xy, first, second, planes, diagonal=visible and p.kind == "醚质")


def short_step(zone, xy, first, second, planes, *, diagonal, minimum=1.05, maximum=2.45, octants=False):
    if first.location.get("mapName") != second.location.get("mapName"):
        return None
    commands = []
    for view in (first, second):
        current = position(view.location, planes)
        heading = view.location.get("camRot") if current else None
        if (
            not view.world
            or view.prompts
            or view.combat
            or view.cost
            or view.in_map
            or view.puzzle
            or view.danger
            or not isinstance(heading, (int, float))
            or not 0 <= heading < 360
            or current[0] != zone
            or re.search("接取|接受任务|提交|获得|已收集|已领取|委托|交付|是否|请选择", view.dialog)
        ):
            return None
        dx, dy = xy[0] - current[1][0], xy[1] - current[1][1]
        distance = math.hypot(dx, dy)
        if not minimum <= distance <= maximum:
            return None
        turn = (math.degrees(math.atan2(dx, -dy)) - heading) % 360
        sector = round(turn / 90)
        if octants and diagonal:
            keys = ("W", "WD", "D", "SD", "S", "SA", "A", "WA")[round(turn / 45) % 8]
        elif abs(turn - sector * 90) > 30:
            if not diagonal:
                return None
            keys = ("WD", "SD", "SA", "WA")[int(turn // 90)]
        else:
            keys = "WDSA"[sector % 4]
        commands.append((keys, distance, current[1]))
    key, distance, xy = commands[1]
    if key != commands[0][0] or math.dist(commands[0][2], xy) > 0.4:
        return None
    return key, min(0.29, distance / (7.5 if octants else 7))


def stuck_warning(v):
    return not (v.world or v.combat or v.in_map or v.cost or v.danger or v.puzzle) and all(
        t in v.dialog for t in ("无法操控", "脱离卡死", "进度丢失", "取消")
    )


def aligned_orb(p, first, second, planes, orb, other):
    # A step can leave the avatar below a ledge. Jump only toward a stable,
    # centred orb, with the camera now facing the marker.
    if p.kind != "醚质" or not orb or not other or math.dist(orb, other) > 28:
        return False
    if not all(560 <= x <= 720 and 180 <= y <= 355 for x, y in (orb, other)):
        return False
    step = pickup_step(p, first, second, planes)
    return bool(step and step[0] == "W" and step[1] <= 0.26)


def vertical_orb(p, first, second, planes, orb, other):
    if p.kind != "醚质" or p.path or not orb or not other or math.dist(orb, other) > 28:
        return False
    if not all(540 <= x <= 740 and 155 <= y <= 350 for x, y in (orb, other)):
        return False
    fixes = []
    for v in (first, second):
        pos = position(v.location, planes)
        if (
            not v.world
            or v.combat
            or v.cost
            or v.danger
            or v.prompts
            or v.in_map
            or v.puzzle
            or not pos
            or pos[0] != p.zone
            or math.dist(pos[1], p.xy) > 1.05
            or re.search("接取|接受任务|提交|获得|是否|请选择", v.dialog)
        ):
            return False
        fixes.append(pos[1])
    return math.dist(*fixes) <= 0.35


def locked_anchor_panel(v, labels, name):
    heading, title, button = labels
    return (
        not (v.world or v.combat or v.danger or v.cost or v.puzzle)
        and name in heading
        and "协议传送点" in title
        and button == "追踪"
        and "与传送点交互后开启传送" in v.dialog
    )


def teleport_panel(view, labels, names):
    heading, title, button = labels
    # 待建设区 is printed on the Hub map, even when only the teleport panel is open.
    expense = EXPENSE.search(view.dialog.replace("待建设区", "") + "".join(view.prompts))
    return (
        not (view.world or view.combat or view.puzzle or expense or view.danger)
        and button == "传送"
        and "协议传送点" in title
        and "远程传输" in view.dialog
        and any(name in title and name in heading for name in names)
    )


def position(info, planes):
    if not isinstance(info, dict) or info.get("status") != 0:
        return None
    name = info.get("mapName", "")
    root = next(
        (
            b
            for b in BASE.values()
            if name == b
            or name.startswith(
                b.removesuffix("_Base") + "_L" if b.endswith("_Base") else b.removesuffix("Base") + "Tier"
            )
        ),
        None,
    )
    if not root or name not in planes:
        return None
    sx, tx, sy, ty = planes[name]
    return root, (float(info["x"]) * sx + tx, float(info["y"]) * sy + ty)


def allowed_failure(root, path, day):
    # Endfield daily reported, no active controller and a terminal, unrelated native failure.
    # Never authorize retry of these tasks or reuse an incomplete transaction.
    data = read(path)
    if (
        data.get("status") != "failed"
        or data.get("game_day") != day
        or data.get("controller") != "CloudWeb"
        or data.get("commit") != PINS["endfield"][2]
        or data.get("step") not in {"environment-monitoring", "dijiang-cabins", "elastic-sell"}
        or data.get("entry")
        != {
            "environment-monitoring": "EnvironmentMonitoringMain",
            "dijiang-cabins": "DijiangRewards",
            "elastic-sell": "AutoSellMain",
        }[data["step"]]
        or path.name != "endfield-cloud-" + day + "-" + data["step"] + ".attempt.json"
        or not daily_complete(root, day)
    ):
        return False
    run = Path(data["run"]).resolve()
    return run.parent == (root / "runs").resolve() and all(
        digest(run / file) == data.get(field + "_sha256")
        for field, file in (("request", "request.json"), ("before", "before.png"), ("after", "after.png"))
    )


def other_work(host, own, launcher=None):
    # A retained AZP window has a separate controller. Its worker still blocks exploration.
    return [
        row
        for row in host
        if row["game"] != "endfield"
        and (row["game"], row.get("name")) != ("azur", "azp-cloud")
        and not (row["game"] == "worker" and row["pid"] in (own, launcher))
    ]


def venv_parent():
    # Windows venv python.exe spawns a second python.exe with the same command line.
    if os.name != "nt" or sys.prefix == sys.base_prefix:
        return None
    parent = os.getppid()
    ps = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    code = (
        "$p=Get-CimInstance Win32_Process -Filter 'ProcessId=" + str(parent) + "'; "
        "$c=Get-CimInstance Win32_Process -Filter 'ProcessId=" + str(os.getpid()) + "'; "
        "if($c.ParentProcessId -eq $p.ProcessId -and $c.CommandLine -eq $p.CommandLine)"
        "{[Console]::Write($p.ExecutablePath)}"
    )
    result = subprocess.check_output(
        [str(ps), "-NoProfile", "-NonInteractive", "-Command", code], text=True, timeout=10
    )
    if result and Path(result).resolve() == Path(sys.executable).resolve():
        return parent
    return None


def preflight(root, locked, *, resuming=False):
    import endfield_cloud as cloud
    from gf2_locked import guest_host_session
    from scheduled_daily import inventories, check_endfield_cloud_launch, endfield_conflicts

    stop(root, resuming=resuming)
    require_execution("endfield")
    allowed = settings()["execution"]["endfield"].get("cloud_launch", {})
    if allowed.get("enabled") is not True or Path(allowed["runtime_root"]).resolve() != root:
        raise RuntimeError("Use the reviewed shared CloudWeb profile")
    session = guest_host_session()
    if locked and session["state"] != "locked":
        raise RuntimeError("Windows is not locked")
    check_endfield_cloud_launch()
    host = inventories()
    if endfield_conflicts(host) or other_work(host, os.getpid(), venv_parent()):
        raise RuntimeError("Another controller or game is active")
    day = game_day()
    batch = root / "state/scheduled-daily" / (day + ".json")
    if batch.exists() and not daily_complete(root, day):
        raise RuntimeError("Daily batch still owns the session")
    for other in cloud.prior_attempts(root, day, "explore"):
        if not allowed_failure(root, other, day):
            raise RuntimeError("Unsettled attempt: " + other.name)
    return session, host


def navigation_overrides(area):
    return {
        "SceneAnyEnterWorld": {"next": ["__ScenePrivateAnyEnterWorldSuccess"]},
        "__ScenePrivateMapTeleportConfirm": {
            "recognition": {
                "type": "And",
                "param": {
                    "all_of": [
                        {"recognition": "OCR", "roi": [0, 0, 270, 67], "expected": [area]},
                        {"recognition": "OCR", "roi": [920, 30, 355, 106], "expected": ["协议传送点"]},
                        {"recognition": "OCR", "roi": [1050, 632, 152, 55], "expected": ["^传送$"]},
                    ],
                    "box_index": 2,
                },
            },
            "pre_wait_freezes": 0,
            "max_hit": 1,
        },
        "__ScenePrivateMapOtherAreaEnterMapOverview": {
            "recognition": {"type": "OCR", "param": {"roi": [1010, 610, 260, 100], "expected": ["地区总览"]}},
            "action": "Click",
            "post_delay": 1100,
        },
    }


# Retained RDP WebView2 can present a stale video texture under live overlay counters.
# Mirror only the official stream in place, below the portal UI, with no input handling.
VIDEO_MIRROR = r"""(() => {
  if (window.top !== window || location.origin !== 'https://endfield.hypergryph.com' || !/^\/cloud\/?$/.test(location.pathname)) return;
  let mirror, ctx, last = -1;
  setInterval(() => {
    const video = document.querySelector('video#WelinkGameVideo, #game-video video');
    if (!video || video.paused || video.readyState < 2 || !video.offsetWidth || !video.videoWidth || video.hidden) {
        if (mirror) mirror.hidden = true;
        return;
    }
    if (!mirror || mirror.previousElementSibling !== video) {
        if (mirror) mirror.remove();
        mirror = document.createElement('canvas');
        mirror.setAttribute('aria-hidden','true');
        mirror.width=1280; mirror.height=720;
        mirror.style.cssText = 'position:absolute;pointer-events:none;background:transparent';
        video.after(mirror);
        ctx=mirror.getContext('2d',{willReadFrequently:true});
    }
    const r=video.getBoundingClientRect();
    if (Math.abs(r.width/r.height-16/9)>.025 || getComputedStyle(video).visibility==='hidden') { mirror.hidden=true; return; }
    if (video.currentTime===last) return;
    Object.assign(mirror.style,{left:video.offsetLeft+'px',top:video.offsetTop+'px',width:video.offsetWidth+'px',height:video.offsetHeight+'px',zIndex:getComputedStyle(video).zIndex});
    ctx.drawImage(video,0,0,1280,720);
    mirror.hidden=false;
    last=video.currentTime;
  }, 75);
})();"""


class Cloud:
    def __init__(self, root, src, atlas, stack, session, locked):
        import endfield_cloud as cloud
        from maa.toolkit import Toolkit

        self.cloud = cloud
        self.root, self.src, self.atlas = root, src, atlas
        self.session, self.locked = session, locked
        self.run = root / "runs" / ("endfield-explore-" + uuid.uuid4().hex)
        self.run.mkdir(parents=True)
        self.expiry = None
        self.trace = stack.enter_context((self.run / "events.jsonl").open("x", encoding="utf8"))
        self.frame = None
        self.expected = None
        self.owner = ""
        self.last_change = time.monotonic()
        self.last_hash = None
        self.current = None
        self.locked_anchors = set()
        self.landing = None
        interact = definition(src / "assets/resource/pipeline/MapNavigator/Interact.json")
        self.rope_text = interact["MapNavigatorRopeUseText"]["recognition"]["param"]["expected"]
        from endfield_explore import landing_history

        self.landings = landing_history(root, atlas.targets.values())
        self.event("landing_history", anchors=len(self.landings))
        Toolkit.init_option(str(root / "cache/endfield-cloud"))
        existing = cloud.window(src, optional=True)
        if not existing:
            from scheduled_daily import inventories

            if any(r["name"] == "maaend-cloud" for r in inventories()):
                raise RuntimeError("A different CloudShell is active")
            stop(root)
            args = [str(cloud.shell_exe(src)), "--user-data-dir", str(root / "cache/endfield-cloud/WebView2")]
            # WebView2 loads document scripts only at launch. RDP may disconnect later.
            render = self.run / "video-mirror.js"
            render.write_text(VIDEO_MIRROR, encoding="utf8")
            args.extend(["--inject", str(render)])
            from launch_memory import before_launch
            before_launch(root, "endfield")
            proc = subprocess.Popen(args, cwd=src / "install")
            self.event("requested", pid=proc.pid)
        self.expected = cloud.wait_launch_frame(root, src)
        if not existing and self.expected[1] != proc.pid:
            raise RuntimeError("CloudShell PID changed on launch")
        self.event("window", pid=self.expected[1])
        self.check()
        self.ctl, self.res, self.tasker = cloud.bind_source_tasker(
            src,
            root,
            self.run,
            catalog("endfield")["controller"],
            stack,
            expected_window=self.expected,
            agent_timeout=180000,
        )
        # The actual client can be 1024x576 under Windows DPI virtualization.
        # Have the controller normalize coordinates for both screenshots and input.
        if not self.ctl.set_screenshot_target_short_side(720):
            raise RuntimeError("CloudWeb cannot establish 720p input coordinates")
        self.register_reader()

    def event(self, action, **fields):
        self.trace.write(
            json.dumps(
                dict(time=now(), action=action, session=self.session["state"], **fields), ensure_ascii=False
            )
            + "\n"
        )
        self.trace.flush()

    def check(self):
        from gf2_locked import guest_host_session

        stop(self.root)
        state = guest_host_session()
        if state["id"] != self.session["id"] or (self.locked and state["state"] != "locked"):
            raise RuntimeError("Windows session changed during operation")
        self.session = state
        if self.expected:
            hwnd, pid = self.expected
            if self.cloud.window_pid(hwnd) != pid:
                raise RuntimeError("CloudShell changed")
        if self.expiry and time.monotonic() >= self.expiry:
            raise RuntimeError("Free time reserve reached")

    def wait(self, job, timeout, *, watch_motion=None):
        deadline = time.monotonic() + timeout
        samples = []
        next_check = time.monotonic() + 4
        prior = self.session["state"]
        while not job.done:
            self.check()
            if watch_motion and (prior != self.session["state"] or time.monotonic() >= next_check):
                prior = self.session["state"]
                self.snap()
                if watch_motion == "ExploreMove" and stagnant_minimap(samples, self.frame):
                    self.save("stalled-minimap")
                    raise RuntimeError("Movement has no minimap progress")
                next_check = time.monotonic() + 4
            if time.monotonic() >= deadline:
                raise RuntimeError("Bounded CloudWeb job timed out")
            time.sleep(0.12)
        return job.succeeded

    def release_keys(self):
        if self.cloud.window_pid(self.expected[0]) != self.expected[1]:
            return
        for key in (87, 65, 83, 68, 16, 32):
            self.ctl.post_key_up(key)
        self.ctl.post_touch_up(0)

    def task(self, entry, override=None, timeout=45):
        self.check()
        if self.expiry and entry != "ExploreRead" and time.monotonic() + timeout >= self.expiry:
            raise RuntimeError("Not enough free time for the next operation")
        self.event("task", entry=entry)
        job = self.tasker.post_task(entry, override or {})
        try:
            ok = self.wait(
                job, timeout, watch_motion=entry if entry in ("ExploreMove", "AutoFight") else None
            )
        finally:
            if not job.done:
                self.tasker.post_stop().wait()
                if entry == "ExploreMove" or entry == "AutoFight":
                    self.release_keys()
        self.event("terminal", entry=entry, ok=ok)
        return ok

    def snap(self):
        import numpy as np

        self.check()
        if not self.wait(self.ctl.post_screencap(), 8):
            raise RuntimeError("CloudWeb frame failed")
        frame = self.ctl.cached_image
        if frame is None or frame.shape[:2] != (720, 1280) or np.ptp(frame[:, :, :3]) < 12:
            raise RuntimeError("Unusable CloudWeb frame")
        from hashlib import sha256

        # The cloud latency indicator can keep blinking over a frozen game stream.
        fingerprint = sha256(frame[96:623:4, 250:1010:4, :3].tobytes()).digest()
        if fingerprint != self.last_hash:
            self.last_hash = fingerprint
            self.last_change = time.monotonic()
        elif time.monotonic() - self.last_change > 15 and getattr(self, "mode", None) != "portal":
            raise RuntimeError("No confirmed frame progress")
        self.frame = frame.copy()

    def save(self, name, *, crop=False):
        from PIL import Image

        path = self.run / (name + "-" + uuid.uuid4().hex + ".png")
        image = Image.fromarray(self.frame[:, :, :3][:, :, ::-1])
        if crop:
            image = image.crop((245, 105, 1060, 605))
        image.save(path)
        return path

    def register_reader(self):
        from maa.custom_action import CustomAction

        parent = self

        class Reader(CustomAction):
            def run(self, context, argv):
                try:
                    parent.answer = parent.scan(context)
                    return True
                except Exception as exc:
                    parent.error = exc
                    return False

        self.reader = Reader()
        if not self.res.register_custom_action("ExploreRead", self.reader):
            raise RuntimeError("Cannot register exploration recognizer")

    def scan(self, context):
        def recognize(node, params=None):
            r = context.run_recognition(node, self.frame, {node: params} if params else {})
            return r if r and r.hit else None

        def ocr(roi):
            r = recognize("ExploreOCR", {"recognition": "OCR", "roi": roi, "expected": [".+"]})

            def coordinates(box):
                return (box.x, box.y) if hasattr(box, "x") else (box[0], box[1])

            return [(re.sub(r"\s+", "", v.text), coordinates(v.box)) for v in r.filtered_results] if r else []

        if self.mode == "scan-ready":
            return bool(recognize("InWorld") and recognize("AutoMissionScanModeButton"))
        if self.mode == "route":
            r = recognize(
                "ExploreRoute",
                {
                    "recognition": "Custom",
                    "custom_recognition": "MapNavmeshQuery",
                    "custom_recognition_param": self.route_query,
                },
            )
            if not r:
                return {}
            result = r.best_result.detail
            return json.loads(result) if isinstance(result, (str, bytes)) else result
        if self.mode == "loot":
            import numpy as np
            from PIL import Image

            crop = Image.fromarray(self.frame[368:579, :318, :3]).resize((954, 633))
            zoom = np.zeros_like(self.frame[:, :, :3])
            zoom[:633, :954] = np.asarray(crop)
            key = "ExploreLoot"
            r = context.run_recognition(
                key, zoom, {key: {"recognition": "OCR", "roi": [0, 0, 954, 633], "expected": [".+"]}}
            )
            return "|".join(re.sub(r"\s+", "", x.text) for x in r.filtered_results) if r and r.hit else ""
        if self.mode == "chest-icon":
            return bool(recognize("MapNavigatorInteractScan"))
        if self.mode == "circuit":
            import numpy as np
            from PIL import Image, ImageOps

            # The counter is dimmed by the module completion overlay.
            band = Image.fromarray(self.frame[8:58, 470:810, :3]).convert("L")
            panel = np.zeros_like(self.frame[:, :, :3])
            panel[:150, :1020] = np.asarray(ImageOps.autocontrast(band.resize((1020, 150))))[:, :, None]
            key = "ExploreModule"
            r = context.run_recognition(
                key, panel, {key: {"recognition": "OCR", "roi": [0, 0, 1020, 150], "expected": [".+"]}}
            )
            title = "".join(x.text for x in r.filtered_results) if r and r.hit else ""
            notice = "".join(s for s, _ in ocr([554, 350, 172, 49]))
            button = "".join(s for s, _ in ocr([480, 550, 320, 62]))
            return circuit_stage(title, notice, button) or ()
        if self.mode == "dialogue":
            # Use recognition only. The upstream AutoSkip task can also choose branches.
            story = bool(recognize("RealTimeAutoSkip"))
            choice = bool(recognize("RealTimeAutoSkipChoose"))
            arrow = bool(recognize("RealTimeAutoSkipNext"))
            speaker = "".join(t for t, _ in ocr([315, 565, 650, 50]))
            line = "".join(t for t, _ in ocr([130, 615, 1020, 74]))
            overlay = [
                t
                for t, _ in ocr([145, 115, 1125, 450])
                if re.search(r"[\u4e00-\u9fff]{2,}|[A-Za-z]{4,}|[0-9]+[/×]", t)
            ]
            return (
                dialogue_action(story, arrow, choice, speaker, line, overlay),
                speaker,
                line,
                story,
                arrow,
                choice,
                bool(overlay),
            )
        if self.mode == "capacity":
            from PIL import Image, ImageOps
            import numpy as np

            panel = np.zeros_like(self.frame[:, :, :3])
            area = Image.fromarray(self.frame[174:209, 755:899, :3]).convert("L")
            enlarged = ImageOps.autocontrast(area.resize((576, 140)))
            panel[:140, :576] = np.asarray(enlarged)[:, :, None]
            key = "ExploreCapacity"
            r = context.run_recognition(
                key, panel, {key: {"recognition": "OCR", "roi": [0, 0, 576, 140], "expected": [".+"]}}
            )
            return "".join(re.sub(r"\s+", "", x.text) for x in r.filtered_results) if r and r.hit else ""
        if self.mode == "bag":
            return "|".join(t for t, _ in ocr([138, 105, 1018, 455]))
        if self.mode == "teleport":
            return [
                "".join(t for t, _ in ocr(r))
                for r in ([0, 0, 260, 60], [935, 35, 330, 90], [1050, 632, 152, 55])
            ]
        if self.mode == "portal":
            return "".join(t for t, _ in ocr([380, 150, 900, 540]))
        if self.mode == "progress":
            from endfield_explore import expected_counts, read_counters
            import numpy as np
            from PIL import Image

            area = self.progress_area
            rows = [t for t in self.atlas.areas[area] if t.zone == self.progress_zone]
            count = len(expected_counts(rows))
            panel = np.zeros_like(self.frame[:, :, :3])

            def place(x, y, w, h, top, scale):
                part = Image.fromarray(self.frame[y : y + h, x : x + w, :3]).resize((w * scale, h * scale))
                panel[top : top + h * scale, : w * scale] = np.asarray(part)

            place(26, 14, 175, 29, 0, 4)
            # At 720p the counters are only ~11px tall, centred as a group at x=742.
            for i in range(count):
                centre = round(742 + (i - (count - 1) / 2) * 52.5)
                place(centre - 26, 667, 52, 21, 119 + 100 * i, 4)
            # The live map places dim street names immediately behind these counters.
            # Remove their low-contrast strokes before recognizing the white lettering.
            level = np.min(panel, axis=2).astype(np.int16)
            panel[:] = np.clip((level - 96) * 3, 0, 255)[:, :, None]
            key = "ExploreCounters"
            hits = context.run_recognition(
                key, panel, {key: {"recognition": "OCR", "roi": [0, 0, 820, 720], "expected": [".+"]}}
            )
            heading = ""
            values = [""] * count
            for hit in hits.filtered_results if hits and hits.hit else []:
                y = hit.box.y if hasattr(hit.box, "y") else hit.box[1]
                text = re.sub(r"\s+", "", hit.text)
                if y < 100:
                    heading += text
                elif 0 <= y // 100 - 1 < count:
                    values[y // 100 - 1] += text
            counters = read_counters(rows, values)
            self.event(
                "map_counts",
                area=area,
                zone=self.progress_zone,
                values=[v if re.fullmatch(r"[0-9/]{1,7}", v) else "?" for v in values],
                matched=bool(counters),
            )
            return heading, counters
        world = bool(recognize("InWorld"))
        in_map = bool(recognize("InMapAny")) if not world else False
        loc = {}
        if world:
            result = recognize(
                "ExploreLocate", {"recognition": "Custom", "custom_recognition": "MapLocateRecognition"}
            )
            if result:
                data = result.best_result.detail
                loc = json.loads(data) if isinstance(data, str) else data
        uid = "".join(t for t, _ in ocr([0, 688, 215, 32])) if world else ""
        if world and self.owner:
            try:
                matched = account_id(uid) == self.owner
            except ValueError:
                matched = False
            if not matched:
                # Tiny UID digits on bright scenery merge with the ground. Re-read a larger crop.
                import numpy as np
                from PIL import Image

                crop = Image.fromarray(self.frame[690:718, 4:180, :3]).resize((704, 112))
                zoom = np.zeros_like(self.frame[:, :, :3])
                zoom[:112, :704] = np.asarray(crop)
                r = context.run_recognition(
                    "ExploreUID",
                    zoom,
                    {"ExploreUID": {"recognition": "OCR", "roi": [0, 0, 704, 112], "expected": [".+"]}},
                )
                if r and r.hit:
                    uid = "".join(x.text for x in r.filtered_results)
                try:
                    matched = account_id(uid) == self.owner
                except ValueError:
                    matched = False
                if not matched:
                    # Read each scaled copy separately. Never splice digits across observations.
                    from PIL import ImageOps

                    raw = self.frame[691:718, :176, :3]
                    zoom.fill(0)
                    for row, data in enumerate((raw, np.min(raw, axis=2), raw[:, :, 0])):
                        for col, scale in enumerate((2, 3)):
                            sample = Image.fromarray(data).resize(
                                (176 * scale, 27 * scale), Image.Resampling.LANCZOS
                            )
                            if row:
                                sample = ImageOps.autocontrast(sample)
                            x, y = 18 + col * 460, 14 + row * 165
                            zoom[y : y + 27 * scale, x : x + 176 * scale] = np.asarray(sample.convert("RGB"))
                    r = context.run_recognition(
                        "ExploreUID",
                        zoom,
                        {"ExploreUID": {"recognition": "OCR", "roi": [0, 0, 1040, 474], "expected": [".+"]}},
                    )
                    for hit in r.filtered_results if r and r.hit else ():
                        try:
                            if account_id(hit.text) == self.owner:
                                uid = hit.text
                                break
                        except ValueError:
                            continue
            try:
                matched = account_id(uid) == self.owner
            except ValueError:
                matched = False
            if not matched:
                uid = self.tight_identity(context) or uid
        lines = ocr([90, 65, 1180, 615])
        prompts = []
        for text, (x, y) in lines:
            if 850 <= x <= 950 and 410 <= y <= 542 and text not in ("F", "G", "E"):
                prompts.append(re.sub(r"^(?:\[F\]|F)", "", text))
        dialog = "".join(t for t, _ in lines)
        results = "".join(t for t, (x, y) in lines if x < 850 or y < 410)
        combat = bool(recognize("AutoFight")) if not in_map and self.owner else False
        if combat and "暂存能量淤积点" not in dialog:
            dialog += incident_panel(ocr)
        puzzle = (
            bool(recognize("PuzzleSolverOnSceneMain") or recognize("PuzzleSolverOnScenePrepare"))
            if not world
            else False
        )
        return View(world, combat, prompts, results, dialog, loc or {}, puzzle, in_map, uid)

    def tight_identity(self, context):
        # Fine white glyphs over bright textured floors are often missed by the text detector.
        import numpy as np
        from PIL import Image, ImageFilter, ImageOps

        gray = Image.fromarray(self.frame[696:711, 6:119, :3]).convert("L")
        background = gray.filter(ImageFilter.GaussianBlur(1.5))
        detail = np.asarray(gray).astype(int) - np.asarray(background).astype(int)
        high = Image.fromarray(np.clip(detail * 3 + 92, 0, 255).astype("uint8"))
        panel = np.zeros_like(self.frame[:, :, :3])
        for crop in (ImageOps.invert(high), high):
            panel[:60, :452] = np.asarray(crop.resize((452, 60), Image.Resampling.LANCZOS))[:, :, None]
            key = "ExploreUID"
            result = context.run_recognition(
                key,
                panel,
                {key: {"recognition": "OCR", "only_rec": True, "roi": [0, 0, 452, 60], "expected": [".+"]}},
            )
            if result and result.hit:
                value = "".join(x.text for x in result.filtered_results)
                try:
                    if account_id(value) == self.owner:
                        return value
                except ValueError:
                    pass
        return ""

    def observe(self, mode="scene", *, snapshot=True):
        self.mode, self.answer, self.error = mode, None, None
        if snapshot:
            self.snap()
        success = self.task(
            "ExploreRead",
            {
                "ExploreRead": {
                    "action": "Custom",
                    "custom_action": "ExploreRead",
                    "pre_delay": 0,
                    "post_delay": 0,
                }
            },
            30,
        )
        if self.error:
            raise self.error
        if not success or self.answer is None:
            raise RuntimeError("Exploration frame analysis failed")
        return self.answer

    def inspect(self, p=None):
        scene = self.observe()
        if scene.danger:
            raise RuntimeError("Unexpected dialog or cloud disconnect")
        if self.owner and scene.world and not scene.combat:

            def matches(s):
                try:
                    return s.world and not s.danger and not s.combat and account_id(s.identity) == self.owner
                except ValueError:
                    return False

            if not matches(scene):
                for _ in range(6):
                    time.sleep(0.4)
                    scene = self.observe()
                    if matches(scene) and matches(fresh := self.observe()):
                        scene = fresh
                        break
                else:
                    raise RuntimeError("Account identity not confirmed")
        self.event(
            "scene",
            world=scene.world,
            combat=scene.combat,
            in_map=scene.in_map,
            point=p.key if p else None,
            prompts=len(scene.prompts),
            expected=bool(p and scene.intent(p.kind) == "interact"),
            position=position(scene.location, self.atlas.planes),
        )
        self.current = scene
        return scene

    def enter(self, book):
        self.book = book
        portal = None
        checked_panel = False
        for _ in range(15):
            text = self.observe("portal")
            if re.search("长时间未操作|本次游戏已自动|登录认证已失效|请重新登录|登录失效", text):
                self.save("session-ended")
                raise RuntimeError("Previous CloudWeb session ended; inspect before another launch")
            if re.search("连接服务器超时|重试连接|断开连接|时长不足|重新登录|验证码", text):
                raise RuntimeError("Cloud session unavailable; no retry or purchase")
            if re.search("预计等待时间|正在加速排队|处于快速队列|排队中", text):
                raise RuntimeError("Existing queue belongs to another launch; keep it intact")
            if "开始游戏" in text:
                portal = self.save("portal")
                seconds = cloud_seconds(text)
                if seconds:
                    self.expiry = time.monotonic() + seconds
                break
            if "验证码" in text or "密码登录" in text:
                raise RuntimeError("Official sign-in required")
            v = self.inspect()
            if not checked_panel and not v.world and "远程传输" in v.dialog:
                session = book.data.get("session", {})
                if (
                    session.get("pid") != self.expected[1]
                    or session.get("hwnd") != int(self.expected[0])
                    or not session.get("pass")
                    or not book.data.get("account")
                ):
                    raise RuntimeError("Unrecognized map session")
                checked_panel = True
                self.owner = book.data["account"]
                if not self.return_from_teleport(v):
                    raise RuntimeError("Map panel not confirmed, keep current window")
                v = self.inspect()
            if v.world:
                session = book.data.get("session", {})
                if (
                    session.get("pid") != self.expected[1]
                    or session.get("hwnd") != int(self.expected[0])
                    or not session.get("pass")
                ):
                    raise RuntimeError("Existing stream lacks a verified time allowance")
                break
            time.sleep(1)
        else:
            raise RuntimeError("No verified free portal or known game world")
        if portal:
            override = self.cloud.free_cloud_start(self.src)
            from endfield_queue import configure_login

            configure_login(
                override,
                self.cloud.definition(self.src / "assets/resource/pipeline/SceneManager/SceneLogin.json"),
            )
            start = "__ScenePrivateCloudWebStartGame"
            if not self.task(start, {start: {**override[start], "max_hit": 1, "timeout": 4000}}, 10):
                raise RuntimeError("Cloud start not verified; do not repeat")
            self.wait_queue()
            override["SceneAnyEnterWorld"] = {
                "timeout": 140000,
                "next": [
                    "__ScenePrivateAnyEnterWorldSuccess",
                    "[JumpBack]__ScenePrivateLogin",
                    "[JumpBack]__ScenePrivateLoginMonthlyPassConfirm",
                    "[JumpBack]SceneWaitLoadingExit",
                    "[JumpBack]__ScenePrivateWhiteScreen1",
                ],
            }
            override["__ScenePrivateLoginAgreementUpdate"] = {"enabled": False}
            override["__ScenePrivateCloseErrorDialog"] = {"enabled": False}
            if not self.task("SceneAnyEnterWorld", override, 210):
                self.snap()
                self.save("login-failed")
                raise RuntimeError("Official login or entry did not complete")
        self.snap()
        self.save("home")
        self.owner = book.data.get("account", "")
        first, second = self.inspect(), self.inspect()
        if not first.world or not second.world or second.combat or first.combat:
            raise RuntimeError("Expected an idle overworld")
        identity = account_id(first.identity)
        if identity != account_id(second.identity):
            raise RuntimeError("UID OCR not stable")
        if first.combat or second.combat or first.cost or second.cost:
            raise RuntimeError("Hold the current world scene")
        self.owner = identity
        if not self.safe_world():
            raise RuntimeError("Overworld idle state not confirmed")
        self.require_motion()
        book.bind(identity)
        book.data["session"] = {
            "pid": self.expected[1],
            "pass": self.expiry is None,
            "hwnd": int(self.expected[0]),
            "time": now(),
        }
        book.save()

    def wait_queue(self):
        """A queue is an observation state. Never submit Start Game a second time."""
        from endfield_queue import LaunchWatch, QUEUE, STARTING

        watch = LaunchWatch(time.monotonic())
        missing = 0
        while missing < 2:
            self.check()
            time.sleep(2)
            text = self.observe("portal")
            if re.search(
                "超时|重试连接|断开连接|时长不足|验证码|重新登录|登录失效|登录认证已失效|长时间未操作|本次游戏已自动",
                text,
            ):
                self.save("queue-blocked")
                raise RuntimeError("Stream unavailable; original attempt retained")
            if re.search("排队中|预计等待时间|处于快速队列|正在加速排队|正在检测网络|游戏启动中", text):
                missing = 0
                watch.observe(
                    STARTING if re.search("正在检测网络|游戏启动中", text) else QUEUE, time.monotonic()
                )
                watch.check(time.monotonic())
                self.event("queue", phase=watch.phase)
                if handoff_time(dt.datetime.now(CN)):
                    raise RuntimeError("Cloud queue overlaps daily handoff; no repeat start")
            else:
                missing += 1

    def advance_lines(self):
        """Explicitly supervised only. Wait for two stable observations per line."""
        previous = None
        waiting = 0
        count = 0
        while waiting < 10:
            info = self.observe("dialogue")
            decision, speaker, line, story, arrow, choice, overlay = info
            self.event(
                "dialogue", decision=decision, story=story, arrow=arrow, choice=choice, overlay=overlay
            )
            if not story and not arrow and not choice and self.inspect().world:
                return "world", count
            if decision == "hold":
                if choice or not story:
                    break
                time.sleep(0.8)
                if self.observe("dialogue")[0] == "hold":
                    break
                waiting += 1
                continue
            if decision != "next" or previous == (speaker, line):
                waiting += 1
                time.sleep(0.7)
                continue
            time.sleep(0.25)
            confirm = self.observe("dialogue")
            if confirm[0] != "next" or confirm[1] != speaker or confirm[2][:4] != line[:4]:
                waiting += 1
                continue
            self.save("line")
            self.check()
            if not self.wait(self.ctl.post_click(640, 705), 4):
                raise RuntimeError("Dialogue input unconfirmed")
            count += 1
            previous = (speaker, line)
            self.event("next_line", count=count)
            waiting = 0
            time.sleep(0.9)
        self.save("dialogue-hold")
        return "hold", count

    def cancel_stuck(self, view):
        if not stuck_warning(view) or not stuck_warning(self.observe()):
            return False
        self.save("stuck")
        key = "CancelStuck"
        if not self.task(
            key,
            {
                key: {
                    "recognition": "OCR",
                    "roi": [430, 432, 186, 67],
                    "expected": ["^取消$"],
                    "action": "Click",
                    "max_hit": 1,
                    "timeout": 1500,
                }
            },
            5,
        ):
            return False
        for _ in range(6):
            time.sleep(1)
            if self.safe_world():
                self.save("cancelled")
                return True
        return False

    def safe_world(self):
        v = self.inspect()
        return v.world and not (v.danger or v.combat or v.cost or v.in_map or v.puzzle)

    def require_motion(self):
        import numpy as np

        self.snap()
        first = self.frame[96:623:3, 250:1010:3, :3].astype(int)
        for _ in range(5):
            time.sleep(0.55)
            self.snap()
            change = np.abs(self.frame[96:623:3, 250:1010:3, :3] - first)
            if np.count_nonzero(change > 6) > 120:
                return
        self.save("stalled")
        raise RuntimeError("No fresh game content; pause before further input")

    def map_progress(self, area, book, phase):
        if not self.safe_world():
            return False
        location = position(self.current.location, self.atlas.planes)
        zones = {p.zone for p in self.atlas.areas[area]}
        self.progress_zone = location[0] if location else next(iter(zones)) if len(zones) == 1 else None
        if not self.task(
            "SceneEnterMapAny", {"SceneAnyEnterWorld": {"next": ["__ScenePrivateAnyEnterWorldSuccess"]}}, 18
        ):
            return False
        view = self.inspect()
        if not view.in_map:
            return False
        self.progress_area = area
        heading, labels = self.observe("progress")
        image = self.save("map-" + phase)
        name = self.atlas.names[area]
        summary = book.data["areas"].setdefault(area, {})
        # Keep unassigned readings for review, never attribute a neighboring panel to this area.
        confirmed = name in heading
        summary[phase] = {
            "image": str(image.relative_to(self.root)),
            "sha256": digest(image),
            "zone": self.progress_zone,
            "area_confirmed": confirmed,
            "progress": labels if confirmed else [],
        }
        if phase == "after" and self.progress_zone in zones and len(zones) > 1:
            summary.setdefault("zones", {})[self.progress_zone] = summary[phase]
        book.save()
        return self.leave_map()

    def leave_map(self):
        if not self.inspect().in_map:
            return False
        self.check()
        if not self.wait(self.ctl.post_click_key(27), 5):
            return False
        time.sleep(0.85)
        return self.safe_world()

    def indoor(self, a):
        # TeleportAnchor has no native unlock threshold. MapFind can select the icon,
        # but the destination and exact free teleport control must be verified separately.
        name = self.atlas.names[a.area]
        region = {"WL_2": "WulingCity", "WL_4": "MarkerStone", "WL_16": "SisPainting"}[a.area]
        entry = "SceneEnterMapWuling" + region
        overrides = navigation_overrides(name)
        if a.area == "WL_16":
            overrides.update(
                {
                    "__ScenePrivateMapAnyEnterMap_region02_map02_lv010_Success": {
                        "recognition": "And",
                        "all_of": [
                            "InMapAny",
                            {"recognition": "OCR", "roi": [0, 0, 300, 85], "expected": [name]},
                        ],
                    },
                    "__ScenePrivateMapOverviewWulingRecognizeEnterMapWulingSisPainting": {
                        "recognition": {
                            "type": "OCR",
                            "param": {"roi": [0, 0, 1280, 720], "expected": [name]},
                        }
                    },
                    "__ScenePrivateMapOverview_region02_EnterMap_map02_lv010": {"enabled": False},
                }
            )
        if not self.task(entry, overrides, 55):
            return False
        guard = {
            "recognition": "And",
            "all_of": ["InMapAny", {"recognition": "OCR", "roi": [0, 0, 360, 95], "expected": [name]}],
            "timeout": 2500,
        }
        if not self.task("ExploreIndoorLabel", {"ExploreIndoorLabel": guard}, 6):
            return False
        if not self.task(
            "ExploreIndoorAnchor",
            {
                "ExploreIndoorAnchor": {
                    "recognition": "Custom",
                    "custom_recognition": "MapFind",
                    "custom_recognition_param": {
                        "zone": a.zone.removesuffix("Base"),
                        "icon": "TeleportAnchor",
                        "at": list(a.xy),
                        "max_attempts": 2,
                    },
                    "action": "Click",
                    "timeout": 4000,
                    "post_delay": 950,
                    "max_hit": 1,
                    "next": [],
                }
            },
            30,
        ):
            return False
        for _ in range(2):
            v = self.inspect()
            if not teleport_panel(v, self.observe("teleport", snapshot=False), [name]):
                return False
        self.save("indoor-confirmed")
        return self.task("__ScenePrivateMapTeleportConfirm", navigation_overrides(name), 65)

    def arrived(self, p, v):
        actual = position(v.location, self.atlas.planes)
        return bool(v.world and actual and actual[0] == p.zone and math.dist(actual[1], p.xy) <= 7)

    def current_position(self):
        return position(self.current.location, self.atlas.planes)

    def approach_pickup(self, p, v, *, orb=None):
        if not pickup_step(p, v, v, self.atlas.planes, visible=orb is not None):
            return v
        second = self.inspect(p)
        if orb is not None:
            other = visible_aurylene(self.frame)
            if not other or math.dist(orb, other) > 28:
                return second
        step = pickup_step(p, v, second, self.atlas.planes, visible=orb is not None)
        if not step:
            return second
        return self.take_step(p, step)

    def take_step(self, p, step):
        keys, duration = step
        self.check()
        self.event("approach_pickup", point=p.key, key=keys, duration=duration)
        held = []
        try:
            jobs = []
            for key in keys:
                held.append(ord(key))
                jobs.append(self.ctl.post_key_down(ord(key)))
            if not all(self.wait(job, 4) for job in jobs):
                raise RuntimeError("Pickup movement not confirmed")
            time.sleep(duration)
        finally:
            releases = [self.ctl.post_key_up(code) for code in reversed(held)]
            for job in releases:
                job.wait()
        time.sleep(0.55)
        return self.inspect(p)

    def approach_visible_orb(self, p, v, orb):
        v = self.approach_pickup(p, v, orb=orb)
        if not self.arrived(p, v) or v.cost or v.combat or v.prompts or "获得" in v.dialog:
            return v
        aligned = visible_aurylene(self.frame)
        vertical = vertical_orb(p, v, v, self.atlas.planes, aligned, aligned)
        if not vertical and not aligned_orb(p, v, v, self.atlas.planes, aligned, aligned):
            return v
        fresh = self.inspect(p)
        check = vertical_orb if vertical else aligned_orb
        if not check(p, v, fresh, self.atlas.planes, aligned, visible_aurylene(self.frame)):
            return fresh
        self.save("before-hop")
        self.event("orb_hop", point=p.key, vertical=vertical)
        self.check()
        try:
            if not vertical and not self.wait(self.ctl.post_key_down(87), 4):
                raise RuntimeError("Orb approach not confirmed")
            self.check()
            if not self.wait(self.ctl.post_click_key(32), 4):
                raise RuntimeError("Orb jump not confirmed")
            time.sleep(0.18)
        finally:
            if not vertical:
                self.ctl.post_key_up(87).wait()
        time.sleep(0.75)
        return self.inspect(p)

    def can_scan(self, p, v):
        location = position(v.location, self.atlas.planes)
        return (
            p.kind in {"醚质", "塔晶"}
            and v.world
            and not (v.combat or v.cost or v.danger or v.puzzle)
            and not re.search("接取任务|接受任务|任务接取|接取委托|确认提交|是否接受", v.dialog)
            and location
            and location[0] == p.zone
            and math.dist(location[1], p.xy) < 4
            and not any(
                q.kind == p.kind and q.key != p.key and q.zone == p.zone and math.dist(location[1], q.xy) < 7
                for q in self.atlas.areas[p.area]
            )
            and (
                (p.kind == "塔晶" and self.collectible_crystal(p, v))
                or self.observe("scan-ready", snapshot=False)
            )
        )

    def collectible_crystal(self, p, v):
        if p.kind != "塔晶" or v.prompts != ["收集"] or not self.arrived(p, v) or v.cost or v.combat:
            return False
        xy = position(v.location, self.atlas.planes)[1]
        return (
            math.dist(xy, p.xy) < 3
            and crystal_icon(self.frame)
            and not any(
                q.key != p.key and q.zone == p.zone and math.dist(q.xy, xy) < 4
                for q in self.atlas.areas[p.area]
            )
        )

    def reveal_crystal(self, p, v):
        """Turn in place when the character is hiding a collectable crystal."""
        for attempt in range(5):
            if (
                not self.arrived(p, v)
                or v.prompts != ["收集"]
                or v.cost
                or v.combat
                or v.danger
                or re.search("接取|提交|选择|消耗", v.dialog)
            ):
                return v
            if self.collectible_crystal(p, v):
                v = self.inspect(p)
                if self.collectible_crystal(p, v):
                    return v
                continue
            if attempt < 4:
                v = self.turn_and_scan(p)
        return v

    def scan_pickup(self, p, book):
        from endfield_explore import pickup_increment, progress_counts

        start = self.save("scan-origin")
        if not self.map_progress(p.area, book, "after"):
            book.record(p, "blocked", "未确认扫描前的地图和现场", [start])
            return "held"
        before = book.data["areas"][p.area]["after"]
        baseline = progress_counts(before["progress"]).get(p.kind)
        fresh = self.inspect(p)
        if p.kind == "塔晶" and fresh.prompts == ["收集"]:
            fresh = self.reveal_crystal(p, fresh)
        if not baseline or baseline[0] >= baseline[1] or not self.can_scan(p, fresh):
            book.record(p, "miss", "扫描前计数、工具或目标不明确，未使用工具", [start])
            return "miss"
        # Only the dedicated scanner button can use R. Never invoke the generic tool wheel.
        direct = self.collectible_crystal(p, fresh)
        if direct:
            crystal = self.save("crystal")
            book.record(p, "submitting", "已确认唯一塔晶与收集提示", [start, crystal])
            self.send_once(p, "收集")
        elif not self.task(
            "AutoMissionOpenScanClick",
            {"AutoMissionOpenScanClick": {"max_hit": 1, "timeout": 1300, "next": []}},
            6,
        ):
            book.record(p, "blocked", "扫描按钮未匹配，保留现场", [start, self.save("scan-hold")])
            return "held"
        frames = []
        adjusted = False
        for _ in range(7):
            time.sleep(0.6)
            v = self.inspect(p)
            if (
                not adjusted
                and p.kind == "醚质"
                and not p.path
                and self.arrived(p, v)
                and not v.prompts
                and not v.combat
                and not v.cost
                and "获得" not in v.dialog
            ):
                orb = visible_aurylene(self.frame)
                if orb:
                    adjusted = True
                    self.save("visible-orb")
                    v = self.approach_visible_orb(p, v, orb)
            if p.kind in v.dialog and not frames:
                frames.append(self.save("scan-hint"))
            if (
                not v.cost
                and not v.combat
                and not v.in_map
                and not v.puzzle
                and not position(v.location, self.atlas.planes)
                and (v.world or frames)
            ):
                # The centered pickup animation darkens the minimap for a few seconds.
                continue
            if not self.arrived(p, v) or v.cost or v.combat:
                book.record(p, "partial", "扫描后状态改变，先核对结果", [start, self.save("scan-hold")])
                return "held"
            if frames:
                break
        end = self.save("scan-end")
        if not self.arrived(p, v) or not self.map_progress(p.area, book, "after"):
            book.record(p, "partial", "扫描后计数无法核实", [start, *frames, end])
            return "held"
        after = book.data["areas"][p.area]["after"]
        proofs = [
            self.root / before["image"],
            start,
            *([crystal] if direct else []),
            *frames,
            end,
            self.root / after["image"],
        ]
        if pickup_increment(before, after, p):
            if direct and "收集" not in v.prompts:
                book.record(p, "verified", "唯一塔晶收集提示消失且地图计数增加一项", proofs)
                return "done"
            if frames:
                book.record(p, "verified", "扫描后出现目标提示且区域计数增加一项", proofs)
                return "done"
            book.record(p, "partial", "区域增加一项，目标回执需要核查", proofs)
            return "held"
        if progress_counts(after.get("progress", [])).get(p.kind) != baseline:
            book.record(p, "partial", "扫描前后计数不明确，需核实", proofs)
            return "held"
        if direct:
            book.record(p, "partial", "已发送塔晶收集，地图未增加，禁止重发", proofs)
            return "held"
        book.record(p, "miss", "已免费扫描，未核实新增收集", proofs)
        return "miss"

    def leave_locked_anchor(self, a):
        for _ in range(2):
            v = self.inspect()
            if not locked_anchor_panel(v, self.observe("teleport"), self.atlas.names[a.area]):
                return False
        self.locked_anchors.add(a.key)
        self.event("locked_anchor", point=a.key, image=self.save("locked-anchor").name)
        self.check()
        if not self.wait(self.ctl.post_click_key(27), 5):
            return False
        time.sleep(1)
        v = self.inspect()
        if v.in_map:
            return self.leave_map()
        return self.safe_world()

    def return_from_teleport(self, v):
        labels = self.observe("teleport", snapshot=False)
        if not teleport_panel(v, labels, self.atlas.names.values()):
            return False
        second = self.inspect()
        fresh = self.observe("teleport", snapshot=False)
        if fresh != labels or not teleport_panel(second, fresh, self.atlas.names.values()):
            return False
        self.save("anchor-panel")
        self.check()
        if not self.wait(self.ctl.post_click_key(27), 5):
            return False
        time.sleep(1.2)
        if self.inspect().in_map:
            return self.leave_map()
        return self.safe_world()

    def teleport(self, a):
        self.landing = None
        if not a.entry or a.key in self.locked_anchors or not self.safe_world():
            return False
        ok = (
            self.indoor(a)
            if a.entry == "ExploreIndoorAnchor"
            else a.entry in self.res.node_list
            and self.task(a.entry, navigation_overrides(self.atlas.names[a.area]), 110)
        )
        if not ok:
            self.snap()
            self.save("teleport-failed")
            v = self.inspect()
            if "与传送点交互后开启传送" in v.dialog:
                self.leave_locked_anchor(a)
            elif "远程传输" in v.dialog:
                self.return_from_teleport(v)
            elif v.in_map:
                self.leave_map()
            return False
        for _ in range(14):
            v = self.inspect()
            actual = position(v.location, self.atlas.planes)
            if v.cost or v.combat:
                return False
            if actual and actual[0] == a.zone and math.dist(actual[1], a.xy) < 18:
                self.save("teleport-arrived")
                self.landing = a
                return True
            time.sleep(0.45)
        self.save("landing-unconfirmed")
        return False

    def preview(self, p, path, origin):
        zone, xy = route_origin(
            p.zone, origin, self.current.location if self.current else None, self.atlas.planes
        )
        self.route_query = {
            "op": "route_preview",
            "position": xy,
            "position_zone": zone,
            "rope_interact_text": self.rope_text,
            "custom_action_param": navigation_params(p.zone, path),
        }
        result = self.observe("route")
        if not isinstance(result, dict) or "ok" not in result:
            raise RuntimeError("Navigation preview unavailable")
        points = result.get("points", [])
        length = sum(math.dist(a, b) for a, b in zip(points, points[1:]))
        self.event(
            "preview",
            point=p.key,
            ok=result["ok"],
            distance=round(length, 1),
            origin=list(origin),
            target=path[-1].get("target"),
            height=path[-1].get("target_deck_y"),
            end=points[-1] if points else None,
            layer=zone,
            ropes=len(result.get("rope_segments", [])),
            failure=(result.get("failure") or {}).get("code"),
            route_status=(result.get("failure") or {}).get("route_status"),
        )
        return length if result["ok"] else None

    def stand_route(self, p, step, origin):
        if not hasattr(self, "zone_ids"):
            self.route_query = {"op": "zones"}
            zones = self.observe("route")
            self.zone_ids = {
                BASE[z["name"]]: z["zone_id"]
                for z in zones.get("zones", [])
                if not z["is_tier"] and z["name"] in BASE
            }
        zone_id = self.zone_ids.get(p.zone)
        if zone_id is None:
            self.event("stand_unavailable", point=p.key, zone=p.zone)
            return None
        for xy in nearby_stands(p, origin):
            self.route_query = {"op": "deck_probe", "zone_id": zone_id, "point": list(xy)}
            result = self.observe("route")
            level = stand_height(result, p)
            self.event("stand_probe", point=p.key, xy=xy, level=level, observed=result.get("decks", []))
            if level is None or (xy == p.xy and abs(level - p.height) < 0.01):
                continue
            path = [{**step, "target": list(xy), "target_deck_y": level}]
            length = self.preview(p, path, origin)
            if length is None:
                continue
            legs = self.answer.get("diagnostics") or []
            planned = legs[-1].get("planned_points") if legs else None
            if not planned or len(planned[-1]) != 3 or not isinstance(planned[-1][2], (float, int)):
                continue
            end = planned[-1]
            if (
                math.dist(end[:2], xy) <= 0.85
                and math.dist(end[:2], p.xy) <= 2.35
                and abs(end[2] - level) <= 0.7
            ):
                self.event(
                    "stand_route",
                    point=p.key,
                    offset=round(math.dist(end[:2], p.xy), 2),
                    height_delta=round(level - p.height, 2),
                )
                return path, length
        return None

    def final_approach(self, p, v):
        if p.kind not in {"宝箱", "暂存能量淤积点", "电路拼图", "塔晶", "醚质"} or p.path or p.unlock:
            return v
        for _ in range(2):
            if not short_step(p.zone, p.xy, v, v, self.atlas.planes, diagonal=True, maximum=4.5):
                break
            origin = position(v.location, self.atlas.planes)[1]
            step = {"action": "NAVMESH", "target": list(p.xy), "target_deck_y": p.height, "required": True}
            if self.preview(p, [step], origin) is None or not flat_approach(
                self.answer, origin, p.xy, p.height
            ):
                break
            second = self.inspect(p)
            command = short_step(p.zone, p.xy, v, second, self.atlas.planes, diagonal=True, maximum=4.5)
            if not command:
                return second
            v = self.take_step(p, command)
            here = position(v.location, self.atlas.planes)
            distance = math.dist(here[1], p.xy) if here and here[0] == p.zone else None
            self.event(
                "final_approach", point=p.key, before=round(math.dist(origin, p.xy), 2), after=distance
            )
            if distance is None or distance > math.dist(origin, p.xy) - 0.35:
                break
        return v

    def approach(self, p, path, origin):
        length = self.preview(p, path, origin)
        if length is not None:
            return path, length
        # The game can spawn several metres off the selected anchor. Test the complete
        # detour from the real position, preserving both decks, before moving at all.
        a = self.landing
        if (
            a is not None
            and len(path) == 1
            and a.area == p.area
            and a.zone == p.zone
            and 3 <= math.dist(origin, a.xy) < 18
            and math.dist(a.xy, p.xy) >= 4
            and path[0].get("target_deck_y") == p.height
        ):
            via = [
                {"action": "NAVMESH", "target": list(a.xy), "target_deck_y": a.height, "required": True},
                *path,
            ]
            length = self.preview(p, via, origin)
            if length is not None:
                return via, length
        # A marker may lie inside a solid object. Only try a nearby ground tile
        # on the same deck, and only in a read-only route query.
        if (
            len(path) == 1
            and path[0].get("target_deck_y") == p.height
            and p.kind in {"宝箱", "暂存能量淤积点", "电路拼图", "塔晶", "醚质"}
        ):
            if p.kind in {"塔晶", "醚质"}:
                floor = [{k: v for k, v in path[0].items() if k != "target_deck_y"}]
                length = self.preview(p, floor, origin)
                if length is not None and pickup_floor(self.answer, p):
                    return floor, length
            stand = self.stand_route(p, path[0], origin)
            if stand:
                return stand
            for dx, dy in sorted(
                ((2, 0), (-2, 0), (0, 2), (0, -2)),
                key=lambda d: math.dist(origin, (p.xy[0] + d[0], p.xy[1] + d[1])),
            ):
                approach = [{**path[0], "target": [p.xy[0] + dx, p.xy[1] + dy]}]
                length = self.preview(p, approach, origin)
                if length is not None:
                    return approach, length
        return [], None

    def check_fragment(self, p, index):
        target = p.unlock[index]
        v = self.inspect(p)
        if v.world and not (v.combat or v.cost or v.danger or v.prompts):
            time.sleep(0.75)
            v = self.inspect(p)
        if v.combat and not v.cost:
            self.fight()
            v = self.inspect(p)
            position_now = position(v.location, self.atlas.planes)
            if (
                position_now
                and position_now[0] == p.zone
                and not (v.cost or v.prompts or v.combat)
                and 2.5 < math.dist(position_now[1], target) < 40
            ):
                self.walk(p, [{"action": "NAVMESH", "target": list(target), "required": True}])
                v = self.inspect(p)
        if not v.world or v.combat or v.cost or v.danger or v.in_map:
            return False
        if short_step(p.zone, target, v, v, self.atlas.planes, diagonal=True, minimum=0.65):
            second = self.inspect(p)
            step = short_step(p.zone, target, v, second, self.atlas.planes, diagonal=True, minimum=0.65)
            v = self.take_step(p, step) if step else second
        pos = position(v.location, self.atlas.planes)
        if not pos or pos[0] != p.zone or v.cost or v.combat or not v.world:
            return False
        error = math.dist(pos[1], target)
        self.event(
            "fragment_position",
            point=p.key,
            index=index,
            distance=round(error, 2),
            image=self.save("fragment-" + str(index)).name,
        )
        if error <= 2.5 and v.prompts == ["触碰"]:
            return self.touch_fragment(p, index, v)
        return error <= 2.5

    def touch_fragment(self, p, index, view):
        if p.kind != "机关宝箱" or len(p.unlock) != 3 or index not in range(3):
            return False
        book = self.book
        slots = book.data.setdefault("fragments", {}).setdefault(p.key, {})
        key = str(index)
        prior = slots.get(key)
        if book.points.get(p.key, {}).get("status") not in {"moving", "miss", "unreachable"}:
            return False
        if prior and (
            prior.get("status") != "prompt_cleared"
            or prior.get("run") == self.run.name
            or prior.get("target") != list(p.unlock[index])
        ):
            return False
        target = p.unlock[index]

        def same_site(v):
            pos = position(v.location, self.atlas.planes)
            return (
                v.world
                and pos
                and pos[0] == p.zone
                and math.dist(pos[1], target) <= 2.5
                and not (v.combat or v.danger or v.cost or v.puzzle or v.in_map)
                and not re.search("提交|接取|接受任务|接受委托|是否|请选择", v.dialog)
            )

        if not same_site(view) or view.prompts != ["触碰"]:
            return False
        second = self.inspect(p)
        if not same_site(second) or second.prompts != view.prompts:
            return False
        before = self.save("touch-before-" + key)
        if prior:
            book.data.setdefault("fragment_history", []).append(
                {"point": p.key, "index": index, "proof": prior}
            )
        slots[key] = {"status": "submitting", "target": list(target), "time": now(), "run": self.run.name}
        book.record(p, "submitting", "单次触碰机关 " + key, [before])
        self.check()
        if not self.wait(self.ctl.post_click_key(70), 5):
            raise RuntimeError("Fragment input unresolved")
        stable = 0
        interrupted = False
        for _ in range(8):
            time.sleep(0.55)
            v = self.inspect(p)
            if v.combat and not interrupted and not v.cost and not v.danger:
                interrupted = True
                stable = 0
                combat = self.save("touch-combat")
                self.fight()
                time.sleep(1)
                v = self.inspect(p)
                pos = position(v.location, self.atlas.planes)
                if (
                    not pos
                    or pos[0] != p.zone
                    or not v.world
                    or v.cost
                    or v.combat
                    or v.danger
                    or math.dist(pos[1], target) > 35
                ):
                    break
                if math.dist(pos[1], target) > 2.5 and not v.prompts:
                    self.walk(p, [{"action": "NAVMESH", "target": list(target), "required": True}])
                    v = self.inspect(p)
                # Only an intervening fight and two fresh prompts at the same fragment
                # justify a single recovery. A missing prompt is never pressed.
                if same_site(v) and v.prompts == ["触碰"]:
                    time.sleep(0.7)
                    fresh = self.inspect(p)
                    if not same_site(fresh) or fresh.prompts != v.prompts:
                        break
                    retry = self.save("touch-after-combat")
                    slots[key]["combat_interruption"] = book.points[p.key]["receipt"]
                    book.record(p, "submitting", "战斗打断后同光点仍可触碰", [before, combat, retry])
                    self.check()
                    if not self.wait(self.ctl.post_click_key(70), 5):
                        raise RuntimeError("Post-combat fragment input unresolved")
                    continue
            if not same_site(v):
                break
            stable = stable + 1 if not v.prompts else 0
            if stable >= 2:
                after = self.save("touch-after-" + key)
                if digest(before) == digest(after):
                    break
                slots[key].update(
                    status="prompt_cleared",
                    images=[[str(path.relative_to(self.root)), digest(path)] for path in (before, after)],
                )
                book.record(p, "moving", "触碰后两帧提示消失，待核实宝箱 " + key, [before, after])
                self.event("fragment_touched", point=p.key, index=index)
                return True
        book.record(p, "partial", "触碰结果不确定，保留现场", [before, self.save("touch-hold")])
        raise RuntimeError("Unverified fragment action; do not repeat")

    def walk(self, p, path):
        if not self.safe_world():
            return False
        fragments = (
            p.kind == "机关宝箱"
            and p.unlock
            and len(path) == len(p.unlock) + 1
            and all(tuple(step["target"]) == xy for step, xy in zip(path, p.unlock))
        )
        batch = 1 if fragments else 6
        for i in range(0, len(path), batch):
            if fragments and i < len(p.unlock):
                past = self.book.data.get("fragments", {}).get(p.key, {}).get(str(i))
                if past:
                    if past.get("status") != "prompt_cleared" or past.get("target") != list(p.unlock[i]):
                        raise RuntimeError("Unsettled or changed fragment position")
                    if past.get("run") == self.run.name:
                        self.event("fragment_preserved", point=p.key, index=i)
                        continue
            if i and not self.safe_world():
                return False
            origin = position(self.current.location, self.atlas.planes)
            if not origin or origin[0] != p.zone:
                return False
            plan, length = self.approach(p, path[i : i + batch], origin[1])
            self.landing = None
            if length is None:
                return False
            self.snap()
            key = "ExploreMove"
            node = {
                "action": "Custom",
                "custom_action": "MapNavigateAction",
                "custom_action_param": navigation_params(p.zone, plan),
            }
            try:
                if not self.task(key, movement_overrides(node), max(125, min(300, 45 + length * 0.7))):
                    return False
            except RuntimeError as exc:
                if (
                    str(exc) not in ("Bounded CloudWeb job timed out", "Movement has no minimap progress")
                    or self.tasker.running
                ):
                    raise
                self.event("movement_stopped", point=p.key, reason=str(exc))
                return False
            if fragments and i < len(p.unlock) and not self.check_fragment(p, i):
                return False
        return True

    def fight(self):
        v = self.inspect()
        if not v.combat or v.cost or not self.task("AutoFight", {"AutoFight": {"timeout": 2000}}, 150):
            raise RuntimeError("Combat not safely resolved")
        time.sleep(0.6)

    def turn_and_scan(self, p):
        key = "__CharacterControllerDeltaSwipeAction"
        if not self.task(key, {key: {"end": [748, 360, 2, 2], "duration": 150}}, 6):
            raise RuntimeError("Cannot adjust camera")
        time.sleep(0.35)
        return self.inspect(p)

    def chest_ready(self, box, v):
        from endfield_explore import hazard_prompt

        pos = position(v.location, self.atlas.planes)
        if (
            not hazard_prompt(self, box, v, "打开")
            or not pos
            or math.dist(pos[1], box.xy) > 2.6
            or re.search("仓库|开门|商店|终端|对话|交付|请选择|确认提交", v.dialog)
        ):
            return False
        hit = self.observe("chest-icon", snapshot=False)
        self.event("chest_check", point=box.key, icon=bool(hit), amber=gold_chest(self.frame))
        return bool(hit)

    def chest_side(self, box, v):
        from endfield_explore import reward_site_clear

        for xy in chest_stands(box, self.current_position()):
            if not reward_site_clear(self, box, v) or v.prompts or not gold_chest(self.frame):
                break
            pos = self.current_position()[1]
            step = dict(action="NAVMESH", target=list(xy), target_deck_y=box.height, required=True)
            if self.preview(box, [step], pos) is None or not flat_approach(self.answer, pos, xy, box.height):
                continue
            fresh = self.inspect(box)
            cmd = short_step(
                box.zone,
                xy,
                v,
                fresh,
                self.atlas.planes,
                diagonal=True,
                minimum=0.7,
                maximum=2.65,
                octants=True,
            )
            if not cmd or not reward_site_clear(self, box, fresh) or not gold_chest(self.frame):
                return fresh
            self.save("chest-side-before")
            self.event("chest_side", point=box.key, target=xy)
            v = self.take_step(box, cmd)
            if not v.prompts and reward_site_clear(self, box, v):
                time.sleep(0.4)
                v = self.inspect(box)
            # Do not chain blind steps if the first one did not expose a prompt.
            return v
        return v

    def unique_chest(self, p, v):
        import numpy as np

        actual = position(v.location, self.atlas.planes)
        if (
            p.kind not in {"宝箱", "机关宝箱", "惊喜宝箱"}
            or not actual
            or actual[0] != p.zone
            or math.dist(actual[1], p.xy) > 2.6
            or re.search("仓库|闸门|开门|商店|终端|对话|任务接取|接取任务|交付", v.dialog)
        ):
            return False
        nearby = [
            q
            for q in self.atlas.areas[p.area]
            if q.zone == p.zone
            and q.key != p.key
            and math.dist(q.xy, p.xy) < 4
            and abs(q.height - p.height) < 3
        ]
        if nearby:
            return False
        if p.kind == "机关宝箱" and math.dist(actual[1], p.xy) <= 1.6:
            from endfield_explore import fragments_observed

            if fragments_observed(p, self.book):
                # At close range the operator can obscure the horizontal lid.
                rim = np.min(self.frame[320:604, 406:809, :3], axis=2) > 204
                columns = rim.sum(axis=0)
                edges = np.flatnonzero(columns > 4)
                if 450 < rim.sum() < 6000 and (columns > 14).sum() >= 4 and 105 < edges[-1] - edges[0] < 345:
                    return True
        if blue_chest(self.frame) or gold_chest(self.frame):
            return True
        # A plain 打开 label is shared with doors. Require the highlighted low rectangular
        # object as well as a unique marker, away from the prompt and party HUD.
        mask = np.min(self.frame[260:718, 210:1110, :3], axis=2) > 214
        mask[150:268, 598:] = False
        for y in range(0, mask.shape[0] - 140, 20):
            strip = mask[y : y + 160]
            for x in range(0, mask.shape[1] - 200, 45):
                block = strip[:, x : x + 240]
                edges = np.flatnonzero(block.sum(axis=0) >= 18)
                if len(edges) > 1 and 75 < edges[-1] - edges[0] and (block.sum(axis=1) > 30).sum() >= 2:
                    return True
        # At close range one illuminated corner may be clipped by the bottom edge.
        corner = mask[260:, 475:]
        if 900 < corner.sum() < 3000 and 5 <= (corner.sum(axis=1) > 20).sum() < 30:
            vertical = np.flatnonzero(corner.sum(axis=0) > 16)
            return bool(len(vertical) >= 8 and vertical[-1] - vertical[0] > 24)
        return False

    def send_once(self, p, prompt, *, cleared=None):
        v = self.inspect(p)
        if p.kind == "塔晶" and not self.collectible_crystal(p, v):
            raise RuntimeError("Crystal prompt or object changed")
        if (
            not self.arrived(p, v)
            or v.prompts != [prompt]
            or v.cost
            or v.combat
            or v.puzzle
            or re.search("任务接取|接取任务|接受委托|接取委托|接受任务|是否接受|确认提交", v.dialog)
        ):
            raise RuntimeError("Single interaction no longer confirmed")
        if p.kind in {"宝箱", "机关宝箱", "惊喜宝箱"}:
            from endfield_explore import linked_chest

            if cleared is not None:
                if linked_chest(cleared, self.atlas.areas[p.area]) != p or not self.chest_ready(p, v):
                    raise RuntimeError("Unconfirmed hazard reward")
            elif not self.unique_chest(p, v) or (prompt == "打开" and not self.chest_ready(p, v)):
                raise RuntimeError("Chest highlight or location changed")
        self.check()
        if not self.wait(self.ctl.post_click_key(70), 5):
            raise RuntimeError("Single interaction not confirmed")

    def reward_frames(self, count=10):
        # Record the short-lived left-hand feed before slow OCR can miss it.
        frames = []
        for i in range(count):
            time.sleep(0.35)
            self.snap()
            frames.append((self.save("loot" + str(i)), self.frame))
        for path, frame in frames:
            self.frame = frame
            yield path, self.observe("loot", snapshot=False)

    def solve_circuit(self, p, prompt):
        """One interaction per robot. A subsequent board must prove its own module number."""
        from endfield_explore import box_reward

        self.send_once(p, prompt)
        stages = []
        total = None
        for index in range(1, 10):
            for _ in range(6):
                time.sleep(0.45)
                view = self.inspect(p)
                if (
                    view.cost
                    or view.combat
                    or view.in_map
                    or re.search("接取任务|确认提交|是否接受|尚未了解|解锁条件", view.dialog)
                ):
                    return False, stages
                if view.puzzle and not view.world:
                    if index == 1 or self.observe("circuit", snapshot=False) == (index, total, False):
                        break
            else:
                return False, stages
            stages.append(self.save("circuit-board"))
            overrides = {
                "PuzzleSolverMaybeLoop": {"next": []},
                "PuzzleSolverOnSuccess": {"action": "DoNothing", "next": []},
                "PuzzleSolverSolvePuzzle": {"max_hit": 1},
            }
            log = self.root / "cache/endfield-cloud/debug/go-service.log"
            offset = log.stat().st_size if log.is_file() else None
            if not self.task("PuzzleSolverMain", overrides, 95):
                from endfield_explore_circuit import fallback

                if not fallback(self, log, offset, stages):
                    return False, stages
            for _ in range(5):
                time.sleep(0.45)
                view = self.inspect(p)
                if view.cost or view.combat or view.in_map or view.world:
                    return False, stages
                result = self.observe("circuit", snapshot=False)
                if result and result[2]:
                    break
            else:
                return False, stages
            if result[0] != index or (total is not None and total != result[1]):
                return False, stages
            total = result[1]
            stages.append(self.save("module-repaired"))
            # Recheck the same completion panel before dismissing it once.
            again = self.inspect(p)
            if (
                again.cost
                or again.world
                or again.in_map
                or again.combat
                or self.observe("circuit", snapshot=False) != result
            ):
                return False, stages
            self.check()
            if not self.wait(self.ctl.post_click(640, 580), 5):
                return False, stages
            if index == total:
                rewards = []
                for path, text in self.reward_frames(18):
                    if box_reward(text):
                        rewards.append(path)
                    if len(rewards) == 2:
                        break
                stages.extend(rewards)
                return len(rewards) == 2 and self.safe_world(), stages
        return False, stages

    def interact(self, p, before):
        v = self.inspect(p)
        if (
            v.intent(p.kind) != "interact"
            or v.prompts != before.prompts
            or v.combat
            or not self.arrived(p, v)
            or account_id(v.identity) != self.owner
        ):
            raise RuntimeError("Prompt, location or account changed")
        self.check()
        if not self.wait(self.ctl.post_click_key(70), 5):
            raise RuntimeError("Interaction not confirmed")
        time.sleep(0.45)
        fought = challenge = False
        for _ in range(7):
            v = self.inspect(p)
            if v.cost or receipt(p.kind, before, v):
                return v
            if v.combat and not fought:
                fought = True
                self.fight()
            elif (
                p.kind == "暂存能量淤积点"
                and not challenge
                and not v.world
                and "暂存能量淤积点" in v.dialog
                and "开始挑战" in v.dialog
            ):
                challenge = True
                name = "ExploreFreeChallenge"
                if not self.task(
                    name,
                    {
                        name: {
                            "recognition": "OCR",
                            "roi": [700, 490, 570, 220],
                            "expected": ["^开始挑战$"],
                            "action": "Click",
                            "timeout": 1200,
                        }
                    },
                    5,
                ):
                    break
            time.sleep(0.45)
        return v

    def assistance(self, p):
        # The assistant can inspect this local crop. Never upload the desktop or invoke a model API.
        if self.current and (
            self.current.danger or re.search("二维码|账号|密码|聊天|好友|UID", self.current.dialog)
        ):
            return
        crop = self.save("review", crop=True)
        self.event("review", point=p.key, crop=crop.name)
        atomic_json(
            state_dir(self.root) / "review.json",
            {"point": p.key, "kind": p.kind, "crop": str(crop), "sha256": digest(crop), "time": now()},
        )

    def close_idle(self):
        if not self.safe_world() or not self.safe_world():
            raise RuntimeError("Hold current scene: not idle")
        self.require_motion()
        self.save("idle")
        self.close_window()

    def close_expired(self, book):
        session = book.data.get("session", {})
        if (
            session.get("pid") != self.expected[1]
            or session.get("hwnd") != int(self.expected[0])
            or any(row["status"] in HELD - {"moving"} for row in book.points.values())
            or book.data.get("storage_pending")
        ):
            raise RuntimeError("Expired window ownership or action history unclear")
        for _ in range(2):
            if not idle_notice(self.observe("portal")):
                raise RuntimeError("No verified official inactivity notice")
            self.save("expired")
            time.sleep(0.6)
        self.close_window()

    def close_window(self):
        hwnd, pid = self.expected
        self.check()
        if not self.cloud.ctypes.windll.user32.PostMessageW(self.cloud.wintypes.HWND(hwnd), 0x10, 0, 0):
            raise RuntimeError("CloudShell close request failed")
        for _ in range(20):
            if not self.cloud.ctypes.windll.user32.IsWindow(self.cloud.wintypes.HWND(hwnd)) and all(
                row["pid"] != pid for row in self.inventory()
            ):
                self.event("window_closed", pid=pid)
                return
            time.sleep(0.5)
        raise RuntimeError("Close unconfirmed")

    @staticmethod
    def inventory():
        from scheduled_daily import inventories

        return inventories()


def consume_pause(root):
    # Only archive our own marker after all read-only preflight checks succeeded.
    stop(root, resuming=True)
    marker = state_dir(root) / "STOP"
    if marker.is_file():
        marker.replace(marker.with_name("resumed-" + uuid.uuid4().hex))
    stop(root)


def run(args):
    import endfield_cloud as cloud

    root = cloud.shared_root()
    require_execution("endfield")
    src = verify("endfield")
    atlas = Atlas(src)
    selected = atlas.select(args.region)
    if args.point:
        p = atlas.targets.get(args.point)
        if (
            not p
            or p.area not in selected
            or p.entry
            or args.hazards_only
            or args.action not in ("explore-run", "explore-resume")
        ):
            raise ValueError("Select one exploration point in the requested region")
        args.region, args.limit = p.area, 1
    os.environ["MAAFW_BINARY_PATH"] = str(src / "deps/bin")
    with exclusive_lock(root / "state/workflow-serial.lock"), exclusive_lock(root / "state/pipeline.lock"):
        book = Journal(root)
        if args.point and not book.eligible(p, args.revisit):
            raise RuntimeError("Point is not eligible; review its receipt")
        if (
            book.audit()
            or book.data.get("storage_pending")
            or any(r["status"] in HELD - {"moving"} for r in book.points.values())
        ):
            raise RuntimeError("Review prior exploration evidence first")
        resuming = args.action == "explore-resume"
        session, host = preflight(root, args.locked, resuming=resuming)
        if handoff_time(dt.datetime.now(CN)):
            closed = not any(item["name"] == "maaend-cloud" for item in host)
            return {"status": "yield_daily", "day": game_day(), "closed": closed}
        if resuming:
            consume_pause(root)
        if resuming and any(item["name"] == "maaend-cloud" for item in host):
            with ExitStack() as stack:
                existing = Cloud(root, src, atlas, stack, session, args.locked)
                if idle_notice(existing.observe("portal")):
                    existing.close_expired(book)
            session, host = preflight(root, args.locked)
        with ExitStack() as stack:
            game = Cloud(root, src, atlas, stack, session, args.locked)
            game.enter(book)
            if book.data.get("handoff", {}).get("status") == "yield_daily":
                book.data["handoff"].update(status="resumed", resumed=now())
                book.save()
            # Interrupted movement can trigger a passive pickup. Leave that point reserved,
            # and resume only independent points after proving this account is idle.
            if any(r["status"] == "moving" for r in book.points.values()) and not game.safe_world():
                raise RuntimeError("Unsettled movement and no idle overworld evidence")
            if args.action == "explore-probe":
                v = game.inspect()
                return {
                    "status": "world_ready",
                    "session": game.session["state"],
                    "run": str(game.run),
                    "position": position(v.location, atlas.planes),
                }
            game.require_motion()
            status = sweep(
                game,
                book,
                atlas,
                args.region,
                args.limit,
                args.revisit,
                hazards_only=args.hazards_only,
                point=args.point,
            )
            closed = False
            if (status == "yield_daily" or (status == "partial" and not args.limit)) and game.safe_world():
                game.close_idle()
                closed = True
                if status == "yield_daily":
                    book.data["handoff"] = {
                        "status": status,
                        "day": game_day(),
                        "closed": True,
                        "time": now(),
                    }
                    book.save()
            return {
                **book.report(atlas, args.region),
                "run": str(game.run),
                "status": status,
                "day": game_day(),
                "closed": closed,
                "session": game.session["state"],
            }
