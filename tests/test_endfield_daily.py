import contextlib
import io
import sys
import tempfile
import json
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"scripts"))
import endfield_daily as daily
import endfield_weekly as weekly
from endfield_cloud_audit import validate_currency
from endfield_cloud_navigation import tier_five_patch
from endfield_cloud_shopping import read_currency
from endfield_coverage import weekly_change
from supervised_evidence import Blocked
from dot_policy import route


class WeeklyPipelineTests(unittest.TestCase):
    day = "2026-12-28"

    def test_empty_tail_is_observation_only_after_both_frames(self):
        key = "tail-wuling"
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            screen = root/"screen.png"
            screen.write_bytes(b"synthetic")
            def call(action, *args):
                if action == "capture":
                    return {"capture":str(screen)}
                self.assertEqual(action,"inspect")
                self.assertIn(args[1], ("depot-wuling","tail-list"))
                return {"status":"page_reached","screen":str(screen)}
            with patch.object(daily.cloud,"prior_attempts",return_value=[]), \
                    patch.object(daily,"empty_tail_list") as check, \
                    patch.object(daily,"game_day",return_value=self.day), \
                    patch.object(daily.cloud,"shared_root",return_value=root), \
                    patch.object(daily.cloud,"observe_extra") as observe:
                check.side_effect = [None,ValueError("Existing order")]
                with self.assertRaises(ValueError):
                    daily.execute_one(root,self.day,key,{},call)
                observe.assert_not_called()
                check.side_effect = None
                daily.execute_one(root,self.day,key,{},call)
                observe.assert_called_once()
                proof=observe.call_args.args[2]
                self.assertEqual((proof["outcome"],proof["region"],proof["orders"]),
                                 ("nothing_claimable","wuling",[]))

    def test_weekly_points_are_not_the_number_of_claims(self):
        before=dict(points=1,claimable=1,visible=[dict(status="领取",award=2)])
        self.assertEqual(weekly_change(before,dict(points=3,claimable=0),"points"),dict(points_gained=2))
        with self.assertRaises(Blocked):
            weekly_change(before,dict(points=2,claimable=0),"points")
        self.assertLess(daily.NATIVE.index("elastic-buy"),daily.NATIVE.index("weekly-rewards"))

    def test_recover_balance_only_from_the_same_unsettled_weekly_result(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            (root/"state").mkdir()
            key="currency-highest"
            receipt=daily.cloud.attempt_file(root,self.day,key)
            original=dict(status="awaiting_visual_verification",
                          currency_batch=dict(weekly_day=self.day,reward="OperatorEXP"))
            receipt.write_text(json.dumps(original))
            actions=[]
            def invoke(*args):
                actions.append(args[0])
                if args[0]=="capture":
                    return dict(capture=receipt)
                if args[0]=="inspect":
                    return dict(status="page_reached")
                return dict(status="recognized",game_action_performed=False,sanity={"reward":"OperatorEXP"})
            with patch.object(daily.cloud,"verify_visual") as verify,patch.object(daily,"fresh",side_effect=Path):
                daily.reread_settlement(root,self.day,invoke)
                self.assertEqual(actions,["capture","inspect","capture","currency-check"])
                self.assertEqual(verify.call_args.kwargs["receipt"],receipt)
                for state in ("unknown","submitting","visually_verified"):
                    receipt.write_text(json.dumps(dict(original,status=state)))
                    with self.assertRaises(ValueError):
                        daily.reread_settlement(root,self.day,invoke)
                self.assertEqual(verify.call_count,1)

    def test_scheduled_options_avoid_an_extra_machine_calendar_gate(self):
        if not (daily.checkout("endfield")/"assets/interface.json").is_file():
            self.skipTest("pinned MaaEnd data required")
        from datetime import date,timedelta
        for i, name in enumerate(weekly.TARGETS):
            day=str(date.fromisoformat(self.day)+timedelta(days=i))
            patch_set=daily.cloud.inventory_overrides(highest_currency=True,currency_count=2,weekly_day=day)
            self.assertNotIn("ProtocolSpaceScheduleEnabled",patch_set)
            self.assertIn(name+".png",str(patch_set["ProtocolSpaceFindTargetRecognition"]))
            self.assertEqual(patch_set["ProtocolSpaceLevelChoose"]["recognition"]["param"]["index"],4)

    def test_recovery_cannot_replay_a_purchase(self):
        with patch.object(daily.cloud, "prior_attempts",return_value=[Path("original")]):
            with self.assertRaises(ValueError):
                daily.execute_one(None,self.day,"elastic-buy",
                    {"elastic-sell":"verified","tail-valleyiv":"verified","tail-wuling":"verified"},
                    lambda *args:self.fail("No call when a receipt exists"))

    def test_full_week_and_stage_gate(self):
        from datetime import date, timedelta
        for i, target in enumerate(("OperatorEXP","SkillUp","T-Creds","WeaponEXP","Promotions","WeaponTune","T-Creds")):
            day = (date.fromisoformat(self.day)+timedelta(days=i)).isoformat()
            plan = daily.schedule(day)
            self.assertEqual((plan["target"],plan["week_start"]),(target,self.day))
            self.assertEqual(route("endfield",{"stamina_target":target+"-V"},"currency-highest")["target"],target+"-V")
            gate = tier_five_patch(target)["ProtocolSpaceEnterSpace"]["all_of"]
            self.assertEqual(gate[0]["expected"],[weekly.title_check(target)[1]])
            self.assertIn("五级",gate[1]["expected"][0])
            self.assertIn("80",gate[2]["expected"][0])
            batch=dict(count=2, sanity_start=204, weekly_day=day, reward=target)
            proof=dict(tier=5,single_reward_verified=True,reward=target,sanity_cost=80,
                       sanity_remaining=44,evidence_sha256="h")
            validate_currency(proof,"h",batch=batch)
            with self.assertRaises(ValueError):
                validate_currency(dict(proof,reward="other"),"h",batch=batch)
            with self.assertRaises(ValueError):
                validate_currency(proof,"h",batch=dict(batch,reward="other"))

    def test_wrong_currency_page_is_not_accepted_as_experience(self):
        def ocr(roi, expected):
            return "金币之祝" if expected == "^金币之祝$" else None
        with self.assertRaises(ValueError):
            read_currency(None,ocr,"OperatorEXP")

    def test_review_queue_separates_operations(self):
        checks = {"safe-maintenance":"unknown", "visit-friends":"verified",
                  "recycle-wuling":"awaiting_visual_verification","transfer-TestArea":"manual_pack_reserved",
                  "credit-review":"recorded_limited", "environment-monitoring":"missing"}
        native, review = daily.split(checks, checks)
        self.assertEqual(native, ["recycle-wuling","environment-monitoring"])
        self.assertEqual(set(review), {"transfer-TestArea","credit-review","safe-maintenance"})

    def test_pending_recycle_reads_effect_only(self):
        calls=[]
        def invoke(*args):
            calls.append(args[0])
            return {"capture":"a", "screen":"b", "status":"page_reached"}
        with patch.object(daily,"fresh",side_effect=lambda path:path):
            daily.execute_one(None,self.day,"recycle-wuling",
                              {"recycle-wuling":"awaiting_visual_verification"},invoke)
        self.assertEqual(calls,["capture","inspect","regional-recycle-verify"])

    def test_native_first_and_stop_on_ambiguous_submission(self):
        seen=[]
        def run(root,day,key,checks,invoke):
            seen.append(key)
            return {"status":"unknown"}
        with patch.object(daily,"execute_one",side_effect=run), patch.object(daily,"current",return_value="unknown"), \
                patch.object(daily,"status",return_value={"visit-friends":"verified"}),contextlib.redirect_stderr(io.StringIO()):
            log=daily.run_native(None,self.day,["visit-friends","safe-maintenance","credit-review"],lambda:None)
        self.assertEqual(seen,["safe-maintenance"])
        self.assertEqual(log[0]["audit"],"unknown")

    def test_prepare_fresh_evidence_and_multiple_exact_batches(self):
        seen=[]
        def invoke(*args):
            seen.append(args[0])
            if args[0]=="capture":
                return {"capture":"frame"}
            self.assertIn("--weekly-plan",args)
            remaining = [441,121,41][seen.count("currency-auto")-1]
            return {"status":"visually_verified","result_review":{"reward":"OperatorEXP","sanity_remaining":remaining}}
        with patch.object(daily.cloud,"prior_attempts",return_value=[]), patch.object(weekly,"options"), \
                patch.object(daily,"fresh",side_effect=lambda path:path):
            result=daily.execute_one(None,self.day,"currency-highest",{},invoke)
        self.assertEqual(seen,["capture","currency-auto"]*3)
        self.assertEqual(result["result_review"]["sanity_remaining"],41)

    def test_cli_does_not_grant_execution(self):
        with patch.object(daily,"run_checked") as run,contextlib.redirect_stderr(io.StringIO()):
            for args in (["run"],["plan","--execute"],["audit","--execute"],["run","--execute"]):
                with self.assertRaises(SystemExit):
                    daily.main(args)
            run.assert_not_called()
