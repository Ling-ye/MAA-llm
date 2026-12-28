"""Replays with synthetic evidence only. No process launch, SDK or real guest."""
import datetime as dt
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import ark_fallback as chips
import dot_daily as dot
import dot_policy as rules
import gf2_study_review as study
from maa_source import PINS
from runner import TZ, atomic_json, game_day
from supervised_evidence import Blocked, seal, sha

NOW = dt.datetime(2026, 12, 28, 5, tzinfo=TZ)
DAY = game_day(NOW)


class DotRules(unittest.TestCase):
    def test_timing_uses_earliest_weapon_threshold_and_never_invents_gf2_rates(self):
        cfg = {"recheck_minutes":120, "lead_minutes":60}
        estimate = rules.next_observation
        self.assertEqual(estimate("azur", {"remaining":200, "seconds_per_point":125}, NOW,cfg),
                         NOW+dt.timedelta(seconds=125))
        self.assertEqual(estimate("azur", {"remaining":201}, NOW,cfg),NOW)
        self.assertEqual(estimate("arknights", {"remaining":20, "max":200}, NOW,cfg),
                         NOW+dt.timedelta(hours=17))
        self.assertEqual(estimate("gf2", {"remaining":5, "max":240, "next_cost":20}, NOW,cfg),
                         NOW+dt.timedelta(hours=2))
        self.assertEqual(estimate("endfield",{"remaining":80},NOW,cfg),NOW)
        self.assertEqual(estimate("endfield",{"remaining":40,"max":360,
                                              "full_at":(NOW+dt.timedelta(hours=8)).isoformat()},NOW,cfg),
                         NOW+dt.timedelta(hours=7))
        with self.assertRaises(Blocked):
            estimate("gf2", {"remaining":1, "max":2, "seconds_per_point":False}, NOW,cfg)

    def test_azur_pause_and_mutation(self):
        state = {"weapon":{"verified":False,"target":"常青之庇"}, "weapon_record_exists":True}
        def action():
            return rules.route("azur", state, "weapon-dungeon")["action"]
        self.assertEqual(action(), "hold")
        state.update(weapon_recheckable=True, exploration_paused=True)
        self.assertEqual(action(), "hold")
        state.update(daily_only_pause=True)
        self.assertEqual(action(), "read_live_balance")
        state["weapon"]["mutation_open"] = True
        self.assertEqual(action(), "hold")
        state["weapon"]["mutation_open"] = False
        state["weapon"]["verified"] = True
        self.assertEqual(action(), "hold")

    def test_navigation_is_not_business_input(self):
        self.assertEqual(rules.navigation("gf2","anniversary")["confirmations"],2)
        for game, action in (("gf2","dispatch-production"), ("gf2","daily-free-box"),
                             ("arknights","visit"),("endfield","transfer"),("azur","claim")):
            self.assertEqual(rules.navigation(game,action)["action"], "hold")
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            (root/"STOP").touch()
            with patch.object(dot.batch,"inspect_game",return_value={}):
                self.assertEqual(dot.guide(root, "gf2", NOW, "anniversary")["action"], "hold")

    def test_endfield_zero_input_only_unblocks_independent_route(self):
        key = "recover-activity-rewards"
        audit = {"do_not_repeat":[key], "review":{key:"failed", "claim-daily-rewards":"missing"}}
        self.assertEqual(rules.route("endfield", audit, key)["action"], "reconcile_only")
        audit["review"][key] = "daily_activity_zero_input_not_retried"
        decision = rules.route("endfield", audit, key)
        self.assertEqual(decision["item"], "claim-daily-rewards")
        self.assertIn(key,decision["omit"])
        audit["review"]["claim-daily-rewards"] = "verified"
        self.assertEqual(rules.route("endfield", audit, key)["action"], "hold")
        audit["review"]["credit-review"] = "invalid: lost proof"
        self.assertEqual(rules.route("endfield", audit, "currency-highest")["action"], "reconcile_only")

    def test_quote_costs_multiplier_wrong_target_and_replay(self):
        for g,target,cost,value,expected,extra in (
            ("azur","常青之庇",120,201,1,dict(multiplier=3, manual_claim=True,tier=5)),
            ("arknights","PR-A-2",36,150,4,{}),
            ("endfield","T-Creds-V",80,180,2,dict(multiplier=1)),
            ("endfield","T-Creds-V",80,761,4,dict(multiplier=1))):
            choice = {"action":"read_live_balance","target":target}
            view = dict(remaining=value, natural_only=True, prior_settled=True,target=target,cost=cost,**extra)
            self.assertEqual(rules.quote(g,choice,view),expected)
            for delta in (dict(cost=cost+1),dict(prior_settled=False),dict(target="other"),
                          dict(natural_only=False),dict(remaining=200 if g=="azur" else cost-1)):
                with self.subTest(game=g,changed=delta), self.assertRaises(Blocked):
                    rules.quote(g,choice,{**view,**delta})

    def test_legacy_unknown_and_partial_are_not_enough_to_authorize(self):
        report={"check_before_input":["friend-visit"]}
        self.assertEqual(rules.route("arknights",report)["action"],"reconcile_only")
        with self.assertRaises(Blocked):
            rules.route("arknights",{}, "mall")
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            with patch.object(dot.batch,"inspect_game",return_value={"check_before_input":["daily-free-box"]}):
                result=dot.guide(root,"gf2",NOW)
                self.assertFalse(result["reviews"])
                self.assertFalse(result["game_action_performed"])

    def test_actual_routes_stay_in_sync_with_the_config(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ,MAA_CONFIG_DIR=tmp,MAA_RUNTIME_ROOT=tmp):
            policy=dot.batch.options()
            cfg=dot.batch.read(dot.config_path("dot-recovery.json"))
            self.assertFalse(rules.validate(cfg)["enabled"])
            self.assertEqual(dot.check(cfg,policy,NOW)["azur"]["target"], "常青之庇")
            plan=dot.batch.route_plan("azur", [], policy,DAY,NOW)
            self.assertEqual(plan["weapon_dungeon"]["stage"], "weapon-dungeon")
            self.assertNotIn("character_experience",plan)

    def test_chip_parent_chain_changes_are_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            file=root/"state"/f"arknights-{DAY}.json"
            parent={"started":NOW.isoformat(),"ended":(NOW+dt.timedelta(minutes=3)).isoformat(),
                    "stage_review":{"sanity":100,"stage":"PR-A-2","group":"A"}}
            atomic_json(file,parent)
            events=[]
            def write_data():
                atomic_json(dot.daily_path(root,DAY),seal({"game_day":DAY,"results":{},
                    "dot":{"schema":1,"runs":{"arknights":[{"events":events}]}}}))
            def verdict(*a):
                return {"status":"drops_verified","sanity_cost":72}
            with patch.object(chips,"audit",side_effect=verdict),patch.object(chips,"check_supplement",side_effect=verdict):
                previous=file
                for i in range(1,3):
                    token=str(i)*64
                    when=NOW+dt.timedelta(hours=i*8)
                    events.append(dict(intent_id=token,item="chip-packs",chip_makeup_of=sha(previous.read_bytes()),
                                       before={"sha256":"original"},count=2))
                    write_data()
                    with self.assertRaises(Blocked):
                        chips.latest_chip(root,when)
                    self.assertEqual(chips.latest_chip(root,when,before_intent=token)[0],previous)
                    path=chips.dot_journal(root, DAY, token)
                    proof=dict(stage="PR-A-2",group="A",runs=2,sanity=80,captured_at=when.isoformat(),
                               dot_intent=token, makeup_of=sha(previous.read_bytes()),frame={"sha256":"original"})
                    atomic_json(path,{"stage_review":proof,"started":when.isoformat(),
                                      "ended":(when+dt.timedelta(minutes=3)).isoformat()})
                    self.assertEqual(chips.latest_chip(root,when)[0],path)
                    previous=path
                file.write_bytes(b"changed")
                with self.assertRaises(Blocked):
                    chips.latest_chip(root, NOW)

    def test_gf2_cycle_needs_settlement_and_new_one_shot_probe(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            settled=NOW+dt.timedelta(minutes=15)
            screen=root/"screen.png"
            screen.write_bytes(b"review")
            image=dict(path="screen.png",sha256=sha(screen.read_bytes()),captured_at=settled.isoformat())
            cycle=root/"state/gf2-native"/DAY/"cycle-guarded.json"
            record=dict(game_day=DAY,phase="cycle",source_commit=PINS["gf2"][2],monitor_state="settled",
                        status="native_effect_verified",settlement_images=[image,image],guest={"pid":99})
            atomic_json(cycle,seal(record))
            at=settled+dt.timedelta(minutes=1)
            facts=dict(dot_intent="a"*64, stage="异维构象VII", cost_per_run=20, runs=3,
                       cost=60, stamina=67,natural_only=True,no_refill=True)
            before=dict(day=DAY,guest_proof="proof",at=at.isoformat(),binding={"vm_index":1},
                        screens={"primary":image,"stage":{},"higher":{}},facts=facts)
            intent=dict(at=at.isoformat(),count=3,before=image,quote=dict(stage=facts["stage"],cost=20,
                        remaining=67,return_reviewed=True,same_account=True))
            with patch.object(dot,"live_intent",return_value=intent), \
                 patch("gf2_cycle.selected_profile",return_value={"profile":"autonomous"}), \
                 patch("gf2_cycle.require_targeted_study"):
                study.verify_dot_sweep(root,at,before)
                prior=dict(status="verified",before=before,after={"binding":before["binding"],"at":settled.isoformat()})
                with self.assertRaises(Blocked):
                    study.verify_dot_sweep(root,at,before,prior)
                with self.assertRaises(Blocked):
                    study.verify_dot_sweep(root,at+dt.timedelta(minutes=2),before)
                atomic_json(cycle,seal({**record,"monitor_state":"running"}))
                with self.assertRaises(Blocked):
                    study.verify_dot_sweep(root,at,before)
