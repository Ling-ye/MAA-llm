"""Deterministic, offline rules shared by Dot previews and dispatch. No game I/O."""
import datetime as dt

from runner import TZ
from supervised_evidence import integer, need, stamp


# Only these named safety reviews can unlock a rejected attempt. A route name is
# never a shell command and never authorizes a claim, purchase, or stage replay.
RECOVERY = {
    "arknights": {"friend-visit": "mumu_daily.py recover-friend-no-input"},
    "gf2": {item: "mumu_daily.py review-rejected-claim"
            for item in ("daily-free-box", "dispatch-production", "squad-daily-supply")},
    "endfield": {"recover-activity-rewards": "endfield_cloud.py reconcile-navigation"},
    "azur": {},
}

STAMINA = {"arknights": "chip-packs", "gf2": "breakthrough-sweep",
           "endfield": "currency-highest", "azur": "weapon-dungeon"}

# Known non-spending gestures. Never interpret an arbitrary button label as a
# navigation primitive. Unknown surfaces require a new, reviewed game-only frame.
NAVIGATION = {
    "gf2": {"anniversary": "gf2_locked.py exit-anniversary",
            "home-shop": "gf2_locked.py enter-shop"},
    "arknights": {"friend": "ark_friend_navigation.py"},
    "endfield": {"daily-page": "review-daily-page"},
    "azur": {"commission": "review-commission"},
}


def navigation(game, screen):
    if screen in NAVIGATION[game]:
        return {"action": "review_navigation", "screen": screen,
                "route": NAVIGATION[game][screen],
                "confirmations": 2, "reuse_old_frame": False}
    return {"action": "hold", "why": "unverified_navigation_or_submission"}


def validate(config):
    need(config.get("schema") == 1 and type(config.get("enabled")) is bool,
         "Invalid dot-recovery policy")
    games = config["followup_games"]
    need(isinstance(games, list) and len(set(games)) == len(games)
         and set(games) <= STAMINA.keys(), "Invalid follow-up scope")
    for k in ("lead_minutes", "recheck_minutes"):
        need(integer(config[k], 1) and config[k] <= 720, "Invalid recovery timing")
    if config["enabled"]:
        need(isinstance(config["schedule_id"], str) and config["schedule_id"].strip()
             and dt.date.fromisoformat(config["start_game_day"]).isoformat() == config["start_game_day"],
             "Bind a private schedule and an activation game day")
    return config


def boundaries(day):
    midnight = dt.datetime.combine(dt.date.fromisoformat(day), dt.time(), TZ)
    return midnight + dt.timedelta(hours=5), midnight + dt.timedelta(days=1, hours=4)


def next_observation(game, stamina, observed, config):
    """Estimate *checks*, never a spend. Unknown rates must not be inferred from costs."""
    value, cap = stamina["remaining"], stamina.get("max")
    interval = dt.timedelta(minutes=config["recheck_minutes"])
    if value is None:
        return observed + interval
    threshold = 201 if game == "azur" else stamina.get("next_cost")
    if game == "arknights":
        threshold = 36
    elif game == "endfield":
        threshold = 80
    if threshold and value >= threshold:
        return observed
    full = stamina.get("full_at")
    if full:
        full = stamp(full)
        need(full >= observed and cap and value < cap, "Invalid recovery timer")
    seconds = stamina.get("seconds_per_point")
    if seconds is not None:
        need(integer(seconds, 1) and seconds <= 86400, "Invalid recovery interval")
    if game == "arknights":
        seconds = 360
    if seconds and cap:
        full = full or observed + dt.timedelta(seconds=seconds * max(0, cap - value))
    if game == "azur":
        # The first eligible point, not the time needed to reach full capacity.
        if seconds:
            return observed + dt.timedelta(seconds=(201 - value) * seconds)
        return min(observed + interval, full) if full else observed + interval
    if full:
        due = full - dt.timedelta(minutes=config["lead_minutes"])
        if threshold and seconds:
            due = max(due, observed + dt.timedelta(seconds=(threshold - value) * seconds))
        return max(observed, due)
    return observed + interval


def route(game, review, item=None):
    """Reduce native audit information to the next supervised step, never a game input."""
    if review.get("input_blocked"):
        return {"action": "hold", "why": "audit_unavailable"}
    pending = list(review.get("check_before_input", []))
    if game == "endfield":
        for key, status in review.get("review", {}).items():
            if key in review.get("isolated_failures", ()) and status == "failed" and item != key:
                continue
            if status not in {"verified", "verified_supervised", "missing", "recorded_limited",
                              "not_unlocked", "daily_activity_zero_input_not_retried", "partial_activity",
                              "wuling_verified_valley_headroom_insufficient", "verified_on_previous_route"}:
                pending.append(key)
    if game == "azur":
        if review["weapon"].get("mutation_open"):
            return {"action": "hold", "why": "mutation_choice"}
        if review.get("exploration_paused") and not review.get("daily_only_pause"):
            return {"action": "hold", "why": "stop"}
    if pending:
        return {"action": "reconcile_only", "pending": pending,
                "reviews": {k: RECOVERY[game][k] for k in pending if k in RECOVERY[game]}}
    if game == "endfield" and item == "recover-activity-rewards":
        states = review.get("review", {})
        if states.get(item) == "daily_activity_zero_input_not_retried":
            if states.get("claim-daily-rewards") != "missing":
                return {"action": "hold", "why": "daily_list_already_attempted"}
            return {"action": "verify_missing", "item": "claim-daily-rewards",
                    "omit": [item], "guard": "independent_daily_list_only"}
        return {"action": "hold", "why": "need_original_navigation_reconciliation"}
    if item in RECOVERY[game]:
        if item in review.get("do_not_repeat", ()):
            return {"action": "reconcile_only", "pending": [item],
                    "reviews": {item: RECOVERY[game][item]}}
        return {"action": "verify_missing", "item": item, "guard": RECOVERY[game][item]}
    if item is None:
        return {"action": "initial", "omit": review.get("do_not_repeat", [])}
    need(item == STAMINA[game], "Unexpected follow-up item")
    if game == "azur":
        if (review["weapon"]["verified"] or
                (review["weapon_record_exists"] and not review.get("weapon_recheckable"))):
            return {"action": "hold", "why": "review_original_weapon"}
        target = review["weapon"]["target"]
    elif game == "arknights":
        fallback = review["natural_sanity_fallback"]
        if not fallback.get("enabled") or review["chip_receipt"]["status"] not in ("drops_verified", "unattempted"):
            return {"action": "hold", "why": "check_active_event_or_chip_receipt"}
        target = fallback["stage"]
    elif game == "gf2":
        target = "highest_authorized_after_cycle"
    else:
        target = review.get("stamina_target", "T-Creds-V")
    return {"action": "read_live_balance", "item": item, "target": target, "natural_only": True}


def quote(game, choice, view):
    """Validate the reviewed live quote; the existing native adapter must still check it again."""
    need(choice["action"] == "read_live_balance" and view["target"] == choice["target"]
         and view.get("prior_settled") is True and view.get("natural_only") is True
         and integer(view["remaining"]) and integer(view["cost"], 1), "Review target and current balance")
    value, cost = view["remaining"], view["cost"]
    if game == "azur":
        need(view.get("tier") == 5 and 200 < value <= 300 and cost == 120
             and view.get("multiplier") == 3 and view.get("manual_claim") is True, "Invalid weapon V quote")
        return 1
    if game == "gf2":
        need(view.get("cycle_verified") is True and view.get("study_verified") is True
             and view.get("highest_verified") is True and view.get("same_account") is True
             and view.get("return_reviewed") is True and view.get("stage") in ("异维构象VII","异维构象VIII")
             and cost == 20 and value // cost <= 12,
             "Require the supported breakthrough quote after cycle confirmation")
    if game == "endfield":
        need(cost == 80 and view.get("multiplier") == 1 and value >= cost, "Only single-reward tier V")
        return min(4, value // cost)
    if game == "arknights":
        need(cost == 36 and value <= 999, "Invalid chip quote")
    need(value >= cost, "Insufficient balance")
    return value // cost
