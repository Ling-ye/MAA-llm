"""Keep the selected study order, quote and one-shot probe bound across stamina ticks."""
import io

from supervised_evidence import contained, need, stamp

TIERS = ("异维构象VII", "异维构象VIII")


def sweep_evidence(stage, screens):
    if stage == TIERS[0]:
        return {"stage","higher"} <= screens.keys()
    return stage == TIERS[1] and "stage" in screens


def top_tier(frame):
    """On the final card, confirm selection, three gold objectives and enabled auto."""
    import numpy as np
    frame.reject_prompt()
    frame.one("决策构象", (12,65,316,228))
    frame.one("08", (44,583,152,678))
    frame.one(TIERS[1], (142,594,419,650))
    frame.one("推荐等级55", (138,634,403,688))
    frame.one("作战奖励", (813,438,1046,519))
    frame.one("20",(1035,567,1121,627))
    frame.one("自律",(817,616,972,691))
    image = np.asarray(frame.image,dtype=int)
    r,g,b = image.transpose(2,0,1)
    gold = (r>165)&(g>105)&(g<226)&(r-b>65)
    need(gold[581:602,42:792].sum()>930 and image[632:655,843:870].mean()>180
         and all(110 <= gold[y-12:y+13,842:878].sum() <= 215 for y in (230,261,293)),
         "Final stage not selected, sweep unavailable or objectives incomplete")
    return TIERS[1]


def check_top_quote(root, before, raw):
    from daily_vision import Frame
    from supervised_evidence import sha
    facts = before["facts"]
    evidence = before["screens"]["stage"]
    payload = contained(root,evidence["path"]).read_bytes()
    need(sha(payload)==evidence["sha256"] and stamp(evidence["captured_at"]) <
         stamp(before["screens"]["primary"]["captured_at"]), "Changed stage or quote order")
    stage = Frame(payload,"gf2")
    need(top_tier(stage)==facts["stage"],"Wrong stage")
    quote = Frame(raw,"gf2")
    quote.reject_prompt()
    quote.one("自律准备",(520,69,785,170))
    quote.one("自律作战次数",(462,213,835,278))
    quote.one(str(facts["runs"]),(552,272,731,322))
    quote.one("消耗",(530,406,661,484))
    quote.one(str(facts["cost"]),(649,406,750,483))
    quote.one(str(facts["stamina"])+"/240",(1107,0,1234,80))
    quote.one("取消",(371,522,566,622))
    quote.one("确认",(722,525,906,617))
    need(facts.get("no_refill") is True and facts.get("natural_only") is True,
         "Only quoted natural stamina")


def verify_dot_sweep(root, now, before, previous=None):
    """The cycle receipt alone doesn't prove that the confirmation was dismissed."""
    import json
    from dot_daily import live_intent
    from gf2_cycle import AUTONOMOUS, require_targeted_study, selected_profile
    from gf2_native import cycle_game_day, journal_root
    from maa_source import PINS
    from supervised_evidence import seal, verify_record_evidence

    facts = before["facts"]
    token = facts["dot_intent"]
    grant = live_intent(root, now, "gf2", token, "breakthrough-sweep")
    quote = grant["quote"]
    need(selected_profile()["profile"] == AUTONOMOUS and before.get("guest_proof")
         and before["day"] == cycle_game_day(now)
         and before["screens"]["primary"]["sha256"] == grant["before"]["sha256"]
         and sweep_evidence(facts["stage"],before["screens"])
         and facts["stage"] == quote["stage"]
         and facts["stamina"] == quote["remaining"] and facts["cost_per_run"] == quote["cost"] == 20
         and type(facts["runs"]) is int and facts["runs"] == grant["count"]
         and 1 <= facts["runs"] <= 12 and facts["cost"] == 20 * facts["runs"]
         and facts.get("natural_only") is True and facts.get("no_refill") is True
         and 0 <= (now - stamp(grant["at"])).total_seconds() <= 60,
         "Require a fresh, reviewed Dot breakthrough quote")
    folder = journal_root(root) / before["day"]
    cycle = folder / "cycle-guarded.json"
    if (folder / "cycle-guarded-retry.json").is_file():
        cycle = folder / "cycle-guarded-retry.json"
        from gf2_native import verified_prestart_cancellation
        first = folder / "cycle-guarded.json"
        need(verified_prestart_cancellation(root, first, json.loads(first.read_bytes())),
             "Review earlier cycle before supplementary sweep")
    record = json.loads(cycle.read_bytes())
    need(record == seal(record) and record.get("game_day") == before["day"]
         and record.get("phase") == "cycle" and record.get("source_commit") == PINS["gf2"][2]
         and record.get("status") == "native_effect_verified" and record.get("monitor_state") == "settled"
         and len(record.get("settlement_images", [])) == 2, "Unsettled or changed GF2 cycle")
    verify_record_evidence(root, record["settlement_images"])
    require_targeted_study(root, now, record["guest"])
    need(quote["return_reviewed"] is True and quote["same_account"] is True
         and stamp(record["settlement_images"][-1]["captured_at"]) < stamp(before["at"]),
         "Check cycle confirmation and return before spending the new balance")
    if previous:
        if previous["status"] == "observed_ineligible":
            need(previous.get("reason") == "no_eligible_resource"
                 and previous["observation"]["binding"] == before["binding"]
                 and stamp(previous["observation"]["at"]) < stamp(before["at"]),
                 "Review the original insufficient-balance observation")
        else:
            need(previous["status"] == "verified" and previous["after"]["binding"] == before["binding"]
                 and stamp(previous["after"]["at"]) < stamp(before["at"]),
                 "Previous breakthrough unsettled or wrong instance")
        pending = [previous]
        while pending:
            entry = pending.pop()
            need(entry.get("before", {}).get("facts", {}).get("dot_intent") != token,
                 "Repeated breakthrough intent")
            pending.extend(entry.get("history", []))


def same_breakthrough(old, fresh, xy, stage=TIERS[0]):
    """Keep the entire confirmation, stage name and natural balance fixed."""
    from PIL import Image
    with Image.open(io.BytesIO(old)) as a, Image.open(io.BytesIO(fresh)) as b:
        need(a.size == b.size == (1920,1080) and 1190 <= xy[0] <= 1290 and 832 <= xy[1] <= 884,
             "Unsupported breakthrough confirmation")
        a,b=a.convert("RGB"),b.convert("RGB")
        need(stage in TIERS,"Unsupported breakthrough stage")
        label = (76,727,356,844) if stage==TIERS[0] else (76,890,356,1029)
        for box in ((365,144,1552,942),label,(1632,38,1825,75)):
            need(a.crop(box).tobytes()==b.crop(box).tobytes(),"Breakthrough quote, stage or stamina changed")
        low,high=b.crop((1190,832,1290,884)).convert("L").getextrema()
        need(low<90 and high>190,"No active confirmation")


def same_confirmation(old, fresh, xy, *, reviewing_balance=False):
    from PIL import Image, ImageChops
    with Image.open(io.BytesIO(old)) as a, Image.open(io.BytesIO(fresh)) as b:
        need(a.size == b.size == (1920,1080) and 1015 <= xy[0] <= 1410 and 915 <= xy[1] <= 962,
             "Unsupported study confirmation layout")
        a, b = a.convert("RGB"), b.convert("RGB")
        box = (200,150,1660,1000)
        need(a.crop(box).tobytes() == b.crop(box).tobytes(), "Study confirmation changed")
        if not reviewing_balance:
            # A translucent HUD introduces small brightness changes behind the digits.
            hud = (1615,22,1892,98)
            diff = ImageChops.difference(a.crop(hud), b.crop(hud))
            need(max(high for low, high in diff.getextrema()) <= 4, "Study balance changed")
        # Both the selected controls and the white label must still be visible.
        button = b.crop((1030,910,1400,968)).convert("L")
        low, high = button.getextrema()
        need(low < 90 and high > 190, "Missing study confirmation button")


def refresh_confirmation(root, prior, obs, now):
    from mumu_guest import proof
    need(prior and prior["status"] == "reserved" and not prior["history"],
         "Only the first unsubmitted study reservation may be refreshed")
    old = prior["before"]
    need(old["guest_identity"] == obs.get("guest_identity") and old["day"] == obs["day"]
         and old["binding"] == obs["binding"] and set(obs["screens"]) == {"primary"}
         and 0 < (now-stamp(old["at"])).total_seconds() <= 900,
         "Study review requires the original session and a fresh confirmation")
    original = proof(root, old["guest_proof"]["path"], "gf2", old["binding"], stamp(old["at"]))
    latch = contained(root, "state/guest-steps/" + original["integrity_sha256"] + ".json")
    need(latch.parent.is_dir() and not latch.exists(), "Study submission already recorded")
    new = obs["facts"]
    balance = new.get("stamina")
    need(type(balance) is int and old["facts"]["stamina"] <= balance <= old["facts"]["stamina"] + 4
         and {**old["facts"], "stamina":balance} == new, "Only natural recovery may change")
    first, latest = (rec["screens"]["primary"] for rec in (old, obs))
    need(stamp(latest["captured_at"]) > stamp(old["at"])
         and first["sha256"] == original["frame"]["sha256"], "Invalid study probe order")
    same_confirmation(contained(root, first["path"]).read_bytes(),
                      contained(root, latest["path"]).read_bytes(), new["confirm_xy"], reviewing_balance=True)
    obs["screens"] = {**old["screens"], "primary":latest}


def review_settlement(root, prior, review, bound, now):
    """Audit an upgrade or one natural tick. Never supplies a live input proof."""
    from mumu_guest import load, proof
    from mumu_daily import PACKAGES, VERSIONS, evidence, period, specific_review
    from supervised_evidence import integer, seal, sha

    item = "targeted-study"
    need(prior and prior["status"] == "reserved" and review["reservation"] == prior["integrity_sha256"],
         "Need the original pending study reservation")
    before = prior["before"]
    need(before["binding"] == bound and before["package"] == PACKAGES["gf2"]
         and before["maa_version"] == VERSIONS["gf2"] and before.get("guest_identity")
         and review["reviewed_same_stage_rewards_and_orders"] is True,
         "Review the same guest, order, stage and rewards")
    specific_review(item, "reserve", before, None)
    original = proof(root, before["guest_proof"]["path"], "gf2", bound, stamp(before["at"]))
    need(original["identity"] == before["guest_identity"] and "navigation_anchor" not in original
         and original["frame"]["sha256"] == before["screens"]["primary"]["sha256"],
         "Mismatched study confirmation")
    key = original["integrity_sha256"]
    latch = contained(root, f"state/guest-steps/{key}.json")
    tap = load(latch)
    need(tap == seal(tap) and tap["status"] == "reserved_no_replay" and tap["action"] == "tap"
         and tap["probe_sha256"] == key and tap["game"] == "gf2" and tap["item"] == item,
         "No matching study submission")
    submitted = stamp(tap["submitted_at"])
    need(stamp(before["at"]) <= submitted and period(item, submitted) == period(item, now),
         "Incorrect study submission time")
    proof(root, before["guest_proof"]["path"], "gf2", bound, submitted)
    refs = review["probes"]
    tick = review["facts"].get("natural_recovery") == 1
    exact = review["facts"].get("exact_debit") is True
    roles = ("balance","reward","primary") if exact else (("reward","balance","spent","primary") if tick else ("level_up","reward","balance","primary"))
    need(set(refs) == set(roles), "Need the exact settlement probe sequence")
    screens, sources = {}, {"tap": {"path": latch.relative_to(root).as_posix(), "sha256": sha(latch.read_bytes())}}
    last = submitted
    for role in roles:
        path = contained(root, refs[role])
        need(path.is_relative_to(contained(root, "evidence/guest")) and path.suffix == ".json"
             and path.stat().st_size <= 65536, "Invalid archived probe")
        captured = stamp(load(path)["captured_at"])
        need(last < captured <= now and (captured - submitted).total_seconds() <= (900 if exact and role=="primary" else 300),
             "Review consecutive study probes within five minutes of the original tap")
        doc = proof(root, path, "gf2", bound, captured)
        need(doc["identity"] == original["identity"] and "navigation_anchor" not in doc
             and stamp(doc["captured_at"]) == captured and doc["frame"]["raw_size"] == original["frame"]["raw_size"],
             "Changed study guest or screen")
        sources[role] = {"path": path.relative_to(root).as_posix(), "sha256": sha(path.read_bytes())}
        screens[role] = {**doc["frame"], "captured_at": captured.isoformat()}
        last = captured
    need(len({s["sha256"] for s in screens.values()}) == len(roles), "Repeated settlement frame")
    facts = review["facts"]
    if exact:
        need(not tick and facts.get("refill_or_purchase") is False and facts.get("targeted_order_complete") is True
             and facts.get("order_progress")=="2/2" and facts.get("runs")==before["facts"]["runs"]
             and facts.get("stage")==before["facts"]["stage"] and facts.get("stamina")==before["facts"]["stamina"]-before["facts"]["quoted_total"],
             "Review exact natural debit, rewards and completion")
        dismissed=load(contained(root,f"state/guest-steps/{key}-dismiss.json"))
        need(dismissed==seal(dismissed) and dismissed["item"]==item and dismissed["original_probe"]==key
             and dismissed["reward"]["frame"]["sha256"]==screens["reward"]["sha256"], "Need matching dismissed reward")
        for other in contained(root,"state/guest-steps").glob("*.json"):
            d=load(other)
            if d.get("game")=="gf2" and d.get("submitted_at") and submitted < stamp(d["submitted_at"]) <= last:
                need(d==seal(d) and "item" in d and d["item"] is None and d.get("action") in {"tap","swipe"}, "Subsequent item submission")
    elif tick:
        check_natural_tick(before["facts"],facts)
    else:
        need(integer(facts["commander_level"], 2) and facts["commander_level"] == facts["reward_level"]
         and integer(facts["reward_level"]) and integer(facts["level_up_stamina"])
         and facts["level_up_stamina"] == 30 and facts["level_up_visually_confirmed"] is True,
         "Review a single +30 commander upgrade and matching reward level")
    return {"at": last.isoformat(), "reviewed_at": now.isoformat(), "binding": bound,
            "package": before["package"], "maa_version": before["maa_version"], "desktop_state": "unknown",
            "day": before["day"], "guest_identity": original["identity"], "facts": facts,
            "study_settlement": sources, "screens": {k: evidence(root, v, stamp(v["captured_at"]) if exact else last) for k,v in screens.items()}}


def check_natural_tick(before, facts):
    from supervised_evidence import integer
    need(integer(facts.get("natural_recovery")) and facts["natural_recovery"]==1
         and facts.get("no_level_up_or_refill_reviewed") is True
         and "level_up_stamina" not in facts and "level_up_visually_confirmed" not in facts
         and before["order_progress"]=="0/2" and before["runs"]==2 and before["quoted_total"]==60
         and facts.get("order_progress")=="2/2" and facts.get("runs")==2
         and facts.get("spend_progress")=="60/60" and facts.get("spend_before")=="0/60"
         and facts.get("reward_experience")==60 and facts.get("refill_or_purchase") is False
         and facts.get("stage")==before["stage"] and integer(facts.get("stamina"))
         and facts["stamina"]==before["stamina"]-59, "Cannot prove a single natural tick")


def verify_exact_archive(root, record, bound):
    """Recheck the immutable exact-debit proof chain without changing the game."""
    from supervised_evidence import sha, seal
    from mumu_guest import load, proof
    original = record["history"][0]
    after = record["after"]
    refs = after["study_settlement"]
    need(set(refs)=={"tap","balance","reward","primary"}, "Incomplete archived study chain")
    need(original==seal(original) and original["status"]=="reserved", "Expected the original study reservation")
    for value in refs.values():
        need(sha(contained(root,value["path"]).read_bytes())==value["sha256"], "Archived evidence changed")
    # Re-evaluate the original reservation and review, using the original review
    # time, not a fabricated current time. The source frame dates remain intact.
    rebuilt=review_settlement(root, original, {
        "reservation":original["integrity_sha256"], "reviewed_same_stage_rewards_and_orders":True,
        "facts":after["facts"], "probes":{k:v["path"] for k,v in refs.items() if k!="tap"}},
        bound,stamp(after["reviewed_at"]))
    need(rebuilt==after, "Archived study result changed")
