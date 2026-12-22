"""Offline Markdown result tables for scheduled and ad hoc game tasks."""
import json
import sys

HEADER = "| 说明执行项 | 执行具体内容 | 完成项 | 未完成项 | 未完成原因 |"
FIELDS = ("item", "detail", "completed", "unfinished", "reason")


def review_rows(items):
    if not isinstance(items, list) or not 1 <= len(items) <= 60:
        raise ValueError("Expected 1-60 checklist items")
    rows = []
    for item in items:
        if not isinstance(item, dict) or set(item) != set(FIELDS):
            raise ValueError("Expected five named checklist fields")
        if any(not isinstance(v, str) or len(v) > 300 for v in item.values()):
            raise ValueError("Checklist values must be text of at most 300 characters")
        row = tuple(item[k].strip() for k in FIELDS)
        task, detail, done, missing, why = row
        if not task or not detail or not (done or missing) or bool(missing) != bool(why):
            raise ValueError("Every unfinished task needs a reason")
        rows.append(row)
    return rows


def table(rows):
    def cell(value):
        text = " ".join(str(value).splitlines()).strip()
        return text.replace("\\", "\\\\").replace("|", r"\|").replace("<", "&lt;") or "—"

    lines = [HEADER, "| --- | --- | --- | --- | --- |"]
    for item, detail, done, missing, why in rows:
        lines.append("| " + " | ".join(map(cell, (item, detail, done, missing, why))) + " |")
    return "\n".join(lines)


def weapon_rows(check):
    target = f'{check["target"]} 第五级'
    if check["verified"]:
        yield "武器副本", target, check["progress"].removeprefix(target+"，"), "", ""
    elif check["skipped"]:
        yield "武器副本", target, "已核对体力", "按规则跳过", check["progress"]
    else:
        yield "武器副本", target, "", "挑战及三倍领奖待核实", check["progress"]
    known = check["mutation_status"] in ("occurred", "not_occurred", "not_applicable")
    if check.get("mutation_open"):
        yield "奇波因子突变", "领奖后监测", check["mutation"], "弹窗待处理", "已保留现场，不代选"
    elif known:
        yield "奇波因子突变", "领奖后监测", check["mutation"], "", ""
    else:
        yield "奇波因子突变", "领奖后监测", "", "未确认", "没有明确的突变结果证据"


def report(label, evidence):
    """The batch coordinator calls this only after checking client exit."""
    status = evidence["status"]
    outcome = {"complete": "完成", "partial": "部分完成", "blocked": "阻塞跳过"}[status]
    rows = [(label, f'本轮汇总（{evidence["attempts"]} 次尝试）',
             evidence["progress"] if status == "complete" else "",
             "" if status == "complete" else outcome, "" if status == "complete" else evidence["progress"])]
    if "checklist" in evidence:
        rows.extend(review_rows(evidence["checklist"]))
    else:
        rows.extend(("执行项", action, "已完成" if status == "complete" else "已执行", "", "")
                    for action in evidence["actions"])
    if "weapon_checklist" in evidence:
        rows.extend(weapon_rows(evidence["weapon_checklist"]))
    elif "experience_checklist" in evidence:
        old = evidence["experience_checklist"]
        rows.append(("旧版体力本", "原回执", old["experience"], "", ""))
        rows.append(("奇波因子突变", "原回执", old["mutation"], "", ""))
    for key, line in evidence.get("home_checklist", {}).items():
        task, _, detail = line.partition("：")
        done = evidence.get("home_verified", {}).get(key)
        rows.append((task, "家园日常", detail if done else "", "" if done else "待完成或核实",
                     "" if done else detail))
    if "activity_checks" in evidence:
        from azur.activity_status import track_line
        for key, title in (("daily-activity", "日活"), ("weekly-activity", "周活")):
            track = evidence["activity_checks"][key]
            if track.get("unread_rows"):
                rows.append((title, track_line(title, track), "五档宝箱已领", "任务行待复核",
                             "画面未读清 " + "、".join(track["unread_rows"])))
                continue
            checked = track["status"] == "checked"
            locked = "、".join(k for k, v in track["tiers"].items() if v == "locked")
            rows.append((title, track_line(title, track), "可领档已核清" if checked else "",
                         locked if checked else "档位复核", ("未解锁" if locked else "") if checked else "记录不完整或需复核"))
    if "daily_checks" in evidence:
        labels = {"safe-maintenance": "维护收取", "currency-highest": "理智本", "visit-friends": "好友访问",
                  "dijiang-cabins": "帝江号舱室", "credit-review": "信用商店复核",
                  "claim-daily-rewards": "每日奖励", "recover-activity-rewards": "活跃奖励复查"}
        for key, state in evidence["daily_checks"].items():
            if state in {"verified", "verified_supervised"}:
                continue
            title = labels.get(key, "信用商店" if key.startswith("credit-") else None)
            if title:
                reason = {"recorded_limited": "已有受限回执", "missing": "缺少回执",
                          "failed": "执行失败"}.get(state, "原记录未通过核验")
                rows.append((title, key, "", "待核实", reason))
    if "regional_checks" in evidence:
        from endfield_cloud_regions import checklist_rows
        rows.extend(checklist_rows(evidence["regional_checks"], evidence["ticket_balances"]))
    stamina = evidence["stamina"]
    if stamina["remaining"] is None:
        rows.append(("剩余体力", stamina["unit"], "", "未核实", "无有效读数"))
    else:
        capacity = f'/{stamina["max"]}' if stamina["max"] is not None else ""
        rows.append(("剩余体力", stamina.get("notice", stamina["unit"]), f'{stamina["remaining"]}{capacity} {stamina["unit"]}', "", ""))
    activity = evidence["activity_rewards"]
    if activity["status"] == "claimed_all":
        rows.append(("每日活跃奖励", activity["detail"], "已领齐", "", ""))
    else:
        gap = "未领齐" if activity["status"] == "not_claimed_all" else "未核实"
        rows.append(("每日活跃奖励", "核对领取状态", "", gap, activity["detail"]))
    if evidence.get("exit_verified") is True:
        rows.append(("游戏退出", label, "已核实退出", "", ""))
    return table(rows)


if __name__ == "__main__":
    print(table(review_rows(json.load(sys.stdin))))
