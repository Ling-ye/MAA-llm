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

    def test_three_tracked_cards_are_bound_to_their_terminal_and_status(self):
        nav=daily.cloud.navigation
        def card(name,pending):
            return dict(name=name,outcome="pending" if pending else "already_recorded")
        observed={"outskirts":dict(cards=[card("七彩鳞",True),card("储备站周围的生态环境",True),card("水灯虫",False)]),
                  "marker_stone":dict(cards=[card("旧庭树",True),card("枯枝",False),card("栖云生态点",False)])}
        nav.check_trio_cards(observed)
        observed["marker_stone"]["cards"][0]=card("旧庭树",False)
        with self.assertRaises(ValueError):
            nav.check_trio_cards(observed)

    def test_presence_of_camera_action_forbids_movement_recovery(self):
        nav=daily.cloud.navigation
        fish,depot,tree=nav.FIELD_TRIO
        failures=[(fish+"QuickTeleportSelect","recognition_timeout",1),
                  ("GoTo"+depot+"NotAtStartPos","action_failed",1),
                  (tree+"QuickTeleportDone","action_failed",1),("EnvironmentMonitoringLoop","action_failed",0)]
        scope=[("t",10,"Node.PipelineNode.Failed",dict(name=n,reason=r,parent_task_id=p)) for n,r,p in failures]
        def action(node,ok=True):
            info=dict(task_id=1,action_id=len(scope),name=node)
            scope.extend([("t",10,"Node.Action.Starting",info),
                          ("t",10,"Node.Action.Succeeded" if ok else "Node.Action.Failed",info)])
        for r in nav.FIELD_TRIO:
            action(r+"Job")
            action("Track"+r)
            if r!=fish:
                action("GoTo"+r+"Move",False)
        for r in nav.FIELD_TRIO:
            action(r+"Failed")
        action("EnvironmentMonitoringFinish",False)
        self.assertEqual(nav.check_tracked(scope,10,1),nav.FIELD_TRIO)
        action(tree+"TakePhoto")
        with self.assertRaises(ValueError):
            nav.check_tracked(scope,10,1)

    def test_purchase_readback_never_accepts_a_recovery_or_wrong_day(self):
        import endfield_stockpile as stock
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            (root/"runs").mkdir()
            row=dict(run=str(root/"runs"),step="elastic-buy",game_day="2001-02-03")
            for changed in (row,row | dict(game_day=self.day,recovery={"attempt":1})):
                with self.assertRaises(ValueError):
                    stock.full_purchase_review(root,self.day,changed,[],[])

    def test_threshold_trace_requires_both_complete_regions_without_any_sale(self):
        def event(node,job=1):
            return {"node":"AutoSell"+node, "task_id":job}
        events=[event("Main")]
        for region in ("ValleyIV","Wuling"):
            events.extend(event("Scan"+region+k) for k in ("Main","SwitchTab","SwitchTabSuccess","ClearCap","TicketCap"))
            start="StockRedistributionItemOpenPrepare"
            events.extend([event("StockRedistributionItemText"),event("Scan"+region+"Save"),
                           event("Execute"+region+"Main"),event(start,2),
                           event(start+"RegionalDevelopment"+region,2),event("OwnTicketCountRecognition",3),
                           event("Ticket"+region+"Overflow",2)])
        events.append(event("Finish"))
        self.assertEqual(daily.threshold_trace(events),dict(valleyiv=1,wuling=1))
        for bad in (events[:-1],events[:9]+events[13:],events[:-1]+[event("Confirm"),events[-1]]):
            with self.assertRaises(ValueError):
                daily.threshold_trace(bad)

    def test_signin_with_stash_does_not_open_yesterdays_unread_letter(self):
        from endfield_coverage import panel_action
        from unittest.mock import MagicMock
        from types import SimpleNamespace
        panel=MagicMock()
        panel.find.side_effect=[[1],[SimpleNamespace(center=(339,303)),SimpleNamespace(center=(334,369))],[1],[]]
        graph=panel_action("signin",panel)
        self.assertEqual(graph["all_of"][2]["roi"][1],288)
        self.assertEqual((graph["action"], graph["next"]),("Click",[]))
        panel.find.side_effect=[[1],[SimpleNamespace(center=(339,303)),SimpleNamespace(center=(334,369))],[1],[1]]
        with self.assertRaises(Blocked):
            panel_action("signin",panel)

    def test_terminal_title_with_quotes_keeps_pending_state(self):
        import endfield_cloud_vision as vision
        from unittest.mock import MagicMock
        image = MagicMock()
        image.__getitem__.return_value.mean.side_effect = [30, 200] * 2
        lines = [(32,20,"环境监测终端"),(73,211,"“旧庭树”"),(332,629,"前往任务"),
                 (460,210,"枯枝"),(500,322,"已收录"),(853,213,"栖云生态点"),(891,322,"已收录")]
        with patch.object(vision, "words", return_value=lines):
            role, cards = vision.terminal(image)
            self.assertEqual(role, "marker_stone")
            self.assertEqual(cards[0], {"name":"旧庭树", "outcome":"pending"})
            lines.append((78,322,"已收录"))
            with self.assertRaises(ValueError):
                vision.terminal(image)

    def test_failed_collection_isolated_only_with_bound_terminal_trace(self):
        import struct
        import time
        cloud = daily.cloud
        with tempfile.TemporaryDirectory() as tmp, contextlib.ExitStack() as stack:
            root = Path(tmp)
            run = root/"runs"/"job"
            run.mkdir(parents=True)
            (root/"state").mkdir()
            original = cloud.attempt_file(root, self.day, "auto-collect")
            entry, route = "AutoCollectResetFailures", "AutoCollectValleyIVTest1"
            patch_data = {route+"Start":{"enabled":True}, "DotMonitorAreaOverview":{"max_hit":1}}
            stack.enter_context(patch.object(cloud, "request", return_value=(entry, patch_data)))
            for fn in ("catalog", "free_cloud_start", "checkout"):
                stack.enter_context(patch.object(cloud, fn, return_value={}))
            row = dict(game_day=self.day, step="auto-collect", entry=entry,
                       controller="CloudWeb", commit=cloud.PINS["endfield"][2])
            (run/"request.json").write_text(json.dumps(dict(row, pipeline_override=patch_data)))
            row.update(run=str(run), status="failed", request_sha256=daily.sha(run/"request.json"))
            png = b"\x89PNG\r\n\x1a\n"+bytes(8)+struct.pack("!II",1280,720)
            for name in ("before", "after"):
                (run/(name+".png")).write_bytes(png)
                row[name+"_sha256"] = daily.sha(run/(name+".png"))
            events = []
            for i, node in enumerate([entry, route+"Start", "AutoCollectFinish", "__"+route+"Failed"]):
                event = dict(node=node, task_id=1, reco_id=i, at=time.time())
                if i >= 2:
                    screen = run/f"{i}-{node}.png"
                    screen.write_bytes(png)
                    event.update(screen=screen.name, sha256=daily.sha(screen))
                events.append(event)
            trace = run/daily.collect.TRACE
            def save():
                trace.write_text("\n".join(map(json.dumps,events)))
                row["node_traces"] = {trace.name:daily.sha(trace)}
                original.write_text(json.dumps(row))
            def separate(step):
                return cloud.independent_field_result(root, self.day, original, step)
            save()
            for step in ("credit-review", "weekly-rewards", "signin-mail", "elastic-sell",
                         "dijiang-cabins", "recover-activity-rewards"):
                self.assertTrue(separate(step))
            for step in ("auto-collect", "gift-unknown"):
                self.assertFalse(separate(step))
            self.assertIn(original,cloud.prior_attempts(root,self.day,"currency-highest"))
            self.assertIn(original,cloud.prior_attempts(root,self.day,"environment-monitoring"))
            for state in ("unknown", "submitting", "awaiting_visual_verification"):
                row["status"] = state
                save()
                self.assertFalse(separate("weekly-rewards"))
                self.assertFalse(separate("recover-activity-rewards"))
            row["status"] = "failed"
            save()
            trace.write_text("")
            self.assertFalse(separate("weekly-rewards"))
            events.pop()
            save()
            self.assertFalse(separate("credit-review"))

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

    def test_weekly_gain_stops_at_the_displayed_cap(self):
        before = dict(points=4,claimable=2,visible=[dict(status="领取",award=n) for n in (5,2)])
        after = dict(points=10,capped=True,claimable=0)
        self.assertEqual(weekly_change(before,after,"points"),dict(points_gained=6))
        for change in (dict(points=2),dict(points=None),dict(claimable=1)):
            with self.assertRaises(Blocked):
                weekly_change(before | change,after,"points")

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
