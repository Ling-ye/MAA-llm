"""Read-only, separately expiring GF2 periodic observations. No game input or claim receipts."""
import json
import re
from datetime import timedelta, timezone

from supervised_evidence import Blocked, contained, integer, need, stamp

CN = timezone(timedelta(hours=8))
CHECKS = {
    "peak": ("峰值推定", "关卡绿勾只表示达标。通关后返回阶群总览，单独打开周期报酬并核对领取结果"),
    "boss": ("首领挑战·常规", "分开核对已挑战次数、剩余凭证、挑战目标和评级"),
    "branch": ("首领挑战·歧路", "单独核对开放条件、凭证与奖励红点"),
    "drill": ("扩编实练", "普通目标、已领奖档和下一关分开核实"),
    "enhanced": ("激化实练", "先查解锁条件，单独记录激化目标和奖励"),
    "leisure": ("逸趣导算", "核对周期进度和最后一档领取勾"),
}


def review_one(key, row, captured, now):
    need(captured <= now, "Future evidence")
    reset = stamp(row["reset_at"]) if row.get("reset_at") is not None else None
    if reset is not None:
        need(reset > captured, "Reset predates capture")
        if now >= reset:
            return {"status": "expired"}
    need("progress" in row or "objectives" in row or "tickets" in row or row.get("rewards") in
         ("claimable", "claimed_available", "locked"), "No observations")
    result = {"status": "reviewed" if reset else "check_reset",
              "observed_at": captured.astimezone(CN).isoformat(timespec="minutes"),
              "reset_at": reset.astimezone(CN).isoformat(timespec="minutes") if reset else None}
    for name in ("progress", "objectives"):
        if name not in row:
            continue
        need(isinstance(row[name], list) and len(row[name]) == 2, "Invalid counter pair")
        done, total = row[name]
        need(integer(done) and integer(total, 1) and done <= total, "Invalid counter")
        result[name] = [done, total]
        result["remaining_" + name] = total - done
    if re.fullmatch(r"branch-(?!00)[0-9]{2}", key):
        name = row.get("boss_name")
        need(isinstance(name, str) and re.fullmatch(r"[一-鿿a-zA-Z0-9·?？ -]{1,24}", name)
             and name == name.strip(), "Invalid boss name")
        result["boss_name"] = name
    if "tickets" in row:
        need(key in ("boss", "branch") and integer(row["tickets"]), "Invalid ticket count")
        result["tickets"] = row["tickets"]
    rewards = row.get("rewards", "unknown")
    need(rewards in ("unknown", "claimable", "claimed_available", "locked"), "Invalid reward state")
    result["rewards"] = rewards
    return result


def periodic_review(root, now):
    """A checked counter is only an operator reading, never evidence that all rewards were collected."""
    from mumu_daily import binding
    from mumu_guest import load, proof
    checks = []
    modes = dict(CHECKS)
    # Each OB stage has independent rewards. Leave the overview unreviewed
    # when only some encounters have been checked.
    try:
        folder = contained(root, "state/gf2-periodic")
        for path in folder.glob("branch-[0-9][0-9].json"):
            if path.stem != "branch-00":
                modes[path.stem] = (f"歧路 {path.stem[-2:]}", "分别核对参与奖励和各阶段分数或击杀目标")
    except (Blocked, OSError):
        pass
    for key, (title, hint) in sorted(modes.items()):
        item = {"id": key, "title": title, "check": hint, "status": "unreviewed"}
        try:
            path = contained(root, f"state/gf2-periodic/{key}.json")
            if key == "branch" and len(modes) > len(CHECKS):
                item["check"] = "逐个查看未核实的首领，已记录的首领单列"
            elif path.is_file():
                need(path.stat().st_size <= 65536, "Review file too large")
                row = json.loads(path.read_text(encoding="utf-8-sig"))
                need(isinstance(row, dict) and row.get("id") == key, "Wrong mode")
                ref = row["probe"]
                need(isinstance(ref, str) and re.fullmatch(r"evidence/guest/[0-9a-f]{32}[.]json", ref), "Expected guest frame")
                # Validate the archive at capture time, then check its own reset against now.
                source = contained(root, ref)
                need(source.is_relative_to(contained(root, "evidence/guest")) and source.stat().st_size <= 65536,
                     "Invalid probe path")
                captured = stamp(load(source)["captured_at"])
                frame = proof(root, ref, "gf2", binding("gf2"), captured)
                need("navigation_anchor" not in frame, "Full frame required")
                item.update(review_one(key, row, captured, now))
                if "boss_name" in item:
                    item["title"] += " · " + item["boss_name"]
        except (Blocked, ValueError, TypeError, OSError, KeyError, AttributeError):
            item["status"] = "invalid_evidence"
        checks.append(item)
    checks.sort(key=lambda item: (item.get("rewards") != "claimable", item.get("reset_at") or ""))
    return {"automatic_input": False, "checks": checks}
