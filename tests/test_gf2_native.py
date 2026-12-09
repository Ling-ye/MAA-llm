import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parents[1] / "scripts"))
import gf2_native as gf


class GF2NativeRecognition(unittest.TestCase):
    def classify(self,phase,values):
        return gf.classify(phase,lambda roi,p:[*values.get(p,[])])

    def test_dispatch_capacity_is_not_running_and_other_buttons_not_submitted(self):
        d={"^调度考核$":["调度考核"],"5/5":["5/5"]}
        self.assertEqual(self.classify("dispatch",d)["state"],"unknown")
        d.update({gf.DISPATCH_TIMER:["19小时59分"]*5})
        self.assertEqual(self.classify("dispatch",d),{"state":"running","running":5})
        d[gf.DISPATCH_ALL[1]]=["一键领取"]
        self.assertEqual(self.classify("dispatch",d)["state"],"unknown")
        d.update({gf.DISPATCH_TIMER:[], "^派遣完成$":["派遣完成"]*5})
        self.assertEqual(self.classify("dispatch",d),{"state":"ready","completed":5})

    def test_daily_activity_score_does_not_prove_claim(self):
        d={k[1]:[value] for k,value in [(gf.ORDERS,"每日订单"),(gf.ORDERS_TITLE,"日活跃度报酬"),(gf.POINTS,"90/80")]}
        self.assertEqual(self.classify("daily-rewards",d)["state"],"unknown")
        d[gf.ALL_CLAIMED[1]]=["已全部领取"]
        self.assertEqual(self.classify("daily-rewards",d)["claimed_tiers"],[20,40,60,80])
        d[gf.POINTS[1]]=["79/80"]
        self.assertEqual(self.classify("daily-rewards",d)["state"],"unknown")

    def test_watering_mature_never_ready(self):
        d={anchor[1]:[value] for anchor,value in [(gf.WATER_STAGE,"生长阶段"),(gf.WATER_DAY,"栽培天数"),
                                                 (gf.WATER_CLICK,"浇灌"),(gf.WATER_AVAILABLE,"0/1")]}
        self.assertEqual(self.classify("watering",d)["state"],"ready")
        d[gf.WATER_MATURE[1]]=["盛放"]
        self.assertEqual(self.classify("watering",d)["state"],"mature")

    def test_other_source_tasks_are_inspection_only(self):
        for phase in gf.READ_ONLY:
            self.assertFalse(self.classify(phase,{})["authorized_to_click"])

    def test_failed_action_globally_blocks_even_after_day_rollover(self):
        from supervised_evidence import Blocked
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            p=gf.journal_root(root)/"2026-12-03"/"dispatch.json"
            p.parent.mkdir(parents=True)
            p.write_text('{"status":"effect_unverified"}')
            with self.assertRaises(Blocked):
                gf.guard_pending(root)
            p.write_text('{"status":"native_effect_verified"}')
            gf.guard_pending(root)

    def test_old_unverified_cycle_is_retained_but_does_not_block_new_day(self):
        from supervised_evidence import Blocked
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            p = gf.journal_root(root) / "2026-12-05" / "cycle-guarded.json"
            p.parent.mkdir(parents=True)
            raw = '{"phase":"cycle","game_day":"2026-12-05","status":"effect_unverified","do_not_retry":true}'
            p.write_text(raw)
            # Dec 6 04:59 CN is still the Dec 5 cycle day.
            with self.assertRaises(Blocked):
                gf.guard_pending(root, now=datetime(2026, 12, 5, 20, 59, tzinfo=timezone.utc))
            gf.guard_pending(root, now=datetime(2026, 12, 5, 21, tzinfo=timezone.utc))
            self.assertEqual(p.read_text(), raw)

    def test_old_cycle_with_active_reservation_or_mismatched_date_still_blocks(self):
        import json
        from supervised_evidence import Blocked
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            p = gf.journal_root(root) / "2026-12-05" / "cycle-guarded.json"
            p.parent.mkdir(parents=True)
            now = datetime(2026, 12, 9, tzinfo=timezone.utc)
            for status, day in (("cycle_monitor_deferred", "2026-12-05"),
                                ("reserved_no_replay", "2026-12-05"),
                                ("effect_unverified", "2026-12-06")):
                with self.subTest(status=status, day=day):
                    p.write_text(json.dumps({"status": status, "phase": "cycle", "game_day": day}))
                    with self.assertRaises(Blocked):
                        gf.guard_pending(root, now=now)
