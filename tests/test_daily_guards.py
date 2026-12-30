import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"scripts"))
import ark_fallback
import azur_workflow
import endfield_cargo_review as cargo
import endfield_cloud_navigation as navigation
import gf2_locked
import scheduled_open
from azur import seeds
from azur.state import Journal
from runner import game_day


class SeedIsolation(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.j = Journal("daily-"+game_day(), Path(folder.name))
        self.old = Journal("daily-2000-01-01",self.j.root)
        self.key = "seed/西瓜种子/本周/31/remaining-2"
        self.j.save(self.key,status="unknown",intent={"item":"西瓜种子×5"})

    def test_mixed_holds_across_days_and_prices(self):
        self.old.save("seed/大米种子/本日/3",status="pending",intent={"item":"大米种子"})
        self.old.save("seed/红茄种子/本日/1",status="verified")
        before = self.old.path.read_bytes()
        route = seeds.seed_route(self.j)
        self.assertEqual(set(route["held_products"]),{"西瓜种子","大米种子"})
        self.assertIn("home-shop",route["stages_to_review"])
        for name in route["held_products"]:
            client=Mock()
            with self.assertRaisesRegex(RuntimeError,"Unresolved purchase"):
                seeds.buy_offer(client,self.j,None,dict(name=name,price=99,limit="每日",stock=3),1)
            client.click.assert_not_called()
        self.assertEqual(self.old.path.read_bytes(),before)
        self.j.save(self.key,status="verified")
        self.assertEqual(seeds.held_seed_names(self.j),{"大米种子"})

    def test_ambiguous_orders_cannot_start_purchases(self):
        for key, intent in ((self.key,{}),(self.key,{"item":"另一个种子*2"}),
                            (self.key,{"item":"西瓜种子…"}),("home-shop",{})):
            self.j.save(key,status="pending",intent=intent)
            self.assertEqual(seeds.seed_route(self.j)["strategy"],"pause_purchases")
            with patch.object(seeds,"enter_shop") as enter:
                self.assertEqual(seeds.buy_seeds(Mock(),self.j)["status"],"blocked")
            enter.assert_not_called()

    def test_new_order_can_reserve_itself_but_never_a_second_click(self):
        offer = dict(name="棉花种子",stock=3,limit="本日",price=7)
        q = dict(name="棉花种子*2",quantity=3,quota=("本日",3),button=(5,6),cost=21,
                 balance=100,wallet=dict(display="100",exact=100))
        client=Mock()
        client.wait.side_effect=RuntimeError("receipt interrupted")
        with (patch.object(seeds,"quote",return_value=q), patch.object(seeds,"shop_open",return_value=True),
              patch.object(seeds,"single_item_mode",return_value=(True,)),
              patch("azur.state.frame_file")):
            with self.assertRaisesRegex(RuntimeError,"receipt interrupted"):
                seeds.buy_offer(client,self.j,None,offer,3)
            with self.assertRaisesRegex(RuntimeError,"Unresolved purchase"):
                seeds.buy_offer(client,self.j,None,offer,3)
        client.click.assert_called_once_with((5,6))
        self.assertEqual(seeds.held_seed_names(self.j),{"西瓜种子","棉花种子"})

    def test_independent_stages_must_be_on_a_stable_page(self):
        for valid in (True,False):
            self.j.save(self.key,status="unknown",intent={"item":"西瓜种子"} if valid else {})
            for safe in (True,False):
                names=["home-shop","home-refill-seeds","daily-activity","return-morphole"]
                defs={n:SimpleNamespace(name=n,run=Mock(return_value={"status":"verified"})) for n in names}
                with (patch.object(azur_workflow,"Journal",return_value=self.j),
                      patch.object(seeds,"shop_open",return_value=False),
                      patch("azur.daily_tasks.activity_recovery_surface",side_effect=["field","field" if safe else None]*3)):
                    azur_workflow.run_daily(Mock(),names,definitions=defs)
                self.assertEqual([defs[n].run.called for n in names],[safe and valid,safe,safe,False])
                self.assertEqual(self.j.rows[self.key]["status"],"unknown")

    def test_basket_or_other_pending_never_gets_recovery_input(self):
        for another in (False,True):
            if another:
                self.j.save("weapon-dungeon",status="pending")
            run=Mock()
            with (patch.object(azur_workflow,"Journal",return_value=self.j),
                  patch.object(seeds,"shop_open",return_value=True),
                  patch.object(seeds,"single_item_mode",return_value=(True,)),
                  patch.object(seeds,"quote",return_value={"button":(1,2)}),
                  patch.object(seeds,"close_receipt_point",return_value=None)):
                azur_workflow.run_daily(Mock(),["home-shop"],definitions={
                    "home-shop":SimpleNamespace(name="home-shop",run=run)})
            run.assert_not_called()


class Opening(unittest.TestCase):
    def test_other_launch_routes_reach_parsers_without_game_input(self):
        import prepare_game
        from contextlib import nullcontext
        with (patch.object(prepare_game,"prepare",return_value={}) as start,
              patch.object(prepare_game.subprocess,"call",return_value=0) as workflow,
              patch("project_paths.local_config_dir",return_value=self.root),
              patch.dict(os.environ,MAA_RUNTIME_ROOT=str(self.root))):
            for name in ("arknights","endfield"):
                self.assertEqual(prepare_game.main(["--game",*scheduled_open.OPEN[name]]),0)
            start.assert_called_once_with("arknights","mumu")
            self.assertIn("--enter-game",workflow.call_args.args[0])
        with (patch("azur.session.connect",return_value=nullcontext(Mock())) as connect,
              patch.object(azur_workflow,"Journal",return_value=Mock(rows={})),
              patch.object(azur_workflow,"run_daily") as run):
            result,code=azur_workflow.main([*scheduled_open.OPEN["azur"][1:],"--while-exploration-paused"])
            self.assertEqual(code,0)
            self.assertFalse(result["tasks_executed"])
            self.assertTrue(connect.call_args.kwargs["allow_daily_under_exploration_pause"])
            run.assert_not_called()

    def test_gf2_launcher_arguments_reach_real_locked_parser(self):
        game, *args = scheduled_open.OPEN["gf2"]
        self.assertEqual(game, "gf2")
        self.assertEqual(args, ["start-guest"])
        with (patch.object(gf2_locked, "require_execution") as authorize,
              patch.object(gf2_locked, "config", return_value={}),
              patch.object(gf2_locked, "Guest") as guest,
              patch.object(gf2_locked, "start_locked", return_value={"status":"offline"}) as start):
            self.assertEqual(gf2_locked.main(args), 0)
        authorize.assert_called_once_with("gf2")
        start.assert_called_once_with(guest.return_value, resume=False, check=gf2_locked.guest_host_session)

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.day = game_day()
        self.games = list(scheduled_open.OPEN)
        self.state = self.root/"state/scheduled-daily"/(self.day+".json")
        self.state.parent.mkdir(parents=True)
        self.state.write_text(json.dumps(dict(game_day=self.day,active=self.games,results={},
            dispatch_claims={g:{"claimed_at":"now"} for g in self.games})))
        self.grant = dict(game_day=self.day,status="parallel_ready",dispatch_claimed=self.games,
            games=[dict(game=g,existing_client=[],ledger_review={}) for g in self.games])
        env=patch.dict(os.environ, SystemRoot="offline")
        env.start()
        self.addCleanup(env.stop)

    @patch("scheduled_open.subprocess.Popen")
    def test_four_clients_open_before_any_wait_and_never_twice(self,spawn):
        self.grant["games"][-1]["ledger_review"].update(exploration_paused=True,daily_only_pause=True)
        result=scheduled_open.open_clients(self.root,self.grant,__file__)
        self.assertEqual([v["status"] for v in result.values()],["requested"]*4)
        spawn.return_value.wait.assert_not_called()
        self.assertIn("--login-only",spawn.call_args.args[0])
        self.assertIn("--while-exploration-paused",spawn.call_args.args[0])
        scheduled_open.open_clients(self.root,self.grant,__file__)
        self.assertEqual(spawn.call_count,4)

    @patch("scheduled_open.subprocess.Popen")
    def test_no_preview_stop_or_existing_target_starts(self,spawn):
        with self.assertRaises(ValueError):
            scheduled_open.open_clients(self.root,dict(self.grant,dispatch_claimed=[]),__file__)
        (self.root/"STOP").touch()
        scheduled_open.open_clients(self.root,self.grant,__file__)
        spawn.assert_not_called()

    @patch("scheduled_open.subprocess.Popen")
    def test_one_start_failure_and_two_existing_holds(self,spawn):
        self.grant["games"][0]["existing_client"]=[{"pid":1}]
        self.grant["games"][1]["ledger_review"]["check_before_input"]=["pending"]
        spawn.side_effect=[OSError("blocked"),Mock(pid=55)]
        outcome=scheduled_open.open_clients(self.root,self.grant,__file__)
        self.assertEqual([v["status"] for v in outcome.values()],
                         ["review_existing","review_existing","launch_unconfirmed","requested"])
        self.assertEqual(outcome["azur"]["pid"],55)

    def test_manager_gate_busy_keeps_guest_exit_result(self):
        guest=Mock(root=self.root,cfg={"mumu_cli":"unused"})
        with patch.object(gf2_locked,"exclusive_lock",side_effect=RuntimeError("busy")):
            self.assertFalse(gf2_locked.close_idle_manager(guest)["closed"])
        guest.command.assert_not_called()


class NativeReview(unittest.TestCase):
    def test_login_only_preview_is_not_a_default_daily(self):
        result, code=azur_workflow.main(["daily","--start","--login-only"])
        self.assertEqual(code,0)
        self.assertEqual(result["stages"],[])
        self.assertFalse(result["input_sent"])

    def test_restock_waits_for_a_stable_pair_without_clicking(self):
        from azur import home_crops as h
        client, journal = Mock(), Mock(rows={})
        with (patch.object(h,"open_seed_warehouse"), patch.object(h,"warehouse",return_value=True),
              patch.object(h,"refill_view",return_value={"state":"ready","target":(1,1)}),
              patch.object(h,"warehouse_counts",side_effect=[{(0,0):2},{(1,1):5},{(1,1):5}]),
              patch.object(h,"end_panel"), patch("time.sleep")):
            h.refill_seeds(client,journal)
        journal.submit.assert_called_once()
        client.click.assert_not_called()

    def test_search_checks_second_column_before_last(self):
        import endfield_cloud_regions as regions
        second=dict(status="consistent",item_name="精选荞愈胶囊",item_volume=50)
        with (patch.object(regions,"inspect_cargo",return_value={"screen":"released.png"}) as inspect,
              patch.object(cargo,"inspect_saved",side_effect=[ValueError(),second])):
            r=regions.search_material(None,None,"PowerPlateau",None)
        self.assertEqual(r["status"],"material_review_required")
        self.assertEqual([c.args[-1] for c in inspect.call_args_list],[(1,1),(2,1)])

    def test_deposit_crop_for_different_widths(self):
        from endfield_coverage import quick_quote
        from supervised_evidence import Blocked
        for amount in (9000,45000,135000):
            f=Mock()
            f.image.getpixel.side_effect=lambda p:(249,219,0) if p[0]==1112 else (240,240,240)
            def label(pattern,rect,*args):
                value={1090:str(amount),1181:f"{amount*10//3//1000/10:g}万",1050:"150万/3000万"}
                return SimpleNamespace(text=value.get(rect[0]))
            f.one.side_effect=label
            f.read.return_value=str(amount)
            self.assertEqual(quick_quote(f)["deposit"],amount)
            self.assertEqual(f.read.call_args.args[0][0],{4:1100, 5:1150, 6:1141}[len(str(amount))])
            self.assertEqual(f.read.call_args.kwargs["threshold"],.96)
            f.read.return_value="9999"
            with self.assertRaises(Blocked):
                quick_quote(f)

    def test_activity_all_five_checks_required(self):
        import numpy as np
        import endfield_cloud_vision as v
        im=np.zeros((720,1280,3),dtype=np.uint8)
        for y in range(236,493,64):
            for x,dy in ((197,0),(202,5),(208,1),(214,-5)):
                im[y+dy-1:y+dy+2,x-1:x+2]=240
        with (patch.object(v,"words",return_value=[(30,20,"行动手册"),(354,150,"日常")]),
              patch.object(v,"engine") as ocr):
            ocr.return_value.text_rec.return_value=([(str(t),.99) for t in (100,100,80,60,40,20)
                                                     for _ in range(2)],None)
            self.assertEqual(v.recovered_activity(im)["claimed_tiers"],[20,40,60,80,100])
            im[220:250]=0
            with self.assertRaises(ValueError):
                v.recovered_activity(im)

    def test_terminal_never_opens_settings(self):
        with tempfile.TemporaryDirectory() as tmp, patch("ark_infrast.pinned_bytes") as pin:
            path = ark_fallback.terminal_resource(tmp,tmp)
            nodes=json.loads((path/"resource/tasks/chip-entry.json").read_bytes())
            self.assertEqual(pin.call_count,2)
            self.assertEqual(nodes["Terminal-Entry"]["onErrorNext"],[])
            self.assertNotIn("Settings",str(nodes))
            self.assertTrue(nodes["ReviewedTerminalLabel"]["fullMatch"])

    def test_second_column_capsule_and_original_canister(self):
        capsule=["精选荞愈胶囊","80000","仓储80000","50"]
        with patch.object(cargo,"read_regions",return_value=capsule):
            self.assertEqual(cargo.read_detail(None,[2,1],None)[2],"80000")
        can=["赤铜耐压罐","210","210","50"]
        with patch.object(cargo,"read_regions",side_effect=[ValueError(),can]) as read:
            self.assertEqual(cargo.read_detail(None,[2,1],None),can)
            self.assertEqual(read.call_args.args[1][0],(197,220,326,252))

    def test_monitor_never_splices_a_large_log(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/"maafw.log"
            p.touch()
            original = Path.stat
            def large(path, *args, **kwargs):
                stat = original(path,*args,**kwargs)
                if path == p:
                    return SimpleNamespace(st_size=256*1024**2+1,st_mode=stat.st_mode)
                return stat
            with patch.object(Path,"stat",large), self.assertRaisesRegex(ValueError,"monitoring log"):
                navigation.tracked_log(p.parent,0,1)
