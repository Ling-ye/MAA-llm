"""One supervised GF2 garden visit. Start on the reviewed cultivation page."""
import argparse
import json
import subprocess
import time

import gf2_garden as garden
import mumu_daily as daily
import mumu_guest as mg
from daily_vision import guest_frame
from gf2_locked import guest_host_session, no_pending
from project_paths import PROJECT, install_path, local_config_dir, require_execution, runtime_root
from runner import game_day, game_lock
from supervised_evidence import Blocked, contained, need, stamp

ORDER = "commission-rest-rewards"


def policy():
    path = local_config_dir() / "gf2-garden.json"
    data = json.loads(path.read_text("utf-8-sig")) if path.is_file() else {}
    return {key: data.get(key) is True for key in ("enabled", "close_when_idle")}


def plan():
    return {**policy(), "step": "garden-daily", "start": "绿意栽培的培养页",
            "route": ["成熟才收获", "空盆选其他免费品种", "浇水", "领取浇水订单"],
            "finish": "close_when_idle 开启时，最后一项完成后查空闲、未决和新全帧，执行 close-guest 并核实游戏和专用实例退出。",
            "command": "workflow.py step --game gf2 --step garden-daily --mode execute --probe-proof <培养页完整探针>",
            "game_action_performed": False}


def open_garden(root, day):
    """Unconfirmed changes to the pot require inspection before another visit or exit."""
    folder = contained(root, f"state/gf2-garden/{day}")
    if not any((folder / (name+".json")).exists() for name in ("harvest","select","sow")):
        return False
    if not (folder / "verify.json").is_file():
        return True
    from supervised_evidence import seal, sha
    verified = mg.load(folder / "verify.json")
    sow = mg.load(folder / "sow.json")
    doc = mg.load(contained(root, verified["latest"]))
    need(verified == seal(verified) and verified["status"] == "plant_verified"
         and sow == seal(sow) and sow["step"] == "sow" and verified["step"] == "verify"
         and verified["seed"] == sow["seed"] and verified["guest"] == sow["guest"] == doc["identity"]
         and doc == seal(doc) and game_day(stamp(doc["captured_at"])) == day
         and stamp(sow["at"]) < stamp(doc["captured_at"]) <= stamp(verified["at"])
         and sha(contained(root, doc["frame"]["path"]).read_bytes()) == doc["frame"]["sha256"],
         "Invalid planting evidence")
    return False


def plant_state(frame):
    frame.reject_prompt()
    if frame.find("可收获", (1090,265,1260,330)):
        return "mature", garden.mature(frame)
    name = frame.one(garden.PLANT_NAME, (875,50,1220,115)).text
    frame.one("生长阶段", (880,250,1100,340))
    frame.one("浇灌", (930,450,1020,510))
    return frame.one("[01]/1", (933,515,1010,575)).text, name


def order_state(frame):
    frame.reject_prompt()
    frame.one("每日订单", (482,7,721,76))
    goals = frame.one(r".?每日指标\d+/\d+", (350,85,690,155)).text
    count = int(goals.split("指标")[-1].split("/")[0])
    y = frame.one("在活动层中绿意栽培浇水一次", (460,170,890,665)).center[1]
    frame.one("1/1", (380,y-41,485,y+15))
    if frame.green_tick(1140,y-15,17):
        return "claimed", count
    frame.one("领取", (1045,y-42,1230,y+13))
    return "ready", count


def cooking_claimed(frame):
    rows = frame.find("在活动层中进行一次美味烹调", (460,170,890,665))
    if len(rows) != 1:
        return False
    y = rows[0].center[1]
    return bool(frame.find("1/1", (380,y-41,485,y+15)) and frame.green_tick(1140,y-15,17))


def lobby(frame):
    # The navigation icons are stationary over an animated lounge.
    frame.one(r"Lv\.\d+", (600,0,770,84))
    for box, digest, size, tiles in (
        ((776,14,818,70), "79b970f6efeb8045a87876477586cf7688b9499ee28537bf4b273665b8c1ba58",
         734, "f0c2fff4ad4e9b50b3c3465ce780a4c9629292df6ba2455d0ad1118f8041dca7"),
        ((18,18,74,74), "a435ee27036446b691b387bf54f56a11c133273a1fabb878b39af9b63532498b",
         405, "ee7be989113ab408d219fd30ccab4a63e10f6dc20b289d512262237603972ee3"),
    ):
        icon = frame.image.crop(box)
        pixels = getattr(icon, "get_flattened_data", icon.getdata)
        core = [i for i,c in enumerate(pixels()) if min(c)>195]
        need(mg.pixel_mask_digest(core)==digest or
             (abs(len(core)-size)<=2 and mg.occupied_tiles_digest(core,*icon.size)==tiles),
             "Missing activity-floor controls")


def navigation(frame, step):
    """Only return non-spending navigation targets on a positively identified page."""
    frame.reject_prompt()
    if step == "loot":
        frame.one("获得道具", (440,45,875,170))
        return frame.one("点击空白处关闭", (410,553,892,707)).center
    if step in ("panel", "exit"):
        lobby(frame)
        return (797,43) if step == "panel" else (45,43)
    if step == "cultivation":
        frame.one("逸趣事件",(45,30,260,110))
        return frame.one("栽培",(320,30,540,110)).center
    if step == "empty":
        frame.one("栽培", (50,40,520,90))
        frame.one("当前未种植花朵.*", (300,285,995,460))
        return frame.one("前往", (910,560,1250,700)).center
    if step == "leave":
        frame.one("是否离开活动层[?]", (380,266,900,416))
        return frame.one("确认", (685,505,960,590)).center
    if step == "home":
        frame.one("战役推进", (970,41,1240,150))
        return frame.one("委托", (765,620,900,715)).center
    raise Blocked("Unknown navigation step")


def desktop_state():
    state = guest_host_session()["state"]
    # A disconnected guest can be reviewed over ADB, but its desktop lock is unknown.
    return "unknown" if state == "disconnected" else state


def native(script, *args):
    python = install_path("gf2") / "python/python.exe"
    result = subprocess.run([str(python), "-E", "-B", "-X", "utf8", str(PROJECT/"scripts"/script), *args],
                            capture_output=True, text=True, encoding="utf8", errors="replace")
    need(result.returncode == 0, "Inspect original native result, never replay: " + result.stdout[-350:])
    return json.loads(result.stdout.strip().splitlines()[-1])


class Visit:
    def __init__(self, root, ref):
        from gf2_native import cycle_game_day
        from maa_source import verify
        require_execution("gf2")
        need(policy()["enabled"], "Garden automation disabled")
        verify("gf2")
        self.root = root
        self.guest = mg.Guest(root, "gf2", mg.config("gf2"))
        self.day = game_day()
        need(self.day == cycle_game_day() and not open_garden(root, self.day), "Review reset or prior planting")
        need(not daily.load_record(root,"gf2",ORDER,mg.utcnow()), "Review previous order. Do not replay")
        self.ref = ref
        self.doc, self.frame = guest_frame(root, ref, "gf2", mg.utcnow())
        self.who = self.doc["identity"]
        need(game_day(stamp(self.doc["captured_at"])) == self.day, "Wrong garden day")
        self.check()

    def check(self):
        mg.stop(self.root)
        need(policy()["enabled"] and game_day() == self.day and self.guest.identity() == self.who,
             "Permission, day or guest changed")
        no_pending(self.root)

    def capture(self, delay=0):
        time.sleep(delay)
        with game_lock(self.root, "gf2"):
            self.check()
            shot = self.guest.capture()
            need(shot[0] == self.who, "Guest changed")
            self.ref = mg.record_frame(self.root, shot)["probe"]
            self.doc, self.frame = guest_frame(self.root, self.ref, "gf2", mg.utcnow())

    def nav(self, step):
        self.check()
        if step == "back":
            need(plant_state(self.frame)[0] == "1/1", "Verify watering before leaving")
            profile = mg.GARDEN_BACK
        else:
            point = navigation(self.frame, step)
            profile = mg.COMMISSION_TEXT if step == "home" else "exact"
        if profile == "exact":
            x,y = (round(i*1.5) for i in point)
            rect = [x-40,y-24,x+40,y+24]
        else:
            rect, (x,y) = mg.FIXED_TEXT[profile]
        shot = (self.who, contained(self.root,self.doc["frame"]["path"]).read_bytes(),
                stamp(self.doc["captured_at"]), self.doc["frame"]["raw_size"])
        ref = mg.record_frame(self.root, shot, rect, profile)["probe"]
        result = mg.gesture(self.root, self.guest, "tap", ref, [x,y], reviewed=True, navigation=True, item=None)
        need(result["status"] == "input_sent_effect_unverified", "Inspect last navigation")
        self.capture(3)

    def replant(self, old):
        garden.run(self.root, "harvest", self.ref, None, True)
        self.capture()
        self.nav("loot")
        self.nav("panel")
        if not self.frame.find("当前未种植花朵.*"):
            self.nav("cultivation")
        self.nav("empty")
        seed = garden.choose(self.frame, old)
        card = self.frame.one(seed,(980,85,1230,535))
        if not garden.highlighted(self.frame,card.center[1]):
            garden.run(self.root,"select",self.ref,seed,True)
            self.capture()
        need(garden.choose(self.frame,old) == seed, "Available seeds changed")
        garden.run(self.root,"sow",self.ref,seed,True)
        self.capture()
        garden.run(self.root,"verify",self.ref,seed,True)
        return seed

    def record_order(self, action, count):
        facts = dict(water_and_cooking_daily_rewards_only=True, watering_task_progress="1/1",
                     label="在活动层中绿意栽培浇水一次", progress="1/1", location=["委托","每日订单"])
        if action == "reserve":
            facts.update(current_exact_item_eligible=True, orders_before=count)
        else:
            facts.update(both_rest_rewards_accounted=True, orders_after=count)
        review = dict(game="gf2", item=ORDER, day=self.day, desktop_state=desktop_state(),
                      transport="mumu", supervised=True, exact_mumu_instance_reviewed=True, adb_device=True,
                      official_package_reviewed=True, decoded_fresh_guest_frame=True, no_unhandled_prompt=True,
                      cross_transport_history_reviewed=True, correct_account_home_reviewed=True,
                      expected_foreground_package_reviewed=True, facts=facts, probe_proof=self.ref,
                      **daily.binding("gf2"), package=self.who["package"], maa_version="v2.8.6",
                      screens=dict(primary=dict(**self.doc["frame"],captured_at=self.doc["captured_at"])))
        daily.mutate(self.root,"gf2",ORDER,action,review,None,mg.utcnow())

    def claim(self):
        self.check()
        state, count = order_state(self.frame)
        if state == "claimed":
            return "already_claimed"
        need(cooking_claimed(self.frame), "Check the separate cooking order before the joint receipt")
        self.record_order("reserve",count)
        result = native("mumu_guest.py","source-free-claim","--game","gf2","--item",ORDER,
                        "--probe-proof",self.ref,"--reviewed-frame")
        need(result["status"] == "input_sent_effect_unverified", "Review order receipt")
        self.capture_after_claim()
        need(order_state(self.frame) == ("claimed",count+1), "Need checked row and order count increase")
        need(cooking_claimed(self.frame), "Confirm both checked orders")
        self.record_order("verify",count+1)
        return "verified"

    def capture_after_claim(self):
        # Only the original reservation may be pending when reading its result.
        from gf2_native import guard_pending
        with game_lock(self.root,"gf2"):
            guard_pending(self.root)
            shot = self.guest.capture()
            need(shot[0] == self.who and self.day == game_day(), "Changed guest after order")
            self.ref = mg.record_frame(self.root,shot)["probe"]
            self.doc,self.frame = guest_frame(self.root,self.ref,"gf2",mg.utcnow())

    def run(self):
        from gf2_native import journal_root
        state, old = plant_state(self.frame)
        seed = old
        if state != "1/1":
            need(not (journal_root(self.root)/self.day/"watering.json").exists(),
                 "Watering already attempted, inspect before any plant change")
        if state == "mature":
            seed = self.replant(old)
            state, name = plant_state(self.frame)
            need(name == seed, "Plant changed")
        if state == "0/1":
            self.check()
            result = native("gf2_native.py","run","--phase","watering","--execute")
            need(result["status"] == "native_effect_verified", "Review original watering transaction")
            self.capture()
        need(plant_state(self.frame) == ("1/1",seed), "Watering not confirmed")
        self.nav("back")
        self.nav("exit")
        self.nav("leave")
        for _ in range(6):
            if self.frame.find("战役推进",(970,41,1240,150)):
                break
            self.capture(2)
        self.nav("home")
        return dict(status="garden_complete",previous=old,plant=seed,watered=True,
                    order=self.claim(),probe=self.ref)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--probe-proof")
    parser.add_argument("--reviewed-visit",action="store_true")
    args = parser.parse_args()
    if not args.reviewed_visit:
        print(json.dumps(plan(),ensure_ascii=False))
    else:
        try:
            need(args.probe_proof and policy()["enabled"],"Missing current cultivation proof or permission")
            print(json.dumps(Visit(runtime_root(), args.probe_proof).run(),ensure_ascii=False))
        except (RuntimeError, ValueError, TypeError, KeyError, OSError) as exc:
            print(json.dumps(dict(status="review_required",reason=str(exc),do_not_retry=True),ensure_ascii=False))
            raise SystemExit(2)
