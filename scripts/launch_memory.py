"""Admission for dedicated game clients. No game input or automatic retries."""
import ctypes
import os
import time

from project_paths import config_path
from runner import atomic_json, exclusive_lock, read_json

GAMES = ("arknights", "gf2", "endfield", "azur")


def policy():
    data = read_json(config_path("launch-memory.json"))
    costs = data["launch_mib"]
    reserves = data.get("reserve_by_game_mib", {})
    unrestricted = data.get("unrestricted_games", [])
    if (not isinstance(unrestricted, list) or any(type(g) is not str or g not in GAMES for g in unrestricted)
            or len(unrestricted) != len(set(unrestricted))):
        raise ValueError("Invalid unrestricted game list")
    if not isinstance(reserves, dict) or not reserves.keys() <= set(GAMES):
        raise ValueError("Invalid per-game reserve")
    if (not isinstance(costs, dict) or set(costs) != set(GAMES)
            or any(type(v) is not int or v <= 0 for v in [data["reserve_mib"], *costs.values(), *reserves.values()])):
        raise ValueError("Expected positive integer MiB for system reserve and all four clients")
    return data


def available_mib():
    """Available physical RAM (including reclaimable pages), never page file capacity."""
    if os.name != "nt":
        return None

    class MemoryStatus(ctypes.Structure):
        _fields_ = [("length", ctypes.c_uint32), ("load", ctypes.c_uint32),
                    ("total", ctypes.c_uint64), ("available", ctypes.c_uint64),
                    ("unused", ctypes.c_uint64 * 5)]

    status = MemoryStatus()
    status.length = ctypes.sizeof(status)
    try:
        if (ctypes.WinDLL("kernel32").GlobalMemoryStatusEx(ctypes.byref(status))
                and status.total and status.available <= status.total):
            return status.available // (1024 * 1024)
    except (OSError, AttributeError):
        pass
    return None


def choose(candidates, config, available, *, occupied=False, reserve=0):
    """Charge a cold start once. Already running clients are reflected in available RAM."""
    remaining = available
    chosen, waiting = [], {}
    if remaining is None:
        # When blind, prefer a verified existing window over opening any new one.
        candidates = sorted(candidates, key=lambda item: not item[1])
    for game, running in candidates:
        cost = 0 if running else config["launch_mib"][game]
        if remaining is None:
            if chosen or (occupied and not running):
                waiting[game] = "无法读取可用内存，等待单游戏串行"
                continue
        elif cost:
            required = max(reserve, config.get("reserve_by_game_mib", {}).get(game, config["reserve_mib"]))
            if cost > remaining - required and game not in config.get("unrestricted_games", []):
                waiting[game] = f"可分配 {max(0, remaining-required)} MiB，启动预计需要 {cost} MiB"
                continue
            # An explicitly exempt game may cold-start without a fixed memory gate.
            # Still charge its estimated usage for subsequent non-exempt games.
            reserve = required
            remaining = max(0, remaining - cost)
        chosen.append(game)
    return chosen, waiting


def other_client(game):
    # Only needed when Windows cannot report RAM. Uncertain inventory blocks a new start.
    from scheduled_daily import inventories, target_inventory
    host = inventories()
    return any(target_inventory(key, host) for key in GAMES if key != game)


def snapshot(root):
    """Account for launches whose working sets may not yet be visible to Windows."""
    available = available_mib()
    path = root / "state/launch-memory.json"
    previous = read_json(path) if path.exists() else None
    warming = bool(previous and 0 <= time.time() - previous["at"] < 60)
    budget = available
    reserve = 0
    if warming:
        ceiling = previous["remaining_mib"]
        reserve = previous.get("reserve_mib", 0)
        budget = None if available is None or ceiling is None else min(available, ceiling)
    return {"available_mib": available, "budget_mib": budget, "warming": warming, "warming_reserve_mib": reserve}


def before_launch(root, game):
    """Reserve headroom before issuing a cold launch, including simultaneous CLI calls."""
    config = policy()
    path = root / "state/launch-memory.json"
    with exclusive_lock(path.with_suffix(".lock"), wait_seconds=5):
        if (root / "STOP").exists():
            raise RuntimeError("STOP prevents game launch")
        sample = snapshot(root)
        reserves = dict(config.get("reserve_by_game_mib", {}))
        config = {**config,"reserve_by_game_mib":reserves}
        required = reserves.get(game, config["reserve_mib"])
        if game == "endfield" and "MAA_ENDFIELD_RESERVE_MIB" in os.environ:
            required = int(os.environ.pop("MAA_ENDFIELD_RESERVE_MIB"))
            if required <= 0:
                raise ValueError("Expected a positive Endfield launch reserve")
        reserves[game] = max(required, sample["warming_reserve_mib"])
        available = sample["budget_mib"]
        occupied = available is None and (sample["warming"] or other_client(game))
        allowed, reasons = choose([(game, False)], config, available, occupied=occupied)
        if not allowed:
            raise RuntimeError("waiting_memory: " + reasons[game])
        if (root / "STOP").exists():
            raise RuntimeError("STOP prevents game launch")
        left = None if available is None else max(0, available - config["launch_mib"][game])
        atomic_json(path, {"at": time.time(), "remaining_mib": left, "reserve_mib": reserves[game]})
