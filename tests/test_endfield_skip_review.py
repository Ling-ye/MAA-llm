import json
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from endfield_extra_audit import sha
from endfield_stockpile import check_skipped_regions
from runner import game_day


class TwoRegionSkip(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        run = self.run_dir = Path(temp.name).resolve()
        self.day = game_day(datetime.now(timezone.utc))
        def shot(name, color):
            path = run / name
            Image.new("RGB",(1280,720),(color,50,80)).save(path)
            return dict(path=str(path),sha256=sha(path))
        shot("before.png",1)
        self.rows, screens, facts = [], {}, {}
        def emit(name):
            i = len(self.rows)+1
            row = dict(node="AutoStockpile"+name,reco_id=i,task_id=1)
            if name in ("GetQuota","GetQuotaAddition","FindMarketMark","GetGoods"):
                row["task_id"]=i
            if name=="GetQuota":
                image = screens[region+"_quota"] = shot(f"{i}-{row['node']}.png",i)
                row.update(screen=Path(image["path"]).name,sha256=image["sha256"],
                           at=Path(image["path"]).stat().st_mtime)
            self.rows.append(row)
        emit("Main")
        emit("Start")
        for area, quota in (("ValleyIV",4),("Wuling",0)):
            region = area.lower()
            emit("Elastic"+area)
            for n in "Task GotoElasticGoods SelectMarket EnaureElasticClicked GetQuota GetQuotaAddition".split():
                emit(n)
            if quota:
                emit("FindMarketMark")
                emit("GetGoods")
            emit("Decision"+area)
            for n in ("ClearDecisionHitCount","RelayNodeDecision","Skip"):
                emit(n)
            facts[region] = dict(quota_before=quota,quota_after=quota,next_replenishment=4,
                                 quota_capacity=12,quantity=0,purchases=[],
                                 balance_display_before="42万",balance_display_after="42万",
                                 outcome="no_eligible_goods" if quota else "quota_used")
        emit("Done")
        screens["wuling"] = shot("after.png",100)
        screens["valleyiv"] = shot("check.png",101)
        self.review = dict(phase="elastic-buy",game_day=self.day,controller="CloudWeb",
                           two_region_skip=True,visually_reviewed=True,screens=screens,facts=facts)

    def validate(self):
        trace = self.run_dir / "regional-nodes.jsonl"
        trace.write_text("".join(json.dumps(row)+"\n" for row in self.rows))
        report = dict(entry="AutoStockpileMain",node_traces={trace.name:sha(trace)})
        check_skipped_regions(self.run_dir,self.run_dir,report,self.review,self.day)

    def test_only_uninterrupted_skip_on_both_sides(self):
        self.validate()
        self.rows.insert(-1,dict(node="AutoStockpileBuy",task_id=1))
        with self.assertRaises(ValueError):
            self.validate()

    def test_no_debit_overflow_or_reused_screen(self):
        valley = self.review["facts"]["valleyiv"]
        for key, value in (("balance_display_after","41万"),("quota_capacity",5),("quantity",1)):
            with self.subTest(key=key):
                old = valley[key]
                valley[key] = value
                with self.assertRaises(ValueError):
                    self.validate()
                valley[key] = old
        self.review["screens"]["valleyiv"] = self.review["screens"]["wuling"]
        with self.assertRaises(ValueError):
            self.validate()
