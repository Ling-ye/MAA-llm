"""Supervised one-pot harvest and replanting. No purchases or uprooting."""
import argparse
import re
import time

from daily_vision import Frame, guest_frame
from gf2_locked import no_pending
from mumu_guest import Guest, config, load, record_frame, stop, utcnow
from project_paths import require_execution, runtime_root
from runner import game_day, game_lock
from supervised_evidence import contained, need, save, seal, stamp

PLANTS = ("三色堇", "幽蓝美人", "紫阳花", "番茄")
PLANT_NAME = "|".join(PLANTS)


def mature(frame):
    name = frame.one(PLANT_NAME, (875, 50, 1220, 115)).text
    frame.one("盛放值:90", (875, 105, 1250, 160))
    frame.one("可收获", (1090, 265, 1260, 330))
    frame.one(f"获得【{name}】", (910, 645, 1255, 694))
    return name


def choose(frame, old):
    """Compare only explicit stock counts. Never infer inventory from a card position."""
    need(old in PLANTS, "Unknown harvested plant")
    frame.reject_prompt()
    frame.one("请选择一个种子进行播种", (860, 0, 1279, 70))
    names = sorted(frame.find(PLANT_NAME, (980, 85, 1230, 535)), key=lambda hit: hit.center[1])
    need(len({x.text for x in names}) == len(names), "Duplicate seed labels")
    choices = []
    for label in names:
        y = label.center[1]
        if label.text == old:
            continue
        frame.one(f"成熟后可收获【{label.text}】", (980, y+10, 1250, y+46))
        row = (870, y-50, 1260, y+70)
        if frame.find(".*(不足|未拥有|未解锁|售罄|购买|锁定).*", row, .70):
            continue
        hints = frame.find(".*(拥有|库存|持有|数量).*", row, .65)
        stock = frame.find(r"(?:拥有|库存|持有|数量)[:：]?\d+", row)
        need(len(stock) == len(hints) <= 1, "Ambiguous seed stock")
        qty = int(re.search(r"\d+$", stock[0].text)[0]) if stock else None
        if qty != 0:
            choices.append((label.text, qty))
    need(choices, "No other free seed visible")
    if all(n is None for _, n in choices):
        return choices[0][0]
    need(all(n is not None for _, n in choices), "Partial seed counts")
    return max(choices, key=lambda pair: pair[1])[0]


def highlighted(frame, y):
    import numpy as np
    # Check both orange rules of this particular seed card.
    for edge in (y-44, y+75):
        crop = np.asarray(frame.image.crop((920, edge-5, 1200, edge+6)), dtype=int)
        r, g, b = crop.transpose(2, 0, 1)
        if ((r > 165) & (r-g > 65) & (g-b > 38)).mean(axis=1).max() < .85:
            return False
    return True


def target(frame, step, seed):
    frame.reject_prompt()
    need(not frame.find(".*(购买|铲除|充值|消耗|商城|晶条|是否花费).*", threshold=.70),
         "Purchase, replacement or cost prompt")
    if step == "harvest":
        mature(frame)
        return frame.one("收获", (900, 610, 1250, 650)).center
    need(seed in PLANTS, "Choose another reviewed seed")
    if step == "verify":
        frame.one(seed, (875, 50, 1220, 115))
        frame.one("生长阶段", (880, 250, 1100, 340))
        frame.one("0天", (1080, 222, 1260, 275))
        need(not frame.find("可收获"), "Not a new plant")
        return None
    frame.one("请选择一个种子进行播种", (860, 0, 1279, 70))
    label = frame.one(seed, (980, 85, 1230, 535))
    y = label.center[1]
    frame.one(f"成熟后可收获【{seed}】", (980, y+10, 1250, y+46))
    selected = highlighted(frame, y)
    if step == "select":
        need(not selected, "Seed already selected")
        return label.center
    need(step == "sow" and selected, "Expected selected seed border")
    frame.read((1032,640,1094,677), "确认", threshold=.88)
    return frame.one("确认", (1000, 630, 1120, 686), .8).center


def previous(root, folder, step, who, seed, at):
    for key in ("harvest", "select", "sow"):
        if key == step:
            break
        # The first seed can already be highlighted when the empty pot opens.
        if key == "select" and not (folder / "select.json").exists():
            continue
        entry = load(folder / (key + ".json"))
        if key == "harvest":
            original, plant = guest_frame(root, entry["latest"], "gf2", at, archive=True)
            need(original["identity"] == who and mature(plant) != seed, "Must change variety")
        if key == "sow" and step == "verify" and not (folder / "sow.result").exists():
            # The first post-sow capture can fall inside a black transition.
            # Only a read-only check of the actual plant can resolve this case.
            need(entry == seal(entry) and entry["step"] == key and entry["seed"] == seed
                 and entry["guest"] == who and stamp(entry["at"]) < at,
                 "Not the same sow request")
            original, before = guest_frame(root, entry["latest"], "gf2", at, archive=True)
            need(original["identity"] == who and target(before, "sow", seed),
                 "Missing original seed selection")
            continue
        result = load(folder / (key + ".result"))
        need(entry == seal(entry) and result == seal(result) and entry["step"] == key
             and result["request"] == entry["integrity_sha256"] and entry["guest"] == who
             and (key == "harvest" or entry["seed"] == seed), "Missing original garden step")
        doc, _ = guest_frame(root, result["probe"], "gf2", at, archive=True)
        need(doc["identity"] == who and stamp(entry["at"]) < stamp(doc["captured_at"]) <= at,
             "Garden frame not on this guest")


def run(root, step, ref, seed, submit):
    with game_lock(root, "gf2"):
        stop(root)
        no_pending(root)
        now = utcnow()
        doc, frame = guest_frame(root, ref, "gf2", now)
        day = game_day(now)
        need(game_day(stamp(doc["captured_at"])) == day, "Changed day")
        folder = contained(root, f"state/gf2-garden/{day}")
        path = folder / (step + ".json")
        need(not path.exists(), "Step already reserved. Inspect the original result")
        if step == "select":
            need(not (folder / "sow.json").exists(), "Sowing already requested")
        previous(root, folder, step, doc["identity"], seed, stamp(doc["captured_at"]))
        point = target(frame, step, seed)
        if not submit:
            return dict(status="preview", target=point)
        require_execution("gf2")
        guest = Guest(root, "gf2", config("gf2"))
        shot = guest.capture()
        new = Frame(shot[1], "gf2")
        need(shot[0] == doc["identity"] and target(new, step, seed) == point, "Changed guest or control")
        if step == "harvest":
            need(mature(frame) == mature(new), "Harvest target changed")
        if step in ("select", "sow"):
            need(not new.find(".*(不足|未拥有|未解锁|售罄|锁定).*", threshold=.70),
                 "Check seed availability before continuing")
            need([(v.text,v.center) for v in new.labels if v.score >= .9] ==
                 [(v.text,v.center) for v in frame.labels if v.score >= .9],
                 "Seed list changed. Review the current page")
        fresh = record_frame(root, shot)["probe"]
        need(guest.identity() == shot[0] and game_day() == day and
             (utcnow()-shot[2]).total_seconds() < 15, "Stale guest")
        stop(root)
        folder.mkdir(parents=True, exist_ok=True)
        entry = seal(dict(step=step, seed=seed, guest=shot[0], reviewed=ref, latest=fresh,
                          at=utcnow().isoformat(), status="plant_verified" if point is None else "reserved_no_replay"))
        save(path, entry, exclusive=True)
        if point is None:
            return dict(status="plant_verified", seed=seed, probe=fresh)
        stop(root)
        guest.adb("shell", "input", "tap", *(str(round(v*1.5)) for v in point))
        time.sleep(6 if step == "sow" else 2)
        # The sow animation can fade to black. Only capture again, never repeat the tap.
        from supervised_evidence import Blocked
        try:
            after = guest.capture()
        except Blocked as exc:
            if step != "sow" or "guest PNG flat or blank" not in str(exc):
                raise
            time.sleep(3)
            after = guest.capture()
        proof = record_frame(root, after)["probe"]
        need(after[0] == shot[0], "Guest changed after input, do not repeat")
        result = dict(status="submitted_review_required", request=entry["integrity_sha256"], probe=proof)
        save(path.with_suffix(".result"), result, exclusive=True)
        return result


if __name__ == "__main__":
    import json
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("step", choices=("harvest", "select", "sow", "verify"))
    p.add_argument("--probe-proof", required=True)
    p.add_argument("--seed")
    p.add_argument("--reviewed-free-action", action="store_true",
                   help="Confirmed account, prior result, in-stock selection and no cost")
    args = p.parse_args()
    print(json.dumps(run(runtime_root(), args.step, args.probe_proof, args.seed, args.reviewed_free_action)))
