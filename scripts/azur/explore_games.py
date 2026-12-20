"""Field challenges. No solver can certify its own success or confirm a dialogue."""
import math
import re
import time

from azur_cloud import observed_hud, words, world
from .farm_combat import is_boss, red_rows
from .world import SOLVERS, challenge_started


BATTLES = {"怪物宝箱挑战", "奇波群落", "苏亚化挑战", "解救奇波", "守护稻草人"}
GUIDES = {"指路草引路", "洄泅鸟引路", "辉印祭坛", "辉印残柱"}
BOARD = {"管道连通", "巡灵踏板", "祭火之坛", "风铃草序列", "奇波好伙伴"}
TIMED = {"花灵演奏", "锁芯校准"}
SCENE = {"寻觅潜影", "深藏器中·乌咪", "涌现的息灵", "滚地飞犰", "嘟噜回巢",
         "遗碑方阵", "鸣雷之门", "一次性探索挑战"}
KINDS = set(SOLVERS) | BATTLES | GUIDES | BOARD | TIMED | SCENE
DANGER = re.compile("原初之流|消耗|购买|兑换|支付|充值|提交材料|交付|修复材料|花费|星结契约|捕捉|放弃挑战|复活|使用道具|解锁剧情|续费|时长不足")


def labels(frame, box=(220, 65, 1720, 1005)):
    return "".join(r["text"].replace(" ", "") for r in words(frame, box))


def safe(frame):
    hud = observed_hud(frame)
    return world(frame) and not any(hud[k] for k in ("in_combat", "loading", "hazard_vignette", "confirm_dialog"))


def target(frame, point, *, active=False):
    """Authorise combat only on an attributable group or a named first-clear target."""
    hud = observed_hud(frame)
    if not world(frame) or hud["hazard_vignette"] or hud["is_flying"]:
        return False
    rows = words(frame, (50, 24, 1815, 860))
    text = "".join(r["text"] for r in rows)
    if DANGER.search(text):
        return False
    boss = is_boss(frame, rows)
    if point["task"] == "boss":
        return (boss and any(point["kind"] in r["text"] and r["center"][1] < 170 for r in rows)
                and (active or "首次击败" in text or "尚未击败" in text or "未讨伐" in text))
    if boss or point["kind"] not in BATTLES:
        return False
    proof = point["kind"] in text or (point["kind"] == "怪物宝箱挑战" and
                                     any(s in text for s in ("守卫宝箱", "宝箱守卫", "宝箱封印", "解除封印")))
    if not (proof or (active and hud["in_combat"])):
        return False
    return hud["in_combat"] or any(
        re.search(r"Lv[. ]?\d+", r["text"], re.I) and 380 < x < 1540 and 180 < y < 730
        and red_rows(frame, (x-120, y-42, x+120, y+48)) > 12
        for r in rows for x, y in [r["center"]])


def fight(client, point):
    from .session import ChallengeScreenLost
    deadline = time.monotonic() + 100
    strikes = 0

    def guard(frame):
        if not target(frame, point, active=strikes > 0):
            raise ChallengeScreenLost("Target changed before strike")

    client.verify_attack_frame = guard
    try:
        while time.monotonic() < deadline and strikes < 180:
            if not target(client.frame(), point, active=strikes > 0):
                break
            client.click((960, 540))
            strikes += 1
            time.sleep(.16)
    except ChallengeScreenLost:
        pass
    finally:
        client.verify_attack_frame = None
        client.release()
    return strikes


# Clockwise ports, N=1 E=2 S=4 W=8. Search in reading order and prune
# connections with already fixed neighbours, including the border.
def pipe_turns(board):
    n, m = len(board), len(board[0])
    if n*m > 64 or any(len(row) != m for row in board):
        return None
    cells = [mask for row in board for mask in row]
    placed, turns = [], []
    budget = 50000

    def search(i):
        nonlocal budget
        budget -= 1
        if budget < 0:
            return False
        if i == len(cells):
            active = {j for j, v in enumerate(placed) if v}
            if not active:
                return False
            seen, stack = set(), [min(active)]
            while stack:
                j = stack.pop()
                if j not in seen:
                    seen.add(j)
                    stack.extend(j+d for b, d in [(1,-m),(2,1),(4,m),(8,-1)] if placed[j] & b)
            return seen == active
        y, x = divmod(i, m)
        mask, tried = cells[i], set()
        for k in range(4):
            if mask in tried:
                break
            tried.add(mask)
            if (bool(mask & 1) == bool(y and placed[i-m] & 4)
                    and bool(mask & 8) == bool(x and placed[i-1] & 2)
                    and not (x == m-1 and mask & 2 or y == n-1 and mask & 4)):
                placed.append(mask)
                turns.append(k)
                if search(i+1):
                    return True
                placed.pop()
                turns.pop()
            mask = ((mask << 1) & 15) | (mask >> 3)
        return False
    return turns if search(0) else None


def tile_path(tiles, start):
    """Non-repeating orthogonal walk on a detected set of tiles."""
    if start not in tiles or len(tiles) > 36:
        return None
    remaining = set(tiles)
    budget = 30000

    def adjacent(cell):
        x, y = cell
        return [p for p in ((x+1,y),(x-1,y),(x,y+1),(x,y-1)) if p in remaining]

    def walk(p):
        nonlocal budget
        budget -= 1
        if budget < 0:
            return None
        remaining.remove(p)
        if not remaining:
            return [p]
        for q in sorted(adjacent(p), key=lambda t: len(adjacent(t))):
            path = walk(q)
            if path:
                return [p] + path
        remaining.add(p)
        return None
    return walk(start)


def flame_taps(board):
    """Solve the cross-toggle board by chasing rows; return the shortest sequence."""
    n, m = len(board), len(board[0])
    if m > 9 or n > 9:
        return None
    best = None
    for first in range(1 << m):
        grid = [list(row) for row in board]
        clicks = []
        for y in range(n):
            for x in range(m):
                if (first & (1 << x)) if y == 0 else not grid[y-1][x]:
                    clicks.append(y*m+x)
                    for dy, dx in ((0,0),(-1,0),(1,0),(0,-1),(0,1)):
                        if 0 <= y+dy < n and 0 <= x+dx < m:
                            grid[y+dy][x+dx] ^= 1
        if all(grid[-1]) and (best is None or len(clicks) < len(best)):
            best = clicks
    return best


def cells(frame):
    """Accept a regular, complete rectangle of repeated square controls only."""
    import cv2
    import numpy as np
    image = np.asarray(frame.convert("RGB").resize((1920,1080)))
    gray = cv2.cvtColor(image, cv2.COLOR_RGB2GRAY)
    contours = cv2.findContours(cv2.Canny(gray, 70, 155), cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)[0]
    boxes = []
    for contour in contours:
        x, y, w, h = cv2.boundingRect(contour)
        if (46 <= w <= 190 and .90 < w/h < 1.11 and 380 < x and x+w < 1540
                and y > 140 and y+h < 970 and cv2.contourArea(contour) > .72*w*h):
            boxes.append((x+w//2, y+h//2, w))
    if not 4 <= len(boxes) <= 250:
        return None
    unique = []
    for x, y, w in sorted(boxes, key=lambda b: -b[2]):
        if not any(math.hypot(x-u, y-v) < 16 for u, v, _ in unique):
            unique.append((x,y,w))
    width = int(np.median([w for _,_,w in unique]))
    unique = [(x,y) for x,y,w in unique if abs(w-width) <= 5]

    def axis(values):
        axis = []
        for v in sorted(values):
            if not axis or v-axis[-1] > 6:
                axis.append(v)
        gaps = np.diff(axis)
        if 2 <= len(axis) <= 8 and min(gaps) >= width-3 and np.ptp(gaps) <= 6:
            return axis
    xs, ys = axis([x for x,y in unique]), axis([y for x,y in unique])
    if not xs or not ys or len(xs)*len(ys) != len(unique):
        return None
    centers = [(x,y) for y in ys for x in xs]
    if not all(any(math.dist(p,q) < 9 for q in unique) for p in centers):
        return None
    return image, centers, len(xs), width


def board_step(frame, kind):
    import cv2
    import numpy as np
    grid = cells(frame)
    if grid is None:
        return None
    rgb, centers, cols, size = grid
    values = []
    for x,y in centers:
        d = size//3
        patch = rgb[y-d:y+d,x-d:x+d]
        if kind == "管道连通":
            gray = cv2.cvtColor(patch, cv2.COLOR_RGB2GRAY)
            _, img = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY+cv2.THRESH_OTSU)
            strips = [img[:5,d-6:d+6],img[d-6:d+6,-5:],img[-5:,d-6:d+6],img[d-6:d+6,:5]]
            if any(55 < s.mean() < 195 for s in strips):
                return None
            values.append(sum(1 << i for i,s in enumerate(strips) if s.mean() >= 195))
        elif kind == "祭火之坛":
            r,g,b = patch.astype(int).transpose(2,0,1)
            values.append(int(((r>196)&(g>85)&(r-b>90)).mean() > .06))
        elif kind == "奇波好伙伴":
            values.append(cv2.resize(patch, (32,32)).astype(float))
        elif kind == "巡灵踏板":
            r,g,b = patch.astype(int).transpose(2,0,1)
            values.append(bool(((g>170)&(b>170)&(r<125)).mean()>.18))
        else:
            return None
    board = [values[i:i+cols] for i in range(0,len(values),cols)]
    if kind == "巡灵踏板" and sum(values) == 1:
        route = tile_path({divmod(i,cols) for i in range(len(values))}, divmod(values.index(True),cols))
        if route:
            return [centers[y*cols+x] for y,x in route[1:]]
    if kind == "管道连通":
        moves = pipe_turns(board)
        if moves and any(moves):
            return [centers[next(i for i,v in enumerate(moves) if v)]]
    if kind == "祭火之坛":
        moves = flame_taps(board)
        if moves:
            return [centers[moves[0]]]
    if kind == "奇波好伙伴":
        for i, a in enumerate(values):
            for j in (i+1, i+cols):
                if j >= len(values) or (j == i+1 and j%cols == 0):
                    continue
                if a.std() > 35 and np.abs(a-values[j]).mean() < 5:
                    return [centers[i], centers[j]]
    return None


def can_start(point):
    if point["kind"] == "花灵演奏":
        from .explore_timing import rhythm_file
        try:
            rhythm_file()
        except (OSError, ValueError):
            return False
    return point["kind"] in KINDS


def active(frame, kind):
    if kind in SOLVERS:
        return challenge_started(frame, kind)
    text = labels(frame, (15, 32, 1900, 990))
    return kind in text and not DANGER.search(text) and not observed_hud(frame)["confirm_dialog"]


def flashing_sequence(client, kind):
    import numpy as np
    initial = cells(client.frame())
    if not initial:
        return
    rgb, centers, _, _ = initial
    def light(arr):
        return np.array([arr[y-13:y+13, x-13:x+13].mean() for x,y in centers])
    baseline = light(rgb)
    last, sequence = None, []
    deadline = time.monotonic()+12
    while time.monotonic() < deadline:
        im = client.frame()
        delta = light(np.asarray(im.convert("RGB").resize((1920,1080))))-baseline
        hits = np.flatnonzero(delta>55)
        if len(hits)==1:
            hit = int(hits[0])
            if last != hit:
                sequence.append(hit)
            last = hit
        elif not len(hits):
            last = None
        if sequence and time.monotonic()+8 > deadline:
            text = labels(im)
            if "依次触碰" in text or "请按顺序" in text:
                for i in sequence:
                    fresh = client.frame()
                    grid = cells(fresh)
                    if not active(fresh,kind) or not grid or grid[1] != centers:
                        return
                    client.click(centers[i])
                    time.sleep(.18)
                return


def track_object(client, kind):
    """Follow the uniquely marked cup as the row shuffles, dropping ambiguous frames."""
    import cv2
    import numpy as np
    def gray(f):
        return np.asarray(f.convert("L").resize((1920,1080)))
    start = client.frame()
    if not active(start, kind):
        return
    tags = [r["center"] for r in words(start,(390,300,1520,750)) if r["text"]=="乌咪"]
    if len(tags) != 1:
        return
    x,y=map(round,tags[0])
    old = gray(start)
    tracks = cv2.goodFeaturesToTrack(old[y+12:y+108,x-47:x+47],35,.03,5)
    if tracks is None or len(tracks)<6:
        return
    tracks += np.float32([x-47,y+12])
    moved, still = False, 0
    for _ in range(180):
        im = client.frame()
        new = gray(im)
        next_pts, status, _ = cv2.calcOpticalFlowPyrLK(old,new,tracks,None)
        if next_pts is None or status.sum()<6:
            return
        good = status.ravel().astype(bool)
        delta = (next_pts-tracks)[good,0,:]
        if np.max(np.std(delta,axis=0)) > 7:
            return
        shift = np.linalg.norm(np.median(delta,axis=0))
        moved |= shift>4
        still = still+1 if shift<1 else 0
        old, tracks = new, next_pts[good]
        if moved and still>3:
            x,y = map(int,np.median(tracks[:,0,:],axis=0))
            if (380<x<1550 and 275<y<850 and active(im,kind)
                    and "选择" in labels(im) and active(client.frame(),kind)):
                client.click((x,y))
            return


def scene_steps(client, point):
    """Restrict advice to actions shown by the current game, never arbitrary keys."""
    from project_paths import runtime_root
    from .explore_review import advise
    kind = point["kind"]
    if kind == "深藏器中·乌咪":
        return track_object(client,kind)
    instructions = {"遗碑方阵": ("推动", "升降"), "鸣雷之门": ("激活", "连接"),
                    "涌现的息灵": ("击中", "敲击"), "滚地飞犰": ("发射", "翻滚"),
                    "寻觅潜影": ("拍照", "捕捉入镜"), "嘟噜回巢": ("驱赶",),
                    "一次性探索挑战": ("调查",)}
    if kind not in instructions:
        return
    for _ in range(12):
        frame = client.frame()
        if not active(frame,kind):
            return
        rows = words(frame, (30,70,1880,1025))
        buttons = {r["text"]:r["center"] for r in rows
                   if r["text"] in instructions[kind] and r["score"]>.8}
        choice = None
        if len(buttons)==1 and kind in ("寻觅潜影","涌现的息灵"):
            choice = next(iter(buttons))
        elif buttons:
            choice = advise(client, runtime_root(),point,buttons,lambda f: active(f,kind))
        if choice:
            fresh = client.frame()
            if not active(fresh,kind):
                return
            same = [r for r in words(fresh,(30,70,1880,1025)) if r["text"]==choice
                    and math.dist(r["center"],buttons[choice])<5]
            if len(same)!=1:
                return
            client.click(same[0]["center"])
            return
        if kind != "寻觅潜影":
            return
        if not client.backend.turn_camera(174,0,steps=6,gw=client.window):
            raise RuntimeError("Camera motion failed")
        time.sleep(.3)


def play(client, point):
    from .session import ChallengeScreenLost
    kind = point["kind"]
    if kind in BATTLES or point["task"] == "boss":
        return fight(client, point)
    if kind in SOLVERS:
        from azp import minigames
        client.wait(lambda f: active(f, kind), description=kind)
        client.challenge_screen = lambda f: active(f, kind)
        try:
            getattr(minigames, SOLVERS[kind])()
        except ChallengeScreenLost:
            pass
        finally:
            client.challenge_screen = None
            client.release()
        return
    if kind in GUIDES:
        from .explore_actions import chase
        return chase(client, "challenge", goal=kind)
    if kind in TIMED:
        from .explore_timing import song, unlock
        if kind == "花灵演奏":
            return song(client)
        if active(client.frame(),kind):
            return unlock(client)
        return
    if kind in SCENE:
        return scene_steps(client,point)
    if kind == "风铃草序列":
        return flashing_sequence(client,kind)
    if kind in BOARD:
        previous = None
        for _ in range(32):
            im = client.frame()
            if not active(im, kind):
                return
            move = board_step(im, kind)
            if not move or (move == previous and kind != "管道连通"):
                return
            if kind == "管道连通":
                identity = (move,hash(im.convert("L").resize((96,54)).tobytes()))
                if identity == previous:
                    return
            for xy in move:
                fresh = client.frame()
                if not active(fresh, kind) or (xy == move[0] and board_step(fresh,kind) != move):
                    return
                client.click(xy)
                time.sleep(.25)
            previous = identity if kind == "管道连通" else move
            if kind == "巡灵踏板":
                return
