"""Synthetic receipts and label geometry. No game connection or SDK."""
from pathlib import Path
import datetime as dt
import json
import sys
import tempfile
import unittest
from unittest.mock import Mock,patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
import ark_fallback as backup
from azur.state import Journal
from azur import seeds
from daily_vision import Frame,Label
from supervised_evidence import Blocked
import gf2_recovery as gf
import gf2_coverage
import endfield_cloud_navigation as nav
import endfield_cloud_regions as regions
import endfield_coverage as ef
from endfield_extras import mail_effect
from endfield_valley_overflow import locate_card


def page(*labels):
    f=object.__new__(Frame)
    f._labels=[Label(text,1.,(x-1,y-1,x+1,y+1)) for text,x,y in labels]
    f.digest="frame"
    return f


class Navigation(unittest.TestCase):
    def trace(self):
        scope=[]
        for r in nav.INDOOR_RAINBOW:
            names=[r+"Job",r+"Execute","Accept"+r,"GoTo"+r+"Mission",r+"TrackOrGoTo","Track"+r,
                   r+"InQuickTeleportMap",r+"QuickTeleportSelect"]
            for phase,order in (("Starting",names),("Succeeded",names[1:]+names[:1])):
                scope.extend(("t",11,"Node.Action."+phase,{"name":k}) for k in order+[r+"Failed"])
            scope.append(("t",11,"Node.PipelineNode.Failed",
                dict(name=names[-1],reason="recognition_timeout",parent_task_id=5)))
        scope.append(("t",11,"Node.PipelineNode.Failed",
            dict(name="EnvironmentMonitoringLoop",reason="action_failed",parent_task_id=0)))
        return scope

    def test_resume_only_tracked_and_never_reaccept(self):
        routes=nav.check_tracked(self.trace(),11,5)
        self.assertEqual(routes,nav.INDOOR_RAINBOW)
        rules=nav.tracked_patch(routes)
        for r in routes:
            self.assertFalse(rules["Accept"+r]["enabled"])
            self.assertEqual(rules[r+"Execute"]["next"],["GoTo"+r+"Mission"])
            self.assertEqual(nav.monitoring_patch()["DotMonitor"+r]["max_hit"],1)

    def test_extra_actions_and_incomplete_trace_rejected(self):
        for name in ["IndoorCropsTakePhoto","Reward","RainbowFinJob","DotMonitorRainbow","TeleportSuccess"]:
            trace=self.trace()+[("t",11,"Node.Action.Starting",{"name":name})]
            self.assertRaises(ValueError,nav.check_tracked,trace,11,5)
        self.assertRaises(ValueError,nav.check_tracked,self.trace()[1:],11,5)
        self.assertRaises(ValueError,nav.check_tracked,self.trace(),12,5)

    def test_two_terminal_images_required(self):
        def cards(n):
            return dict(cards=[dict(name=n,outcome="pending"),dict(name="甲",outcome="already_recorded"),
                               dict(name="乙",outcome="already_recorded")])
        source={"outskirts":cards("室内作物"),"marker_stone":cards("彩虹")}
        nav.check_pending_pair(source)
        source["marker_stone"]["cards"][1]["outcome"]="unknown"
        self.assertRaises(ValueError,nav.check_pending_pair,source)

    def test_recycle_navigation_cannot_collect_or_cross_region(self):
        for page_id,suffix,title in (("recycle-valley","ValleyIV","四号谷地"),("recycle-wuling","Wuling","武陵")):
            rules=regions.recycle_navigation(page_id)
            self.assertNotIn("ResourceRecycleCheckStation",str(rules))
            for key in ("ResourceRecycleClickReminder","ResourceRecycleClickCollectPrompt"):
                self.assertEqual(rules[key+suffix]["all_of"][0]["expected"],[title])
            self.assertFalse(rules["ResourceRecycleClickCollectPrompt"+suffix]["next"])

    def test_one_scroll_when_six_rare_only(self):
        f=page(("//武陵/武陵城",85,29),("采集提示",223,65),
               *(("有稀有采集物达到储存上限",140,95+i*33) for i in range(6)))
        node=ef.panel_action("recycle-wuling",f)
        self.assertEqual((node["action"],node["max_hit"],node["next"]),("Swipe",1,[]))
        self.assertRaises(Blocked,ef.panel_action,"recycle-valley",f)
        f._labels.pop()
        self.assertIsNone(ef.panel_action("recycle-wuling",f))

    def test_weekly_inspect_stops_before_rewards(self):
        from endfield_cloud import weekly_navigation
        graph=weekly_navigation()
        self.assertEqual(graph["DotWeeklyTab"]["next"],[])
        self.assertNotIn("PickAll",str(graph))
        self.assertNotIn("RedDot",str(graph))


class Regional(unittest.TestCase):
    def card(self,x=600,balance="3043万/3000万"):
        return page(("//地区建设/四号谷地物资调度",130,32),("稳定需求物资",144,84),
                    (balance,1111,36),("雅各布的遗产",x,364),("库存40",x-39,212),("20万",x+28,324))

    def test_third_and_fourth_card(self):
        for x,col in [(600,4),(446,3)]:
            self.assertEqual(locate_card(self.card(x))["target"],[x,262])
            self.assertEqual(locate_card(self.card(x))["column"],col)

    def test_ambiguous_card_wrong_price_or_no_overflow(self):
        self.assertRaises(ValueError,locate_card,self.card(balance="3000万/3000万"))
        f=self.card()
        f._labels.append(Label("雅各布的遗产",1,(440,360,444,364)))
        self.assertRaises(Blocked,locate_card,f)
        f=self.card()
        f._labels[-1]=Label("20万",1,(466,321,470,327))
        self.assertRaises(Blocked,locate_card,f)

    def test_dynamic_gifts_require_all_labels(self):
        from endfield_extras import policy
        names=[v[0] for v in policy()["gifts"].values()][::-1]
        f=page(("//地区建设/四号谷地物资调度",130,32),("稳定需求物资",144,84),
               *((name,138+154*i,357) for i,name in enumerate(names)))
        result=ef.gift_shelf(f)
        self.assertEqual(len(result["columns"]),7)
        self.assertFalse(result["purchase_authorized"])
        f._labels.pop()
        self.assertRaises(Blocked,ef.gift_shelf,f)

    def test_bid_is_not_a_tail_or_a_permission(self):
        f=page(("//地区建设/仓储节点/调度申请",141,29),("大型精密制品货箱",114,86),("报价列表",710,77),
               ("运送或转交都会立刻获得30%定金",829,618),("快速转交",966,661),("开始运送",1177,661),
               ("63360",1182,620),("21.1万",1228,178),("2200万/3000万",1126,27))
        f.image=Mock()
        f.image.getpixel=lambda xy:(250,234,1) if xy[0]>1050 else (234,235,235)
        f.read=Mock(return_value="63360")
        quote=ef.quick_quote(f)
        self.assertIsNone(quote["tail"])
        self.assertEqual(quote["nominal_bid"],211200)
        f.read.return_value="6336"
        self.assertRaises(Blocked,ef.quick_quote,f)
        f.read.return_value="63360"
        f.image.getpixel=lambda xy:(250,234,1)
        self.assertRaises(Blocked,ef.quick_quote,f)

    def test_material_search_does_not_pack_or_ignore_conflict(self):
        root=Path(".")
        from endfield_valley_transfer import NODES
        node=next(iter(NODES))
        with patch.object(regions,"inspect_cargo",return_value={"screen":"released.png"}) as inspect, \
                patch("endfield_cargo_review.inspect_saved",return_value={"status":"stock_conflict"}):
            result=regions.search_material(root,None,node,"frame")
            self.assertFalse(result["packing_submitted"])
            self.assertEqual(inspect.call_count,1)
        with patch.object(regions,"inspect_cargo",return_value={"screen":"released.png"}), \
                patch("endfield_cargo_review.inspect_saved",side_effect=[ValueError("unknown"),
                    dict(status="consistent",item_volume=50,item_name="精选荞愈胶囊")]):
            self.assertEqual(regions.search_material(root,None,node,"frame")["status"],"material_review_required")

    def test_mail_single_row_only(self):
        f=page(("收件箱",60,65),("NEW",392,282),("「每日签到」奖励发放",216,302),
               ("「每日签到」奖励发放",216,475),("全部收取",121,663))
        self.assertEqual(ef.signin_row(f),302)
        self.assertNotIn("全部收取",str(ef.panel_action("signin",f)))
        f._labels.append(Label("NEW",1,(392,450,394,452)))
        self.assertRaises(Blocked,ef.signin_row,f)

    def test_same_mail_and_reward_required(self):
        initial=dict(issued="2026-12-24T05:00:00+08:00",claimable=True)
        actions=[dict(node=n,id=i+1) for i,n in enumerate(("DotSigninOnly","DailyEmailConfirmEmail"))]
        views=dict(before=initial,reward=page(("邮箱奖励",650,103)),after=dict(initial,claimable=False))
        self.assertTrue(mail_effect(views,actions,"2026-12-24")["signin_attachment_received"])
        self.assertRaises(ValueError,mail_effect,views,actions,"2026-12-25")
        views["after"]=initial
        self.assertRaises(ValueError,mail_effect,views,actions,"2026-12-24")


class ChipTests(unittest.TestCase):
    def test_four_week_open_and_balanced(self):
        groups=[]
        for n in range(56):
            value=backup.rotation((backup.ANCHOR+dt.timedelta(days=n)).isoformat())
            self.assertIn(value["group"],("AB","BD","CD","AC","AB","BCD","ACD")[n%7])
            self.assertEqual(value["cost"],36)
            self.assertRegex(value["stage"],"^PR-[ABCD]-2$")
            groups.append(value["group"])
        self.assertEqual(groups[:28],groups[28:])
        self.assertEqual([groups[:28].count(g) for g in "ABCD"],[7]*4)
        for first in range(0,28,7):
            self.assertEqual(set(groups[first:first+7]),set("ABCD"))

    def test_game_reset_and_event_priority(self):
        with patch.object(backup,"rerun_plan",return_value={"status":"review_required"}):
            self.assertFalse(backup.plan()["enabled"])
        with patch.object(backup,"rerun_plan",return_value={"status":"outside_battle_window"}):
            first=backup.plan(dt.datetime.fromisoformat("2026-12-28T04:00:00+08:00"))
            prev=backup.plan(dt.datetime.fromisoformat("2026-12-28T03:59:59+08:00"))
            self.assertEqual(first["group"],"A")
            self.assertEqual(prev["group"],"C")
            self.assertNotEqual(first["week"],prev["week"])

    def test_sanity_floor(self):
        self.assertEqual([backup.runs_for(i) for i in [0,35,36,69,71,72,210]],[0,0,1,1,1,2,5])
        self.assertRaises(Blocked,backup.runs_for,False)

    def test_home_must_agree(self):
        f=page(("TERMINAL",982,140),("OPERATOR",1117,345),("采购中心",842,439),
               ("理智/200",810,246),("144",805,184))
        f.read=Mock(return_value="144")
        self.assertEqual(backup.home_sanity(f),144)
        f.read.return_value="44"
        self.assertRaises(Blocked,backup.home_sanity,f)

    def test_drop_and_count_require_native_stage(self):
        d=dict(stars=3,stage=dict(stageCode="PR-A-2",stageId="pro_a_2"),drops=[dict(itemId="3232",quantity=1)])
        events=[dict(msg=20003,details=dict(what="StageDrops",taskchain="Fight",details=d))]
        self.assertEqual(backup.chip_results(events,"A",1)["drops"]["重装"],1)
        self.assertEqual(backup.chip_results(events,"A",2)["status"],"partial")
        self.assertRaises(Blocked,backup.chip_results,events,"D",1)
        self.assertRaises(Blocked,backup.chip_results,events*2,"A",1)
        d["stars"]=2
        self.assertRaises(Blocked,backup.chip_results,events,"A",1)
        d.update(stars=3,drops=[dict(itemId="3231",quantity=1)])
        self.assertRaises(Blocked,backup.chip_results,events,"A",1)

    def test_fight_only_and_no_refill(self):
        import runner
        c=runner.read_json(Path(__file__).with_name("safe-config.json"))
        c.update(fight=dict(enabled=True,stage="PR-A-2",times=3),
                 fallback_review=dict(stage="PR-A-2",runs=3))
        task,=runner.make_plan(c)
        self.assertEqual(task["type"],"Fight")
        self.assertEqual([task["params"][k] for k in ("medicine","medicine_expire_days","stone")],[0,0,0])
        c["fight"]["stage"]="PR-B-2"
        self.assertRaises(ValueError,runner.make_plan,c)

    def test_worker_chain_replay_and_double_run_protection(self):
        import runner
        from types import SimpleNamespace
        from supervised_evidence import sha
        now=dt.datetime.now(dt.timezone.utc)
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            home=root/"home.png"
            home.write_bytes(b"synthetic")
            cfg=root/"cfg.json"
            data=runner.read_json(Path(__file__).with_name("safe-config.json"))
            data.update(ready=True,fight={"enabled":False})
            cfg.write_text(json.dumps(data))
            proof=dict(backup.rotation(runner.game_day(now)),runs=1,sanity=60,
                       frame=dict(path=home.name,sha256=sha(home.read_bytes())))
            args=SimpleNamespace(config=cfg,chip_home_probe="fixture",execute=True,
                                 launch_emulator=False,stage_reviewed=True)
            def worker(cmd,**kwargs):
                sub=Path(cmd[-1])
                group=proof["group"]
                self.assertEqual(sub.name,"00-Fight")
                self.assertEqual(json.loads((sub/"task.json").read_bytes())["params"]["stage"],proof["stage"])
                drop=dict(stars=3,stage=dict(stageCode=proof["stage"],stageId=f"pro_{group.lower()}_2"),
                          drops=[dict(itemId=next(iter(backup.CHIPS[group])),quantity=1)])
                row=dict(msg=20003,details=dict(what="StageDrops",taskchain="Fight",details=drop))
                (sub/"events.jsonl").write_text(json.dumps(row))
                (sub/"result.json").write_text('{"ok":true}')
                return SimpleNamespace(returncode=0)
            with (patch.object(runner,"ROOT",root),patch.object(runner,"config_path",return_value=cfg),
                  patch.object(backup,"prepare",return_value=proof),patch.object(runner,"preflight"),
                  patch.object(runner,"screenshot"),patch.object(runner.subprocess,"run",side_effect=worker) as run,
                  patch("builtins.print")):
                self.assertEqual(runner.run(args),0)
                self.assertEqual(backup.audit(root,now)["status"],"drops_verified")
                self.assertEqual(runner.run(args),0)
                run.assert_called_once()
                home.write_bytes(b"changed")
                self.assertRaises(Blocked,backup.audit,root,now)

    def test_nonbattle_command_has_no_stage_evidence(self):
        import daily_pipeline
        with patch.object(daily_pipeline,"read_json",return_value={"fight":{"enabled":False}}):
            cmd=daily_pipeline.command("arknights",screen_evidence="home.png")
        self.assertNotIn("--stage-reviewed",cmd)


class EchoAndDuty(unittest.TestCase):
    def test_unread_slot_does_not_hide_choice(self):
        f=page(("回响计划",488,510),("回响计划",133,259),("08",803,187),("领取",1163,191),
               ("10",803,375),("未达成",1163,380))
        review=gf2_coverage.echo(f)
        self.assertEqual(review["unread_slots"],[9])
        self.assertTrue(review["hold_choice"])
        self.assertFalse(review["auto_select"])

    def test_cancel_requires_full_unique_dialog(self):
        f=page(("回响计划心智自选礼箱",617,140),("请在以上奖励中选择1项",610,500),
               ("开启",817,566),("取消",488,570),*((str(i),324,264+i*18) for i in range(7)))
        self.assertEqual(gf.cancel_button(f),(488,570))
        f._labels.pop()
        self.assertRaises(Blocked,gf.cancel_button,f)

    def test_cross_game_does_not_cancel(self):
        import mumu_guest
        with tempfile.TemporaryDirectory() as tmp:
            auth=Mock()
            code=mumu_guest.main(["cancel-echo-choice","--game","arknights","--execute"],
                 root=Path(tmp),authorize=auth,load_config=lambda _:dict(serial="127.0.0.1:1234",vm_index=0))
            self.assertEqual(code,2)
            auth.assert_not_called()

    def test_echo_eight_no_reservation(self):
        import mumu_daily as md
        now=dt.datetime(2026,12,26,3,tzinfo=dt.timezone.utc)
        obs={"facts":dict(echo_plan_visible=True,selected_current_day=True,free_reward_only=True,
                          current_exact_item_eligible=True,slot=8,confirm_xy=[1744,280],event="回响计划",price=0),
             "guest_proof":{"path":"original.json"}}
        with (tempfile.TemporaryDirectory() as tmp,patch.object(md,"frame",return_value=obs),
              patch.object(md,"specific_review"),patch("mumu_guest.guard_replay"),
              patch("mumu_guest.guard_native_overlap"),patch.object(md,"current_items",return_value=[])):
            root=Path(tmp)
            result=md.mutate(root,"gf2","echo-plan-signin","reserve",{},None,now,
                             authorize=lambda _:None,bind=lambda _:{})
            self.assertEqual(result["status"],"choice_required")
            self.assertFalse(md.path_for(root,"gf2","echo-plan-signin",now).exists())

    def test_duty_is_not_per_item_loot(self):
        order=page(("每日订单",617,45),("每日指标:每日要务",545,234),
                   ("在每日要务中获胜一次",572,264),("1/1",432,257))
        banner=page(("每日要务I",937,137),("作战目标",914,241),("全部歼灭",940,269),
                    ("每日要务奖励",952,468),("每日要务已完成",1018,608))
        order.green_tick=Mock(return_value=False)
        self.assertRaises(Blocked,gf.duty_result,order,banner)
        order.green_tick.return_value=True
        result=gf.duty_result(order,banner)
        self.assertTrue(result["task_completed"])
        self.assertFalse(result["deployment_verified"] or result["individual_drops_verified"])


class SeedIsolation(unittest.TestCase):
    def test_previous_item_blocks_only_same_product(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            old=Journal("daily-2026-12-24",root)
            old.save("seed/月麻种子/本日/20",status="pending",intent={"item":"月麻种子*10"})
            original=old.path.read_bytes()
            today=Journal("daily-2026-12-26",root)
            result=seeds.seed_route(today)
            self.assertEqual(result["held_products"],["月麻种子"])
            self.assertEqual(result["stages_to_review"],["home-shop","home-refill-seeds","home-seed-priority"])
            today.save("seed/云棉种子/本日/20",status="unknown")
            self.assertEqual(seeds.seed_route(today)["stages_to_review"],[])
            self.assertEqual(original,old.path.read_bytes())

    def test_only_known_hold_can_leave_shelf(self):
        held=[dict(reason="older unresolved purchase")]
        self.assertTrue(seeds.can_leave_shelf(held,True,[1]))
        self.assertFalse(seeds.can_leave_shelf(held,False,[1]))
        self.assertFalse(seeds.can_leave_shelf(held+[dict(reason="unknown")],True,[1]))
        self.assertFalse(seeds.can_leave_shelf(held,True,[]))


if __name__=="__main__":
    unittest.main()
