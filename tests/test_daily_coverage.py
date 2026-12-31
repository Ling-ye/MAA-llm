"""Offline fixtures only. No real guest, window, SDK or runtime evidence."""
import datetime as dt
from io import BytesIO
import json
from pathlib import Path
import re
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
import ark_weekly as ark
import daily_coverage as coverage
from daily_vision import Frame,Label,normalized,read_pair
import endfield_coverage as ef
import endfield_extras as extra
import gf2_bonus as bonus
import gf2_coverage as gf
from supervised_evidence import Blocked,save

NOW=dt.datetime(2026,12,25,7,tzinfo=dt.timezone.utc)


def page(*rows,game="gf2"):
    f=object.__new__(Frame)
    f.game=game
    f._labels=[Label(normalized(text),1.,(x-3,y-4,x+3,y+4)) for text,x,y in rows]
    return f


def native(phase,labels):
    def scan(box,pattern):
        return [s for roi,s in labels if box==roi and re.fullmatch(pattern,s)]
    return bonus.classify(phase,scan)


class Boundaries(unittest.TestCase):
    def test_examples_do_not_enable_any_optional_action(self):
        for game in coverage.PAGES:
            p=json.loads((Path(coverage.__file__).parents[1]/"config.example/daily-coverage.json").read_bytes())[game]
            with patch.object(coverage,"profile",return_value=p):
                plan=coverage.plan(game)
            self.assertTrue(plan["actions"])
            self.assertFalse(any(x["enabled"] or "--execute" in x["command"] for x in plan["actions"]))
            self.assertFalse(plan["game_action_performed"])
        self.assertIsNone(coverage.plan("azur"))

    def test_empty_audits_do_not_create_receipts(self):
        with tempfile.TemporaryDirectory() as temp:
            for game in coverage.PAGES:
                data=coverage.audit(Path(temp),game,NOW)
                self.assertFalse(data["daily_gate_updated"])
                self.assertTrue(all(v["status"]=="unattempted" for v in data["items"].values()))
            self.assertFalse(list(Path(temp).iterdir()))

    def test_ambiguous_number_prompt_and_mismatch_rejected(self):
        f=page(("3/3",50,50),("3/3",60,70),("确认购买",300,430))
        self.assertRaises(Blocked,f.one,"3/3")
        self.assertRaises(Blocked,f.reject_prompt)
        self.assertRaises(Blocked,coverage.analyse,f,"site",NOW)
        self.assertRaises(Blocked,read_pair,"5/4")
        self.assertRaises(Blocked,read_pair,"1/5",4)
        self.assertEqual(normalized(" １ ： ２ "), "1:2")

    def test_reject_wrong_capture_dimensions(self):
        from PIL import Image
        buf=BytesIO()
        Image.new("RGB",(1280,720)).save(buf,format="PNG")
        self.assertRaises(Blocked,Frame,buf.getvalue(),"gf2")
        self.assertRaises(Blocked,Frame,buf.getvalue(),"arknights")

    def test_proof_boundary(self):
        with tempfile.TemporaryDirectory() as temp:
            ref=Path(temp)/"receipt.json"
            ref.write_text("{}")
            self.assertRaises(Blocked,coverage.evidence,Path(temp),"gf2",ref,NOW,True)

    def test_ordered_identity_and_hash_required_for_reward(self):
        a,b,c=[Mock(digest=h) for h in "abc"]
        one=(a,NOW,1)
        two=(b,NOW+dt.timedelta(seconds=1),1)
        for last in ((a,NOW+dt.timedelta(seconds=2),1),(c,NOW,1),(c,NOW+dt.timedelta(seconds=2),2),
                     (c,NOW+dt.timedelta(seconds=301),1)):
            with patch.object(coverage,"evidence",side_effect=[one,two,last]):
                self.assertRaises(Blocked,coverage.verify_reward,Path("."),"gf2","cake",["a","b","c"],NOW)

    def test_archive_reward_requires_exact_delta(self):
        pictures=[(Mock(digest=h),NOW+dt.timedelta(seconds=i),1) for i,h in enumerate("abc")]
        for actual in (45,46):
            with patch.object(coverage,"evidence",side_effect=pictures),patch.object(coverage,"analyse",side_effect=[
                    {"earned":5,"balance":40},{"earned":0,"balance":actual}]):
                args=(Path("."),"gf2","cake",list("abc"),NOW+dt.timedelta(seconds=4))
                if actual==45:
                    self.assertEqual(coverage.verify_reward(*args),{"earned":5})
                else:
                    self.assertRaises(Blocked,coverage.verify_reward,*args)


class ArkTests(unittest.TestCase):
    def setUp(self):
        self.before=dict(status="ready",cap=1800,earned=1500,stage="测试关",tickets=3,sanity=110,sanity_max=180)
        self.after=dict(self.before,earned=1800,remaining=0,tickets=2,sanity=85)
        self.policy=dict(annihilation=True,weekly_tickets=2,stage="测试关",reserve_sanity=0)

    def test_week_resets_monday_four_china(self):
        start=dt.datetime(2026,12,20,20,tzinfo=dt.timezone.utc)
        self.assertEqual(ark.week(start),"2026-12-21")
        self.assertEqual(ark.week(start-dt.timedelta(seconds=1)),"2026-12-14")

    def test_stop_at_weekly_cap(self):
        f=page(("每周报酬合成玉",175,623),("1800/1800",163,666),("剿灭委托",202,94))
        f.read=Mock(return_value="1800/1800")
        self.assertEqual(ark.commission(f)["status"],"weekly_cap")
        f.read.return_value="1700/1800"
        self.assertRaises(Blocked,ark.commission,f)

    def test_budget_stage_and_stock(self):
        for key,val,reason in (("reserve_sanity",86,"sanity_reserved"),("stage","错","stage_not_authorized"),
                               ("weekly_tickets",1,"configured_limit")):
            self.assertEqual(ark.allowance(self.before,dict(self.policy,**{key:val}),1),reason)
        self.assertEqual(ark.allowance(self.before,self.policy,1),"ready")
        self.assertEqual(ark.allowance(dict(self.before,status="select_prts"),self.policy,1),"select_prts")
        self.assertRaises(Blocked,ark.allowance,self.before,dict(self.policy,weekly_tickets=True),0)

    def test_settlement_three_independent_numbers(self):
        self.assertEqual(ark.settle(self.before,self.after)["gained"],300)
        for key,val in (("stage","错"),("tickets",3),("sanity",84),("earned",1500),("cap",1900)):
            self.assertRaises(Blocked,ark.settle,self.before,dict(self.after,**{key:val}))

    def test_seven_clues_and_countdown_separate(self):
        f=page(("会客室",400,40),("7/7解锁线索",611,642))
        with patch.object(ark,"template",return_value=None):
            self.assertRaises(Blocked,ark.reception,f)
        with patch.object(ark,"template",return_value=(616,639)):
            self.assertEqual(ark.reception(f)["node"],"UnlockClues")
        active=page(("会客室",400,40),("线索交流中",615,610),("23:59:01",615,660))
        self.assertEqual(ark.reception(active)["status"],"exchange_active")
        self.assertEqual(ark.reception(page(("会客室",400,40),("6/7解锁线索",611,642),
            ("自有库10/10",1080,30)))["status"],"inventory_open")

    def test_incomplete_journal_and_corruption(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            folder,_=ark.history(root,NOW,"annihilation")
            folder.mkdir(parents=True)
            path=folder/"01.json"
            row=dict(period=ark.week(NOW),action="annihilation",index=1,status="reserved_no_replay",frames=[])
            save(path,row)
            self.assertEqual(ark.history(root,NOW,"annihilation")[1][0]["status"],"reserved_no_replay")
            save(path,dict(row,status="verified"))
            self.assertRaises(Blocked,ark.history,root,NOW,"annihilation")
            path.write_text("{}")
            self.assertRaises(Blocked,ark.history,root,NOW,"annihilation")


class GF2Tests(unittest.TestCase):
    def test_only_verified_first_row_points_release_reservation(self):
        import uuid
        from PIL import Image
        import mumu_guest as mg
        import mumu_daily as md
        entry=dict(status="claimable",item="frontline-login",event="前线召集令",objective="每日签到",points=50,gain=10)
        bound=dict(serial="127.0.0.1:12345",vm_index=2)
        package=mg.PACKAGES["gf2"]
        identity=dict(bound,game="gf2",package=package,activity=package+"/.Main",focus=package+"/.Main",
                      pid=8,boot=str(uuid.uuid4()))
        def shot(n):
            buf=BytesIO()
            img=Image.new("RGB",(1920,1080),(155+int(n>0)*82,33,44))
            img.paste((30,207,247),(40,40,250,90))
            img.save(buf,format="PNG")
            return (identity,buf.getvalue(),NOW+dt.timedelta(seconds=n),[1920,1080])
        for value,expected in ((60,"verified"),(50,"input_sent_effect_unverified")):
            with tempfile.TemporaryDirectory() as tmp:
                root=Path(tmp)
                (root/"state").mkdir()
                fake=Mock()
                fake.identity.return_value=identity
                fake.capture.side_effect=[shot(-1),shot(2)]
                ref=mg.record_frame(root,shot(-2))["probe"]
                original=md.mutate
                t=NOW
                def send(*args,**kw):
                    nonlocal t
                    t=NOW+dt.timedelta(seconds=4)
                    return dict(status="input_sent_effect_unverified")
                with (patch.object(coverage,"profile",return_value={"frontline_claims":True}),
                      patch.object(mg,"utcnow",side_effect=lambda:t),
                      patch.object(md,"binding",return_value=bound),
                      patch.object(md,"mutate",side_effect=lambda *a,**kw:original(*a,**kw,bind=lambda _:bound)),
                      patch.object(mg,"gesture",side_effect=send) as submit,patch.object(mg.time,"sleep"),
                      patch.object(Frame,"reject_prompt"),patch("gf2_locked.no_pending"),
                      patch.object(gf,"frontline",side_effect=[entry,dict(item="other",points=value)])):
                    result=mg.frontline_once(root,fake,ref,lambda _:None)
                self.assertEqual(submit.call_count,1)
                self.assertEqual(result["status"],expected)
                self.assertEqual(md.load_record(root,"gf2",entry["item"],NOW)["status"],
                                 "verified" if value==60 else "reserved")

    def test_selected_region_never_follows_free_rewards_flag(self):
        key="frontier-invest"
        self.assertFalse(bonus.enabled(key,dict(frontier_rewards=True)))
        self.assertFalse(bonus.enabled(key,dict(frontier_invest=True)))
        self.assertTrue(bonus.enabled(key,dict(frontier_invest=True,frontier_region="十字区")))
        first=dict(state="ready",region="十字区",influence=30)
        last=dict(state="invested",region="十字区",influence=30)
        self.assertTrue(bonus.verified_result(key,first,[],last)["invested"])
        self.assertRaises(Blocked,bonus.verified_result,key,first,[],dict(last,region="旧镇区"))
        self.assertRaises(Blocked,bonus.verified_result,key,first,[],first)

    def test_boss_excludes_branch_and_zero_tickets(self):
        info=[(bonus.BOSS[0],"常规挑战"),(bonus.TIER[0],"当前层级3/9"),
              (bonus.COST[0],"消耗0/1"),(bonus.BOSS_AUTO[0],"自律")]
        self.assertEqual(native("boss-sweep",info)["state"],"empty")
        info[2]=(bonus.COST[0],"消耗2/1")
        self.assertEqual(native("boss-sweep",info)["state"],"ready")
        for roi,title in ((bonus.NO_RECORD[0],"挑战目标0/5"),(bonus.ADVANCE[0],"进阶至下一层级")):
            self.assertEqual(native("boss-sweep",info+[(roi,title)])["state"],"review_tier")
        self.assertEqual(native("boss-sweep",info+[([0,85,371,119],"选择首领")])["state"],"unknown")
        self.assertEqual(native("boss-sweep",info+[(bonus.DANGER[0],"购买")])["state"],"stop")

    def test_require_same_tier_and_one_overlay(self):
        first=dict(state="ready",tier="3",tickets=3)
        last=dict(state="empty",tier="3",tickets=0)
        steps=["prepare","selected","reward"]
        self.assertEqual(bonus.verified_result("boss-sweep",first,steps,last)["tickets_used"],3)
        self.assertRaises(Blocked,bonus.verified_result,"boss-sweep",first,steps[:-1],last)
        self.assertRaises(Blocked,bonus.verified_result,"boss-sweep",first,steps,dict(last,tier="4"))

    def test_claim_receipt_needs_native_callbacks_and_return(self):
        info=dict(state="ready",subject="stage",claim_count=1)
        frames={k:dict(at=(NOW+dt.timedelta(seconds=n)).isoformat(),facts=v) for n,(k,v) in enumerate([
              ("first",info),("before",info),("reward",dict(state="reward")),
              ("after",dict(info,state="clear",claim_count=0))])}
        row=dict(frames=frames,reviewed=info,actions=[dict(node="claimRewards",job=1),dict(node="closeResultPage",job=2)])
        self.assertEqual(bonus.receipt_result("peak-rewards",row)["cleared_visible_claims"],1)
        frames["after"]["facts"]["claim_count"]=1
        self.assertRaises(Blocked,bonus.receipt_result,"peak-rewards",row)
        frames["after"]["facts"]["claim_count"]=0
        row["actions"].pop()
        self.assertRaises(Blocked,bonus.receipt_result,"peak-rewards",row)

    def test_no_automatic_restart_or_team_switch(self):
        outcomes=("任务完成-通用战斗","任务失败-通用战斗")
        graph=bonus.battle_graph({bonus.AUTO:dict(action="Click",next=["again"]),
                                  **{k:dict(expected=["a"],action="Click") for k in outcomes}})
        self.assertEqual(graph[bonus.AUTO]["max_hit"],1)
        self.assertEqual(graph[bonus.AUTO]["next"],list(outcomes))
        self.assertTrue(all(graph[k]["action"]=="DoNothing" and not graph[k]["next"] for k in outcomes))
        self.assertNotIn("again",str(graph))

    def test_conquest_needs_actionable_turn_and_the_off_switch(self):
        source={bonus.AUTO:dict(action="Click",recognition="TemplateMatch",template="mock",
                               order_by="Score",threshold=.8,green_mask=True),
                **{name+"-通用战斗":dict(expected=["end"]) for name in ("任务完成","任务失败")}}
        graph=bonus.battle_graph(bonus.conquest_nodes(source))
        rule=graph[bonus.AUTO]
        self.assertEqual(rule["recognition"],"And")
        self.assertEqual(rule["all_of"][rule["box_index"]]["template"],"mock")
        self.assertIn("行动结束",rule["all_of"][1]["expected"][0])
        self.assertIn("开拓经验",rule["all_of"][0]["expected"][0])
        objective=rule["all_of"][0]["expected"][0]
        self.assertRegex("- 攻击首领获取开拓经验",objective)
        self.assertRegex("攻击首领获取开拓经验",objective)
        self.assertNotRegex("攻击首领获取挑战点数",objective)
        self.assertEqual(rule["max_hit"],1)
        self.assertEqual(source[bonus.AUTO]["recognition"],"TemplateMatch")
        self.assertEqual(source["任务完成-通用战斗"]["expected"],["end"])

    def test_drill_legacy_receipt_reserves_one_stage_and_duplicate_is_blocked(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder=Path(tmp)
            def record(file,stage):
                save(folder/(file+".json"),dict(phase="drill-battle",game_day=folder.name,
                     reviewed=dict(stage=stage),status="battle_failed"),exclusive=True)
            record("drill-battle","EW-01-1")
            record("drill-battle-EW-01-2","EW-01-2")
            self.assertEqual(set(bonus.drill_receipts(folder)),{"EW-01-1","EW-01-2"})
            record("drill-battle-EW-01-1","EW-01-1")
            with self.assertRaises(Blocked):
                bonus.drill_receipts(folder)

    def test_drill_rejects_mislabeled_receipts_and_keeps_unresolved_hold(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder=Path(tmp)
            save(folder/"drill-battle-EW-01-1.json",dict(phase="drill-battle",game_day=folder.name,
                 reviewed=dict(stage="EW-02-1"),status="reserved_no_replay"))
            with self.assertRaises(Blocked):
                bonus.drill_receipts(folder)
            with patch.object(bonus,"drill_receipts",return_value={"EW-01-1":"a","EW-01-2":"b"}), \
                    patch.object(bonus,"audit_one",side_effect=[dict(status="battle_failed"),
                                                                dict(status="unresolved_no_replay")]):
                out=bonus.audit(folder,"2026-12-25","drill-battle",NOW)
                self.assertEqual(out["status"],"unresolved_no_replay")
                self.assertEqual(out["stages"]["EW-01-1"]["status"],"battle_failed")

    def test_drill_deployment_stage_and_loss(self):
        hits=[(bonus.SQUAD[0],"部署人形"),(bonus.FULL[0],"4/5"),(bonus.START[0],"作战开始")]
        self.assertEqual(native("drill-battle",hits)["state"],"unknown")
        hits[1]=(bonus.FULL[0],"5/5")
        self.assertEqual(native("drill-battle",hits)["state"],"deployed")
        start=dict(state="ready",stage="EW-01-2")
        fail=dict(state="settled",stage="EW-01-2",cleared=False)
        out=bonus.verified_result("drill-battle",start,["deployed"],fail)
        self.assertFalse(out["cleared"] or out["retry"])
        self.assertRaises(Blocked,bonus.verified_result,"drill-battle",start,["deployed"],dict(fail,stage="other"))

    def test_cake_pickup_is_bound_to_the_golden_icon_in_its_row(self):
        from PIL import Image, ImageDraw
        frame=page(("半夏衔雾",855,300),("其他对话",854,360))
        frame.image=Image.new("RGB",(1280,720),(40,40,40))
        pen=ImageDraw.Draw(frame.image)
        with patch.object(frame,"read",side_effect=["Lv.31","Lv.31","半夏衔雾"]):
            pen.rectangle((785,351,799,370),fill=(231,191,153))
            self.assertRaises(Blocked,gf.cake_pickup,frame)
            pen.rectangle((785,291,799,310),fill=(231,191,153))
            observed=gf.cake_pickup(frame)
            self.assertEqual(observed["interaction"],[884,300])
            self.assertFalse(observed["reward_verified"])
            frame._labels.append(Label("确认",1,(700,341,759,379)))
            self.assertRaises(Blocked,gf.cake_pickup,frame)

    def test_drill_mark_on_translucent_tinted_panel(self):
        from PIL import Image, ImageDraw
        for color,passed in (((231,173,21),True),((157,156,155),False)):
            panel=Image.new("RGB",(1280,720),(73,61,59))
            marker=ImageDraw.Draw(panel)
            for start in (238,247):
                marker.rectangle((1179,start,1192,start+4),fill=color)
            self.assertIs(gf.drill_mark(panel,246),passed)
            marker.rectangle((1183,243,1188,246),fill=color)
            self.assertRaises(Blocked,gf.drill_mark,panel,246)
        self.assertRaises(Blocked,gf.drill_mark,Image.new("RGB",(1280,720),(87,81,77)),246)

    def test_drill_xp_screen_proves_stage_victory_only(self):
        hits=[([834,56,328,87],"任务完成"),([296,123,963,88],"EW-07-4 模拟关卡IV"),
              ([28,590,346,74],"指挥官等级57"),([29,652,263,56],"50/800")]
        view=native("drill-battle",hits)
        self.assertEqual(view,dict(state="settled",stage="EW-07-4",cleared=True,summary=True))
        outcome=bonus.verified_result("drill-battle",dict(state="ready",stage="EW-07-4"),["deployed"],view)
        self.assertFalse(outcome["all_objectives_verified"])
        for i in range(len(hits)):
            self.assertEqual(native("drill-battle",hits[:i]+hits[i+1:])["state"],"unknown")
        for label in ("确认","重新挑战","撤退"):
            self.assertEqual(native("drill-battle",hits+[([0,0,1280,720],label)])["state"],"unknown")

    def test_drill_review_requires_full_same_stage_and_session(self):
        from gf2_drill_review import validate
        from supervised_evidence import seal
        def at(seconds):
            return (NOW+dt.timedelta(seconds=seconds)).isoformat()
        ready=dict(state="ready",stage="EW-01-2")
        day=NOW.date().isoformat()
        row=seal(dict(phase="drill-battle",status="effect_unverified",game_day=day,
                 error="Missing settled after action; do not replay",do_not_retry=True,
                 daily_gate_updated=False,source_commit=bonus.PINS["gf2"][2],reviewed=ready,
                 guest={"boot":"same"},actions=[dict(node=name,job=n) for n,name in
                    enumerate(("DotDrillEnter",bonus.DEPLOY,"DotAwaitBattle"),1)],
                 frames=dict(first=dict(at=at(0),facts=ready),before=dict(at=at(5),facts=ready),
                             deployed=dict(at=at(25),facts=dict(state="deployed")))))
        doc=dict(captured_at=at(180),identity=row["guest"],frame={"raw_size":[1920,1080]})
        validate(row,"EW-01-2",day,doc)
        self.assertRaises(Blocked,validate,row,"EW-01-1",day,doc)
        for change in (dict(identity={"boot":"other"}),dict(captured_at=at(551)),
                       dict(captured_at=at(1)),dict(navigation_anchor={})):
            self.assertRaises(Blocked,validate,row,"EW-01-2",day,dict(doc,**change))
        for change in (dict(actions=row["actions"][:2]),dict(error="timeout"),dict(status="battle_failed")):
            self.assertRaises(Blocked,validate,seal(dict(row,**change)),"EW-01-2",day,doc)

    def test_drill_overview_counts_both_panels_and_separates_peak_level(self):
        f=page(("周期订单",782,49),("扩编实练",98,127),("3/40",97,150),("首领挑战",107,210),
               ("已挑战次数:1/3",132,241),("峰值推定",116,294),("激化等级:16/120",139,330),
               ("逸趣导算",103,398),("逸趣导算进度:300/400",151,423),("当期实练奖励",413,218),
               ("3/40",398,253),("激化实练奖励",408,288),("2/48",401,320))
        self.assertEqual(gf.drill(f),dict(status="overview",current=3,remaining=37,enhanced=[2,48]))
        summary=gf.periodic(f)
        self.assertNotIn("peak",summary)
        self.assertEqual(summary["peak_level"]["progress"],[16,120])
        self.assertEqual(summary["enhanced"]["remaining"],46)
        f._labels.append(Label("4/40",1,(396,248,405,255)))
        with self.assertRaises(Blocked):
            gf.drill(f)
        with self.assertRaises(Blocked):
            gf.periodic(f)

    def test_extreme_peak_split_level_is_independent_of_normal_rewards(self):
        base=(("周期订单",797,48),("扩编实练",99,127),("16/40",95,152),("首领挑战",100,215),
              ("已挑战次数:2/3",128,240),("峰值推定",99,303),("逸趣导算",99,391),
              ("逸趣导算进度:200/400",155,416),("周期报酬",380,292),("5/35",368,323),
              ("极限峰值",409,447),("推定进度",380,518),("21/40",383,547),("8/40",384,581))
        split=(("激化等级:",101,328),("29/120",176,327))
        last=("0/40",384,615)
        for level in (split,(("激化等级:29/120",139,330),)):
            summary=gf.periodic(page(*base,*level,last))
            self.assertEqual(summary["peak"]["progress"],[5,35])
            self.assertEqual(summary["peak_level"]["remaining"],91)
            self.assertEqual([summary[f"extreme_{i}"]["progress"][0] for i in range(1,4)],[21,8,0])
            self.assertEqual(summary["extreme_1"]["rewards"],"unknown")
        for bad in ((),(("1/40",384,615),),(last,last),(last,("29/120",175,333)),
                    (last,("激化等级:29/120",125,330))):
            self.assertRaises(Blocked,gf.periodic,page(*base,*split,*bad))

    def test_frontier_preview_and_paid_exclusion(self):
        labels=(("快速战斗",640,614),("50000",188,376),("80000",1111,376),("剩余补给：9/12",639,549))
        self.assertFalse(gf.frontier(page(*labels,("战斗失败",640,101)))["can_quick"])
        win=gf.frontier(page(*labels,("战斗胜利",640,101)))
        self.assertTrue(win["can_quick"])
        self.assertFalse(win["victory_verified"])
        loan=(("出战确认",630,105),("本次使用系统预设小队",587,413))
        self.assertTrue(gf.frontier(page(*loan,("300",810,495)))["hold"])
        self.assertFalse(gf.frontier(page(*loan,("免费",810,495)))["hold"])

    def test_daily_claim_is_not_all_tasks(self):
        f=page(("每日订单",522,45),("日活跃度报酬",168,118),("每日指标11/13",544,119),
               ("150/80",220,164),("已全部领取",122,302),("每日指标：契合度",582,317),("2/5",412,320))
        info=gf.orders(f)
        self.assertEqual((info["completed"],info["unaccounted"],info["claimed_all"]),(11,1,True))
        policy={"gift":{"recipient":"角色","item":"礼物","limit":4}}
        self.assertEqual(coverage.restricted_review("gf2","orders",info,policy)["review_gift"]["count"],2)
        self.assertFalse(coverage.restricted_review("gf2","orders",info,{})["premium_purchase"])

    def test_duplicated_floor_title_keeps_both_goals_and_earned_signin(self):
        f=page(("每日订单",615,49),("日活跃度报酬",114,126),("每日指标0/13",464,125),
               ("0/80",236,192),("每日指标：活动层",578,231),("0/1",440,244),
               ("在活动层中进行一次美味烹调",628,259),("每日指标：活动层",578,330),
               ("0/1",440,345),("在活动层中绿意栽培浇水一次",629,358),
               ("每日指标：签到",568,464),("1/1",440,479),("领取",1141,479))
        info=gf.orders(f)
        self.assertEqual(list(info["visible_goals"]),["美味烹调","绿意栽培浇水","签到"])
        self.assertTrue(info["visible_rows"][-1]["claimable"])
        self.assertEqual(info["unaccounted"],10)

    def test_half_visible_footer_is_not_an_order(self):
        labels=[("每日订单",615,49),("日活跃度报酬",114,126),("每日指标1/13",464,125),
                ("20/80",236,192),("每日指标:契合度",578,294),("5/5",440,309),
                ("领取",1141,308),("每日指标:休息室",578,592)]
        self.assertEqual(gf.orders(page(*labels))["visible_goals"],{"契合度":[5,5]})
        with self.assertRaises(Blocked):
            gf.orders(page(*labels,("每日指标:作战",577,415)))

    def test_echo_exact_unique_target_only(self):
        info=gf.echo(page(("回响计划心智自选礼箱",610,125),("请在以上奖励中选择1项",621,500),
                          ("开启",817,561),("奖励甲",571,267)))
        self.assertFalse(info["claimed"] or info["auto_select"])
        for label,expected in (("奖励",None),("奖励甲","奖励甲"),("",None)):
            self.assertEqual(coverage.restricted_review("gf2","echo",info,{"echo_choice":label})["review_choice"],expected)

    def test_frontline_checkins_is_once_only(self):
        from gf2_calendar import ONCE,check_open
        f=page(("前线召集令",134,114),("POINTS",85,570),("320",73,625),("2天后结束",858,111),
               ("领取",744,186),("签到统计",262,164),("7/7",82,187),("累计签到7次",270,197),("100",605,216))
        row=gf.frontline(f)
        self.assertIn(row["item"],ONCE)
        self.assertEqual(check_open(row["item"],NOW)["scope"],"event")

    def test_transaction_unknown_blocks_another_native_action(self):
        import gf2_native
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            p=gf2_native.journal_root(root)/"2026-12-25"/"boss-sweep.json"
            p.parent.mkdir(parents=True)
            save(p,dict(status="effect_unverified",source_commit=bonus.PINS["gf2"][2],daily_gate_updated=False,
                        game_day=p.parent.name,phase=p.stem))
            self.assertRaises(Blocked,gf2_native.guard_pending,root,NOW)
            self.assertEqual(coverage.audit(root,"gf2",NOW)["status"],"hold")

    def test_required_return_marks(self):
        tasks={"explore":"claimed","dig":"claimable","rank_s":"incomplete"}
        before=dict(tasks=tasks)
        self.assertRaises(Blocked,gf.check_free_rewards,"frontier",before,before)
        after=dict(tasks=dict(tasks,dig="claimed"))
        self.assertEqual(gf.check_free_rewards("frontier",before,after),{"tasks":["dig"]})
        self.assertRaises(Blocked,gf.check_free_rewards,"exercise",
                          dict(tiers={5:dict(claimable=True)},tickets=0),dict(tiers={},tickets=0))


class EndfieldTests(unittest.TestCase):
    def setUp(self):
        from endfield_outposts import SITES
        self.wallets=[dict(region=key,balance=600,cap=1000) for key in SITES]
        self.sites=[dict(region=key,site=site,quota=100) for key in SITES for site in SITES[key]]
        self.policy=dict(enabled=True,days=3,limit=2)

    def test_exact_room_and_reserve(self):
        self.assertEqual(ef.allocation(self.wallets,self.sites,40)["mode"],"both")
        hold=ef.allocation(self.wallets,self.sites,41)
        self.assertEqual(hold["mode"],"hold")
        self.assertEqual(hold["regions"]["valleyiv"]["additional_space_required"],1)
        self.assertFalse(hold["auto_purchase"])

    def test_only_wuling_when_valley_cannot_fit(self):
        self.wallets[0]["balance"]=800
        self.assertEqual(ef.allocation(self.wallets,self.sites)["mode"],"wuling_only")
        self.wallets[1]["balance"]=641
        self.assertEqual(ef.allocation(self.wallets,self.sites)["mode"],"hold")

    def test_duplicate_site_and_missing_wallet(self):
        self.assertRaises(Blocked,ef.allocation,self.wallets,self.sites[1:]+[self.sites[-1]])
        self.assertRaises(Blocked,ef.allocation,self.wallets[:1],self.sites)
        self.wallets[0]["balance"]=1024
        self.assertRaises(Blocked,ef.allocation,self.wallets,self.sites)

    def test_expiry_notice_is_not_stock_or_permission(self):
        frame=page(("收件箱",70,52),("限时理智药剂使用提醒",662,89),("终末地工业",519,119),
                   ("2026/12/25 13:59",573,153),("限时理智药剂将于2026/12/27 04:00(UTC+8)到期",720,190),
                   ("应急理智加强剂×2",683,222),game="endfield")
        message=ef.medicine_notice(frame,NOW)
        self.assertEqual(message["status"],"urgent")
        self.assertFalse(message["use_authorized"] or message["current_inventory_verified"])
        self.assertEqual(ef.medicine_notice(frame,NOW+dt.timedelta(days=2))["status"],"expired")

    def test_clue_full_is_not_gift_or_collection(self):
        frame=page(("收集线索",931,62),("会客室",979,312),("当前自有线索库容量：20/20",1062,502),
                   ("已达自有线索库容量上限",920,391))
        result=ef.clue_storage(frame)
        self.assertEqual(result["free_slots"],0)
        self.assertFalse(result["claimed"] or result["allow_gift"])
        self.assertFalse(coverage.restricted_review("endfield","clue-storage",result,{}))

    def test_transfers_are_not_tail_payment(self):
        from endfield_valley_transfer import NODES
        node,name=next(iter(NODES.items()))
        frame=page(("我转交的委托",546,100),("尾款",1130,151),("("+name+")",681,259),
                   ("已发布",867,252),("等待接单中...",158,260))
        data=ef.transfers(frame)
        self.assertEqual(data["published"],[node])
        self.assertFalse(data["payment_verified"] or data["orders"][node]["claimed"])

    def test_smallest_expiring_dose(self):
        for current,target in ((0,2),(39,2),(40,1),(79,1)):
            plan=extra.dose_plan(current,self.policy)
            self.assertEqual(plan["count"],target)
            self.assertEqual(extra.check_dose_effect(plan,plan["expected"])["consumed"],target)
            self.assertRaises(ValueError,extra.check_dose_effect,plan,plan["expected"]+1)

    def test_hold_when_disabled_sufficient_or_above_limit(self):
        for balance,opts in ((80,{}),(42,dict(enabled=False)),(36,dict(limit=1)),(64,dict(days=2)),
                             (62,dict(limit=True)),(-1,{})):
            self.assertRaises(ValueError,extra.dose_plan,balance,dict(self.policy,**opts))

    def test_only_confirm_exact_projected_gain(self):
        plan=extra.dose_plan(46,self.policy)
        self.assertRaises(ValueError,extra.dose_confirm,plan,(46,126))
        graph=extra.dose_confirm(plan,(46,86))
        node=next(iter(graph.values()))
        self.assertEqual((node["max_hit"],node["next"],node["on_error"]),(1,[],[]))
        self.assertEqual(node["all_of"][2]["expected"],["^86$"])

    def test_weekly_return_requires_gain_and_reward(self):
        before=dict(points=1,claimable=2,milestone=False)
        changed=dict(points=3,claimable=0,milestone=True,visible=[1])
        after=dict(changed,milestone=False)
        self.assertRaises(Blocked,ef.weekly_change,before,dict(changed,points=2),"points")
        views=dict(before=before,points=changed,after=after,reward=page(("获得奖励",602,84)))
        nodes=[dict(id=i+1,node=name) for i,name in enumerate((
               extra.WEEKLY+"PickOne",extra.WEEKLY+"PickAll",extra.CLOSE_REWARDS))]
        self.assertRaises(Blocked,extra.weekly_effect,views,nodes)
        views["reward"]=page(("获得奖励",606,98),("8",514,392),("物品",505,421))
        self.assertEqual(extra.weekly_effect(views,nodes),dict(points_gained=2,milestone_collected=True))
        self.assertRaises(ValueError,extra.weekly_effect,views,nodes[:-1])
        self.assertRaises(Blocked,ef.weekly_change,changed,dict(after,visible=[]),"milestone")

    def test_unverified_medication_cannot_use_generic_review(self):
        from endfield_cloud import verify_visual
        for key in ("expiring-medication","weekly-rewards"):
            self.assertRaises(ValueError,verify_visual,None,key,None,"reviewed")

    def test_stop_prevents_job(self):
        fake=Mock()
        def stop():
            raise RuntimeError("STOP")
        self.assertRaises(RuntimeError,extra.native_step,fake,"example",{},stop)
        fake.post_task.assert_not_called()


if __name__=="__main__":
    unittest.main()
