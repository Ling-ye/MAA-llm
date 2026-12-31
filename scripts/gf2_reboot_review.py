"""Review the same commander after a VM restart between study settlement and cycle start."""
import argparse
import json

from gf2_native import cycle_game_day, journal_root
from supervised_evidence import Blocked, contained, need, save, seal, stamp

ROLES = ("prior", "current", "orders", "effects", "queue")


def verify_restart(root, now, old, ident, study, review):
    """Also used by the embedded runtime, without importing the desktop OCR stack."""
    from mumu_guest import load, proof
    from mumu_daily import binding
    record = review.get("restart")
    need(record and review == seal(review) and record["study"] == study["integrity_sha256"]
         and set(review["probes"]) == set(record["digests"]) == set(ROLES),
         "Review the two account screens and all fresh session views after a reboot")
    settled = stamp((study.get("after") or study["observation"])["at"])
    reviewed = stamp(record["at"])
    need(settled < reviewed <= now and (now-reviewed).total_seconds() <= 300,
         "Restart review is stale")
    last = None
    images = set()
    for role in ROLES:
        path = contained(root, review["probes"][role])
        need(path.is_relative_to(contained(root, "evidence/guest")) and path.suffix == ".json"
             and path.stat().st_size <= 65536, "Expected a full original guest receipt")
        at = stamp(load(path)["captured_at"])
        doc = proof(root, path, "gf2", binding("gf2"), at)
        need(cycle_game_day(at) == cycle_game_day(now) and at <= reviewed
             and doc["identity"] == (old if role == "prior" else ident)
             and doc["integrity_sha256"] == record["digests"][role]
             and "navigation_anchor" not in doc and doc["frame"]["raw_size"] == [1920,1080],
             "Wrong session or altered restart evidence")
        if role == "prior":
            need(at < settled, "Require the original commander before study settlement")
        else:
            need(max(last, settled) < at and (now-at).total_seconds() <= 300,
                 "Use fresh, ordered views after the restart")
        last = at
        images.add(doc["frame"]["sha256"])
    need(len(images) == len(ROLES), "Duplicate restart views")


def check_views(orders, effects, queue):
    import numpy as np
    for frame in (orders, effects, queue):
        frame.reject_prompt()
    orders.one("每日订单", (510,15,700,82))
    goal = orders.one("在定向精研中获胜2次", (490,210,805,670))
    y = goal.center[1] - 14
    orders.one("2/2", (391,y-18,487,y+18))
    need(orders.green_tick(1140, y), "The completed study row must be checked")

    effects.one("菜品档案", (495,55,789,132))
    effects.read((247,199,367,229), "芝士烤土豆", threshold=.85)
    effects.one("攻击力提高25点。增益不可驱散。", (235,229,635,282))
    effects.read((245,430,324,461), "红枣茶", threshold=.85)
    effects.one("每消耗10情报拼图,可获取2~3数据链路", (251,458,767,526))
    effects.one("增益效果将于每日05:00重置", (420,576,882,646))

    queue.one("定向精研", (58,110,346,209))
    queue.one("优先执行循环设置中的配件选择", (371,187,855,255))
    queue.one("配件枪械", (372,300,630,362))
    queue.one("加入循环(列队|队列)", (936,628,1152,700))
    queue.one("开始循环", (98,599,363,700))
    # This toggle shows a white handle on the left and a dim cross on the right when off.
    bright = np.asarray(queue.image).min(axis=2) > 150
    need(bright[652:678,1156:1186].mean() > .72 and bright[652:678,1198:1222].mean() < .04,
         "Targeted study must stay outside the cycle")


def review_restart(root, refs):
    import mumu_guest as mg
    from daily_vision import guest_frame
    from gf2_cycle import recheck_cycle_session
    from gf2_locked import no_pending
    from gf2_tea_review import match_account
    from mumu_daily import load_record
    from runner import game_lock
    with game_lock(root, "gf2"):
        mg.stop(root)
        no_pending(root)
        now = mg.utcnow()
        folder = journal_root(root)/cycle_game_day(now)
        need(not (folder/"cycle-guarded.json").exists(), "Existing cycle must not be restarted")
        study = load_record(root, "gf2", "targeted-study", now)
        need(study and study["status"] in ("verified", "observed_already_done"), "Missing original study")
        views = [guest_frame(root, refs[key], "gf2", now, archive=key!="queue") for key in ROLES]
        ident = views[-1][0]["identity"]
        need(views[0][0]["identity"]["boot"] != ident["boot"], "Use only after a guest restart")
        match_account(views[0][1], views[1][1])
        check_views(*(pair[1] for pair in views[2:]))
        checked = mg.utcnow()
        data = seal(dict(same_account_reviewed=True, order_progress="2/2", drink="红枣茶",
                         meal="芝士烤土豆", current_effects_reviewed=True, study_disabled=True,
                         probes=refs, restart=dict(study=study["integrity_sha256"], at=checked.isoformat(),
                             digests={k:d["integrity_sha256"] for k,(d,_) in zip(ROLES,views)})))
        recheck_cycle_session(root, checked, ident, data)
        need(mg.Guest(root,"gf2",mg.config("gf2")).identity() == ident, "Guest changed")
        path = folder/("cycle-restart-"+data["integrity_sha256"][:24]+".review")
        mg.stop(root)
        folder.mkdir(parents=True, exist_ok=True)
        save(path, data, exclusive=True)
        return dict(review=str(path), game_action_performed=False)


if __name__ == "__main__":
    from project_paths import runtime_root, require_execution
    parser = argparse.ArgumentParser(description=__doc__)
    for field in ROLES:
        parser.add_argument("--"+field, required=True)
    parser.add_argument("--reviewed-same-account", action="store_true", required=True)
    args = parser.parse_args()
    try:
        require_execution("gf2")
        print(json.dumps(review_restart(runtime_root(), {k:getattr(args,k) for k in ROLES})))
    except (Blocked, KeyError, ValueError, TypeError, OSError, RuntimeError) as exc:
        raise SystemExit(str(exc))
