import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from daily_vision import Frame, Label
from gf2_cake_review import validate_chain, reviewed, review_path, ITEM
from gf2_garden import target, previous
from supervised_evidence import Blocked, save, seal


def page(*labels):
    frame = Frame.__new__(Frame)
    frame._labels = [Label(t, 1., (x-1,y-1,x+1,y+1)) for t,x,y in labels]
    return frame


class Garden(unittest.TestCase):
    def test_new_plant(self):
        labels = [("三色堇",914,82),("生长阶段",955,290)]
        self.assertIsNone(target(page(*labels,("0天",1220,255)), "verify", "三色堇"))
        with self.assertRaises(Blocked):
            target(page(*labels,("1天",1220,255)), "verify", "三色堇")
        with self.assertRaises(Blocked):
            target(page(*labels,("0天",1220,255)), "verify", "幽蓝美人")

    def test_wrong_return_glyph(self):
        from mumu_guest import rest_back
        with self.assertRaises(Blocked):
            rest_back(80,74,[190]*5920,garden=True)

    def test_harvest(self):
        labels = [("番茄",911,84),("盛放值:90",946,132),("可收获",1199,289),
                  ("获得【番茄】",1012,660),("收获",991,632)]
        self.assertEqual(target(page(*labels),"harvest",None),(991,632))
        for bad in (labels[:-1], labels[1:], labels + [("铲除",70,80)], labels+[("购买",70,80)]):
            with self.assertRaises(Blocked):
                target(page(*bad),"harvest",None)

    @patch("gf2_garden.highlighted",return_value=False)
    def test_seed(self, highlight):
        frame = page(("请选择一个种子进行播种",990,36),("三色堇",1020,123),
                     ("成熟后可收获【三色堇】",1100,149),("确认",1056,656))
        self.assertEqual(target(frame,"select","三色堇"),(1020,123))
        with self.assertRaises(Blocked):
            target(frame,"sow","三色堇")
        highlight.return_value = True
        with patch.object(frame, "read", return_value="确认"):
            self.assertEqual(target(frame,"sow","三色堇"),(1056,656))
        for seed in ("番茄","其他","确认.*",None):
            with self.assertRaises(Blocked):
                target(frame,"select",seed)
        with self.assertRaises(Blocked):
            target(frame,"verify","三色堇")

    def test_missing_harvest(self):
        with TemporaryDirectory() as tmp, self.assertRaises(OSError):
            previous(Path(tmp),Path(tmp),"select",{}, "三色堇",None)

    def test_cake_chain(self):
        def ts(i):
            return f"2026-12-20T11:00:{i:02d}+00:00"
        row = dict(game="gf2",item=ITEM,status="reserved",period="2026-12-20",
                   before=dict(at=ts(2),guest_identity={"pid":1},facts=dict(price=0),
                               screens=dict(primary=dict(sha256="a")),maa_version="v2.8.6"))
        docs = [dict(integrity_sha256="k",captured_at=ts(i),identity={"pid":1},frame=dict(sha256=h))
                for i,h in zip((1,4,5,6,7),"abccd")]
        latch = dict(status="reserved_no_replay",game="gf2",action="tap",item=ITEM,
                     probe_sha256="k",submitted_at=ts(3))
        last = seal(dict(latch,status="captured_unverified",after_probe="p"))
        step = dict(status="reserved_no_replay",action="inspect-return-from-tea-loot",xy=[940,943])
        args = (row,latch,last,step,dict(status="input_sent_effect_unverified"),docs)
        validate_chain(*args)
        for d,k,v in [(row,"status","unknown"),(docs[3],"identity",{"pid":2}),
                      (docs[2],"frame",{"sha256":"x"}),(step,"xy",[0,0]),(latch,"submitted_at",ts(5))]:
            with patch.dict(d,{k:v}), self.assertRaises(Blocked):
                validate_chain(*args)

    def test_bad_review(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            row = dict(period="2026-12-20",integrity_sha256="orig",before=dict(facts=dict(earned=10)))
            self.assertFalse(reviewed(root,row))
            path = review_path(root,row["period"])
            path.parent.mkdir(parents=True)
            save(path,dict(original="other",status="reviewed_effect"))
            with self.assertRaises(Blocked):
                reviewed(root,row)
