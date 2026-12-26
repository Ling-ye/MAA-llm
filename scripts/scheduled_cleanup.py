"""Exact, reviewed adapters for the preflight coordinator; no global process kills."""
import io
import subprocess
import sys
import time

from project_paths import PROJECT, require_execution
from runner import game_day


def close_reviewed(root, game, review, hits, *, window_only=False):
    if window_only and game != "azur":
        raise ValueError("Window-only cleanup is for the dedicated Azur window")
    if game in ("arknights", "gf2"):
        from gf2_locked import close_locked, guest_host_session, vm_info
        from mumu_guest import Guest, config
        from mumu_daily import gf2_daily_completion
        guest = Guest(root, game, config(game))
        expected = [h for h in hits if h["name"] == f'mumu-vm-{guest.cfg["vm_index"]}']
        if len(expected) != 1 or review.suffix.lower() != ".json":
            raise ValueError("Expected one dedicated emulator and its sealed guest probe")
        current = vm_info(guest)
        if any(current[k] != expected[0][k] for k in ("pid", "created_timestamp")):
            raise ValueError("Dedicated emulator changed after inventory")
        require_execution(game)
        return close_locked(guest, review, check=guest_host_session,
                            completion_check=gf2_daily_completion if game == "gf2" else None,
                            partial_reason="Reviewed idle guest; scheduled batch cleanup")
    if review.suffix.lower() != ".png":
        raise ValueError("Cloud clients require a reviewed current idle PNG")
    if game == "endfield":
        if len(hits) != 1 or hits[0]["name"] != "maaend-cloud":
            raise ValueError("Only the dedicated idle CloudWeb window can be closed; no PC game or worker")
        from endfield_cloud import prior_attempts
        if prior_attempts(root, game_day(), "close"):
            raise ValueError("Reconcile unresolved Endfield submissions before reviewed preflight cleanup")
        result = subprocess.run(
            [sys.executable, "-B", "-X", "utf8", str(PROJECT/"scripts/workflow.py"), "step",
             "--game", game, "--step", "close", "--mode", "execute",
             "--home-evidence", str(review), "--partial-close-reason", "Reviewed idle cloud; scheduled batch cleanup"],
            capture_output=True, encoding="utf-8", text=True, timeout=45, check=True)
        import json
        return json.loads(result.stdout)

    if len(hits) != 1 or hits[0]["name"] != "azp-cloud":
        raise ValueError("Cannot close a shared browser or multiple CloudShell windows")
    if not 0 <= time.time() - review.stat().st_mtime <= 120:
        raise ValueError("Blue CloudShell idle review must be less than 2 minutes old")
    from PIL import Image, ImageChops, ImageStat
    from azur.handoff import _close, window_identity
    from azur.session import connect
    from azur.state import Journal, timestamp
    with connect(False, allow_daily_under_exploration_pause=True) as cloud:
        journal = Journal("daily-" + game_day(), root)
        pending = any(r.get("status") in ("pending", "unknown") for r in journal.rows.values())
        if pending and not window_only:
            raise ValueError("Reconcile the unresolved Blue daily submission before closing")
        if any(r.get("mutation_open") for r in journal.rows.values()):
            raise ValueError("Mutation choice still open")
        if cloud.window.pid != hits[0]["pid"]:
            raise ValueError("Blue CloudShell process changed after inventory")
        window = window_identity(cloud.window.hwnd, cloud.window.pid)
        actual = cloud.frame().convert("RGB")
        with Image.open(io.BytesIO(review.read_bytes())) as saved:
            if saved.size != actual.size or max(ImageStat.Stat(ImageChops.difference(saved.convert("RGB"), actual)).mean) > 7:
                raise ValueError("Blue CloudShell no longer matches its reviewed idle screen")
        request = {"window": window}
        if not window_only:
            from azur.daily_return import finish
            final = finish(cloud, journal)
            if final["status"] != "verified":
                raise RuntimeError("Daily boss return and map difficulty not verified")
            request["daily_return"] = final
        else:
            request["window_only"] = True
            if pending:
                from azur.handoff import daily_idle
                request["retained_seed_orders"] = daily_idle(cloud, journal)
        cloud.check()
        path = root / "state/scheduled-daily/azur-reviewed-close.json"
        result = _close(window, path, {"time": timestamp(), **request})
        from runner import atomic_json
        atomic_json(path, result)
        return result
