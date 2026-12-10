import json
from pathlib import Path
import sys
import tempfile
import unittest
from contextlib import ExitStack
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import azur_workflow
from azur import home_production as production
from azur.daily_stages import catalog, recover_field
from azur.state import Journal


class DailyCompositionTests(unittest.TestCase):
    def test_flour_120_plan_execution_and_recovery_use_station_policy(self):
        example = (
            Path(__file__).resolve().parents[1]
            / "config.example/azur-home-production.json"
        )
        config = json.loads(example.read_text("utf-8-sig"))
        config["mill"].update(
            priority=["面粉", "派派粉", "红茄酱", "玉米粉"], quantity=120
        )
        with tempfile.TemporaryDirectory() as tmp, ExitStack() as stack:
            root = Path(tmp)
            policy = root / "local.json"
            policy.write_text(json.dumps(config), encoding="utf8")
            stack.enter_context(
                patch.object(production, "config_path", return_value=policy)
            )
            overall, code = azur_workflow.main(["plan"])
            self.assertEqual(
                (
                    code,
                    overall["home_production"]["mill_total"],
                    overall["home_production"]["mill_priority"][0],
                ),
                (0, 120, "面粉"),
            )
            preview, code = azur_workflow.main(
                ["daily", "--stage", "home-mill", "--stage", "daily-activity"]
            )
            self.assertEqual(preview["stages"], ["home-mill", "daily-activity"])
            details = preview["stage_plans"]["home-mill"]
            self.assertEqual(
                (details["priority"][0], details["quantity"], preview["input_sent"]),
                ("面粉", 120, False),
            )
            client = Mock()
            journal = Journal("daily", root)
            # Simulate the native editor. Amount changes and material debits are
            # observable separately from the two submit clicks.
            queued = []
            amount = 1

            def frame():
                return amount, tuple(queued)

            def quote(im, plan, recipe, **kwargs):
                count, jobs = im
                stock = 300 - sum(jobs)
                return production.Quote(
                    recipe,
                    count,
                    stock,
                    1,
                    (8, 9),
                    None,
                    None,
                    None,
                    None,
                    material=((stock, 1),),
                    native=True,
                )

            def adjust(client, im, plan, recipe, count):
                nonlocal amount
                amount = count
                return frame()

            def wait(check, **kwargs):
                self.assertTrue(check(frame()))
                return frame()

            client.frame.side_effect = frame
            client.wait.side_effect = wait
            client.click.side_effect = lambda xy: queued.append(amount)
            seen = []

            def select(client, im, plan):
                seen.append(plan)
                self.assertEqual((plan.priority[0], plan.quantity), ("面粉", 120))
                return im, quote(im, plan, "面粉")

            for name, fn in (
                ("open_producer", lambda *_: frame()),
                ("stable_busy_slots", lambda *_: None),
                ("pick_recipe", select),
                ("stock_one", lambda *_: adjust(None, None, None, None, 1)),
                ("native_quantity", adjust),
                ("native_quote", quote),
                ("free_slots", lambda im: 4 - len(im[1])),
                (
                    "queue_counts",
                    lambda im: {i: (0, count) for i, count in enumerate(im[1])},
                ),
                ("confirmed_building", lambda *_: True),
            ):
                stack.enter_context(patch.object(production, name, side_effect=fn))
            close = stack.enter_context(patch.object(production, "close_producer"))
            stack.enter_context(patch("azur.state.frame_file"))
            stack.enter_context(patch.object(production, "frame_file"))
            stack.enter_context(
                patch.object(azur_workflow, "Journal", return_value=journal)
            )
            stages = catalog()
            stages["home-mill"].describe()  # snapshot for this invocation
            row = azur_workflow.run_daily(client, ["home-mill"], definitions=stages)[
                "home-mill"
            ]
            self.assertEqual(
                (row["recipe"], row["quantity"], row["status"]), ("面粉", 120, "queued")
            )
            self.assertEqual([job["quantity"] for job in row["jobs"]], [100, 20])
            self.assertEqual(queued, [100, 20])
            self.assertTrue(
                azur_workflow.run_daily(client, ["home-mill"], definitions=stages)[
                    "home-mill"
                ]["already_recorded"]
            )
            self.assertEqual(client.click.call_count, 2)
            config["mill"]["quantity"] = 300
            policy.write_text(json.dumps(config), encoding="utf8")
            with patch("azur.daily_tasks.daily_field", return_value=False):
                self.assertTrue(recover_field(client, stages["home-mill"]))
            self.assertIs(close.call_args.args[1], seen[0])
            # A new invocation uses the edited configuration.
            self.assertEqual(catalog()["home-mill"].describe()["quantity"], 300)
