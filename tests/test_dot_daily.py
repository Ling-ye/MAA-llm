"""Offline Dot coordinator tests. Never open a window or connect an adapter."""
import contextlib
import datetime as dt
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import dot_daily as dot
import dot_policy as rules
import runner
import scheduled_daily as batch
import scheduled_makeup as manual
from supervised_evidence import Blocked, seal, sha

NOW = dt.datetime(2026, 12, 28, 5, 0, tzinfo=runner.TZ)
DAY = runner.game_day(NOW)
VERSION = {"code": "a" * 40, "rules": "b" * 64}
FREE = dict(user_active=False, controller_idle=True, account_checked=True, session_verified=True,
            background_safe=True, cold_start_safe=True)


def audit(root, game, now):
    return {"check_before_input": [], "do_not_repeat": [], "rerun": {"status": "disabled"},
            "natural_sanity_fallback": {"enabled": True, "stage": "PR-A-2"},
            "chip_receipt": {"status": "unattempted"}, "weapon": {"verified": False, "target": "常青之庇"},
            "weapon_record_exists": False, "weapon_recheckable": False}


class Coordinator(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.now = NOW
        self.seq = 0
        self.cfg = dict(schema=1, enabled=True, schedule_id="test", start_game_day=DAY,
                        followup_games=list(batch.ORDER), recheck_minutes=120, lead_minutes=60)
        self.policy = {"games": [{"game": g, "label": g} for g in batch.ORDER],
                       "max_attempts": 3, "single_dispatch": True}
        self.path = dot.daily_path(self.root, DAY)
        self.host = []
        self.kw = dict(observe=lambda: self.host, ready=self.targets, targets=self.targets,
                       authorize=lambda g: None)
        self.memory = {"budget_mib": 20000, "warming": False, "warming_reserve_mib": 0}
        self.stack = contextlib.ExitStack()
        self.addCleanup(self.stack.close)
        self.stack.enter_context(patch.dict(os.environ, MAA_RUNTIME_ROOT=str(self.root)))
        self.stack.enter_context(patch("launch_memory.snapshot", return_value=self.memory))
        self.stack.enter_context(patch("launch_memory.policy", return_value={
            "reserve_mib": 1000, "launch_mib": dict.fromkeys(batch.ORDER, 2000)}))
        self.inspect = self.stack.enter_context(patch.object(batch, "inspect_game", side_effect=audit))
        self.stack.enter_context(patch.object(batch, "route_plan", side_effect=lambda *a: {"opening_command": "do not launch", "manual_checklist":["test"]}))
        self.stack.enter_context(patch("subprocess.Popen", side_effect=AssertionError("unexpected process")))

    @staticmethod
    def targets(game, host):
        return [r for r in host if r["game"] == game]

    def advance(self, minutes=1):
        self.now += dt.timedelta(minutes=minutes)

    def file(self, name, data):
        file = self.root / name
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(json.dumps(data), encoding="utf8")
        os.utime(file, (self.now.timestamp(), self.now.timestamp()))
        return name

    def tick(self):
        return dot.tick(self.root, dot.load_day(self.root, runner.game_day(self.now)), self.cfg, self.now)

    def change(self, action, **args):
        request = dict(schedule_id="test", observed_at=self.now.isoformat())
        request.update(args)
        return dot.transition(action, self.root, self.cfg, self.policy, self.now, request, VERSION, **self.kw)

    def claim(self, *games, **kw):
        self.seq += 1
        args = dict(tick_id=self.tick()["tick_id"], trigger_id=f"task-{self.seq}",
                    games={g: dict(FREE) for g in games})
        return self.change("claim", **{**args, **kw})

    def close(self, game, grant, outcomes, attempts=1, remaining=0, **overrides):
        self.advance()
        name = self.file(f"{game}-{self.seq}.json", {"screen": self.seq})
        row = {"schema": 1, "game": game, "game_day": DAY, "status": "partial", "attempts": attempts,
               "actions": ["observed"], "reviewed_at": self.now.isoformat(), "progress": "checked",
               "progress_evidence": name, "stamina": {"remaining": remaining, "max": 200, "unit": "AP",
                 "observed_at": self.now.isoformat(), "evidence": name},
               "activity_rewards": {"status": "unknown", "detail": "unconfirmed"},
               "checklist": [{"item": k, "detail": "review", "completed": "checked",
                              "unfinished": "" if outcomes[k] == "verified" else "not done",
                              "reason": "" if outcomes[k] == "verified" else outcomes[k]} for k in outcomes],
               "outcomes": outcomes}
        row.update(overrides)
        return self.change("record", game=game, run_id=grant["run_id"], receipt=row)

    def test_disabled_and_cli_never_execute(self):
        self.cfg["enabled"] = False
        self.assertEqual(self.tick()["status"], "disabled")
        with self.assertRaises(Blocked):
            self.claim("gf2")
        self.assertFalse(self.path.exists())
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            dot.main(["tick", "--execute"])
        with contextlib.redirect_stdout(io.StringIO()) as buf:
            self.assertEqual(dot.main(["check"]), 0)
        self.assertFalse(json.loads(buf.getvalue())["enabled"])

    def test_early_late_same_trigger_and_replay(self):
        self.now = NOW - dt.timedelta(minutes=1)
        self.assertEqual(self.tick()["status"], "before_05")
        self.assertFalse(self.path.exists())
        tick = self.tick()
        self.advance(70)
        with self.assertRaises(Blocked):
            self.claim("arknights", tick_id=tick["tick_id"])
        old = self.tick()
        grant = self.claim("arknights", "gf2")
        self.assertEqual(grant["dispatch_claimed"], ["arknights","gf2"])
        self.assertNotIn("opening_command", grant["grants"][0]["plan"])
        self.assertEqual(self.tick()["waiting"]["gf2"]["hold"], "in_progress")
        before = self.path.read_bytes()
        with self.assertRaises(Blocked):
            self.claim("gf2", tick_id=old["tick_id"])
        with self.assertRaises(Blocked):
            self.claim("endfield", trigger_id="task-2")
        self.assertEqual(before, self.path.read_bytes())

    def test_new_trigger_cannot_adopt_user_window(self):
        self.host = [{"game": "azur", "pid": 8}]
        grant = self.claim("arknights","azur")
        self.assertEqual(grant["dispatch_claimed"], ["arknights"])
        self.assertIn("unowned", grant["waiting"]["azur"])
        self.assertEqual(self.claim(games={"gf2":dict(FREE, user_active=True)})["status"],"waiting")
        self.assertEqual(self.claim(games={"gf2":dict(FREE, cold_start_safe=False)})["status"],"waiting")

    def test_memory_and_worker_defer_without_attempt(self):
        self.memory["budget_mib"] = 3000
        self.assertEqual(self.claim(*batch.ORDER)["dispatch_claimed"], ["arknights"])
        self.memory["budget_mib"] = None
        self.assertEqual(self.claim("gf2")["waiting"]["gf2"],"unknown_memory")
        self.host = [{"game": "worker"}]
        with self.assertRaises(Blocked):
            self.claim("gf2")
        self.assertNotIn("gf2", batch.read(self.path)["dispatch_claims"])

    def test_legacy_not_migrated_and_legacy_dispatch_cannot_overwrite(self):
        old = dot.daily_path(self.root, "2026-12-27")
        runner.atomic_json(old, {"game_day": old.stem, "results": {}})
        self.claim("gf2")
        snapshot = self.path.read_bytes()
        from types import SimpleNamespace
        out, code = batch.step(SimpleNamespace(action="next"), self.root, self.policy, clock=self.now)
        self.assertEqual((out["status"], code), ("dot_managed", 2))
        self.assertEqual(self.path.read_bytes(), snapshot)
        self.advance(1440)
        file = dot.daily_path(self.root, runner.game_day(self.now))
        runner.atomic_json(file, {"game_day":file.stem,"results":{"gf2":{"reported":True}}})
        self.assertEqual(self.tick()["status"],"legacy_batch_read_only")
        with self.assertRaises(Blocked):
            self.claim("gf2")

    def test_stop_midclaim_and_stale_snapshot_fail_closed(self):
        with self.assertRaises(Blocked):
            self.claim("gf2", observed_at=(self.now-dt.timedelta(seconds=61)).isoformat())
        self.kw["clock"] = lambda: self.now + dt.timedelta(days=1)
        with self.assertRaises(Blocked):
            self.claim("gf2")
        self.assertFalse(self.path.exists())
        (self.root/"STOP").touch()
        self.assertEqual(self.tick()["status"], "stop")
        with self.assertRaises(Blocked):
            self.claim("gf2")

    def test_delivery_is_separate_and_carries_across_day(self):
        grant = self.claim("gf2")["grants"][0]
        original = self.close("gf2",grant,{"tea":"verified"})
        self.assertIn("说明执行项",original["report"])
        self.assertIn("游戏退出", original["report"])
        self.assertEqual(len(self.tick()["pending_reports"]),1)
        self.assertEqual(self.claim("arknights")["dispatch_claimed"],["arknights"])
        self.advance(1440)
        self.assertEqual(self.tick()["waiting"]["arknights"]["hold"], "prior_unresolved")
        ack = dict(game="gf2", day=DAY, report_id=original["report_id"], message_id="delivery-1")
        with self.assertRaises(Blocked):
            self.change("ack",**ack)
        self.assertEqual(self.tick()["pending_reports"][0]["report"],original["report"])
        self.change("ack", delivered=True, **ack)
        self.assertEqual(self.tick()["pending_reports"],[])
        with self.assertRaises(Blocked):
            self.change("ack", delivered=True, **ack)

    def test_unknown_does_not_replay_or_expire_at_reset(self):
        grant = self.claim("gf2")["grants"][0]
        self.close("gf2",grant,{"tea":"unknown"})
        self.assertEqual(self.tick()["waiting"]["gf2"]["hold"], "reconcile_only")
        self.advance(1440)
        self.assertNotIn("gf2",self.tick()["due"])
        self.assertIn("azur",self.tick()["due"])

    def test_partial_is_not_blanket_replay(self):
        g = self.claim("gf2")["grants"][0]
        self.close("gf2",g,{"daily-free-box":"no_input", "tea":"user_choice"},attempts=3)
        self.assertNotIn("gf2",self.tick()["due"])
        self.advance(240)
        self.assertEqual(self.tick()["waiting"]["gf2"]["hold"],"complete")

    def test_zero_input_recheck_and_attempt_cap(self):
        g = self.claim("gf2")["grants"][0]
        self.close("gf2",g,{"daily-free-box":"no_input"},attempts=2)
        self.advance(120)
        next_run = self.claim("gf2")["grants"][0]
        self.assertEqual(next_run["steps"][0]["action"], "verify_missing")
        with self.assertRaises(Blocked):
            self.close("gf2",next_run,{"daily-free-box":"no_input"},attempts=2)
        self.close("gf2",next_run,{"daily-free-box":"no_input"})
        self.assertEqual(self.tick()["waiting"]["gf2"]["hold"],"complete")

    def test_stamina_due_after_delivery_repeat_and_no_replay(self):
        g = self.claim("gf2")["grants"][0]
        self.close("gf2", g, {"breakthrough-sweep":"insufficient"})
        first = batch.read(self.path)["results"]["gf2"]
        self.assertNotIn("gf2", self.tick()["due"])
        self.advance(120)
        grant = self.claim("gf2")["grants"][0]
        self.assertEqual(grant["kind"],"followup")
        self.host = [{"game":"gf2","pid":33}]
        view = dict(evidence=self.file("new.json",{"balance":110}), target="highest_authorized_after_cycle",
                    stage="异维构象VII", return_reviewed=True, same_account=True, cost=20, remaining=110, cycle_verified=True, study_verified=True,
                    highest_verified=True, natural_only=True, prior_settled=True)
        args = dict(FREE, game="gf2", item="breakthrough-sweep", owned_pid=33, ownership_verified=True,
                    run_id=grant["run_id"], view=view)
        with self.assertRaises(Blocked):
            self.change("reserve", **{**args, "view":{**view, "cycle_verified":False}})
        intent = self.change("reserve", **args)["intent"]
        self.assertEqual(intent["count"],5)
        runner.atomic_json(self.root/"dot-recovery.json", self.cfg)
        with patch.dict(os.environ, MAA_CONFIG_DIR=str(self.root)), patch.object(dot,"identity",return_value=VERSION):
            bound=dot.followup_intent(self.root, "gf2", "breakthrough-sweep", self.now)
            self.assertEqual(bound["intent_id"],intent["intent_id"])
            with self.assertRaises(Blocked):
                dot.followup_intent(self.root,"gf2","tea",self.now)
            with self.assertRaises(Blocked):
                dot.followup_intent(self.root,"gf2","breakthrough-sweep",self.now+dt.timedelta(seconds=61))
            with patch.object(dot,"identity",return_value={}), self.assertRaises(Blocked):
                dot.followup_intent(self.root,"gf2","breakthrough-sweep",self.now)
        with self.assertRaises(Blocked):
            self.change("reserve", **args)
        with self.assertRaises(Blocked):
            self.close("gf2",grant,{"breakthrough-sweep":"verified"})
        self.host.clear()
        with self.assertRaises(Blocked):
            self.close("gf2",grant,{"breakthrough-sweep":"verified"},
                       settlements={intent["intent_id"]: "gf2-2.json"})
        confirmed = {"status": "verified", "before": {"facts":{"dot_intent":intent["intent_id"]}},
                     "after":{"at":(self.now+dt.timedelta(minutes=1)).isoformat(),
                              "facts":{"remaining":0}, "screens":{"reward":{
                                  "sha256":sha((self.root/"gf2-2.json").read_bytes())}}}}
        with patch("mumu_daily.load_record",return_value=confirmed):
            self.close("gf2",grant,{"breakthrough-sweep":"verified"},
                       settlements={intent["intent_id"]: "gf2-2.json"})
        self.assertEqual(first,batch.read(self.path)["results"]["gf2"])
        self.assertEqual(len(self.tick()["pending_reports"]),2)
        self.advance(120)
        self.assertEqual(self.tick()["due"]["gf2"]["items"],["breakthrough-sweep"])
        self.assertEqual(dot.summary(self.root,DAY,10)["expected"],40)

    def test_legacy_pending_report_is_visible_but_never_claimed(self):
        old = dot.daily_path(self.root, "2026-12-27")
        runner.atomic_json(old, {"game_day":old.stem,"results":{
            "azur":{"reported":False,"report":"preserve original","evidence":{"status":"partial"}}}})
        original = old.read_bytes()
        self.assertTrue(self.tick()["pending_reports"][0]["legacy_review_only"])
        self.assertEqual(self.tick()["due"]["azur"]["kind"], "initial")
        self.assertEqual(old.read_bytes(),original)

    def test_same_game_lock_and_pending_attempts_are_not_ignored(self):
        with runner.game_lock(self.root,"gf2"):
            claimed=self.claim("gf2","arknights")
        self.assertEqual(claimed["dispatch_claimed"],["arknights"])
        self.inspect.side_effect=lambda *a: {"check_before_input":["daily-free-box"]}
        held = self.claim("gf2")
        self.assertFalse(held["dispatch_claimed"])
        self.assertEqual(held["waiting"]["gf2"][0]["action"], "reconcile_only")

    def test_cannot_launch_same_game_through_a_manual_request(self):
        from types import SimpleNamespace
        self.claim("arknights")
        args = SimpleNamespace(action="claim",game="arknights",request_id="Sentinel_123",
                               requested_at=NOW.isoformat(),execute=True)
        with self.assertRaisesRegex(ValueError, "automatic follow-up"):
            manual.step(args,self.root,self.policy,clock=NOW)

    def test_tampering_with_the_source_receipt_defers_only_that_game(self):
        current=self.claim("gf2")["grants"][0]
        self.close("gf2",current,{"breakthrough-sweep":"insufficient"})
        self.advance(120)
        (self.root/"gf2-1.json").write_text("{}")
        result=self.claim("gf2","arknights")
        self.assertEqual(result["dispatch_claimed"],["arknights"])
        self.assertIn("gf2", result["waiting"])

    def test_unverified_report_has_no_effect_on_state(self):
        grant=self.claim("gf2")["grants"][0]
        before=self.path.read_bytes()
        with self.assertRaises(Blocked):
            self.close("gf2", grant, {"tea":"verified"},checklist=[
                dict(item="tea", detail="review",completed="",unfinished="unknown",reason="no proof")])
        self.assertEqual(self.path.read_bytes(),before)

    def test_report_and_attempts_are_bound_to_single_game(self):
        grants=self.claim("gf2","arknights")["grants"]
        with self.assertRaises(Blocked):
            self.close("arknights",grants[1],{"mail":"verified"})
        self.close("gf2",grants[1],{"tea":"verified"})
        self.assertTrue(self.tick()["pending_reports"])
        self.assertIn("arknights",self.tick()["waiting"])
        self.assertEqual(dot.summary(self.root, DAY, 1)["initial_rate"],1.0)

    def test_pending_across_reset_requires_independent_old_handoff(self):
        grant=self.claim("gf2")["grants"][0]
        self.advance(24*60)
        self.assertNotIn("gf2", self.tick()["due"])
        params=dict(game="gf2",day=DAY,run_id=grant["run_id"],read_only_reconciled=True,
                    evidence=self.file("current.json",{"proof":"current"}))
        self.host.append({"game":"gf2","pid":1})
        with self.assertRaises(Blocked):
            self.change("handoff",**params)
        self.host.clear()
        self.change("handoff",**params)
        self.assertIn("gf2",self.tick()["due"])
        self.assertFalse(batch.read(self.path)["results"])

    def test_dot_recheck_never_grants_twice_after_azur_triple(self):
        def inspect(root, game, now):
            return {**audit(root,game,now),"weapon_record_exists":True,"weapon_recheckable":True}
        self.inspect.side_effect=inspect
        g=self.claim("azur")["grants"][0]
        with patch("scheduled_daily.facts",side_effect=lambda r,x,*a: {
                 "status":"partial","attempts":1,"progress":"threshold","actions":["check"],
                 "progress_evidence":{"path":x["progress_evidence"],
                        "sha256":sha((r/x["progress_evidence"]).read_bytes())},
                 "activity_rewards":x["activity_rewards"],
                 "stamina":{**x["stamina"],"evidence":{"path":x["progress_evidence"],
                        "sha256":sha((r/x["progress_evidence"]).read_bytes())}},
                 "weapon_checklist":{"verified":False,"skipped":True,"mutation_open":False,
                         "target":"常青之庇","progress":"skipped","mutation_status":"not_applicable",
                         "mutation":"not applicable"}}):
            self.close("azur",g,{"weapon-dungeon":"insufficient"},remaining=200)
        self.advance(121)
        g2=self.claim("azur")["grants"][0]
        self.assertEqual(g2["steps"][0]["target"],"常青之庇")
        self.host=[{"game":"azur","pid":33}]
        request = dict(FREE,game="azur",owned_pid=33,ownership_verified=True,run_id=g2["run_id"],
                       item="weapon-dungeon",view=dict(evidence=self.file("quote.json",{"remaining":201}),
                       cost=120,remaining=201,target="常青之庇",tier=5,multiplier=3,manual_claim=True,
                       prior_settled=True,natural_only=True))
        self.assertEqual(self.change("reserve",**request)["intent"]["count"],1)
        with self.assertRaises(Blocked):
            self.change("reserve",**request)
        self.assertNotIn("azur",self.tick()["due"])

    def test_cli_simulates_two_wakes_one_handoff_and_delivery(self):
        # Use real routes, native ledger readers, review validation and command parsing.
        # The environment, process inventory and game readiness stay entirely synthetic.
        profile = self.root/"config.local"
        runner.atomic_json(profile/"dot-recovery.json", self.cfg)
        def command(*args):
            with contextlib.redirect_stdout(io.StringIO()) as buf:
                code = dot.main(args)
            result = json.loads(buf.getvalue())
            self.assertEqual(code, 0, result)
            return result
        class Frozen(dt.datetime):
            @classmethod
            def now(cls, tz=None):
                return self.now.astimezone(tz)
        transition = dot.transition
        def simulate(*args, **kwargs):
            return transition(*args, **self.kw, **kwargs)
        self.stack.close()
        with patch.dict(os.environ, MAA_CONFIG_DIR=str(profile), MAA_RUNTIME_ROOT=str(self.root)),              patch("subprocess.Popen",side_effect=AssertionError("No game or network access")),              patch("launch_memory.available_mib", return_value=32768),              patch.object(dot, "identity", return_value=VERSION),              patch.object(dot, "transition", side_effect=simulate), patch("datetime.datetime", Frozen):
            preview = command("tick")
            self.assertEqual(len(preview["due"]), 4)
            self.assertFalse(self.path.exists())
            review = dict(schedule_id="test", trigger_id="scheduled-test", observed_at=self.now.isoformat(),
                          games=dict.fromkeys(batch.ORDER,FREE),tick_id=preview["tick_id"])
            grants=command("claim","--review",self.file("claim.json",review))["grants"]
            self.assertEqual([g["game"] for g in grants], list(batch.ORDER))
            self.assertEqual(grants[-1]["plan"]["review_order"][0],"weapon-dungeon")
            self.assertFalse(command("tick")["due"])
            self.advance()
            progress = self.file("reviewed.json", {"stage":"reviewed"})
            receipt=dict(schema=1, game="gf2", game_day=DAY, status="partial", attempts=1,
                         actions=["observed"],reviewed_at=self.now.isoformat(), progress="Observed",
                         progress_evidence=progress, stamina=dict(remaining=None, unit="AP"),
                         activity_rewards=dict(status="unknown",detail="unknown"),
                         checklist=[dict(item="tea", detail="drink", completed="",
                                         unfinished="not started", reason="review")],
                         outcomes=dict(tea="external"))
            data=dict(schedule_id="test",game="gf2",observed_at=self.now.isoformat(),
                      run_id=grants[1]["run_id"],receipt=receipt)
            result=command("record","--review",self.file("report.json",data))
            self.assertIn("说明执行项",result["report"])
            self.assertEqual(command("tick")["pending_reports"][0]["report_id"],result["report_id"])
            proof=dict(schedule_id="test",game="gf2",day=DAY,message_id="test-only",
                       report_id=result["report_id"],delivered=True)
            command("ack","--review",self.file("delivered.json",proof))
            self.assertEqual(command("tick")["pending_reports"],[])
            self.assertEqual(command("summary","--days","10")["missing"],39)

    def test_same_snapshot_under_contention_never_grants_twice(self):
        from concurrent.futures import ThreadPoolExecutor
        req=dict(schedule_id="test",observed_at=NOW.isoformat(),games={"gf2":FREE},
                 tick_id=self.tick()["tick_id"],trigger_id="same-wake")
        def race(_):
            try:
                return dot.transition("claim",self.root,self.cfg,self.policy,self.now,
                                      req,VERSION,**self.kw)["dispatch_claimed"]
            except RuntimeError:
                return []
        with ThreadPoolExecutor(max_workers=2) as pool:
            claims=list(pool.map(race, range(2)))
        self.assertEqual(sum(len(group) for group in claims),1)
        self.assertEqual(len(dot.load_day(self.root,DAY)["dot"]["runs"]["gf2"]),1)

    def test_draft_is_current_and_obsolete_routes_fail_check(self):
        draft=(dot.PROJECT/"config.example/dot-instructions.md").read_text(encoding="utf8")
        self.assertIn("instructions_sha256",dot.inspect_instructions(draft))
        for invalid in ("makeup-next", "UR-6", "不以武备获取替代"):
            with self.assertRaises(Blocked):
                dot.inspect_instructions(draft+invalid)

    def test_rollback_retains_outbox_but_prevents_new_dispatch(self):
        grant = self.claim("gf2")["grants"][0]
        self.cfg["enabled"]=False
        original = self.close("gf2",grant,{"tea":"verified"},manual_help=True)
        self.assertEqual(self.tick()["status"],"disabled")
        self.assertFalse(self.tick()["due"])
        self.assertEqual(dot.summary(self.root,DAY,1)["initial_rate"],0)
        self.change("ack",game="gf2",day=DAY,report_id=original["report_id"],
                    delivered=True,message_id="delivered")
        self.assertFalse(self.tick()["pending_reports"])

    def test_tamper_and_version_drift(self):
        self.claim("gf2")
        with self.assertRaisesRegex(Blocked, "Code/profile changed"):
            dot.transition(
                        "claim",self.root,self.cfg,self.policy,self.now,
                        {"observed_at":self.now.isoformat(), "schedule_id":"test"}, {}, **self.kw)
        state = batch.read(self.path)
        state["dot"]["runs"]["gf2"][0]["status"] = "closed"
        runner.atomic_json(self.path,state)
        with self.assertRaisesRegex(Blocked,"changed"):
            self.tick()
