import sys
from pathlib import Path
import unittest
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from ark_makeup_guest import resolve,home,task_page
from daily_vision import Label

class Fake:
    def __init__(self,labels,light=True,overlay=False):
        from PIL import Image,ImageDraw
        self.image=Image.new("RGB",(1280,720),"white")
        d=ImageDraw.Draw(self.image)
        if light:d.rectangle((480,14,500,55),fill=(30,30,30))
        self.rows=[Label(t,1,(x-2,y-2,x+2,y+2)) for t,x,y in labels]
        if overlay:self.rows.append(Label("报酬已领取",1,(800,450,810,460)))
    def reject_prompt(self): pass
    def find(self,p,b=(0,0,1280,720),threshold=.9):
        import re
        return [r for r in self.rows if re.fullmatch(p,r.text) and b[0]<=r.center[0]<b[2] and b[1]<=r.center[1]<b[3]]
    def one(self,p,b=(0,0,1280,720),**kw):
        hits=self.find(p,b)
        if len(hits)!=1:raise RuntimeError("ambiguous")
        return hits[0]

TASK=[("日常任务",598,34),("周常任务",797,34),("主线任务",993,32),("特勤任务",1174,34)]
HOME=[("TERMiNAL",1012,141),("OPERATOR",1118,346),("MISSION",867,607),("BASE",1095,631)]

class MakeupGuestTests(unittest.TestCase):
    def test_navigation_restricts_known_pages(self):
        self.assertEqual(resolve(Fake(HOME),"mission"),(850,610))
        self.assertEqual(resolve(Fake(TASK),"weekly-tab"),(796,34))
        self.assertEqual(resolve(Fake(TASK),"task-scroll-down"),(1120,645,1120,245,420))
        with self.assertRaises(RuntimeError):resolve(Fake(HOME),"weekly-tab")
        with self.assertRaises(RuntimeError):resolve(Fake(TASK),"mission")
    def test_claim_requires_daily_selected_and_actual_native_control(self):
        f=Fake(TASK+[("收集全部",1000,90)])
        with patch("ark_makeup_guest.template_match",return_value=(1090,90)):
            self.assertEqual(resolve(f,"daily-collect"),(1090,90))
            with self.assertRaises(RuntimeError):resolve(Fake(TASK),"daily-collect")
            with self.assertRaises(RuntimeError):resolve(Fake(TASK+[("收集全部",1000,90)],light=False),"daily-collect")
            with self.assertRaises(RuntimeError):resolve(Fake(TASK+[("收集全部",1000,90)],overlay=True),"daily-collect")
        with patch("ark_makeup_guest.template_match",return_value=(1210,190)):
            with self.assertRaises(RuntimeError):resolve(f,"daily-collect")
    def test_reward_overlay_dismiss_only(self):
        self.assertEqual(resolve(Fake(TASK,overlay=True),"close-reward"),(630,660))
        with self.assertRaises(RuntimeError):resolve(Fake(TASK),"close-reward")
        with self.assertRaises(RuntimeError):resolve(Fake(TASK,overlay=True),"back")

if __name__=="__main__":unittest.main()
