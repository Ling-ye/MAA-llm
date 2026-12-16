"""Report each activity track against the last observed home action."""
from datetime import datetime


def _time(row):
    try:
        value = datetime.fromisoformat(row["time"])
        return value if value.tzinfo else None
    except (KeyError, TypeError, ValueError):
        return None


def activity_checks(rows):
    times = [_time(row) for key,row in rows.items()
             if (key.startswith(("seed/","home-")) or key in ("harvest","free-gift"))
             and row.get("status") in ("queued","verified","collected")]
    latest_home = max((v for v in times if v is not None), default=None)
    tracks = {}
    for name in ("daily-activity","weekly-activity"):
        row = rows.get(name,{})
        observed = _time(row)
        chests = row.get("activity_chests",{})
        states = {str(tier):chests.get(f"chest-{i}","unknown")
                  for i,tier in enumerate((20,40,60,80,100))}
        if not row:
            status = "missing"
        elif row.get("status") in ("pending","unknown"):
            status = "unresolved"
        elif latest_home and (not observed or observed < latest_home):
            status = "needs_recheck"
        elif (observed is not None and row.get("status") in ("verified","nothing_available")
              and row.get("claimable_activity_chests_cleared") is True
              and row.get("visible_claim_actions_remaining") == 0
              and all(s in ("claimed","locked") for s in states.values())):
            status = "checked"
        else:
            status = "partial"
        tracks[name] = {"status":status, "tiers":states, "observed_at":row.get("time")}
        if (status == "partial" and row.get("claimable_activity_chests_cleared") is True
                and all(s == "claimed" for s in states.values()) and row.get("unread_slots")):
            tracks[name]["unread_rows"] = list(row["unread_slots"])
    return tracks


def track_line(label, track):
    descriptions = {"needs_recheck":"家园操作后待复核", "missing":"未检查", "unresolved":"原领取待核对",
                    "partial":"部分待核对", "checked":"可领档已核清"}
    terms = {"claimed":"已领","locked":"锁定","claimable":"可领","unknown":"未识别"}
    tiers = "、".join(f"{n}{terms.get(s,'未识别')}" for n,s in track["tiers"].items())
    return f"{label}（{descriptions[track['status']]}）：{tiers}"
