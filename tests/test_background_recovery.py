"""Offline regressions for the supervised background routes."""
import sys
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch, Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import endfield_cloud as cloud
import mumu_guest as guest
from azur import bobo_table, home_production as production, travelogue
from supervised_evidence import Blocked


class BackgroundRecoveryTests(TestCase):
    def test_queue_survives_thirty_minutes_but_requires_live_evidence(self):
        from endfield_queue import LaunchWatch, QUEUE
        watch = LaunchWatch(10)
        for tick in range(11, 4000, 60):
            watch.observe(QUEUE, tick)
            watch.check(tick + 59)
        with self.assertRaisesRegex(RuntimeError, "no longer recognized"):
            watch.check(tick + 180)

    def test_authentication_is_not_queue_timeout(self):
        from endfield_queue import LaunchWatch, QUEUE, STREAM, AUTH
        watch = LaunchWatch(1)
        watch.observe(QUEUE, 50)
        watch.observe(STREAM, 132)
        watch.check(400)
        watch.observe(AUTH, 401)
        watch.observe(QUEUE, 402)
        with self.assertRaisesRegex(RuntimeError, "authentication expired"):
            watch.check(403)

    def test_stuck_login_cannot_extend_its_own_timeout(self):
        from endfield_queue import LaunchWatch, STREAM, STARTING
        w = LaunchWatch(12)
        w.observe(STARTING, 100)
        w.observe(STREAM, 200)
        w.observe(STREAM, 480)
        with self.assertRaisesRegex(RuntimeError, "login timed out"):
            w.check(501)

    def test_queue_and_auth_never_click(self):
        from endfield_queue import configure_login, AUTH, ENDED, QUEUE
        portal = {"any_of": [], "next": []}
        graph = {"__ScenePrivateCloudWebLogin":portal}
        configure_login(graph,{name:{"next":["existing"]} for name in
                                ("__ScenePrivateLoginContinue","__ScenePrivateLoginContinueDisappeared")})
        for node in (QUEUE, AUTH, ENDED):
            self.assertEqual(graph[node]["action"], "DoNothing")
            self.assertEqual(len(graph[node]["all_of"]), 2)
        self.assertEqual(portal["next"][:2], [AUTH, ENDED])

    def test_no_trade_requires_complete_ordered_price_trace(self):
        names = """Main ScanValleyIVMain ScanValleyIVSwitchTab ScanValleyIVSwitchTabSuccess
            ScanValleyIVClearCap ScanValleyIVTicketCap StockRedistributionItemText ScanValleyIVSave
            ExecuteValleyIVMain StockRedistributionItemOpenPrepare
            StockRedistributionItemOpenPrepareRegionalDevelopmentValleyIV OwnTicketCountRecognition
            StockRedistributionItemOpenInRegionalDevelopment SellGoodsOpenSuccess FriendsPricesOpen
            FriendsPricesOpenSuccess FriendsPriceRecognition FriendsPricesUnExpected
            FriendsPricesBackToSellGoods FriendsPricesBackToView0 StockRedistributionItemOpenPrepare
            StockRedistributionItemOpenPrepareRegionalDevelopmentValleyIV OwnTicketCountRecognition
            StockRedistributionItemOpenInRegionalDevelopment SellGoodsOpenSuccess FriendsPricesOpen
            FriendsPricesOpenSuccess FriendsPriceRecognition FriendsPricesExpected""".split()
        events = [dict(node="AutoSell"+name, at=i+0.8, task_id=1) for i,name in enumerate(names)]
        self.assertTrue(cloud.price_only(events, 1, 29))
        self.assertFalse(cloud.price_only(events, 5, 29))
        self.assertFalse(cloud.price_only(events[:-1], 1, 29))
        self.assertFalse(cloud.price_only(events + [dict(events[-1], node="AutoSellFriendsPricesExpectedBuyClick")], 1, 29))
        events[9]["at"] = 11
        self.assertFalse(cloud.price_only(events, 1, 29))

    def test_game_label_and_clear_background_required(self):
        for fn in (guest.activity_text, guest.commission_text):
            with self.assertRaises(Blocked):
                fn(87, 50, [0]*4350)
        with self.assertRaises(Blocked):
            guest.rest_back(80, 74, [200]*5920)
        self.assertEqual(guest.FIXED_TEXT[guest.ACTIVITY_TEXT][1], (1119, 1001))

    def test_delayed_table_frame_does_not_send_escape_twice(self):
        from azur import home_food as food, daily_tasks
        client = Mock()
        client.frame.return_value = "table"
        def settle(predicate, **kwargs):
            self.assertFalse(predicate("table"))
            self.assertTrue(predicate("field"))
            return "field"
        client.wait.side_effect = settle
        with patch.object(food, "tab_title", return_value=("奇波餐桌", (0, 0))), \
             patch.object(food, "rows", return_value=[("奇波餐桌", (0, 0))]), \
             patch.object(daily_tasks, "daily_field", side_effect=lambda f: f == "field"), \
             patch.object(daily_tasks, "home_hub_ready", return_value=False):
            food.close_food_panel(client, "feed")
        client.key.assert_called_once_with("esc")

    def test_cloud_pack_requires_full_gauge_and_named_yellow_control(self):
        from endfield_cloud_regions import DEPOT_SUBMIT, reserved_pack_button
        entry, config = DEPOT_SUBMIT["manual_pack_reserved"]
        plan = reserved_pack_button(entry,config,{"capacity":8000})
        node = plan[entry]
        caption, color, gauge, bar = node["all_of"]
        self.assertEqual((node["box_index"],caption["expected"]),(0,["^下一步$"]))
        self.assertEqual(color["recognition"], "ColorMatch")
        self.assertEqual(gauge["expected"],["^8000/8000$"])
        self.assertEqual(bar, "DeliveryJobsCheckCargoFilledToMax")
        self.assertNotIn("all_of",config[entry])
        self.assertEqual(node["max_hit"],1)
        self.assertEqual(node["next"],["DeliveryJobsInCargoRedistributionBid"])
        self.assertEqual(plan[node["next"][0]],{"action":"DoNothing","next":[]})

    def test_dining_recheck_rejects_disagreement(self):
        confirm = bobo_table.corroborate
        confirm("41", [("+41",.98), ("41",.91)])
        for votes in [[("27",.98), ("41",.99)], [("41",.85)], [("41",.1),("41",.95)]]:
            with self.assertRaises(RuntimeError):
                confirm("41", votes)

    def test_ui_quality_prefix_never_changes_recipe_priority(self):
        self.assertIn("优质红茄酱", production.ALIASES["红茄酱"])
        self.assertNotIn("优质红茄酱", production.ALIASES["派派粉"])

    def test_travelogue_seasonal_button_requires_task_and_claim(self):
        controls = {"title","close","tasks-tab"}
        labels = ["普罗米利亚游记","登录游戏","领取","一键领取"]
        frame = Mock(size=(1280, 720))
        def check(values):
            return patch("azur.home_food.rows", side_effect=[[(s,(1736,859))] for s in values])
        with patch.object(travelogue, "control", side_effect=lambda im,k: k if k in controls else None):
            with check(labels):
                self.assertEqual(travelogue.page(frame), ("tasks", (1736,859)))
            with check([*labels[:3],"购买"]):
                self.assertIsNone(travelogue.page(frame))
            controls.add("rewards-tab")
            self.assertIsNone(travelogue.page(frame))

    def test_workshop_quantity_clamps_without_changing_the_debit(self):
        from types import SimpleNamespace
        quote = lambda n, amount, batches: SimpleNamespace(material=((n,amount),), batches=batches)
        unit = quote(548, 5, 1)
        selected = quote(548, 500, 100)
        self.assertEqual(production.scaled_materials(unit, 100), selected.material)
        self.assertFalse(production.scaled_materials(selected, 100))
        self.assertIn((48,45), production.after_materials(selected, (5,), 100))
        self.assertTrue(production.verified_debit(selected, quote(48,45,9), (5,), 100, 9))
        self.assertFalse(production.verified_debit(selected, quote(47,45,9), (5,), 100, 9))

    def test_duplicate_login_stops_before_navigation(self):
        from azur_cloud import check_duplicate_login, InputPaused
        with patch("azur_cloud.words", return_value=[{"text":"重复登录", "score":.98}]):
            with self.assertRaises(InputPaused):
                check_duplicate_login(object())

    def test_rest_room_button_must_not_change_or_shift(self):
        import io
        from PIL import Image, ImageDraw
        image = Image.new("RGB", (1920,1080))
        draw = ImageDraw.Draw(image)
        draw.rectangle((1610,445,1810,491), fill=(148,60,60))
        draw.rectangle((1686,450,1718,458), fill="white")
        def raw():
            data = io.BytesIO()
            image.save(data, "PNG")
            return data.getvalue()
        original = raw()
        guest.check_rest_order(original, original, [1710,468])
        with self.assertRaises(Blocked):
            guest.check_rest_order(original, original, [1710,615])
        draw.rectangle((620,410,640,450), fill="white")
        with self.assertRaises(Blocked):
            guest.check_rest_order(original, raw(), [1710,468])

    def test_rotating_cards_reuse_fallback_not_legacy_retry(self):
        import endfield_cloud_navigation as nav
        overrides = nav.monitoring_patch()
        for name in nav.ROTATING_TELEPORTS:
            self.assertEqual(overrides[name+"QuickTeleportSelect"]["next"],
                             [name+"QuickTeleport","DotMonitor"+name])
            self.assertEqual(overrides["DotMonitor"+name]["max_hit"], 1)
            with self.assertRaises(ValueError):
                nav.restrict_monitor_cards([name])

    def test_depot_waterfall_only_resume_verified_preteleport_pair(self):
        import endfield_cloud_navigation as nav
        scope = []
        def event(name, suffix="Succeeded", parent=1, reason=None):
            kind = "Node.Action." + suffix if suffix != "timeout" else "Node.PipelineNode.Failed"
            scope.append(["", 44, kind, dict(name=name, parent_task_id=parent, task_id=10, reason=reason)])
        def pair(name):
            event(name,"Starting")
            event(name)
        a,b = nav.DEPOT_WATERFALL
        for route in (a,b):
            event(route+"Job","Starting")
            for node in [route+"Execute","Accept"+route,"GoTo"+route+"Mission",route+"TrackOrGoTo","Track"+route]:
                pair(node)
            if route == a:
                pair("GoTo"+a)
                event("GoTo"+a+"NotAtStartPos","Starting")
                pair("SceneEnterWorldWulingWulingCityFieldLogisticsDepotWest")
                pair(nav.DEPOT_ANCHOR)
                event(nav.DEPOT_ANCHOR,"timeout",10,"recognition_timeout")
                event("GoTo"+a+"NotAtStartPos","Failed")
                event("GoTo"+a,"timeout",1,"action_failed")
            else:
                pair(b+"InQuickTeleportMap")
                pair(b+"QuickTeleportSelect")
                event(b+"QuickTeleportSelect","timeout",1,"recognition_timeout")
            event(route+"Job")
        pair(a+"Failed")
        pair(b+"Failed")
        event("EnvironmentMonitoringFinish","Failed")
        event("EnvironmentMonitoringLoop","timeout",0,"action_failed")
        self.assertEqual(nav.check_tracked(scope,44,1), (a,b))
        for extra in ("TakePhoto","EnvironmentMonitoringClaim","AnnularWaterfallQuickTeleport","WaterlampJob"):
            with self.assertRaises(ValueError):
                nav.check_tracked(scope+[["",44,"Node.Action.Starting",{"name":extra}]],44,1)
        with self.assertRaises(ValueError):
            nav.check_tracked(scope[1:],44,1)
        with self.assertRaises(ValueError):
            nav.tracked_patch([b,a])
        rules = nav.tracked_patch([a,b])
        for route in (a,b):
            self.assertFalse(rules["Accept"+route]["enabled"])
            self.assertEqual(rules[route+"Execute"]["next"],["GoTo"+route+"Mission"])
        self.assertIn("DotMonitorDepot",nav.monitoring_patch()[nav.DEPOT_ANCHOR]["next"])

    def test_monitor_archive_does_not_merge_partial_active_trace(self):
        import gzip, tempfile
        from datetime import datetime
        import endfield_cloud_navigation as nav
        at = datetime.now().replace(microsecond=0)
        stamp = at.timestamp()
        def line(event):
            return f"[{at}] [Px42] [msg={event}] [details={{}}]\n"
        with tempfile.TemporaryDirectory() as folder:
            base=Path(folder)
            (base/"maafw.bak.fixture.log.gz").write_bytes(gzip.compress(line("Tasker.Task.Starting").encode()))
            self.assertEqual(nav.tracked_log(base,stamp,stamp)[0][2],"Tasker.Task.Starting")
            (base/"maafw.log").write_text(line("Tasker.Task.Failed"),"utf8")
            self.assertEqual([e[2] for e in nav.tracked_log(base,stamp,stamp)],["Tasker.Task.Failed"])

    def test_tracking_continuation_never_accepts_or_replays_photo(self):
        import endfield_cloud_navigation as nav
        scope = []
        def event(name, action, reason=None, parent=1):
            scope.append(["unused", 44, action, dict(name=name, reason=reason, parent_task_id=parent)])
        for route in nav.ROTATING_TELEPORTS:
            event(route+"Job", "Node.Action.Starting")
            for node in [route+"Execute", "Accept"+route, "GoTo"+route+"Mission",
                         route+"TrackOrGoTo", "Track"+route, route+"InQuickTeleportMap",
                         route+"QuickTeleportSelect"]:
                event(node, "Node.Action.Starting")
                event(node, "Node.Action.Succeeded")
            event(route+"QuickTeleportSelect","Node.PipelineNode.Failed","recognition_timeout")
            event(route+"Job","Node.Action.Succeeded")
            event(route+"Failed","Node.Action.Starting")
            event(route+"Failed","Node.Action.Succeeded")
            self.assertFalse(nav.tracked_patch()["Accept"+route]["enabled"])
            self.assertEqual(nav.tracked_patch()[route+"Execute"]["next"], ["GoTo"+route+"Mission"])
        event("EnvironmentMonitoringLoop","Node.PipelineNode.Failed","action_failed",0)
        nav.check_tracked(scope, 44, 1)
        import copy
        other = copy.deepcopy(scope)
        for *_, event_data in other:
            for src, dst in zip(nav.ROTATING_TELEPORTS, nav.JADE_PILLAR):
                event_data["name"] = event_data["name"].replace(src, dst)
        self.assertEqual(nav.check_tracked(other,44,1), nav.JADE_PILLAR)
        reused = [row for row in other if not row[-1]["name"].startswith("Accept")]
        self.assertEqual(nav.check_tracked(reused,44,1), nav.JADE_PILLAR)
        with self.assertRaises(ValueError):
            nav.check_tracked([row for row in other if not (row[2].endswith("Starting")
                              and row[-1]["name"].startswith("Accept"))],44,1)
        for name in nav.JADE_PILLAR:
            self.assertFalse(nav.tracked_patch(nav.JADE_PILLAR)["Accept"+name]["enabled"])
            self.assertIn("DotMonitor"+name, nav.monitoring_patch())
        with self.assertRaises(ValueError):
            nav.check_tracked(other + [["",44,"Node.Action.Starting",{"name":"CleansingJadeTakePhoto"}]],44,1)
        with self.assertRaises(ValueError):
            nav.check_tracked(scope[:-1], 44, 1)
        with self.assertRaises(ValueError):
            nav.check_tracked(scope, 43, 1)
        event("PierWaterwheelTakePhoto", "Node.Action.Starting")
        with self.assertRaises(ValueError):
            nav.check_tracked(scope, 44, 1)

    def test_theme_friend_controls_cannot_enter_mall_or_settings(self):
        import ark_friend_navigation as ark
        self.assertEqual(ark.destination((ark.HOME, "", ""))[0], "friends")
        self.assertEqual(ark.destination(("", ark.LIST, ""))[0], "list")
        self.assertEqual(ark.destination(("", ark.ACTIVE, ark.BASE))[0], "visit")
        for masks in (("", "", ""), ("", ark.ACTIVE, ""), (ark.HOME, ark.ACTIVE, ark.BASE)):
            with self.assertRaises(ValueError):
                ark.destination(masks)

    def test_ark_friend_step_requires_its_own_reservation(self):
        import ark_friend_navigation as ark
        import tempfile
        from supervised_evidence import Blocked
        with tempfile.TemporaryDirectory() as temp:
            client = Mock(game="arknights", root=Path(temp), cfg={"vm_index":0})
            with patch("mumu_daily.load_record", return_value={"status":"verified"}), \
                    patch("mumu_guest.guard_replay"):
                with self.assertRaises(Blocked):
                    ark.checked_step(client, "probe.json", Mock())
            client.adb.assert_not_called()

    def test_detail_capture_releases_even_when_interrupted(self):
        from endfield_cloud_regions import capture_cargo_detail
        for stop in (True, False):
            controller = Mock()
            guard = Mock(side_effect=[None, RuntimeError("STOP")] if stop else None)
            capture = Mock(side_effect=OSError("capture error"))
            with patch("endfield_cloud_regions.time.sleep"), self.assertRaises((OSError, RuntimeError)):
                capture_cargo_detail(controller, 153, 402, guard, capture)
            controller.post_touch_down.assert_called_once_with(153,402)
            controller.post_touch_up.assert_called_once_with()
            controller.post_click.assert_not_called()

    def test_detail_capture_saves_pressed_and_released_frames(self):
        from endfield_cloud_regions import capture_cargo_detail
        controller = Mock()
        with patch("endfield_cloud_regions.time.sleep"):
            self.assertEqual(capture_cargo_detail(controller, 153, 402, Mock(), str),
                             ("detail","released"))
        controller.post_touch_up.assert_called_once_with()
        controller.post_click.assert_not_called()

    def test_only_an_identified_empty_cargo_box_can_be_inspected(self):
        from endfield_cloud_regions import cargo_labels
        def parse(gauge):
            return cargo_labels(["精密制品货物一览", gauge, "填充至满", "选择要放入的货物"])
        self.assertEqual(parse("0/8000"), 8000)
        self.assertEqual(parse("O/9000"), 9000)
        for raw in ("1/8000", "0/0", "8000/8000", "/8000", "O/8OOO", None):
            with self.assertRaises(ValueError):
                parse(raw)

    def test_second_stack_is_independent_and_never_replays_first(self):
        from azur import home_food
        from unittest.mock import call
        client = Mock()
        journal = Mock(rows={})
        client.frame.return_value = "changed-stock"
        client.wait.return_value = "field"
        first = {"status":"verified", "quantity":20, "per_cookie":27}
        second = {"status":"verified", "quantity":28, "per_cookie":41}
        with patch.object(home_food, "open_food_panel", return_value="first"), \
             patch.object(home_food, "food_view", return_value=bobo_table.Table(0, 3000, {}, {27:(20,404),41:(28,547)})), \
             patch.object(bobo_table, "second_stack", return_value=(41,28)), \
             patch.object(bobo_table, "transfer", side_effect=[first, second]) as send, \
             patch("azur.daily_tasks.home_hub_ready", return_value=False), \
             patch("azur.daily_tasks.daily_field", return_value=True):
            result = home_food.fill_bobo_trough(client,journal)
            self.assertEqual(result["quantity"],48)
            self.assertEqual(send.call_args_list, [
                call(client,journal,"first",remaining=None),
                call(client,journal,"changed-stock",remaining=(41,28))])
            journal.rows = {home_food.FEED_KEY:first, home_food.FEED_KEY+"/remaining-41":second}
            home_food.fill_bobo_trough(client,journal)
            self.assertEqual(send.call_count,2)

    def test_secondary_cookie_quantity_must_match_earlier_after_frame(self):
        from azur import bobo_table as table
        client = Mock()
        j = Mock(rows={})
        changed = table.Table(10, 3000, {}, {41:(27,404)})
        with patch.object(table,"second_stack",return_value=(41,28)), \
             patch.object(table,"read_table",return_value=changed):
            with self.assertRaisesRegex(RuntimeError,"no longer matches"):
                table.transfer(client,j,"frame",remaining=(41,28))
        client.click.assert_not_called()
        j.submit.assert_not_called()

    def test_detail_overlay_can_move_but_box_indicators_cannot(self):
        import tempfile
        from PIL import Image, ImageDraw
        from endfield_cloud_regions import cargo_unchanged
        with tempfile.TemporaryDirectory() as directory:
            before, after = (Path(directory)/name for name in ("before.png","released.png"))
            frame = Image.new("RGB",(1280,720))
            frame.save(before)
            draw = ImageDraw.Draw(frame)
            draw.rectangle((189,25,485,610), fill="white")
            frame.save(after)
            self.assertTrue(cargo_unchanged(before,after))
            draw.rectangle((1185,109,1194,129), fill="white")
            frame.save(after)
            self.assertFalse(cargo_unchanged(before,after))

    def test_conflicting_stock_is_not_enough_for_a_full_box(self):
        from endfield_cargo_review import reconcile
        for capacity in (8000,13000,14000):
            result = reconcile(["蓝铁装备原件","6400","6","20"],capacity)
            self.assertEqual(result["status"],"stock_conflict")
            self.assertEqual(result["quantity"],capacity//20)
            self.assertFalse(result["game_action_performed"])
        self.assertEqual(reconcile(["材料","200","200","50"],12000)["status"],"low_stock")
        self.assertEqual(reconcile(["材料","999","999","51"],9000)["status"],"invalid_quantity")
        with self.assertRaises(ValueError):
            reconcile(["材料","200","200","20r"],8000)

    def test_manifest_must_match_the_current_node_and_both_stocks(self):
        import json
        import tempfile
        from endfield_cargo_review import reconcile, check_reservation
        from supervised_evidence import sha
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            directory = root/"runs"/("cargo-inspection-"+"a"*32)
            directory.mkdir(parents=True)
            hashes = {}
            for name in ("before.png","detail.png","released.png"):
                (directory/name).write_bytes(name.encode())
                hashes[name] = sha(name.encode())
            record = dict(frame_hashes=hashes,status="detail_review_required",node="WulingCity",
                          capacity=9000,empty_indicators_unchanged=True)
            data = json.dumps(record).encode()
            (directory/"inspection.json").write_bytes(data)
            result = reconcile(["赤铜耐压罐","72000","72000","50"],9000)
            result.update(node="WulingCity",hashes_bound_at_capture=True,
                          frame_hashes=hashes,inspection_sha256=sha(data))
            frame = dict(node="WulingCity",stock_quantity=72000,item_volume=50,item_name="赤铜耐压罐",
                         capacity=9000,quantity=180,cargo_check=result,
                         supporting_evidence={"item_identity":{"path":str(directory/"detail.png")}})
            check_reservation(root,frame)
            for change in [dict(node="TestArea"),dict(quantity=179),dict(stock_quantity=71999),
                           dict(cargo_check=None),dict(cargo_check=dict(result,detail_stock=1)),
                           dict(cargo_check=dict(result,hashes_bound_at_capture=False))]:
                with self.assertRaises(ValueError):
                    check_reservation(root,dict(frame,**change))
            (directory/"released.png").write_bytes(b"changed")
            with self.assertRaisesRegex(ValueError,"Changed"):
                check_reservation(root,frame)

    def test_cargo_ocr_only_accepts_three_consistent_reads(self):
        from endfield_cargo_review import read_detail
        try:
            from PIL import Image
            import numpy
        except ImportError:
            self.skipTest("requires local visual dependencies")
        frame = Image.new("RGB",(1280,720))
        values = [(v, .99) for v in ("蓝铁装备原件","6400","仓储6","20") for _ in range(3)]
        self.assertEqual(read_detail(frame,[2,3],lambda imgs:(values,None)),
                         ["蓝铁装备原件","6400","6","20"])
        high = [(v, .99) for v in ("高晶装备原件","2800","仓储2800","50") for _ in range(3)]
        self.assertEqual(read_detail(frame,[2,3],lambda imgs:(high,None)),["高晶装备原件","2800","2800","50"])
        for cell in ([2,4],[4,4]):
            self.assertEqual(read_detail(frame,cell,lambda imgs:(values,None)),["蓝铁装备原件","6400","6","20"])
        with self.assertRaises(ValueError):
            read_detail(frame,[2,3],lambda imgs:(high[:-3]+values[-3:],None))
        for changed in [("200", .99),("20",.5)]:
            with self.assertRaises(ValueError):
                read_detail(frame,[2,3],lambda imgs:(values[:-1]+[changed],None))

    def test_cooking_is_opt_in_and_uses_one_shared_allowance(self):
        from azur import DAILY
        from azur.daily_stages import catalog
        from azur.home_food import COOK_KEY, cook_bobo
        key = "home-cook-small-bobo"
        self.assertNotIn(key, DAILY)
        self.assertEqual(catalog()[key].describe()["maximum_portions_per_game_day"], 200)
        client = Mock()
        journal = Mock(rows={COOK_KEY: {"status":"queued","quantity":200}})
        result = production.cook_small_cookie(client,journal)
        self.assertTrue(result["already_recorded"])
        self.assertEqual(client.mock_calls, [])
        journal.rows={COOK_KEY+"/job-0":{"status":"pending"}}
        with self.assertRaises(RuntimeError):
            production.cook_small_cookie(client,journal)
        with self.assertRaises(RuntimeError):
            cook_bobo(client,journal)
        self.assertEqual(client.mock_calls, [])

    def test_cooking_requires_the_reviewed_wheat_rate_and_visible_empty_slots(self):
        from azur.home_food import COOK_KEY
        journal = Mock(rows={})
        client = Mock()
        with patch.object(production, "open_producer", return_value="pot"), \
             patch.object(production, "queue_layout", return_value=dict.fromkeys(range(4))) as slots, \
             patch.object(production, "pick_recipe") as pick, \
             patch.object(production, "native_jobs") as jobs:
            pick.return_value = ("small", Mock(native=True, batches=1, material=((1000, 5),)))
            with self.assertRaises(RuntimeError):
                production.cook_small_cookie(client,journal)
            jobs.assert_not_called()
            pick.return_value = ("small", Mock(native=True, batches=1, material=((1000, 4),)))
            production.cook_small_cookie(client,journal)
            plan = jobs.call_args.args[3]
            self.assertEqual((plan.key, plan.building,plan.priority,plan.quantity),
                             (COOK_KEY, "烹饪锅", ("小份波波饼",), 200))
            slots.return_value = {0:(3,100),1:None,2:None,3:None}
            with self.assertRaises(RuntimeError):
                production.cook_small_cookie(client,journal)
            jobs.assert_called_once()

    def test_cloud_queue_timeout_only_uses_retry_once(self):
        portal = {"any_of":["start"], "next":["return"]}
        patches = {"__ScenePrivateCloudWebLogin":portal}
        cloud.queue_reconnect(patches)
        retry = patches["CloudReconnectQueue"]
        self.assertEqual(retry["max_hit"],1)
        self.assertEqual(retry["all_of"][retry["box_index"]]["expected"],["^重试连接$"])
        self.assertEqual(portal["next"],["[JumpBack]CloudReconnectQueue","return"])

    def test_weekly_unfinished_ratio_cannot_replace_reward_proof(self):
        from azur.daily_tasks import weekly_go_row
        frame = Mock(size=(1280,720))
        for text in ("10/10","10","0/0",""):
            with patch("azur.daily_tasks.words",return_value=[{"text":text,"score":.99}]):
                self.assertFalse(weekly_go_row(frame,511))
