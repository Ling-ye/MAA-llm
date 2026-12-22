import datetime as dt
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import ark_events as events
import scheduled_daily as batch

PROFILE = dict(enabled=True, review_events=True, event=events.EVENT, stage="UR-6")
NOW = dt.datetime.fromisoformat("2026-12-20T05:00:00+08:00")


class ArkEventsTests(unittest.TestCase):
    def test_no_default_authorization(self):
        for change in (dict(enabled=False), dict(stage="DS-7"), dict(review_events=1), dict(event="old")):
            self.assertEqual(events.agenda(NOW, {**PROFILE, **change}), [])

    def test_windows(self):
        def at(stamp, delta=0):
            instant = dt.datetime.fromisoformat(stamp) + dt.timedelta(seconds=delta)
            return events.agenda(instant.astimezone(dt.timezone.utc), PROFILE)
        self.assertEqual(at(events.START, -1), [])
        self.assertEqual([r["battle_until"] for r in at(events.START)], [None, events.END])
        self.assertEqual(len(at(events.STARS_END, -1)), 2)
        self.assertEqual(len(at(events.STARS_END)), 1)
        self.assertEqual(at(events.END, -1)[0]["battle_until"], events.END)
        self.assertIsNone(at(events.END)[0]["battle_until"])
        self.assertIn("禁止作战", events.checklist(at(events.END))[0])
        self.assertEqual(at(events.SHOP_END), [])

    def test_page_evidence(self):
        agenda = events.agenda(NOW, PROFILE)
        labels = ["白日梦集", "星光集市", "浮空舱检修单", "平流层售楼处"]
        proof = lambda path: dict(path=path, sha256=path)
        self.assertEqual(events.review_pages(agenda, None, proof), ({}, labels))
        pages = {name: dict(reviewed=True, evidence=name + ".png") for name in labels}
        self.assertEqual(events.review_pages(agenda, pages, proof)[1], [])
        pages[labels[1]] = pages[labels[0]]
        pages[labels[2]]["reviewed"] = False
        pages[labels[3]]["evidence"] = "record.json"
        self.assertEqual(events.review_pages(agenda, pages, proof)[1], labels[1:])

    def test_archived_page_bound_to_game_date_and_original_guest(self):
        import tempfile
        import io
        from PIL import Image
        import mumu_guest as guest

        binding = dict(vm_index=0, serial="127.0.0.1:12345")
        package = guest.PACKAGES["arknights"]
        identity = dict(binding, game="arknights", package=package,
                        activity=package + "/Activity", focus=package + "/Activity")
        buf = io.BytesIO()
        im = Image.new("RGB", (1280, 720), "white")
        im.paste("black", (0, 0, 300, 250))
        im.save(buf, "PNG")
        with tempfile.TemporaryDirectory() as folder, patch("mumu_daily.binding", return_value=binding):
            root = Path(folder).resolve()
            def record(at, who=identity):
                obs = guest.record_frame(root, (who, buf.getvalue(), at, [1280, 720]))
                return obs["frame"]["path"]

            path = record(NOW - dt.timedelta(minutes=50))
            self.assertEqual(events.archived_page(root, path, NOW)["path"], path)
            cases = [record(NOW - dt.timedelta(hours=2)), record(NOW + dt.timedelta(seconds=1)),
                     record(NOW, dict(identity, vm_index=1)), record(NOW, dict(identity, game="gf2"))]
            (root / path).write_bytes(buf.getvalue()[:12])
            for bad in [path, *cases]:
                with self.assertRaises(guest.Blocked):
                    events.archived_page(root, bad, NOW)

    def test_missing_probe_keeps_other_valid_pages(self):
        def proof(path):
            if path == "missing.png":
                raise FileNotFoundError
            return dict(path=path, sha256=path)
        checked, gaps = events.review_pages([dict(tasks="任务", shop="商店")], {
            "任务": dict(reviewed=True, evidence="missing.png"),
            "商店": dict(reviewed=True, evidence="shop.png")}, proof)
        self.assertEqual(gaps, ["任务"])
        self.assertEqual(list(checked), ["商店"])

    def test_week_rollover_uses_beijing_four(self):
        reset = dt.datetime.fromisoformat("2026-12-20T20:00:00+00:00")
        last = events.weekly_checks(reset - dt.timedelta(seconds=1))
        self.assertTrue(last["last_day"])
        self.assertEqual(last["reset_at"], "2026-12-21T04:00:00+08:00")
        fresh = events.weekly_checks(reset)
        self.assertFalse(fresh["last_day"])
        self.assertEqual(fresh["reset_at"], "2026-12-28T04:00:00+08:00")
        self.assertEqual(events.weekly_checks(reset + dt.timedelta(days=14))["game_day"], "2027-01-04")

    def test_sanity_at_or_above_capacity_is_not_a_retry(self):
        self.assertIn("超过自然恢复上限 265 点", events.sanity_note(475, 210))
        self.assertIn("已达", events.sanity_note(210, 210))
        for values in [(209, 210), (0, 210), (685, None), (None, None), (5, True)]:
            self.assertEqual(events.sanity_note(*values), "")

    def test_dispatch_order(self):
        with patch.object(events, "agenda", return_value=events.agenda(NOW, PROFILE)), \
             patch.object(batch, "rerun_plan", return_value={"status": "review_required"}):
            route = batch.route_plan("arknights", [], {"games": [{}], "max_attempts": 3}, now=NOW)
        lines = "".join(route["manual_checklist"])
        self.assertLess(lines.index("检修单"), lines.index("UR-6"))
        self.assertLess(lines.index("UR-6"), lines.index("日周奖励"))
        self.assertNotIn("DS-7", lines)
