"""A bounded exact cover fallback for unstarted single-colour, full circuit boards."""

from dataclasses import dataclass
import json


@dataclass(frozen=True)
class Move:
    piece: int
    x: int
    y: int
    clockwise: int
    cells: frozenset


def full_board(desc):
    """A one-count discrepancy is redundant only if every free cell must be covered."""
    w, h = desc["W"], desc["H"]
    if not (type(w) is int and type(h) is int and 2 <= w <= 7 and 2 <= h <= 7):
        return None
    hues = desc["HueList"]
    if (
        len(hues) != 1
        or desc["BannedBlockList"]
        or desc["LockedBlockList"] != [[]]
        or len(desc["ProjDescList"]) != 1
    ):
        return None
    profile = desc["ProjDescList"][0]
    cols, rows = profile["XProjList"], profile["YProjList"]
    if (
        len(cols) != w
        or len(rows) != h
        or sorted([h - x for x in cols] + [w - y for y in rows]) != [0] * (w + h - 1) + [1]
    ):
        return None
    pieces = desc["PuzzleList"]
    if not 1 <= len(pieces) <= 8:
        return None
    shapes = []
    for piece in pieces:
        raw = piece["Blocks"]
        if (
            abs(piece["Hue"] - hues[0]) > 6
            or not 1 <= len(raw) <= 9
            or not all(len(pt) == 2 and all(type(k) is int and abs(k) <= 3 for k in pt) for pt in raw)
        ):
            return None
        shape = frozenset(map(tuple, raw))
        if (0, 0) not in shape or len(shape) != len(raw):
            return None
        shapes.append(shape)
    if sum(map(len, shapes)) != w * h:
        return None
    return w, h, shapes


def solve(desc):
    try:
        board = full_board(desc)
    except (KeyError, TypeError, ValueError):
        return None
    if not board:
        return None
    w, h, shapes = board
    choices = {}
    for index, shape in enumerate(shapes):
        positions = {}
        for turns in range(4):
            for y in range(h):
                for x in range(w):
                    cells = frozenset((x + dx, y + dy) for dx, dy in shape)
                    if all(0 <= i < w and 0 <= j < h for i, j in cells):
                        positions.setdefault(cells, Move(index, x, y, turns, cells))
            shape = frozenset((-dy, dx) for dx, dy in shape)
        choices[index] = list(positions.values())
    budget = 30000

    def visit(used, remaining):
        nonlocal budget
        budget -= 1
        if budget < 0:
            return None
        if not remaining:
            return [] if len(used) == w * h else None
        options = {i: [m for m in choices[i] if not (used & m.cells)] for i in remaining}
        index = min(options, key=lambda i: len(options[i]))
        for m in options[index]:
            result = visit(used | m.cells, remaining - {index})
            if result is not None:
                return [m, *result]
        return None

    result = visit(frozenset(), set(choices))
    return sorted(result, key=lambda m: m.piece) if result else None


def centre(w, h, x, y):
    return round(640 + (x - (w - 1) / 2) * 61.44), round(360 + (y - (h - 1) / 2) * 61.2)


def failed_board(lines):
    """Only the recognition and failure logged during this one native operation count."""
    candidates = []
    failure = False
    for raw in lines:
        try:
            item = json.loads(raw)
        except (ValueError, UnicodeError):
            continue
        if not isinstance(item, dict) or "puzzle-solver/" not in str(item.get("caller", "")).replace(
            chr(92), "/"
        ):
            continue
        if "boardDesc" in item:
            candidates.append(item["boardDesc"])
        if item.get("message") in ("Placing puzzle piece", "Puzzle solved successfully"):
            return None
        if item.get("error") == "no solution found" and len(candidates) == 1:
            failure = True
    return candidates[0] if failure and len(candidates) == 1 else None


def projections_full(frame, desc):
    """Confirm every expected illuminated row and column bar in the current frame."""
    import numpy as np

    if frame.shape[:2] != (720, 1280):
        return False
    w, h = desc["W"], desc["H"]
    hsv = desc["HueList"][0]
    from PIL import Image

    hue, sat, val = (
        np.asarray(Image.fromarray(frame[:, :, :3][:, :, ::-1]).convert("HSV"))
        .astype(float)
        .transpose(2, 0, 1)
    )
    same = (abs((hue * 360 / 255 - hsv + 180) % 360 - 180) < 22) & (sat > 78) & (val > 65)
    for x in range(w):
        cx, _ = centre(w, h, x, 0)
        for j in range(h):
            y = round(360 - h * 30.6 - 10 - 9.36 * j)
            if same[y - 4 : y + 5, cx - 10 : cx + 11].sum() < 14:
                return False
    for y in range(h):
        _, cy = centre(w, h, 0, y)
        for i in range(w):
            x = round(640 - w * 30.72 - 10 - 9.36 * i)
            if same[cy - 10 : cy + 11, x - 4 : x + 5].sum() < 14:
                return False
    return True


def fallback(game, log, offset, proofs):
    if offset is None or not log.is_file():
        return False
    with log.open("rb") as stream:
        stream.seek(offset)
        desc = failed_board(stream.read(2_000_000).splitlines())
    moves = solve(desc)
    if not moves:
        return False
    for _ in range(2):
        view = game.inspect()
        if (
            not view.puzzle
            or view.world
            or view.danger
            or view.cost
            or view.combat
            or view.in_map
            or "重置" not in view.dialog
            or not projections_full(game.frame, desc)
            or occupancy(game.frame, desc)
        ):
            return False
    proofs.append(game.save("full-grid"))
    expected = set()
    for move in moves:
        proofs.append(place(game, desc, move, expected))
        expected.update(move.cells)
        if move != moves[-1] and occupancy(game.frame, desc) != expected:
            return False
    return True


def occupancy(frame, desc):
    import numpy as np

    w, h = desc["W"], desc["H"]
    if frame.shape[:2] != (720, 1280):
        raise ValueError("Unsupported frame")
    active = set()
    for y in range(h):
        for x in range(w):
            i, j = centre(w, h, x, y)
            patch = frame[j - 15 : j + 15, i - 15 : i + 15, :3].astype(np.int16)
            if ((patch.max(axis=2) - patch.min(axis=2) > 42) & (patch.max(axis=2) > 92)).mean() > 0.58:
                active.add((x, y))
    return active


def place(game, desc, move, expected):
    import time

    view = game.inspect()
    if (
        not view.puzzle
        or view.world
        or view.in_map
        or view.cost
        or view.danger
        or view.combat
        or occupancy(game.frame, desc) != set(expected)
    ):
        raise RuntimeError("Circuit changed before placement")
    game.check()
    x, y = centre(desc["W"], desc["H"], move.x, move.y)

    def send(job):
        if not game.wait(job, 4):
            raise RuntimeError("Circuit placement input unconfirmed")

    game.event("place_circuit", piece=move.piece, turns=move.clockwise)
    try:
        send(game.ctl.post_touch_down(1084 + 100 * (move.piece % 2), 170 + 101 * (move.piece // 2)))
        time.sleep(0.2)
        game.check()
        send(game.ctl.post_touch_move(x, y))
        time.sleep(0.28)
        for _ in range(move.clockwise):
            game.check()
            send(game.ctl.post_click_key(82))
            time.sleep(0.26)
    finally:
        game.ctl.post_touch_up().wait()
    time.sleep(0.65)
    game.snap()
    return game.save("placed-" + str(move.piece))
