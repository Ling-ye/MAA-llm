import argparse
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import dot_daily
import gf2_garden as garden
import gf2_garden_daily as visit
import workflow
from daily_vision import Frame, Label
from supervised_evidence import Blocked


def frame(*rows):
    picture = Frame.__new__(Frame)
    picture._labels = [Label(t, .99, (x-1,y-1,x+1,y+1)) for t,x,y in rows]
    return picture


def seeds(*quantities):
    rows = [("请选择一个种子进行播种",1055,40)]
    for i,(name,qty) in enumerate(zip(garden.PLANTS, quantities)):
        y = 120 + 130*i
        rows.extend([(name,1034,y),("成熟后可收获【"+name+"】",1100,y+25)])
        if qty is not None:
            rows.append(("库存:"+str(qty),1190,y))
    return frame(*rows)


class DailyGarden(unittest.TestCase):
    def test_largest_different_seed_or_first_visible(self):
        self.assertEqual(garden.choose(seeds(10,2,7,4),"三色堇"),"紫阳花")
        self.assertEqual(garden.choose(seeds(0,3,3,2),"番茄"),"幽蓝美人")
        self.assertEqual(garden.choose(seeds(None,None,None,None),"三色堇"),"幽蓝美人")
        self.assertEqual(garden.choose(seeds(0,0,0,3),"三色堇"),"番茄")
        with self.assertRaises(Blocked):
            garden.choose(seeds(1,0,0,0),"三色堇")

    def test_named_plant_and_produce_must_match(self):
        for name in garden.PLANTS:
            labels = [(name,912,80),("盛放值:90",950,134),("可收获",1210,294),("收获",992,632)]
            good = frame(*labels,("获得【"+name+"】",1008,662))
            self.assertEqual(visit.plant_state(good),("mature",name))
            with self.assertRaises(Blocked):
                garden.mature(frame(*labels,("获得【其他】",1008,662)))
            with self.assertRaises(Blocked):
                garden.target(frame(*labels,("获得【"+name+"】",1008,662),("购买",900,300)),
                              "harvest",None)

    def test_same_row_claim_only(self):
        rows = [("每日订单",610,46),("每日指标8/13",465,125),("在活动层中绿意栽培浇水一次",600,263),
                ("1/1",440,245)]
        with patch.object(Frame,"green_tick",return_value=False):
            self.assertEqual(visit.order_state(frame(*rows,("领取",1140,244))),("ready",8))
            with self.assertRaises(Blocked):
                visit.order_state(frame(*rows,("领取",1140,345),("一键领取",1120,630)))
        with patch.object(Frame,"green_tick",return_value=True):
            self.assertEqual(visit.order_state(frame(*rows)),("claimed",8))
            self.assertFalse(visit.cooking_claimed(frame(*rows)))
            self.assertTrue(visit.cooking_claimed(frame(*rows, ("在活动层中进行一次美味烹调",600,360),
                                                         ("1/1",440,345))))

    def test_private_opt_in_and_no_partial_plant_exit(self):
        with TemporaryDirectory() as tmp, patch.object(visit,"local_config_dir",return_value=Path(tmp)):
            self.assertFalse(visit.plan()["enabled"])
            (Path(tmp)/"gf2-garden.json").write_text('{"enabled":true,"close_when_idle":true}')
            self.assertTrue(visit.plan()["enabled"])
            self.assertTrue(visit.plan()["close_when_idle"])
            self.assertFalse(visit.open_garden(Path(tmp),"today"))
            p = Path(tmp)/"state/gf2-garden/today"
            p.mkdir(parents=True)
            (p/"harvest.json").write_text("{}")
            self.assertTrue(visit.open_garden(Path(tmp),"today"))

    def test_workflow_and_daily_dispatch(self):
        step = workflow.GF_PROFILE_STEPS["garden-daily"]
        args = argparse.Namespace(probe_proof="frame.json")
        cmd = workflow.step_command("gf2",step,args,"execute")
        self.assertEqual(cmd,["gf2_garden_daily.py","--reviewed-visit","--probe-proof","frame.json"])
        with self.assertRaises(ValueError):
            workflow.step_command("gf2",step,argparse.Namespace(),"execute")
        review = dict(garden={"enabled": True,"close_when_idle":True},
                      review_order=["cooking","garden-daily","commission-rest-rewards"])
        seq = dot_daily.review_sequence("gf2",review)
        self.assertEqual(seq[-1],"close-guest")
        self.assertLess(seq.index("cooking"),seq.index("garden-daily"))
        self.assertNotIn("watering",seq)
        self.assertNotIn("commission-rest-rewards",seq)
        review["do_not_repeat"] = ["garden-daily"]
        self.assertNotIn("garden-daily",dot_daily.review_sequence("gf2",review))

    def test_visit_mature_and_unripe(self):
        for status in ("mature","0/1","1/1"):
            task = visit.Visit.__new__(visit.Visit)
            task.check = Mock()
            task.frame = Mock()
            task.nav = Mock()
            task.claim = Mock(return_value="verified")
            task.ref = "proof"
            task.replant = Mock(return_value="幽蓝美人")
            task.capture = Mock()
            task.day = "day"
            name = "幽蓝美人" if status == "mature" else "三色堇"
            states = [(status,"三色堇")]
            if status == "mature":
                states.append(("0/1",name))
            states.append(("1/1",name))
            with TemporaryDirectory() as tmp, patch.object(visit,"plant_state",side_effect=states), \
                    patch.object(visit,"native",return_value={"status":"native_effect_verified"}) as call:
                task.root = Path(tmp)
                self.assertEqual(task.run()["plant"],name)
                self.assertEqual(task.replant.call_count,int(status=="mature"))
                self.assertEqual(call.call_count,int(status!="1/1"))
                self.assertEqual([c.args[0] for c in task.nav.call_args_list],["back","exit","leave","home"])
                task.claim.assert_called_once()

    def test_wrong_empty_pot_does_not_proceed(self):
        with self.assertRaises(Blocked):
            visit.navigation(frame(("栽培",412,74),("前往",1076,630)), "empty")
        self.assertEqual(visit.navigation(frame(("栽培",412,74),("前往",1076,630),
                             ("当前未种植花朵",550,369)), "empty"), (1076,630))

    def test_unknown_or_partial_inventory(self):
        with self.assertRaises(Blocked):
            garden.choose(seeds(1,None,4,2),"番茄")
        with self.assertRaises(Blocked):
            garden.choose(seeds(1,2,3,4),"未知")
        with self.assertRaises(Blocked):
            garden.choose(seeds("?",2,3,4),"番茄")
