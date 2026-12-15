import argparse
import datetime as dt
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import scheduled_daily as batch

NOW = dt.datetime.now(dt.timezone.utc)
DAY = batch.game_day(NOW)
GAMES = [{"game": key, "label": key} for key in batch.ORDER]
POLICY = {"games": GAMES, "max_attempts": 3}


class ScheduledDailyTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.env = patch.dict(os.environ, {"MAA_RUNTIME_ROOT": str(self.root)})
        self.env.start()
        self.addCleanup(self.env.stop)
        proof = self.root / "proof.json"
        proof.write_text('{"observed":true}', encoding="utf-8")
        os.utime(proof, (NOW.timestamp(), NOW.timestamp()))

    def step(self, action, game=None, receipt=None, execute=False, reviewed_idle=False, observed=(), cleanup=None,
             ready=None):
        args = argparse.Namespace(action=action, game=game, receipt=receipt, execute=execute,
                                  reviewed_idle=reviewed_idle)
        return batch.step(args, self.root, POLICY, observe=lambda: observed, clock=NOW, cleanup=cleanup,
                          ready=ready or self.targets, targets=self.targets)

    @staticmethod
    def targets(game, host):
        return [row for row in host if row["game"] == game]

    def review(self, game, **kwargs):
        data = {"schema": 1, "game": game, "game_day": DAY, "reviewed_at": NOW.isoformat(), "status": "complete",
                "attempts": 1, "actions": ["claimed mail"], "progress": "3/3", "progress_evidence": "proof.json",
                "stamina": {"remaining": 0, "max": 240, "unit": "AP", "evidence": "proof.json"},
                "activity_rewards": {"status": "claimed_all", "detail": "all tiers", "evidence": "proof.json"}}
        data.update(kwargs)
        (self.root / "report.json").write_text(json.dumps(data), encoding="utf-8")
        return data

    def test_gf2_activity_rewards_do_not_prove_stamina_or_orders_complete(self):
        def checked(remaining, cost, done):
            stamina = dict(remaining=remaining, unit="AP", evidence="proof.json",
                           next_cost=cost, cost_evidence="proof.json")
            orders = dict(completed=done, total=13, evidence="proof.json")
            return batch.facts(self.root, self.review("gf2", stamina=stamina, daily_orders=orders),
                               "gf2", DAY, NOW, 3)
        self.assertEqual(checked(0, None, 13)["status"], "complete")
        self.assertEqual(checked(19, 20, 13)["status"], "complete")
        self.assertEqual(checked(20, 20, 13)["status"], "partial")
        self.assertEqual(checked(227, None, 13)["status"], "partial")
        self.assertEqual(checked(0, None, 10)["status"], "partial")
        self.assertEqual(batch.facts(self.root, self.review("gf2"), "gf2", DAY, NOW, 3)["status"], "partial")
        for invalid in (True, -1, 0):
            with self.assertRaises(ValueError):
                checked(1, invalid, 13)
        with self.assertRaises(ValueError):
            checked(0, None, 14)

    def test_ad_hoc_table_escapes_cells_and_does_not_imply_exit(self):
        from game_report import review_rows, table
        item = {"item": "临时任务", "detail": "查 A|B\n奖励", "completed": "领取一档",
                "unfinished": "第二档", "reason": "尚未解锁"}
        lines = table(review_rows([item])).splitlines()
        self.assertEqual(len(lines), 3)
        self.assertIn(r"查 A\|B 奖励 | 领取一档 | 第二档 | 尚未解锁", lines[-1])
        self.assertNotIn("已核实退出", lines[-1])
        with self.assertRaisesRegex(ValueError, "reason"):
            review_rows([{**item, "reason": ""}])

    def test_outstanding_review_row_downgrades_success_and_survives_delivery(self):
        self.step("next")
        items = [{"item": "公招", "detail": "检查四槽", "completed": "三槽已在招募",
                  "unfinished": "第四槽", "reason": "标签未核实"}]
        self.review("arknights", checklist=items)
        message = self.step("record", "arknights", "report.json", True)[0]
        self.assertIn("部分完成", message["report"])
        self.assertIn("| 公招 | 检查四槽 | 三槽已在招募 | 第四槽 | 标签未核实 |", message["report"])
        self.assertEqual(message, self.step("next")[0])

    def test_existing_batch_keeps_serial_selection_and_per_game_delivery(self):
        state = self.root / "state/scheduled-daily" / (DAY + ".json")
        state.parent.mkdir(parents=True)
        state.write_text(json.dumps({"game_day": DAY, "results": {}, "selected": "arknights"}))
        for game in batch.ORDER:
            ready = self.step("next")[0]
            self.assertEqual(ready["game"], game)
            if game == "azur":
                self.assertTrue(any("大地图找奇波蛋" in line for line in ready["manual_checklist"]))
                self.assertIn("weapon-dungeon", ready["manual_checklist"][0])
                for name in ("home-shop", "home-refill-seeds", "home-feed-bobo", "不制作"):
                    self.assertIn(name, " ".join(ready["manual_checklist"]))
                self.assertEqual(ready["weapon_dungeon"]["tier"], 5)
                self.assertNotIn("--execute", ready["plan"])
            elif game == "endfield":
                self.assertIn("regional-tickets", ready["manual_checklist"][0])
            elif game == "gf2":
                checklist = " ".join(ready["manual_checklist"])
                for item in ("免费箱", "浇水单项", "recover-prewar", "refresh-study", "reconcile-mail", "KF-1-5", "自主循环", "定向精研 2 次", "体力", "每日目标"):
                    self.assertIn(item, checklist)
            else:
                self.assertEqual(game, "arknights")
                checklist = " ".join(ready["manual_checklist"])
                for item in ("公招聘用", "--page-probe", "公招补槽", "基建", "会客室", "信用领取", "信用购物"):
                    self.assertIn(item, checklist)
            self.review(game)
            blocked = self.step("record", game, "report.json", True,
                                observed=[{"game": game}])
            self.assertEqual(blocked[0]["status"], "handoff_blocked")
            with self.assertRaisesRegex(ValueError, "selected game"):
                self.step("record", "not-current", "report.json", True)
            recorded = self.step("record", game, "report.json", True)[0]
            self.assertEqual(recorded["status"], "report_pending")
            self.assertIn("0/240 AP", recorded["report"])
            self.assertIn("已核实退出", recorded["report"])
            self.assertTrue(recorded["report"].startswith("| 说明执行项 | 执行具体内容 | 完成项 | 未完成项 | 未完成原因 |"))
            self.assertTrue(all(line.count("|") == 6 for line in recorded["report"].splitlines()))
            if game == "endfield":
                self.assertIn("仓储已验收 0/3", recorded["report"])
                self.assertIn("仓储已验收 0/2", recorded["report"])
            self.assertEqual(self.step("next")[0], recorded)
            self.step("reported", game, execute=True)
        self.assertEqual(self.step("next")[0]["status"], "batch_complete")

    def finish_emulators(self):
        for game in ("arknights", "gf2"):
            plan = self.step("next")[0]
            self.assertEqual((plan["status"], plan["game"]), ("ready", game))
            self.review(game)
            self.step("record", game, "report.json", True)
            self.step("reported", game, execute=True)

    def test_cloud_pair_is_reserved_once_and_reports_in_either_order(self):
        self.finish_emulators()
        preview = self.step("preflight")[0]
        self.assertEqual(preview["status"], "parallel_ready")
        self.assertEqual([g["game"] for g in preview["games"]], ["endfield", "azur"])
        self.assertIn("manual_checklist", preview["games"][1])
        self.assertEqual(self.step("wait")[0], preview)
        self.assertEqual(self.step("next")[0], {"status": "parallel_in_progress",
                                               "remaining": ["endfield", "azur"]})
        self.review("endfield")
        with self.assertRaisesRegex(ValueError, "identity/game day"):
            self.step("record", "azur", "report.json", True)
        self.review("azur")
        self.assertEqual(self.step("record", "azur", "report.json", True,
                                   observed=[{"game": "azur"}])[0]["status"], "handoff_blocked")
        az = self.step("record", "azur", "report.json", True, observed=[{"game": "endfield"}])[0]
        self.assertIn("武器副本", az["report"])
        self.assertIn("本轮未确认完成", az["report"])
        self.assertIn("奇波因子突变 | 领奖后监测 | — | 未确认", az["report"])
        self.assertIn("生产建筑 | 家园日常 | — | 待完成或核实 | 未确认收齐", az["report"])
        self.assertIn("作坊商品 | 家园日常 | — | 待完成或核实 | 未确认完成", az["report"])
        with self.assertRaisesRegex(ValueError, "selected game"):
            self.step("record", "azur", "report.json", True)
        self.assertEqual(self.step("next")[0]["game"], "azur")
        self.review("endfield", status="partial")
        self.step("record", "endfield", "report.json", True)
        self.step("reported", "endfield", execute=True)
        self.step("reported", "azur", execute=True)
        self.assertEqual(self.step("next")[0]["status"], "batch_complete")
        results = self.step("status")[0]["results"]
        self.assertEqual([results[g]["evidence"]["status"] for g in ("endfield", "azur")],
                         ["partial", "partial"])

    def test_azur_weapon_receipt_requires_same_day_and_matching_original(self):
        from azur.weapons import preview
        row={"status":"verified","claims":1,"reward_multiplier":3,"mutation":"occurred",
             "stage":preview(DAY)["target"],"tier":5,"stamina_before":201,"natural_stamina_cost":120,
             "evidence":str(self.root / "xp")}
        original=Path(row["evidence"]) / "receipt.json"
        original.parent.mkdir()
        original.write_text(json.dumps({"task":"weapon-dungeon", **row}),encoding="utf-8")
        os.utime(original,(NOW.timestamp(),NOW.timestamp()))
        state = self.root / "state/azur" / f"daily-{DAY}.json"
        state.parent.mkdir(parents=True)
        track = {"status":"nothing_available","time":NOW.isoformat(),"claimable_activity_chests_cleared":True,
                 "visible_claim_actions_remaining":0,"activity_chests":{f"chest-{i}":"claimed" for i in range(5)}}
        state.write_text(json.dumps({"weapon-dungeon":row,"daily-activity":track,"weekly-activity":track,
            "harvest":{"scopes":{"building":{"status":"collected"},"ranch":{"status":"collected"}}},
            "home-crop-harvest":{"status":"nothing_available"},
            "home-mill":{"status":"verified","recipe":"派派粉","quantity":400},
            "home-workshop":{"status":"verified","recipe":"灵角摆饰","quantity":400},
        }),encoding="utf-8")
        data=self.review("azur")
        checked=batch.facts(self.root,data,"azur",DAY,NOW,3)
        self.assertEqual(checked["status"],"complete")
        self.assertIn("已观察到奇波因子突变",checked["weapon_checklist"]["mutation"])
        rendered = batch.report("蓝原", checked)
        self.assertIn("已观察到奇波因子突变", rendered)
        self.assertNotIn("已核实退出", rendered)
        self.assertIn(preview(DAY)["target"]+" 第五级", rendered)
        original.write_text(json.dumps({"task":"weapon-dungeon", **row, "mutation":"unknown"}),encoding="utf-8")
        os.utime(original,(NOW.timestamp(),NOW.timestamp()))
        with self.assertRaisesRegex(ValueError,"does not match"):
            batch.facts(self.root,data,"azur",DAY,NOW,3)

    def test_cloud_selection_respects_blue_pause_scope(self):
        self.finish_emulators()
        stop = self.root / "state/azur-kibo/STOP"
        stop.parent.mkdir()
        stop.write_text("user-paused-azur-exploration-2026-12-01")
        def ready(game, host):
            return batch.route_ready(game, host, guests=self.targets, launch=lambda: None)
        self.assertEqual(self.step("preflight", ready=ready)[0]["status"], "parallel_ready")
        stop.write_text("rare sighting")
        plan = self.step("next", ready=ready)[0]
        self.assertEqual((plan["status"], plan["game"], plan["waiting"]),
                         ("ready", "endfield", {"azur": "azur_STOP"}))
        self.assertEqual(stop.read_text(), "rare sighting")

    def test_stop_during_second_cloud_probe_does_not_reserve_pair(self):
        self.finish_emulators()
        def ready(game, host):
            if game == "azur":
                (self.root / "STOP").touch()
            return []
        with self.assertRaisesRegex(ValueError, "STOP"):
            self.step("next", ready=ready)
        self.assertEqual(self.step("status")[0]["cloud_pair"], "available")

    def test_incomplete_missing_measurements_not_misrepresented(self):
        self.step("next")
        self.review("arknights", stamina={"remaining": None, "unit": "理智"})
        with self.assertRaisesRegex(ValueError, "Complete requires"):
            self.step("record", "arknights", "report.json", True)
        self.review("arknights", status="partial", stamina={"remaining": None, "unit": "理智"},
                    activity_rewards={"status": "not_claimed_all", "detail": "80/100", "evidence": "proof.json"})
        output = self.step("record", "arknights", "report.json", True)[0]["report"]
        self.assertIn("未核实", output)
        self.assertIn("未领齐", output)

    def test_blocked_requires_attempt_limit_and_unknown_remains_unknown(self):
        self.step("next")
        kw = {"status": "blocked", "actions": [], "activity_rewards": {"status": "unknown", "detail": "login"},
              "stamina": {"remaining": None, "unit": "体力"}}
        self.review("arknights", **kw)
        with self.assertRaisesRegex(ValueError, "attempt limit"):
            self.step("record", "arknights", "report.json", True)
        self.review("arknights", attempts=3, **kw)
        self.assertIn("3 次尝试", self.step("record", "arknights", "report.json", True)[0]["report"])

    def test_rejects_wrong_day_and_unsafe_path(self):
        self.step("next")
        self.review("arknights", game_day="2020-01-01")
        with self.assertRaisesRegex(ValueError, "identity/game day"):
            self.step("record", "arknights", "report.json", True)
        with tempfile.NamedTemporaryFile(suffix=".json") as outsider:
            self.review("arknights", progress_evidence=outsider.name)
            with self.assertRaisesRegex(ValueError, "must stay inside"):
                self.step("record", "arknights", "report.json", True)

    def test_old_artifact_cannot_pass_current_review(self):
        self.step("next")
        self.review("arknights")
        yesterday = (NOW - dt.timedelta(days=1)).timestamp()
        os.utime(self.root / "proof.json", (yesterday, yesterday))
        with self.assertRaisesRegex(ValueError, "Evidence file is not from the current game day"):
            self.step("record", "arknights", "report.json", True)

    def test_azur_window_only_closes_reviewed_target_without_running_daily_return(self):
        from contextlib import nullcontext
        from unittest.mock import Mock
        from PIL import Image
        from scheduled_cleanup import close_reviewed
        proof = self.root / "idle.png"
        image = Image.new("RGB", (1280, 720))
        image.save(proof)
        cloud = Mock()
        cloud.window.pid = 123
        cloud.window.hwnd = 456
        cloud.frame.return_value = image
        hits = [{"game": "azur", "name": "azp-cloud", "pid": 123}]
        args = argparse.Namespace(action="close-idle", game="azur", execute=True,
                                  receipt=proof, reviewed_idle=True, window_only=True)
        observations = iter([hits, []])
        with (patch("azur.session.connect", return_value=nullcontext(cloud)),
              patch("azur.handoff.window_identity", return_value={"pid": 123}),
              patch("azur.handoff._close", return_value={"status": "closed"}) as close,
              patch("azur.daily_return.finish", side_effect=AssertionError("unexpected game input"))):
            result, code = batch.step(args, self.root, POLICY, observe=lambda: next(observations),
                                      targets=self.targets, clock=NOW, cleanup=close_reviewed)
            self.assertEqual((result["status"], code), ("closed", 0))
            self.assertTrue(close.call_args.args[2]["window_only"])
            self.assertNotIn("daily_return", close.call_args.args[2])

    def test_stop_and_worker_prevent_even_reviewed_close(self):
        action = lambda *_: self.fail("unexpected close")
        args = ("close-idle", "gf2", "proof.json", True, True)
        rows = [{"game": "gf2"}, {"game": "worker"}]
        with self.assertRaisesRegex(ValueError, "active automation worker"):
            self.step(*args, observed=rows, cleanup=action)
        (self.root / "STOP").touch()
        with self.assertRaisesRegex(ValueError, "STOP"):
            self.step(*args, cleanup=action)

    def test_close_only_selected_target_and_check_it_disappeared(self):
        occupied = [{"game": "gf2"}, {"game": "azur"}]
        after = [{"game": "azur"}]
        observations = iter([occupied, after])
        args = argparse.Namespace(action="close-idle", game="gf2", execute=True,
                                  reviewed_idle=True, receipt="proof.json")
        def perform(*call):
            self.assertEqual(call, (self.root, "gf2", self.root / "proof.json", [{"game": "gf2"}]))
            return {"status": "guest_stopped"}
        result, code = batch.step(args, self.root, POLICY, observe=lambda: next(observations),
                                  clock=NOW, cleanup=perform, targets=self.targets)
        self.assertEqual((result["status"], code), ("closed", 0))
        unconfirmed, code = self.step("close-idle", "gf2", "proof.json", True, True,
                                      observed=occupied, cleanup=perform)
        self.assertEqual((unconfirmed["status"], code), ("close_unverified", 2))

    def test_endfield_conflicts_scope_and_idle_check(self):
        host = [{"game": "endfield", "name": "maaend", "pid": 321},
                {"game": "azur", "name": "azp-cloud", "pid": 654}]
        self.assertEqual(batch.endfield_conflicts(host, lambda _: True), [])
        self.assertEqual(batch.endfield_conflicts(host, lambda _: False), ["maaend"])

    def test_adb_and_existing_cloud_window_progress_without_a_desktop(self):
        connected = False
        window_calls = []
        host = [{"game": "azur", "name": "azp-cloud", "pid": 654}]

        def launch():
            if not connected:
                raise RuntimeError("RDP disconnected")

        def window(game, pid):
            window_calls.append((game, pid))
            return True

        def ready(game, rows):
            return batch.route_ready(game, rows, guests=lambda _: [], launch=launch, window=window)

        for game in ("arknights", "gf2", "azur"):
            selected, code = self.step("next", observed=host, ready=ready)
            self.assertEqual((selected["game"], code), (game, 0))
            if game == "azur":
                self.assertEqual(selected["waiting"], {"endfield": "RDP disconnected"})
            else:
                self.assertEqual(window_calls, [])
            self.review(game)
            occupied = host if game != "azur" else []
            self.assertEqual(self.step("record", game, "report.json", True, observed=occupied)[1], 0)
            self.step("reported", game, execute=True)

        self.assertEqual(window_calls, [("azur", 654)])
        waiting, code = self.step("next", ready=ready)
        self.assertEqual((waiting["status"], waiting["waiting"], code),
                         ("waiting", {"endfield": "RDP disconnected"}, 2))
        connected = True
        self.assertEqual(self.step("wait", ready=ready)[0]["game"], "endfield")
        self.assertEqual(tuple(self.step("status")[0]["results"]), ("arknights", "gf2", "azur"))

    def test_unusable_cloud_window_waits_without_launching_another_instance(self):
        host = [{"game": "endfield", "name": "maaend-cloud", "pid": 321}]
        with self.assertRaisesRegex(RuntimeError, "no verifiable current frame"):
            batch.route_ready("endfield", host, window=lambda *_: False,
                              launch=lambda: self.fail("Duplicate cloud window launch"))

    def test_wait_checks_again_and_stops_on_game_day_rollover(self):
        waiting = ({"status": "waiting", "waiting": {"endfield": "RDP disconnected"}}, 2)
        expired = ({"status": "game_day_changed", "game_day": DAY}, 2)
        with patch.object(batch, "options", return_value=POLICY), patch.object(batch, "game_day", return_value=DAY), \
             patch.object(batch, "step", side_effect=[waiting, expired]) as step, \
             patch.object(batch.time, "sleep") as delay, patch("builtins.print"):
            self.assertEqual(batch.main(["wait"]), 2)
        delay.assert_called_once_with(30)
        self.assertTrue(all(call.kwargs == {"expected_day": DAY} for call in step.call_args_list))
        args = argparse.Namespace(action="wait")
        result, _ = batch.step(args, self.root, POLICY, clock=NOW, expected_day="2020-01-01",
                               observe=lambda: self.fail("No cross-day observation"))
        self.assertEqual(result["status"], "game_day_changed")

    def test_cli_entry_rejects_execute_flag_on_preview(self):
        with patch("builtins.print") as print_result:
            self.assertEqual(batch.main(["preflight", "--execute"]), 2)
            self.assertEqual(json.loads(print_result.call_args.args[0])["status"], "blocked")


if __name__ == "__main__":
    unittest.main()
