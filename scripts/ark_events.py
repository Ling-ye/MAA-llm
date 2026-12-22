"""Read-only event agenda for the CN Arknights supervisor. No input or spending authority."""
import datetime as dt
import json

from ark_rerun import END, EVENT, START
from project_paths import config_path

STARS_END = "2026-12-23T03:59:00+08:00"
SHOP_END = "2026-12-30T03:59:00+08:00"


def agenda(now=None, profile=None):
    if profile is None:
        path = config_path("ark-rerun.json")
        profile = json.loads(path.read_text(encoding="utf-8-sig")) if path.is_file() else {}
    if (not isinstance(profile, dict) or profile.get("enabled") is not True
            or profile.get("review_events") is not True or profile.get("event") != EVENT
            or profile.get("stage") != "UR-6"):
        return []
    now = now or dt.datetime.now(dt.timezone.utc)
    if not dt.datetime.fromisoformat(START) <= now < dt.datetime.fromisoformat(SHOP_END):
        return []
    rows = []
    if now < dt.datetime.fromisoformat(STARS_END):
        rows.append(("星星不愿入睡", "白日梦集", "星光集市", "小仙女的赠礼", STARS_END))
    rows.append((EVENT, "浮空舱检修单", "平流层售楼处", "天空氧气瓶", SHOP_END))
    return [dict(event=name, tasks=tasks, shop=shop, currency=currency, closes_at=end,
                 battle_until=END if name == EVENT and now < dt.datetime.fromisoformat(END) else None)
            for name, tasks, shop, currency, end in rows]


def weekly_checks(now=None):
    """Game-day boundaries only. This schedule never authorizes a battle or a refill."""
    from runner import game_day

    day = dt.date.fromisoformat(game_day(now))
    reset = day + dt.timedelta(days=7 - day.weekday())
    return {"game_day": day.isoformat(), "reset_at": f"{reset}T04:00:00+08:00",
            "last_day": day.weekday() == 6,
            "checks": ["剿灭合成玉与每周上限", "周常和特勤奖励", "临期理智药库存与到期时间"]}


def sanity_note(remaining, capacity):
    if type(remaining) is not int or type(capacity) is not int or capacity <= 0 or remaining < capacity:
        return ""
    excess = remaining - capacity
    value = f"超过自然恢复上限 {excess} 点" if excess else "已达自然恢复上限"
    return f"理智 {remaining}/{capacity}，{value}，自然恢复暂停。按生效的作战计划核对剩余理智。"


def checklist(events):
    lines = []
    for event in events:
        if event["battle_until"]:
            lines.append("先看浮空舱检修单、蚀刻章和镀层。旧三星不代表复刻任务已完成。查 UR-4、UR-5 至 8 三星、EX 全部普通、EX-8 突袭及累计 10/25/40 次。"
                         "仅按本机授权优先补普通、EX 和突袭缺项，复核结算再分配剩余理智。")
        lines.append(f'{event["event"]}（{"战后再查" if event["battle_until"] else "仅收尾，禁止作战"}）'
                     f'分别查 {event["tasks"]} 和 {event["shop"]}，截至 {event["closes_at"]}。'
                     f'核对免费固定奖励及{event["currency"]}余额，兑换按本机授权。保留自选。')
    return lines


def archived_page(root, value, now):
    """Check a same-day observation for reporting only. Never authorize input from it."""
    from mumu_daily import binding
    from mumu_guest import checked_png, load, PACKAGES, package_from_component
    from runner import game_day
    from supervised_evidence import contained, need, seal, sha, stamp

    image = contained(root, value)
    directory = contained(root, "evidence/guest")
    probe = contained(root, image.with_suffix(".json"))
    need(image.parent == probe.parent == directory and image.suffix == ".png"
         and probe.stat().st_size <= 65536 and image.stat().st_size <= 20 * 1024 * 1024,
         "Expected an original game screenshot and guest probe")
    body = load(probe)
    need(body == seal(body) and body["schema"] == 1 and body["transport"] == "mumu-adb",
         "Changed game probe")
    who = body["identity"]
    bound = binding("arknights")
    need(who["game"] == "arknights" and who["package"] == PACKAGES["arknights"]
         and all(package_from_component(who[k]) == who["package"] for k in ("focus", "activity"))
         and type(who["vm_index"]) is int and who["vm_index"] == bound["vm_index"]
         and who["serial"] == bound["serial"], "Not the configured Arknights guest")
    at = stamp(body["captured_at"])
    need(at <= now and game_day(at) == game_day(now), "Outside current game day")
    raw = image.read_bytes()
    frame = body["frame"]
    need(contained(root, frame["path"]) == image and sha(raw) == frame["sha256"]
         and checked_png(raw) == frame["raw_size"], "Screenshot does not match its probe")
    return dict(path=image.relative_to(root).as_posix(), sha256=frame["sha256"], captured_at=at.isoformat())


def review_pages(events, pages, proof):
    """A supervisor must identify each page. File integrity alone never confirms a claim."""
    checked, missing = {}, []
    seen = set()
    for event in events:
        for label in (event["tasks"], event["shop"]):
            row = pages.get(label, {}) if isinstance(pages, dict) else {}
            if not isinstance(row, dict) or row.get("reviewed") is not True or not row.get("evidence"):
                missing.append(label)
                continue
            try:
                evidence = proof(row["evidence"])
            except (OSError, ValueError, TypeError, KeyError, RuntimeError, AttributeError):
                missing.append(label)
                continue
            if not evidence["path"].lower().endswith(".png") or evidence["sha256"] in seen:
                missing.append(label)
                continue
            seen.add(evidence["sha256"])
            checked[label] = evidence
    return checked, missing
