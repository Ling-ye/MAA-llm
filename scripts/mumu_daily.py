"""MuMu-first planning and evidence journal. Never launches or controls a game."""
import argparse
import datetime as dt
import json
import re
import unicodedata
from pathlib import Path

from gf2_periodic import periodic_review
from gf2_material_review import resolved as material_reviewed
from gf2_calendar import (ANNIVERSARY_END, ANNIVERSARY_START, EVENT_ITEMS, FREE_EVENTS, OBSERVE_ONLY,
                          ONCE, RELIC_SUPPLY, SIGNIN_SLOTS, check_observation, check_open, event_review,
                          relic_open, review_plan)
from gf2_zero_stamina import (
    DESTINY_SCOPE, DESTINY_START, destiny_scope,
    HERO_BRANCH_SCOPE, HERO_SCOPE, MATERIAL_SCOPE, daily_material_scope, MODES, QUOTAS, RESULT, SCOPE, activity_review, key_format, scope_key,
)
from ark_rerun import rerun_plan, check_scheduled_batch, begin_batch, batch_summary, check_balance
from ark_recruit_refill import review_skip as recruit_refill_skip, review_slot as recruit_refill_review, slot_number
from project_paths import config_path, require_execution, runtime_root
from runner import game_lock, read_json
from supervised_evidence import Blocked, contained, image_size, integer, need, save, seal, sha, stamp

ROOT = runtime_root()
TZ = dt.timezone(dt.timedelta(hours=8))
HEATDEATH_END = dt.datetime(2026, 11, 24, 8, 59, tzinfo=TZ)
PACKAGES = {"arknights": "com.hypergryph.arknights", "gf2": "com.Sunborn.SnqxExilium",
            "endfield": "com.hypergryph.endfield"}
VERSIONS = {"arknights": "v6.22.0", "gf2": "v2.8.6", "endfield": "v3.1.0"}
VALIDATION = {"arknights": "established_maa_adb_requires_current_readiness",
              "gf2": "supervised_adb_requires_current_guest_proof_when_locked_not_unattended",
              "endfield": "android_path_not_login_or_workflow_validated"}
# item : (required scope attestations, required visible result attestations)
ITEMS = {
    "arknights": {
        "sanity-tl9": ("tl9 exact_current_open_stage auto_deploy natural_sanity_only",
                       "same_stage_clear sanity_delta_verified"),
        "sanity-event-stage": (
            "explicit_stage_and_window_authorized exact_current_open_stage auto_deploy natural_sanity_only prior_sanity_runs_reviewed",
            "same_stage_clear exact_completed_count sanity_delta_verified"),
        "recruit-ready-hire": ("completed_candidates_only no_expedite_no_cancellation",
                               "no_completed_candidate_left"),
        "public-recruit": ("operations_v2 high_priority_tags_protected refresh_policy_reviewed expedite_limit_reviewed",
                           "recruitment_slots_verified refresh_and_expedite_delta_verified"),
        **{f"recruit-refill-slot-{slot}": ("same_slot_current_tags_reviewed", "same_slot_timer_and_cost_verified")
           for slot in range(1, 5)},
        "base": ("operations_v2 full_facility_rotation money_trade_drone_only",
                 "rotation_verified collection_verified drone_delta_verified"),
        "reception": ("no_clue_gift_or_discard all_seven_before_start", "exchange_active_verified"),
        "credit-claim": ("operations_v2 free_credit_collection_only", "credit_collection_verified"),
        "credit": ("operations_v2 recruitment_priority blacklist_respected no_forced_purchase",
                   "credit_delta_verified selected_items_verified"),
        "friend-visit": ("existing_friend_only no_social_changes", "friend_visit_verified"),
        "mail": ("mailbox_free_attachments_only", "mailbox_no_claimable_attachments"),
        "daily-rewards": ("daily_award_only no_originite", "daily_progress_and_claims_verified"),
        "weekly-rewards": ("weekly_award_only no_originite", "weekly_progress_and_claims_verified"),
        "close": ("configured_guest_app_only relevant_maa_worker_only", "guest_package_stopped helper_absent"),
    },
    "gf2": {
        "daily-free-box": ("daily_exact_box same_detail_free_zero one_daily_claim",
                           "daily_box_limit_exhausted claimed_rewards_verified paid_balance_unchanged"),
        "weekly-free-box": ("theme_selection weekly_exact_box same_detail_free_zero one_weekly_claim",
                            "same_weekly_offer_exhausted claimed_rewards_verified paid_balance_unchanged"),
        "squad-daily-supply": ("daily_refresh_supply selected_single_item existing_squad",
                               "selected_green_check independent_claim_log"),
        "squad-duty": ("current_duty_and_existing_team clear_objective no_extra_spend",
                       "stage_result deployment_and_rewards duty_completed_banner"),
        "squad-duty-supply": ("duty_trigger_supply selected_single_item existing_squad",
                              "selected_green_check independent_claim_log"),
        "dispatch-collect": ("original_dispatch_teams one_completed_batch", "team_results_and_rewards"),
        "dispatch-redispatch": ("original_roster_unchanged no_acceleration",
                                "all_reviewed_teams_in_progress timers_verified"),
        "dispatch-weekly-5": ("exact_weekly_tier_only", "selected_tier_claim_verified"),
        "dispatch-weekly-10": ("exact_weekly_tier_only", "selected_tier_claim_verified"),
        "dispatch-weekly-15": ("exact_weekly_tier_only", "selected_tier_claim_verified"),
        "dispatch-weekly-25": ("exact_weekly_tier_only", "selected_tier_claim_verified"),
        "dispatch-stored-puzzle": ("stored_puzzle_first_option no_consumables inventory_room_verified",
                                   "stored_puzzle_change_verified stamina_change_verified paid_balance_unchanged"),
        "dispatch-production": ("free_production_only no_other_dispatch_action", "production_rewards_verified"),
        "targeted-study": ("current_targeted_stage sweep_available natural_stamina_only no_refill",
                           "targeted_order_complete"),
        "breakthrough-sweep": ("highest_sweepable_tier natural_or_levelup_stamina_only no_refill",
                               "exact_tier_and_sweep_number rewards_and_stamina_delta"),
        "event-material": ("active_reviewed_event highest_reviewed_sweepable_stage existing_special_keys_only no_refill",
                           "event_reward_result special_key_delta"),
        "tea": ("existing_free_tea_audited daily_free_attempt_available", "tea_daily_complete effect_verified"),
        "cooking": ("standard_recipe first_serving_free no_more_servings", "cooking_daily_complete reward_or_effect_verified"),
        "watering": ("existing_flower_only no_seeds_or_fertilizer", "watering_daily_complete"),
        "commission-rest-rewards": ("water_and_cooking_daily_rewards_only", "both_rest_rewards_accounted"),
        "rest-room-order": ("rest_room_one_of_one single_free_reward", "rest_room_reward_claimed"),
        "squad-duty-order": ("daily_duty_one_of_one single_free_reward", "daily_duty_reward_claimed"),
        RELIC_SUPPLY: ("current_free_reward single_reward", "today_claimed five_items_checked"),
        **{event: ("current_free_reward single_reward", "reward_observed") for event in FREE_EVENTS},
        **{event: ("single_reward", "claimed_mark_visible") for event in OBSERVE_ONLY},
        "echo-plan-signin": ("echo_plan_visible selected_current_day free_reward_only", "same_slot_claimed"),
        "prewar-signin": ("active_prewar_supply selected_current_day", "current_signin_claimed"),
        "daily-rewards": ("daily_activity_rewards_only", "daily_activity_goal_met all_reward_tiers_accounted"),
        "close": ("configured_guest_app_only relevant_maa_worker_only", "guest_package_stopped helper_absent"),
    },
    "endfield": {
        "friend-visit": ("existing_friend_only no_social_changes", "friend_visit_verified"),
        "base-rewards": ("approved_quick_collection only_approved_base_items", "base_collection_verified"),
        "protocol-space": ("reviewed_target_inventory single_reward no_medicine_or_double",
                           "stage_and_inventory_delta_verified"),
        **{f"environment-monitoring-{site}": ("approved_monitoring_sites current_site_state_reviewed",
                                               "approved_site_results_individually_verified")
           for site in ("first-reviewed", "second-reviewed")},
        **{f"{action}-{region}": checks
           for action, checks in {
               "stock-sell": ("elastic_approved_regions only_existing_elastic_policy no_upload", "ticket_delta_verified"),
               "stock-buy": ("elastic_approved_regions no_stable_purchase no_upload", "ticket_delta_verified"),
               "tail": ("prior_transfer_list same_region correct_claimable_state", "tail_status_and_balance_verified"),
               "recycle": ("remote_collection_only same_region", "recycle_rewards_verified"),
           }.items() for region in ("valleyiv", "wuling")},
        **{f"valley-gift-{gift}": ("visible_positive_discount reviewed_single_valley_gift", "gift_and_balance_delta_verified")
           for gift in ("breeze-of-kjersch", "tidestone-specimen", "simonch-shawl", "frontiers-watch",
                        "aurylene-camera", "cosmic-gate-puzzle", "surfing-festival-ticket")},
        **{f"delivery-{site}": ("approved_warehouse_node current_order_and_reserve_review quick_transfer_only",
                               "node_results_and_settlement_state_verified")
           for site in ("originium-science-park", "origin-lodespring", "power-plateau", "wuling-city", "test-area")},
        "credit-claim": ("credit_claim_only", "credit_claim_delta_verified"),
        **{f"credit-{product}-{cycle}": ("exact_reviewed_target credit_price_and_daily_budget_reviewed",
                                       "credit_delta_and_target_verified")
           for cycle in range(5) for product in ("oroberyl", "arsenal-ticket")},
        **{f"credit-refresh-{cycle}": ("two_targets_reviewed exact_refresh_cost_and_daily_budget_reviewed",
                                       "credit_delta_and_refreshed_shelf_verified") for cycle in range(4)},
        "credit-final-review": ("last_shelf_and_both_targets_reviewed", "credit_budget_and_limit_outcome_reviewed"),
        "daily-rewards": ("daily_activity_rewards_only", "activity_100 all_reward_tiers_accounted"),
        "close": ("configured_guest_app_only relevant_maa_worker_only", "guest_package_stopped helper_absent"),
    },
}
WEEKLY = {"weekly-free-box", *(f"dispatch-weekly-{tier}" for tier in (5, 10, 15, 25))}
BEFORE_SWEEP = ("dispatch-stored-puzzle", "dispatch-production")
SKIP = {
    **{f"recruit-refill-slot-{slot}": {"top_senior_hold", "already_running", "no_permit"}
       for slot in range(1, 5)},
    "reception": {"missing_clues"},
    "sanity-tl9": {"stage_closed", "auto_deploy_unavailable", "no_eligible_resource"},
    "sanity-event-stage": {"stage_closed", "auto_deploy_unavailable", "no_eligible_resource"},
    "event-material": {"event_closed", "no_eligible_resource", "stage_unavailable"},
    "echo-plan-signin": {"event_closed", "not_yet_available"},
    "frontline-800": {"insufficient_points"},
    "frontline-1000": {"insufficient_points"},
    "prewar-signin": {"event_closed", "not_yet_available"},
    "dispatch-stored-puzzle": {"nothing_stored", "would_overflow"},
    "dispatch-production": {"nothing_stored"},
    "weekly-free-box": {"not_available_in_current_week", "not_yet_available"},
    "dispatch-collect": {"nothing_to_collect"},
    "dispatch-redispatch": {"teams_already_in_progress"},
    "squad-duty-supply": {"no_matching_eligible_supply"},
    "tea": {"not_yet_available"},
    "watering": {"no_existing_flower", "mature_existing_flower_not_waterable"},
    "cooking": {"no_eligible_free_recipe"},
    "breakthrough-sweep": {"no_eligible_resource", "stage_unavailable"},
    **{f"dispatch-weekly-{tier}": {"tier_not_yet_unlocked"} for tier in (5, 10, 15, 25)},
}


def game_day(now):
    return (now.astimezone(TZ) - dt.timedelta(hours=4)).date().isoformat()


def period(item, now):
    if key_format(item):
        return "activities"
    # These daily rewards and actions reset at 05:00 CN, after the general ledger day.
    if item in ("tea", "targeted-study", RELIC_SUPPLY):
        return (now.astimezone(TZ) - dt.timedelta(hours=5)).date().isoformat()
    day = game_day(now)
    if item not in WEEKLY:
        return day
    year, week, _ = dt.date.fromisoformat(day).isocalendar()
    return f"{year}-W{week:02d}"


ARK_REVIEW = {
    "recruit-ready-hire": "Review all four slots first. Use the reviewed Recruit page. An earlier attempt is not proof that no candidates remain.",
    "reception": "Check clues 1-7 separately. Record missing numbers or active countdown. Never give away or discard clues.",
    "public-recruit": "Check all four slots before and after. Hire ready candidates, use free refresh only, protect Top Operator, no expedite. Record permit and timer changes.",
    "base": "Review staffing and dorm counts, exhausted operators, pending output and clue capacity separately. Do not repeat a submitted shift.",
    "credit": "Compare both shelves and credit balances. Record pre-existing sold-out items separately.",
    "mail": "Confirm no unclaimed attachments. Check daily and weekly rewards on separate pages.",
}


def checklist(game):
    return [{**({"review": ARK_REVIEW[item]} if game=="arknights" and item in ARK_REVIEW else {}), "id": item, "period": "weekly" if item in WEEKLY else "daily",
             "before_checks": before.split(), "after_checks": after.split(),
             "allowed_skip_reasons": sorted(SKIP.get(item, ())),
             "first_review": list(BEFORE_SWEEP) if item == "breakthrough-sweep" else [],
             **({"optional_explicit_scope": True} if item == "sanity-event-stage" else {}),
             **({"reset_cn": "05:00", "before_roles": ["primary", "orders", "stage"],
                 "after_roles": ["primary", "balance", "reward"], "goal": 2, "cost_per_run": 30}
                if item == "targeted-study" else {}),
             **({"reset_cn": "05:00", "before_roles": ["primary", "confirm"],
                 "after_roles": ["primary", "drink_effect"]} if item == "tea" else {}),
            **({"reset_cn": "05:00", "optional_explicit_scope": True, "after_roles": ["primary","reward"]}
               if item == RELIC_SUPPLY else {}),
            **({"period": "event"} if item in ONCE else {}),
            **({"observe_only": True} if item in OBSERVE_ONLY else {}),
            **({"before_roles": ["primary", "recipe"], "after_roles": ["primary", "meal_effect"],
                 "ineligible_roles": ["primary", "regular"]} if item == "cooking" else {})}
            for item, (before, after) in ITEMS[game].items()]


def item_checks(game, item):
    if game == "gf2" and key_format(item):
        return SCOPE, RESULT
    need(item in ITEMS[game], "unknown item")
    return ITEMS[game][item]


def current_items(root, game, now):
    names = list(ITEMS[game])
    if game == "gf2":
        path = contained(root, "state/mumu/gf2/activities")
        names.extend(sorted(p.stem for p in path.glob("activity-*.json") if key_format(p.stem)))
    return names


def route(game, now=None):
    now = now or dt.datetime.now(TZ)
    plan = review_plan(now) if game == "gf2" else None
    active = {c["id"] for c in plan["reward_checks"]} if plan else set()
    return {"game": game, "transport": "mumu", "package": PACKAGES[game],
            "reviewed_maa_version": VERSIONS[game], "validation": VALIDATION[game],
            "native_fallback": False, "game_action_performed": False,
            "automatic_game_input": False,
            **({"rerun": rerun_plan(now)} if game == "arknights" else {}),
            "checklist": [row for row in checklist(game) if (row["id"] in active or row["id"] not in EVENT_ITEMS) and not (
                game == "gf2" and row["id"] == "event-material" and
                now >= HEATDEATH_END)],
            **({"supervised_review": plan,
                "opt_in_activity_scope": {
                "automatic": False, "required_input": "explicit one-stage scope",
                "modes": sorted(MODES), "quota_types": sorted(QUOTAS),
                "before_checks": SCOPE.split(), "after_checks": RESULT.split(),
                **({
                    "reviewed_material_batch": {"scope": daily_material_scope(game_day(now)), "max_runs": 6},
                    "reviewed_story_hero": {"scope": dict(HERO_SCOPE), "battle_control": False},
                    "reviewed_story_hero_branch": {"scope": dict(HERO_BRANCH_SCOPE), "battle_control": False},
                } if now < stamp(MATERIAL_SCOPE["cycle"]) else {}),
                **({"reviewed_material_batch": {"scope": destiny_scope(game_day(now)),
                                                "max_runs": 6, "reset_cn": "05:00"}}
                   if stamp(DESTINY_START) <= now < stamp(DESTINY_SCOPE["cycle"]) and
                   now.astimezone(TZ).hour != 4 else {}),
            }}
               if game == "gf2" else {})}


def path_for(root, game, item, now):
    return contained(root, f"state/mumu/{game}/{period(item, now)}/{item}.json")


def load_record(root, game, item, now):
    path = path_for(root, game, item, now)
    from gf2_material_review import recovery_file
    recovery = recovery_file(root, item) if game == "gf2" and key_format(item) else None
    if recovery and recovery.exists():
        original = read_json(path)
        record = read_json(recovery)
        need(record.get("lf_original") == original["integrity_sha256"]
             and record.get("status") in ("reserved", "verified", "unknown")
             and record["before"]["facts"].get("activity_scope") == original["before"]["facts"]["activity_scope"]
             and material_reviewed(root, item, now, original)
             and item == scope_key(destiny_scope(original["before"]["day"])),
             "LF recovery lost its original no-submit evidence")
    elif path.exists():
        record = read_json(path)
    else:
        return None
    need(seal(record) == record and record.get("schema") == 1 and
         (record.get("game"), record.get("item"), record.get("period")) ==
         (game, item, period(item, now)), "unreadable or mismatched receipt; do not retry")
    if record.get("status") == "deferred_choice":
        need(game=="gf2" and item=="echo-plan-signin" and record["reason"]=="unselected_reward"
             and record["original"]["status"]=="reserved" and seal(record["original"])==record["original"]
             and record["original"]["period"]==record["period"] and record["original"]["item"]==item
             and len(record["choice_evidence"])==5,"Invalid unselected Echo reward")
    elif record.get("status") == "reviewed_no_submission" and item != "tea":
        from gf2_no_input import valid_review
        valid_review(root, record)
    elif record.get("status") == "reviewed_no_submission":
        need(game == "gf2" and item == "tea" and len(record["history"]) == 1
             and record["history"][0]["status"] == "reserved"
             and seal(record["history"][0]) == record["history"][0]
             and len(record["cancellation"]) == 5
             and all(isinstance(entry,dict) and {"path","sha256"} <= entry.keys()
                     for entry in record["cancellation"]), "Invalid tea cancellation evidence")
    else:
        need(record.get("status") in ("reserved", "verified", "observed_already_done",
             "observed_ineligible", "unknown"), "invalid state; do not retry")
    from supervised_evidence import verify_record_evidence
    verify_record_evidence(root, record)
    if game == "gf2" and item == RELIC_SUPPLY and record["status"] == "reserved":
        from gf2_relic_review import reviewed, STATUS
        if reviewed(root,record):
            return seal(dict(record,status=STATUS,original=record["integrity_sha256"],
                             reason="supply_control_still_visible_after_reopen",do_not_retry=True,
                             reward_verified=False))
    if game == "gf2" and item == "daily-free-box" and record["status"] == "reserved":
        from gf2_box_review import reviewed
        if reviewed(root, record):
            return seal(dict(record,status="reviewed_effect",original=record["integrity_sha256"],
                             sold_out_verified=False))
    if game == "gf2" and item == "tea-cake-earned" and record["status"] == "reserved":
        from gf2_cake_review import reviewed
        if reviewed(root, record):
            return seal(dict(record, status="reviewed_effect", original=record["integrity_sha256"]))
    return record


def review_record(root, game, item, now):
    """Keep original daily paths. Never reopen a previous day's attempt for writing."""
    record = load_record(root, game, item, now)
    if game != "gf2" or item not in ONCE or not ANNIVERSARY_START <= now < ANNIVERSARY_END:
        return record
    first = ANNIVERSARY_START.date()
    day = dt.date.fromisoformat(game_day(now))
    for offset in range(1, (day - first).days + 1):
        previous = load_record(root, game, item, now.astimezone(TZ) - dt.timedelta(days=offset))
        if previous and previous["status"] != "observed_ineligible":
            need(not record, "Conflicting event receipts; inspect all attempts")
            record = previous
    return record


def dispatch_pair(root, now, bound=None):
    """Only a complete native pair can cover both empty manual slots."""
    from gf2_native import MANUAL_LEDGER, phase_path, verified_scope
    if not phase_path(root,"dispatch",now).is_file():
        return {}
    if any(review_record(root,"gf2",item,now) is not None for item in MANUAL_LEDGER["dispatch"]):
        return {}
    proof=verified_scope(root,"dispatch",now,bound or binding("gf2"))
    if not proof:
        return {}
    need(proof["phase"]=="dispatch" and proof["status"]=="native_effect_verified"
         and proof["day"]==game_day(now) and proof["facts"]==dict(completed=5,running=5,unchanged_leaders=True),
         "Review the native dispatch pair")
    return proof


def reported_state(root, game, now):
    rows = []
    dispatch = None
    for item in current_items(root, game, now):
        try:
            record = review_record(root, game, item, now)
            row = {"id": item, "period": record["period"] if record and item in ONCE else period(item, now),
                   "status": record["status"] if record else "unreviewed"}
            if game=="gf2" and item in ("dispatch-collect","dispatch-redispatch") and not record:
                if dispatch is None:
                    dispatch=dispatch_pair(root,now)
                row.update(dispatch)
            if game == "gf2" and item == "watering" and not record:
                from gf2_native import journal_root, verified_scope
                if (journal_root(root) / game_day(now) / "watering.json").is_file():
                    row.update(verified_scope(root, item, now, binding(game)) or {})
            if game == "gf2" and material_reviewed(root, item, now, record):
                row["resolution"] = "reviewed_no_submission"
            if item == "sanity-event-stage" and record and record.get("continuous") and record["status"] == "verified":
                row["batches"] = batch_summary(record)
            if record and "reason" in record:
                row["reason"] = record["reason"]
        except (Blocked, OSError, ValueError, TypeError, KeyError):
            row = {"id": item, "period": period(item, now), "status": "blocked_invalid_receipt"}
        rows.append(row)
    report = {**route(game, now), "day": game_day(now), "items": rows}
    if game == "gf2":
        pending = [row["id"] for row in rows
                   if row["status"] in {"reserved", "unknown", "blocked_invalid_receipt"}
                   and row.get("resolution") != "reviewed_no_submission"]
        report["review_before_input"] = pending
        report["event_review"] = event_review(report["supervised_review"], rows)
        report["event_review"]["periodic_review"] = periodic_review(root, now)
        opt = report["opt_in_activity_scope"]
        batch = opt.get("reviewed_material_batch")
        if batch:
            key = scope_key(batch["scope"])
            # A reviewed no-click attempt still occupies this day's batch.
            if pending or any(row["id"] == key and row["status"] != "unreviewed" for row in rows):
                del opt["reviewed_material_batch"]
    return report



GF2_DAILY_REQUIRED = (
    "daily-free-box", "dispatch-stored-puzzle", "dispatch-production",
    "breakthrough-sweep", "squad-duty", "squad-daily-supply", "squad-duty-supply",
    "dispatch-collect", "dispatch-redispatch", "tea", "cooking", "watering",
    "commission-rest-rewards", "daily-rewards",
)
GF2_WEEKLY_CHECKS = ("weekly-free-box", *(f"dispatch-weekly-{n}" for n in (5, 10, 15, 25)))
GF2_ACTIVITY_GOAL = 80
GF2_DAILY_REWARD_TIERS = (20, 40, 60, 80)


def gf2_reward_result(facts):
    activity, goal, tiers = (facts.get(k) for k in ("activity", "activity_goal", "claimed_tiers"))
    need(integer(activity, GF2_ACTIVITY_GOAL) and type(goal) is int and goal == GF2_ACTIVITY_GOAL,
         "GF2 daily activity must visibly reach the 80-point target")
    need(isinstance(tiers, list) and all(type(n) is int for n in tiers) and
         sorted(tiers) == list(GF2_DAILY_REWARD_TIERS),
         "GF2 daily reward tiers 20, 40, 60 and 80 must each be visibly claimed")
    return {"activity": activity, "goal": goal, "claimed_tiers": sorted(tiers)}


def gf2_mature_flower_skip(facts):
    """A harvest-ready existing flower cannot be watered; this never authorizes harvest."""
    value, goal = facts.get("bloom_value"), facts.get("bloom_goal")
    need(isinstance(facts.get("flower_name"), str) and bool(facts["flower_name"].strip()) and
         integer(value, 1) and type(goal) is int and value == goal and
         facts.get("visible_status") == "\u53ef\u6536\u83b7" and
         facts.get("water_control") in {"absent", "disabled"} and
         facts.get("garden_tooltip_reviewed") is True and facts.get("no_plant_mutation") is True,
         "current named mature flower tooltip and unavailable water control are required")


def gf2_daily_completion(root, now, *, bind=None):
    """Aggregate independently reviewed MuMu records; never access or mutate the game."""
    bound = (bind or binding)("gf2")
    day = game_day(now)
    rows, blockers, follow_up, pending = [], [], [], []
    reward_progress = None
    dispatch = None
    from gf2_cycle import AUTONOMOUS, selected_profile
    priority = ("targeted-study", "rest-room-order") if selected_profile()["profile"] == AUTONOMOUS else ()
    required = (*priority, *GF2_DAILY_REQUIRED, *GF2_WEEKLY_CHECKS)
    for item in current_items(root, "gf2", now):
        required_item = item in required
        row = {"id": item, "period": period(item, now), "required": required_item,
               "status": "unreviewed"}
        try:
            record = review_record(root, "gf2", item, now)
            if item in ("dispatch-collect","dispatch-redispatch") and not record:
                if dispatch is None:
                    dispatch=dispatch_pair(root,now,bound)
                if dispatch:
                    row.update(dispatch)
                    rows.append(row)
                    continue
            if item in ("watering","daily-rewards") and not record:
                from gf2_native import verified_scope
                scope = verified_scope(root, item, now, bound)
                if scope:
                    if item=="daily-rewards":
                        need(scope.get("phase")==item and scope.get("status") in
                             ("native_effect_verified","activity_verified_after_level"),
                             "Verify the independent daily activity receipt")
                        results = scope["facts"]
                        reward_progress = gf2_reward_result(dict(results,activity_goal=results["goal"]))
                    row.update(scope)
                    rows.append(row)
                    continue
            if record is not None:
                if item in ONCE:
                    row["period"] = record["period"]
                status = row["status"] = record["status"]
                if status == "observed_ineligible":
                    row["reason"] = record.get("reason")
                if status in ("reserved", "unknown"):
                    if material_reviewed(root, item, now, record):
                        row["resolution"] = "reviewed_no_submission"
                    else:
                        pending.append(item)
                if required_item and status in ("verified", "observed_already_done", "observed_ineligible"):
                    view = record["after" if status == "verified" else "observation"]
                    need(view["binding"] == bound and view["package"] == PACKAGES["gf2"]
                         and view["maa_version"] == VERSIONS["gf2"], "receipt guest/version mismatch")
                    seen = stamp(view["at"])
                    need(seen <= now and period(item, seen) == row["period"],
                         "receipt outside current period")
                    need(isinstance(view["screens"], dict) and "primary" in view["screens"],
                         "missing supervised primary after-frame")
                    archived_exact = item=="targeted-study" and status=="verified" and view["facts"].get("exact_debit") is True
                    if archived_exact:
                        from gf2_study_review import verify_exact_archive
                        verify_exact_archive(root,record,bound)
                    for shot in view["screens"].values():
                        evidence(root, shot, stamp(shot["captured_at"]) if archived_exact else seen)
                        need(period(item, stamp(shot["captured_at"])) == row["period"],
                             "screenshot outside current period")
                    facts = view["facts"]
                    if status == "observed_ineligible":
                        reason = record.get("reason")
                        need(reason in SKIP.get(item, ()) and game_day(seen) == day,
                             "ineligibility must be observed today for a recognized reason")
                        all_true(facts, "exact_ineligibility_visually_confirmed")
                        if item == "watering" and reason == "mature_existing_flower_not_waterable":
                            gf2_mature_flower_skip(facts)
                            # Harvesting later that day can make watering possible again.
                            from gf2_native import verified_scope
                            watered = verified_scope(root, item, now, bound)
                            if watered and watered["status"] == "native_effect_verified":
                                receipt = read_json(contained(root, watered["receipt"]))
                                need(stamp(receipt["before_image"]["captured_at"]) > seen,
                                     "Watering precedes the mature plant observation")
                                row.update(watered, prior_reason=row.pop("reason"))
                                rows.append(row)
                                continue
                        row["reason"] = reason
                        # A temporary inability to do a core action is not completion.
                        if reason in {"would_overflow", "stage_unavailable", "no_eligible_free_recipe"}:
                            blockers.append(item)
                        else:
                            follow_up.append(item)
                    else:
                        if item=="squad-duty" and status=="observed_already_done" and "cycle_duty" in view:
                            from gf2_recovery import check_duty_receipt
                            check_duty_receipt(root,view,day)
                            row["cycle_duty"]=view["cycle_duty"]
                        else:
                            all_true(facts, item_checks("gf2", item)[1])
                        if item == "targeted-study":
                            need(facts.get("order_progress") == "2/2", "Targeted study order incomplete")
                        if item == "daily-rewards":
                            reward_progress = gf2_reward_result(facts)
        except (Blocked, OSError, ValueError, TypeError, KeyError, AttributeError) as exc:
            row.update(status="blocked_invalid_receipt", reason=str(exc))
            if not required_item:
                pending.append(item)
        if required_item and row["status"] not in ("verified", "observed_already_done", "observed_ineligible"):
            blockers.append(item)
        rows.append(row)
    if priority:
        from gf2_native import verified_scope
        mail = {"id":"mail", "period":day, "required":True, "status":"unreviewed"}
        try:
            scope = verified_scope(root, "mail", now, bound)
            if scope:
                mail.update(scope)
            if mail["status"] not in ("native_effect_verified", "mail_reward_received_returned"):
                blockers.append("mail")
                if mail["status"] == "mail_unavailable_response_not_claimed":
                    mail.update(no_repeat=True, reason="empty_or_inventory_limit")
        except (Blocked, OSError, ValueError, TypeError, KeyError, AttributeError) as exc:
            mail.update(status="blocked_invalid_receipt", no_repeat=True, reason=str(exc))
            pending.append("mail")
        required = (*required, "mail")
        rows.append(mail)
    # List missing work in the safe order used by the supervised daily route.
    blocked = [item for item in required if item in blockers or item in pending]
    blocked += [item for item in pending if item not in required]
    return {"game": "gf2", "day": day, "transport": "mumu",
            "verification": "supervised_recorded_evidence_only",
            "status": "verified_complete" if not blocked else "partial",
            "verified_complete": not blocked, "daily_rewards": reward_progress,
            "blocked_items": blocked, "unresolved_attempts": pending,
            "next_review": blocked[0] if blocked else None,
            "ineligible_reviewed": follow_up,
            "event_review": {**event_review(review_plan(now), rows), "periodic_review": periodic_review(root, now)},
            "items": rows, "game_action_performed": False, "auto_replay": False}


def binding(game):
    path = config_path("mumu-supervised.json")
    binding = read_json(path)["emulators"][game]
    serial = binding.get("serial")
    match = isinstance(serial, str) and re.fullmatch(r"127\.0\.0\.1:([0-9]{1,5})", serial)
    need(binding.get("enabled") is True and match and 1 <= int(match[1]) <= 65535 and
         integer(binding.get("vm_index")), "configure and review an enabled exact local MuMu instance")
    for other, item in read_json(path)["emulators"].items():
        if other != game:
            need(item.get("serial") != serial and item.get("vm_index") != binding["vm_index"],
                 "MuMu identity must be dedicated; one instance or serial configured twice")
    return {"serial": serial, "vm_index": binding["vm_index"]}


def evidence(root, ev, now):
    seen = stamp(ev.get("captured_at"))
    age = (now - seen).total_seconds()
    need(0 <= age <= 300, "guest frame stale or from the future")
    path = contained(root, ev["path"])
    need(path.is_relative_to(contained(root, "evidence")) and path.suffix.lower() == ".png",
         "bind actual guest PNG under evidence/")
    need(path.stat().st_size <= 24 * 1024 * 1024, "guest frame too large")
    raw = path.read_bytes()
    need(raw.startswith(b"\x89PNG\r\n\x1a\n") and sha(raw) == ev.get("sha256"), "guest PNG changed")
    w, h = image_size(raw)
    need(w > 0 and h > 0 and w * 9 == h * 16, "need reviewed 16:9 guest frame")
    return {"path": path.relative_to(root.resolve()).as_posix(), "sha256": sha(raw),
            "captured_at": seen.isoformat()}


def all_true(review, fields):
    need(isinstance(review, dict) and all(review.get(x) is True for x in fields.split()),
         "missing explicit review: " + ", ".join(x for x in fields.split()
                                                  if not isinstance(review, dict) or review.get(x) is not True))


def frame(root, review, game, item, now, bound, *, close_result=False):
    need((review.get("game"), review.get("item"), review.get("day"), review.get("transport")) ==
         (game, item, game_day(now), "mumu"), "review game/item/day/transport mismatch")
    need(review.get("package") == PACKAGES[game] and review.get("maa_version") == VERSIONS[game] and
         review.get("serial") == bound["serial"] and type(review.get("vm_index")) is int and
         review.get("vm_index") == bound["vm_index"], "wrong guest serial/instance/package/version")
    need(review.get("desktop_state") in ("locked", "unlocked", "unknown"), "declare observed host lock state")
    if game == "endfield":
        raise Blocked("Endfield Android login/workflow not validated; plan/status only until reviewed adapter approval")
    all_true(review, "supervised exact_mumu_instance_reviewed adb_device official_package_reviewed decoded_fresh_guest_frame no_unhandled_prompt cross_transport_history_reviewed")
    if not close_result:
        all_true(review, "correct_account_home_reviewed expected_foreground_package_reviewed")
    else:
        all_true(review, "correct_guest_after_close_reviewed")
    if item in WEEKLY:
        need(review.get("reviewed_period") == period(item, now), "weekly period mismatch")
        all_true(review, "actual_weekly_cycle_reviewed")
    need(isinstance(review.get("facts"), dict), "review facts required")
    shots = review.get("screens")
    need(isinstance(shots, dict) and 1 <= len(shots) <= 8 and "primary" in shots, "guest evidence required")
    for key in shots:
        need(re.fullmatch(r"[a-z][a-z0-9_-]{0,31}", key), "invalid evidence role")
    by_role = {key: evidence(root, value, now) for key, value in shots.items()}
    need(len({e["sha256"] for e in by_role.values()}) == len(by_role), "duplicate evidence roles")
    result = {"at":now.isoformat(), "binding":bound, "day":game_day(now),
              "desktop_state":review["desktop_state"], "package":review["package"],
              "maa_version":review["maa_version"], "facts":review["facts"], "screens":by_role}
    if (game == "gf2" and (review["desktop_state"] != "unlocked" or review.get("probe_proof"))) or (game == "arknights" and review.get("probe_proof")):
        from mumu_guest import proof
        ref = review.get("probe_proof")
        need(isinstance(ref,str) and ref and not close_result,
             "locked or unknown GF2 host requires a current focused guest proof; close is not yet covered")
        doc = proof(root,ref,game,bound,now)
        need("navigation_anchor" not in doc, "use a full-frame proof for daily evidence, not a navigation anchor")
        primary, guest_frame = by_role["primary"], doc["frame"]
        if item == RELIC_SUPPLY:
            need(guest_frame["raw_size"] == [1920,1080], "Unsupported Suomi layout")
        need(primary["path"] == guest_frame["path"] and primary["sha256"] == guest_frame["sha256"] and
             stamp(primary["captured_at"]) == stamp(doc["captured_at"]),
             "review must cover the exact current ADB guest frame")
        path = contained(root,ref)
        result["guest_proof"] = {"path":path.relative_to(root.resolve()).as_posix(),
                                 "sha256":sha(path.read_bytes())}
        result["guest_identity"] = doc["identity"]
    return result


def reviewed_production(root, obs):
    """Link a new observation to the same guest's earlier native production collection."""
    from maa_source import PINS
    from supervised_evidence import verify_record_evidence
    day = obs["day"]
    folder = contained(root, f"state/gf2-native/{day}")
    path = folder / "dispatch-production.json"
    receipt = read_json(path)
    need(seal(receipt) == receipt and receipt["phase"] == "dispatch-production"
         and receipt["game_day"] == day and receipt["source_commit"] == PINS["gf2"][2]
         and receipt["guest"] == obs.get("guest_identity")
         and receipt["status"] == "native_effect_verified" and receipt["game_action_performed"] is True
         and receipt["before"]["state"] == "ready" and integer(receipt["before"]["stock"], 1)
         and receipt["after"] == {"state":"empty", "stock":0}, "Missing verified production transition")
    events = [name for _, name in receipt["events"]]
    need(events.count("DispatchCenter-collectResourceProduction") == 1
         and events.count("DotGF2CloseReward") == 1
         and events.index("DispatchCenter-collectResourceProduction") < events.index("DotGF2CloseReward"),
         "Production action proof incomplete")
    shots = [receipt[k] for k in ("before_image", "result_image", "after_image")]
    times = [stamp(shot["captured_at"]) for shot in shots]
    need(times[0] < times[1] < times[2] <= stamp(obs["at"])
         and all(game_day(t) == day for t in times)
         and len({s["sha256"] for s in shots}) == 3
         and all(contained(root, s["path"]).parent == folder/"dispatch-production-evidence" for s in shots),
         "Production frames do not prove the same collection")
    verify_record_evidence(root, receipt)
    return {"receipt":{"path":path.relative_to(root).as_posix(), "sha256":sha(path.read_bytes())},
            "reward":shots[1], "empty":shots[2], "stock_before":receipt["before"]["stock"]}


def duty_order_session(root, duty, obs):
    """After a reboot require the same completed stage on the same guest before claiming an order."""
    old = duty["after"]
    if old.get("guest_identity") == obs["guest_identity"]:
        return True
    from mumu_guest import proof
    from PIL import Image, ImageStat
    facts = obs["facts"]
    renewed = obs["screens"].get("completed_duty")
    if (not renewed or facts.get("same_squad_and_account_reviewed") is not True
            or old["day"] != obs["day"] or old["binding"] != obs["binding"]
            or old["facts"].get("duty_completed_banner") is not True
            or old["facts"].get("stage") not in ("每日要务I","每日要务V")):
        return False
    at = stamp(renewed["captured_at"])
    if not stamp(old["at"]) < at < stamp(obs["screens"]["primary"]["captured_at"]):
        return False
    latest = proof(root, facts["completed_duty_probe"], "gf2", obs["binding"], at)
    if (latest.get("navigation_anchor") or latest["identity"] != obs["guest_identity"]
            or stamp(latest["captured_at"]) != at or latest["frame"]["sha256"] != renewed["sha256"]
            or latest["frame"]["path"] != renewed["path"]):
        return False
    if any(old["guest_identity"].get(k) != v for k,v in latest["identity"].items() if k not in ("pid","boot")):
        return False
    first = old["screens"]["primary"]
    origin = contained(root, first["path"])
    need(sha(origin.read_bytes()) == first["sha256"], "Duty completion changed")
    with Image.open(origin) as before, Image.open(contained(root, renewed["path"])) as after:
        if before.size != (1920,1080) or after.size != before.size:
            return False
        for box in ((1300,155,1740,714), (1303,887,1783,958)):
            region = before.crop(box).convert("RGB")
            if max(ImageStat.Stat(region).stddev) < 10 or region.tobytes() != after.crop(box).convert("RGB").tobytes():
                return False
    return True


def specific_review(item, stage, data, record):
    f = data["facts"]
    before = record["before"]["facts"] if record and stage == "verify" else None
    if item == RELIC_SUPPLY:
        now = stamp(data["at"])
        need(relic_open(now) and now.astimezone(TZ).hour != 4 and data.get("guest_proof")
             and all(period(item, stamp(s["captured_at"])) == period(item, now) for s in data["screens"].values())
             and f.get("event") == "危区探遗" and f.get("page") == "索米的关怀"
             and f.get("objective") == "每日补给" and integer(f.get("depth"), 1) and f["depth"] <= 3
             and integer(f.get("price")) and f["price"] == 0 and "confirm_xy" not in f,
             "Review the current free Suomi supply at depth 1 to 3")
        if stage == "reserve":
            need(f.get("control") == "领取", "Need the available Suomi claim")
        else:
            need(f.get("control") == "今日已领取", "Review the claimed Suomi page")
            if before:
                need(f["depth"] == before["depth"] and "reward" in data["screens"]
                     and stamp(data["screens"]["reward"]["captured_at"]) < stamp(data["screens"]["primary"]["captured_at"]),
                     "Review Suomi reward then the same depth with five checked items")
    if (slot := slot_number(item)) is not None:
        recruit_refill_review(slot, stage, data, record)
    if item == "targeted-study":
        if stage == "reserve":
            progress = f.get("order_progress")
            runs = {"0/2": 2, "1/2": 1}.get(progress)
            xy = f.get("confirm_xy")
            need(runs and {"orders", "stage"} <= data["screens"].keys()
                 and isinstance(f.get("stage"), str) and f["stage"].startswith("定向·")
                 and integer(f.get("runs")) and f["runs"] == runs
                 and integer(f.get("cost_per_run")) and f["cost_per_run"] == 30
                 and integer(f.get("quoted_total")) and f["quoted_total"] == 30 * runs
                 and integer(f.get("stamina"), 30 * runs) and f.get("refill_or_purchase") is False
                 and isinstance(xy, list) and len(xy) == 2 and all(integer(v) for v in xy),
                 "Review the remaining targeted study order, stage, exact natural cost and confirmation")
        else:
            need(f.get("order_progress") == "2/2", "Targeted study order incomplete")
            if before:
                recovery = 0
                if "study_settlement" in data:
                    if f.get("exact_debit") is True:
                        need(set(data["study_settlement"])=={"tap","reward","balance","primary"}, "Missing exact study evidence")
                    elif "spent" in data["study_settlement"]:
                        from gf2_study_review import check_natural_tick
                        check_natural_tick(before,f)
                        need(set(data["study_settlement"])=={"tap","reward","balance","spent","primary"}
                             and "spent" in data["screens"],"Missing natural recovery evidence")
                        recovery = 1
                    else:
                        recovery = 30
                need({"reward", "balance"} <= data["screens"].keys() and f.get("stage") == before["stage"]
                     and integer(f.get("runs")) and f["runs"] == before["runs"]
                     and integer(f.get("stamina")) and f.get("refill_or_purchase") is False
                     and before["stamina"] + recovery
                     - f["stamina"] == before["quoted_total"],
                     "Review the same targeted stage, reward, count and stamina debit")
    if item == "reception" and stage in ("verify", "observe"):
        need(integer(f.get("exchange_remaining_seconds"), 1), "active clue exchange timer required")
    if item == "tea":
        tea_period = period(item, stamp(data["at"]))
        need(all(period(item, stamp(shot["captured_at"])) == tea_period for shot in data["screens"].values()),
             "tea evidence crosses actual 05:00 reset")
        need(f.get("recipe") == "红枣茶" and type(f.get("recipe_level")) is int and f["recipe_level"] == 4,
             "only the reviewed Lv4 red-date tea is covered")
        if stage == "reserve":
            need("confirm" in data["screens"] and f.get("confirmation_recipe") == f["recipe"]
                 and f.get("cost_reviewed_free") is True and f.get("fee_or_premium_prompt") is False
                 and type(f.get("free_uses_remaining")) is int and f["free_uses_remaining"] == 1,
                 "same named tea confirmation with one free use and no cost required")
        else:
            effect = f.get("effect_text")
            normalized = re.sub(r"[\s，,。]", "", unicodedata.normalize("NFKC", effect)) if isinstance(effect, str) else ""
            need("drink_effect" in data["screens"] and f.get("effect_type") == "饮品加成"
                 and normalized == "每消耗10情报拼图可获取2~3数据链路"
                 and f.get("cup_active_reviewed") is True and f.get("tea_task_progress") == "1/1",
                 "actual drink effect plus completed tea task required; cooking effect is not proof")
            if before:
                need(before.get("recipe") == f["recipe"], "result is not bound to the reserved beverage")
    if item == "cooking":
        need(f.get("recipe") == "芝士烤土豆" and f.get("menu") == "常规菜品",
             "only the reviewed standard baked potato route is covered")
        if stage == "reserve":
            need("recipe" in data["screens"] and f.get("recipe_control") == "下一步"
                 and f.get("final_control") == "确认邀请" and f.get("first_serving_free_visible") is True
                 and f.get("fee_or_premium_prompt") is False and f.get("cooking_task_progress") == "0/1",
                 "standard recipe and final invitation, actual first-free text and 0/1 required")
        else:
            need("meal_effect" in data["screens"] and f.get("cooking_task_progress") == "1/1"
                 and f.get("active_meal_effect_reviewed") is True,
                 "actual active meal effect and cooking 1/1 required")
            if before:
                need(before.get("recipe") == f["recipe"] and before.get("menu") == f["menu"],
                     "cooking result not bound to reserved recipe")
    if key_format(item):
        activity_review(item, stage, data, record)
    if item == "sanity-event-stage":
        stage_id, mode = f.get("stage"), f.get("mode")
        need(isinstance(stage_id, str) and re.fullmatch(r"[A-Z]{1,5}-[1-9][0-9]{0,2}", stage_id)
             and stage_id != "TL-9" and mode == "native-auto-deploy"
             and isinstance(f.get("event"), str) and bool(f["event"].strip()),
             "exact normal event stage and native auto-deploy only; TL-9 has a separate item")
        opened, closed = stamp(f.get("battle_starts_at")), stamp(f.get("battle_ends_at"))
        at = stamp(data["at"])
        need(opened < closed and closed - opened <= dt.timedelta(days=31),
             "short explicit battle window required, not shop deadline")
        if stage == "reserve":
            need("event_window" in data["screens"] and opened <= at < closed,
                 "fresh stage/window screenshots required before actual battle deadline")
            need(0 <= (at - stamp(data["screens"]["event_window"]["captured_at"])).total_seconds() <= 300,
                 "event evidence is stale")
            need(integer(f.get("sanity_per_run"), 1) and integer(f.get("planned_runs"), 1)
                 and f["planned_runs"] <= 100 and integer(f.get("natural_sanity_before"), 1)
                 and f["planned_runs"] * f["sanity_per_run"] <= f["natural_sanity_before"]
                 and f.get("refill_or_retry") is False,
                 "bounded count and sufficient current natural sanity required, no refills")
            if f.get("scheduled_rerun") is True:
                check_scheduled_batch(f, at)
        else:
            need("result" in data["screens"] and opened <= at and integer(f.get("completed_runs"), 1)
                 and integer(f.get("observed_sanity_spent"), 1),
                 "visible completion, run count and observed natural sanity cost required")
            if before:
                need(all(f.get(k) == before.get(k) for k in
                         ("stage", "mode", "event", "battle_starts_at", "battle_ends_at"))
                     and f["completed_runs"] == before["planned_runs"]
                     and f["observed_sanity_spent"] == f["completed_runs"] * before["sanity_per_run"],
                     "wrong stage/window/count/cost; inspect partial result without retry")
                if record.get("continuous"):
                    elapsed = stamp(data["screens"]["primary"]["captured_at"]) - stamp(record["before"]["at"])
                    check_balance(before, f, elapsed.total_seconds())
    if item == "daily-free-box":
        need(f.get("location") == ["商城", "品质甄选", "周期礼包", "每日礼包"] and
             f.get("product") == "每日补给箱" and f.get("price_text") == "免费" and
             type(f.get("price")) is int and f["price"] == 0 and integer(f.get("paid_balance")),
             "wrong daily free box, price or balance")
        if stage == "reserve":
            need(f.get("limit") == "日限购1/1" and f.get("control") == "购买", "daily box not eligible")
        else:
            need(f.get("limit") == "日限购0/1" and f.get("control") == "已售罄", "same daily box not exhausted")
            if before:
                need(f["paid_balance"] == before["paid_balance"] and "reward" in data["screens"],
                     "balance changed or reward overlay evidence missing")
    if item == "event-material":
        need(f.get("event") == "热寂悖论" and f.get("stage") == "DF-1-5 于乱流中 V" and
             f.get("material_mode") is True, "only the reviewed event/material stage is allowed")
        if stage == "reserve":
            need(stamp(data["at"]) < HEATDEATH_END,
                 "reviewed event battle deadline passed; no alternative event")
    if item == "squad-duty" and stage == "reserve":
        need(data.get("guest_proof") and "stage" in data["screens"]
             and f.get("stage") in ("每日要务I", "每日要务III", "每日要务V") and f.get("deployed") == 5
             and f.get("objective") == "全部歼灭"
             and data["screens"]["stage"]["sha256"] != data["screens"]["primary"]["sha256"],
             "Review the exact daily duty and unchanged five-person deployment")
    if item == "squad-duty" and before and before.get("stage") in ("每日要务I","每日要务V"):
        shots = data["screens"]
        need(f.get("stage") == before["stage"] and data.get("guest_proof")
             and {"result", "reward", "primary"} <= shots.keys()
             and len({shots[k]["sha256"] for k in ("result", "reward", "primary")}) == 3
             and stamp(shots["result"]["captured_at"]) < stamp(shots["reward"]["captured_at"])
             < stamp(shots["primary"]["captured_at"]), "Require duty victory, loot, then completed banner")
    if item == "squad-duty-supply":
        need(f.get("location") == ["班组", "补给", "分配中"] and f.get("product") == "要务补给·一"
             and f.get("source") == "委托触发" and isinstance(f.get("item_reference"), str)
             and bool(f["item_reference"].strip()), "wrong or ambiguous squad duty supply")
        need(f.get("claim_all") is False, "never claim all squad supply")
        if stage == "reserve":
            all_true(f, "selected_claim_available")
        else:
            need({"primary", "log"} <= data["screens"].keys() or
                 (f.get("same_frame_green_and_claim_log") is True and "reward" in data["screens"]),
                 "Need green check and claim log, plus original reward when on a single frame")
            if before:
                need(f["item_reference"] == before["item_reference"], "different squad supply item")
    if item in ("dispatch-stored-puzzle", "dispatch-production"):
        need(f.get("location") == ["委托", "每日订单", "调度室"], "wrong dispatch production/storage page")
        if item == "dispatch-stored-puzzle":
            need(f.get("selected_method") == "快速取出调度室储存情报拼图", "only the stored first option is allowed")
            for name in ("stored", "stamina", "stamina_capacity", "paid_balance"):
                need(integer(f.get(name)), "numeric storage, stamina, capacity and balance required")
            if stage == "reserve":
                need(f["stored"] > 0 and f["stamina"] + f["stored"] <= f["stamina_capacity"],
                     "stored withdrawal would overflow or nothing to withdraw")
            elif before:
                need(f["stored"] == 0 and f["stamina"] == before["stamina"] + before["stored"] and
                     f["stamina_capacity"] == before["stamina_capacity"] and
                     f["paid_balance"] == before["paid_balance"], "unexpected stored puzzle/stamina/balance delta")
        else:
            need(f.get("selected_method") == "资源生产" and f.get("price") == 0 and
                 type(f.get("price")) is int and integer(f.get("stored")), "only free storage production")
            if stage == "reserve":
                need(f["stored"] > 0, "nothing to collect")
            elif stage == "observe" and "production_proof" in data:
                need(f.get("native_reward_and_empty_reviewed") is True, "Review native production frames")
            else:
                need(f["stored"] == 0 and "reward" in data["screens"], "production receipt and empty store required")
    if item == "weekly-free-box":
        need(f.get("location") == ["商城", "品质甄选", "臻品礼包", "主题精选"]
             and f.get("product") == "周周乐补给箱" and f.get("price_text") == "免费"
             and type(f.get("price")) is int and f["price"] == 0 and integer(f.get("paid_balance")),
             "wrong weekly box, price or balance")
        if stage == "reserve":
            need(f.get("limit") == "周限购1/1" and f.get("control") == "购买" and
                 integer(f.get("progress")) and integer(f.get("goal"), 1)
                 and f["progress"] <= f["goal"], "incorrect weekly-box eligibility")
        else:
            need(f.get("remaining") == 0 and type(f.get("remaining")) is int, "same weekly box not exhausted")
            if before:
                need(f["paid_balance"] == before["paid_balance"] and "reward" in data["screens"],
                     "balance changed or reward overlay evidence missing")
    if item == "daily-rewards" and data.get("package") == PACKAGES["gf2"] and stage != "reserve":
        gf2_reward_result(f)
    if item.startswith("dispatch-weekly-"):
        need(type(f.get("tier")) is int and f["tier"] == int(item.rsplit("-", 1)[-1]),
             "wrong weekly dispatch tier")


def check_material_history(root, item, now):
    for prior_item in current_items(root, "gf2", now):
        if prior_item == item or not key_format(prior_item):
            continue
        old = load_record(root, "gf2", prior_item, now)
        if old:
            before = old["before"]
            scope = before["facts"]["activity_scope"]
            if {k:v for k,v in scope.items() if k != "game_day"} in (MATERIAL_SCOPE, DESTINY_SCOPE):
                need((old["status"] == "verified" or material_reviewed(root, prior_item, now, old))
                     and before["day"] != game_day(now),
                     "Prior material batch is unsettled or already used this game day")


def mutate(root, game, item, action, review, reason, now, *, authorize=require_execution, bind=binding):
    root = Path(root).resolve()
    scope, result_checks = item_checks(game, item)
    authorize(game)
    need(not (root/"STOP").exists(), "STOP exists")
    if game == "endfield":
        raise Blocked("Endfield Android login/workflow not validated; plan/status only")
    with game_lock(root, game):
        need(not (root/"STOP").exists(), "STOP exists")
        previous = review_record(root, game, item, now)
        need(item not in ONCE or not previous or previous["period"] == period(item, now),
             "Previous event attempt or claim; do not replay")
        need(item not in OBSERVE_ONLY or action == "observe", "This reward is observation only")
        path = path_for(root, game, item, now)
        if action == "defer-echo-choice":
            from gf2_prewar import check_row
            from mumu_guest import guard_replay, load, proof, unresolved
            need(game=="gf2" and item=="echo-plan-signin" and previous and previous["status"]=="reserved"
                 and review.get("reviewed_unselected_box_and_return") is True
                 and review.get("reservation")==previous["integrity_sha256"],"Review the original unselected Echo box")
            guard_replay(root)
            before=previous["before"]
            initial=proof(root,before["guest_proof"]["path"],game,before["binding"],stamp(before["at"]))
            last=load(unresolved(root))
            need(last==seal(last) and last["item"]==item and last["status"]=="captured_unverified"
                 and last["probe_sha256"]==initial["integrity_sha256"]
                 and initial["identity"]==before["guest_identity"],"Echo probe or input changed")
            step=contained(root,review["cancel_path"])
            need(step.parent==root/"state/guest-steps" and step.suffix==".json","Need original cancellation")
            cancel=load(step)
            result=load(step.with_suffix(".result"))
            need(cancel==seal(cancel) and result==seal(result) and cancel["action"]=="cancel-echo-choice"
                 and step.stem=="supervised-"+Path(cancel["probe"]).stem
                 and cancel["status"]=="reserved_no_replay" and result["status"]=="input_sent_effect_unverified"
                 and len(cancel["xy"])==2 and 490<=cancel["xy"][0]<=910 and 820<=cancel["xy"][1]<=892,
                 "Only the Cancel control on an unselected reward")
            evidence=[]
            at=stamp(last["submitted_at"])
            for ref in (cancel["probe"],cancel["latest"],result["probe"]):
                seen=stamp(load(contained(root,ref))["captured_at"])
                doc=proof(root,ref,game,before["binding"],seen)
                need(at<seen<=now and game_day(seen)==previous["period"] and not doc.get("navigation_anchor")
                     and doc["identity"]==initial["identity"],"Choice screenshots out of order or guest changed")
                evidence.append(doc["frame"])
                at=seen
            check_row(contained(root,initial["frame"]["path"]).read_bytes(),
                      contained(root,evidence[-1]["path"]).read_bytes(),before["facts"]["confirm_xy"])
            evidence.extend({"path":p.relative_to(root).as_posix(),"sha256":sha(p.read_bytes())}
                            for p in (step,step.with_suffix(".result")))
            need(not (root/"STOP").exists(),"STOP exists")
            save(path,{"schema":1,"game":game,"item":item,"period":previous["period"],
                       "status":"deferred_choice","original":previous,"choice_evidence":evidence,
                       "reason":"unselected_reward","input":last})
            return {"status":"deferred_choice","game_action_performed":False,"claimed":False}
        if action == "review-rejected-claim":
            from gf2_no_input import reconcile
            from mumu_guest import Guest, config
            need(game == "gf2" and previous and review.get("reservation") == previous["integrity_sha256"], "Exact original reservation required")
            data = reconcile(root, previous, review["probe_proof"], now, Guest(root, game, config(game)))
            save(path, data)
            return {"status": data["status"], "game_action_performed": False}
        if action == "review-cancelled-tea":
            from gf2_tea import cancelled_before_input
            need(game == "gf2" and item == "tea" and previous
                 and review.get("reservation") == previous["integrity_sha256"]
                 and review.get("reviewed_free_tea_dialog_cancelled") is True
                 and review.get("reviewed_no_other_submission") is True,
                 "Review the original reservation, cancellation, return and other input paths")
            evidence = cancelled_before_input(root, previous, review["cancel_path"], now)
            need(not (root/"STOP").exists(), "STOP exists")
            data = {"schema": 1, "game": game, "item": item, "period": previous["period"],
                    "status": "reviewed_no_submission", "history": [previous],
                    "cancellation": evidence, "reviewed_at": now.isoformat()}
            save(path, data)
            return {"status":data["status"], "game_action_performed":False, "tea_completed":False}
        lf_recovery = action == "recover-lf"
        if lf_recovery or (previous and previous.get("lf_original")):
            from gf2_material_review import recovery_file
            need(game == "gf2" and key_format(item), "Only the LF material activity can recover")
            path = recovery_file(root, item)
        refresh = action == "refresh-study"
        if refresh:
            need(game == "gf2" and item == "targeted-study", "Only targeted study can refresh")
        recovery = action == "recover-prewar"
        if recovery:
            need(game == "gf2" and item == "prewar-signin", "Only supervised prewar recovery")
        if action == "mark-unknown":
            need(previous and previous["status"] == "reserved" and isinstance(reason, str)
                 and bool(reason.strip()), "mark-unknown requires a pending reservation and reason")
            previous.update(status="unknown", reason=reason.strip(), finished_at=now.isoformat())
            save(path, previous)
            return {"status": "unknown", "game_action_performed": False}
        if action == "reconcile-study":
            need(game == "gf2" and item == "targeted-study", "Only supervised targeted study reconciliation")
            from gf2_study_review import review_settlement
            obs = review_settlement(root, previous, review, bind(game), now)
            action = "verify"
        else:
            obs = frame(root, review, game, item, now, bind(game),
                        close_result=(item == "close" and action != "reserve"))
        facts = obs["facts"]
        if lf_recovery:
            from gf2_material_review import check_lf_recovery
            check_lf_recovery(root, item, now, previous, obs)
            action = "reserve"
        if refresh:
            from gf2_study_review import refresh_confirmation
            refresh_confirmation(root, previous, obs, now)
            action = "reserve"
        if action in ("recover-friend", "recover-friend-no-input"):
            need(game == "arknights" and item == "friend-visit", "Only interrupted friend navigation")
            from ark_friend_navigation import check_recovery,check_no_input_recovery
            (check_no_input_recovery if action=="recover-friend-no-input" else check_recovery)(root, previous, obs)
            recovery = True
            action = "reserve"
        elif recovery:
            from gf2_prewar import check_recovery
            check_recovery(root, previous, obs)
            action = "reserve"
        if game == "gf2" and item == "cooking" and (action == "reserve" or
                action == "observe" and review.get("observation") == "already_done"):
            from gf2_cycle import AUTONOMOUS, require_cycle_preparation, selected_profile
            if selected_profile()["profile"] == AUTONOMOUS:
                require_cycle_preparation(root, now, obs.get("guest_identity"), full=False)
        if item == "targeted-study":
            need(obs.get("guest_identity") and all(period(item, stamp(s["captured_at"])) == period(item, now)
                 for s in obs["screens"].values()), "Need same-period targeted study guest proof")
            if action == "reserve":
                from gf2_cycle import require_cycle_preparation
                require_cycle_preparation(root, now, obs["guest_identity"])
        if action == "reserve":
            if game == "gf2":
                from mumu_guest import guard_native_overlap, guard_replay
                guard_replay(root)
                guard_native_overlap(root,item,now)
            cancelled_tea = item == "tea" and previous and previous["status"] == "reviewed_no_submission"
            if cancelled_tea:
                need(obs.get("guest_proof") and obs["guest_identity"] == previous["history"][0]["before"]["guest_identity"]
                     and all(stamp(s["captured_at"]) > stamp(previous["reviewed_at"]) for s in obs["screens"].values()),
                     "Review the free tea again on the original guest after cancellation")
            retry_claim = game == "gf2" and item != "tea" and previous and previous["status"] == "reviewed_no_submission"
            if retry_claim:
                from gf2_no_input import check_no_input
                check_no_input(root, previous["history"][0], now)
                need(obs.get("guest_identity") == previous["history"][0]["before"]["guest_identity"] and stamp(obs["at"]) > stamp(previous["reviewed_at"]), "Need fresh original guest review")
            if game == "gf2" and item == "breakthrough-sweep":
                from dot_daily import followup_intent
                active_intent = followup_intent(root, game, item, now)
                if active_intent:
                    need(facts.get("dot_intent") == active_intent["intent_id"], "Wrong Dot breakthrough scope")
            dot_batch = game == "gf2" and item == "breakthrough-sweep" and "dot_intent" in facts
            if dot_batch:
                from gf2_study_review import verify_dot_sweep
                verify_dot_sweep(root, now, obs, previous)
            continuous = item == "sanity-event-stage" and begin_batch(previous, obs, now)
            need(dot_batch or continuous or lf_recovery or recovery or refresh or cancelled_tea or retry_claim or not previous
                 or previous["status"] == "observed_ineligible",
                 "existing attempt or prior completion; inspect and do not replay")
            if slot_number(item) is not None and previous:
                need(previous.get("reason") == "no_permit",
                     "protected or already running recruitment slot is terminal for this day")
            for other_game in ITEMS:
                read = review_record if game == other_game else load_record
                for other_item in current_items(root, other_game, now):
                    if (other_game, other_item) == (game, item):
                        continue
                    other = read(root, other_game, other_item, now)
                    if game == other_game and other_item in ONCE:
                        need(not other or other["status"] != "unknown", "Resolve previous event attempt first")
                    if other and other["status"] == "reserved":
                        owner = other["before"]["binding"]
                        need(other_game != game and all(owner[k] != obs["binding"][k] for k in ("vm_index", "serial")),
                             "another supervised item still reserved on this game or instance")
            all_true(facts, scope + " current_exact_item_eligible")
            if item == "breakthrough-sweep":
                for required in BEFORE_SWEEP:
                    r = load_record(root, game, required, now)
                    need(r and r["status"] in ("verified", "observed_already_done", "observed_ineligible"),
                         "review stored puzzle and production independently before sweeping")
            specific_review(item, action, obs, None)
            if key_format(item):
                activity = facts["activity_scope"]
                if activity["mode"] == "event-material-sweep":
                    # Earlier versions issued one receipt for the whole event. Keep its evidence and
                    # block any unsettled attempt, but allow replenished stock on a later game day.
                    check_material_history(root, item, now)
                if activity["attempt"] > 1:
                    prev_item = scope_key({**activity, "attempt": activity["attempt"] - 1})
                    prev = load_record(root, game, prev_item, now)
                    need(prev and prev["status"] == "verified", "prior ordered attempt not verified")
                    prior = prev["after"]["facts"]
                    need(prior["activity_scope"]["quota_type"] == activity["quota_type"] and
                         prior["quota_remaining"] == facts["quota_remaining"] and
                         all(prior.get(field) == facts.get(field)
                             for field in ("ticket", "window_start", "window_end")),
                         "activity quota or window changed since prior attempt")
            data = {"schema": 1, "game": game, "item": item, "period": period(item, now),
                    "status": "reserved", "before": obs, "history": previous.get("history", []) if previous else []}
            if lf_recovery:
                data["lf_original"] = previous["integrity_sha256"]
            if dot_batch and previous:
                data["history"] = [previous]
            if continuous:
                data["continuous"] = True
                data["history"] = [previous] if previous else []
            if recovery or refresh or cancelled_tea or retry_claim:
                data["history"] = [previous]
            if item == "squad-duty-order":
                duty = review_record(root, game, "squad-duty", now)
                need(duty and duty.get("status") == "verified" and obs.get("guest_proof")
                     and duty_order_session(root, duty, obs)
                     and facts.get("label") == "每日指标：每日要务" and facts.get("progress") == "1/1"
                     and facts.get("confirm_xy") in ([1710,716], [1710,416], [1710,864]) and integer(facts.get("orders_before")),
                     "Need completed daily duty and its exact individual order")
            if item == "rest-room-order":
                need(obs.get("guest_proof") and facts.get("confirm_xy") == [1710, 468]
                     and facts.get("label") in ("每日目标：休息室", "每日指标：休息室") and integer(facts.get("orders_before")),
                     "Review the completed rest-room order row and individual claim")
            if item in FREE_EVENTS:
                from gf2_calendar import check_event_reward
                need(obs.get("guest_proof"), "Full event proof required")
                check_event_reward(item, facts, now)
            if item == "echo-plan-signin":
                check_open(item, now)
                xy = facts.get("confirm_xy")
                need(obs.get("guest_proof") and integer(facts.get("slot"), 1) and facts["slot"] <= SIGNIN_SLOTS[item]
                     and facts.get("event") == "回响计划" and type(facts.get("price")) is int
                     and facts["price"] == 0 and isinstance(xy, list) and len(xy) == 2
                     and all(integer(v, 1) for v in xy) and 1640 <= xy[0] <= 1810 and 190 <= xy[1] <= 865,
                     "Review the current free Echo Plan slot and its exact control")
                if facts["slot"]==8:
                    return {"status":"choice_required","slot":8,"claimed":False,
                            "game_action_performed":False,"reservation_created":False}
            if item == "prewar-signin" and (recovery or "confirm_xy" in facts):
                xy = facts.get("confirm_xy")
                need(obs.get("guest_proof") and integer(facts.get("slot"), 1)
                     and isinstance(xy, list) and len(xy) == 2 and all(integer(v) for v in xy)
                     and 1640 <= xy[0] <= 1810 and 190 <= xy[1] <= 865,
                     "Review the current prewar slot and claim control on a full guest proof")
        elif action == "verify":
            need(previous and previous["status"] == "reserved", "no matching reservation; never create success retroactively")
            start = previous["before"]
            need(start["binding"] == obs["binding"] and (item in ("tea", "targeted-study") or key_format(item) or start["day"] == obs["day"]),
                 "reservation context changed")
            if start.get("guest_identity"):
                need(start["guest_identity"] == obs.get("guest_identity"),
                     "GF2 guest process/boot changed; inspect without replay")
            start_screens = start["screens"].values()
            for shot in obs["screens"].values():
                need(stamp(shot["captured_at"]) > stamp(start["at"]) and
                     shot["sha256"] not in {old["sha256"] for old in start_screens},
                     "fresh, distinct post-action evidence required")
            all_true(facts, result_checks)
            if item in ("rest-room-order", "squad-duty-order"):
                need(obs.get("guest_proof") and facts.get("orders_after") == start["facts"]["orders_before"] + 1
                     and "reward" in obs["screens"], "Review order loot and one additional completed order")
            if item in FREE_EVENTS:
                prev = start["facts"]
                need(obs.get("guest_proof") and facts.get("event") == prev["event"]
                     and facts.get("objective") == prev["objective"], "Confirm the same event")
                if item == "tea-cake-earned":
                    need(facts.get("cake_after") == prev["cake_before"] + prev["earned"]
                         and facts.get("task_rewards_cleared") is True and "reward" in obs["screens"],
                         "Review cake rewards, exact change and cleared claims")
                elif item == "frontline-600":
                    need(facts.get("chest_claimed") is True and "reward" in obs["screens"]
                         and facts.get("points_after") == prev["points_before"], "Review the claimed 600-point chest")
                elif item == "glory-signin":
                    need(facts.get("slot") == prev["slot"] and facts.get("slot_claimed") is True
                         and "reward" in obs["screens"], "Review the reward and claimed slot")
                else:
                    need(facts.get("points_after") == prev["points_before"] + prev["gain"],
                         "Review the exact points delta")
            if item == "echo-plan-signin":
                need(obs.get("guest_proof") and facts.get("event") == "回响计划"
                     and facts.get("slot") == start["facts"]["slot"] and "reward" in obs["screens"],
                     "Review the same Echo Plan slot after the reward")
            if item == "prewar-signin" and "slot" in start["facts"]:
                need(facts.get("slot") == start["facts"]["slot"] and "reward" in obs["screens"],
                     "Review prewar reward and same slot claimed")
            specific_review(item, action, obs, previous)
            if item == "breakthrough-sweep" and "dot_intent" in start["facts"]:
                quote = start["facts"]
                need(facts.get("dot_intent") == quote["dot_intent"] and facts.get("stage") == quote["stage"]
                     and facts.get("runs") == quote["runs"] and "reward" in obs["screens"]
                     and integer(facts.get("remaining")) and
                     0 <= facts["remaining"] - (quote["stamina"] - quote["cost"]) <= 1,
                     "Require a matching breakthrough reward and measured stamina delta")
            if item == "squad-duty-supply" and facts.get("same_frame_green_and_claim_log") is True:
                from mumu_guest import load
                key = load(contained(root,start["guest_proof"]["path"]))["integrity_sha256"]
                dismissal = load(contained(root,f"state/guest-steps/{key}-dismiss.json"))
                need(dismissal == seal(dismissal) and dismissal["item"] == item
                     and dismissal["original_probe"] == key
                     and dismissal["reward"]["frame"]["sha256"] == obs["screens"]["reward"]["sha256"],
                     "Supply reward must match the original dismissal")
            if item in (RELIC_SUPPLY, "tea-cake-earned", "glory-signin"):
                from mumu_guest import load
                key = load(contained(root, start["guest_proof"]["path"]))["integrity_sha256"]
                dismissal = load(contained(root, f"state/guest-steps/{key}-dismiss.json"))
                need(dismissal == seal(dismissal) and dismissal["item"] == item
                     and dismissal["original_probe"] == key
                     and dismissal["reward"]["frame"]["sha256"] == obs["screens"]["reward"]["sha256"],
                     "Loot must match the original dismissal evidence")
            data = {**previous, "status": "verified", "after": obs}
            if "study_settlement" in obs:
                data["history"] = [previous]
        elif action == "observe":
            if item in OBSERVE_ONLY or (item in SIGNIN_SLOTS and review.get("observation") == "already_done"):
                seen = stamp(obs["screens"]["primary"]["captured_at"])
                need(obs.get("guest_proof") and game_day(seen) == game_day(now)
                     and seen.astimezone(TZ).hour != 4, "Need a full current event proof")
                check_open(item, seen)
                check_observation(item, facts, now, review.get("observation"))
                if previous and previous["status"] == "observed_ineligible":
                    old = previous["observation"]
                    need(seen > stamp(old["at"]) and obs["screens"]["primary"]["sha256"] !=
                         old["screens"]["primary"]["sha256"], "Need a newer chest frame after earning points")
            else:
                need(item not in FREE_EVENTS, "Event row requires its own reservation")
            need(not key_format(item), "activity results require individual reservation and verification")
            need(not previous or previous["status"] == "observed_ineligible" or (game=="gf2" and item=="dispatch-production" and previous["status"]=="reviewed_no_submission" and facts.get("native_reward_and_empty_reviewed") is True),
                 "existing attempt or terminal result cannot be replaced")
            outcome = review.get("observation")
            refill_slot = slot_number(item)
            if refill_slot is not None:
                need(outcome == "ineligible", "refill observations must use exact slot skip evidence")
                need(not previous or previous.get("reason") == "no_permit",
                     "protected or already running recruitment slot is terminal for this day")
            if outcome == "already_done":
                if game=="gf2" and item=="squad-duty" and review.get("cycle_order_probe"):
                    from gf2_recovery import verify_duty,check_duty_receipt
                    all_true(facts,"prior_completion_visually_confirmed")
                    obs["cycle_duty"]=verify_duty(root,[review["cycle_order_probe"],review["probe_proof"]],now)
                    check_duty_receipt(root,obs,game_day(now))
                else:
                    all_true(facts, scope + " " + result_checks + " prior_completion_visually_confirmed")
                if item == "dispatch-production" and facts.get("native_reward_and_empty_reviewed") is True:
                    obs["production_proof"] = reviewed_production(root, obs)
                specific_review(item, action, obs, None)
                status = "observed_already_done"
            else:
                allowed = set(SKIP.get(item, ()))
                need(outcome == "ineligible" and review.get("reason") in allowed, "unapproved skip or unknown state")
                all_true(facts, "exact_ineligibility_visually_confirmed")
                if item == "reception":
                    missing = facts.get("missing_clues")
                    need(isinstance(missing, list) and missing and
                         all(type(n) is int and 1 <= n <= 7 for n in missing) and len(set(missing)) == len(missing),
                         "record distinct missing clue numbers 1-7")
                if refill_slot is not None:
                    recruit_refill_skip(refill_slot, review["reason"], obs)
                if item == "cooking" and review["reason"] == "no_eligible_free_recipe":
                    need("regular" in obs["screens"] and facts.get("cooking_task_progress") == "0/1"
                         and facts.get("reviewed_menu") == "常规菜品"
                         and facts.get("regular_first_free_unavailable_verified") is True
                         and facts.get("standard_recipe_next_absent_verified") is True,
                         "must review actual standard recipes; other tabs or the read-only archive are not proof")
                if item == "watering" and review["reason"] == "mature_existing_flower_not_waterable":
                    gf2_mature_flower_skip(facts)
                status = "observed_ineligible"
            data = {"schema": 1, "game": game, "item": item, "period": period(item, now),
                    "status": status, "observation": obs, "history": previous.get("history", []) if previous else []}
            if previous and previous["status"] == "reviewed_no_submission":
                data["history"] = [previous]
            if status == "observed_ineligible":
                data["reason"] = review["reason"]
                data["history"].append({"status": status, "reason": data["reason"], "screens": obs["screens"]})
        else:
            raise Blocked("unknown action")
        path.parent.mkdir(parents=True, exist_ok=True)
        save(path, data, exclusive=lf_recovery or previous is None)
        return {"game": game, "item": item, "period": data["period"], "status": data["status"],
                "game_action_performed": False, "operator_must_recheck_live_scope": True}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("plan", "status", "verify-complete", "activity-key", "reserve", "verify", "observe", "mark-unknown", "recover-lf", "recover-prewar", "recover-friend", "recover-friend-no-input", "refresh-study", "reconcile-study", "review-cancelled-tea", "review-rejected-claim", "defer-echo-choice"))
    parser.add_argument("--game", choices=PACKAGES, required=True)
    parser.add_argument("--item")
    parser.add_argument("--review", type=Path)
    parser.add_argument("--reason")
    args = parser.parse_args(argv)
    try:
        now = dt.datetime.now(dt.timezone.utc)
        if args.action == "plan":
            result = route(args.game)
        elif args.action == "status":
            result = reported_state(ROOT, args.game, now)
        elif args.action == "verify-complete":
            need(args.game == "gf2" and not (args.item or args.review or args.reason),
                 "verify-complete reads the current GF2 journal; no input/review arguments")
            result = gf2_daily_completion(ROOT, now)
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 0 if result["verified_complete"] else 2
        elif args.action == "activity-key":
            need(args.game == "gf2" and args.review, "GF2 activity scope JSON is required")
            result = {"item": scope_key(read_json(args.review)), "game_action_performed": False}
        else:
            review = read_json(args.review) if args.review else {}
            result = mutate(ROOT, args.game, args.item, args.action, review, args.reason, now)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    except (Blocked, OSError, ValueError, KeyError, TypeError, RuntimeError, AttributeError) as exc:
        print(json.dumps({"status": "blocked", "reason": str(exc), "game_action_performed": False}, ensure_ascii=False))
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
