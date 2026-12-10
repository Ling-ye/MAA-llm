"""Offline handoff scenarios on the task entry paths; no cloud backend."""

from contextlib import ExitStack
from pathlib import Path
from types import SimpleNamespace
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from azur import farm, farm_tracking, flight, minimap_watch
from azur_navigation import NavigationResult as Result
from azur.quests.navigation import QuestApproach
from azur.quests.panel import QuestNavigationBlocked, ready_for_field_action
from azur.state import read, stops


class NavigationHandoffTests(unittest.TestCase):
    def test_encounter_before_arrival_never_clears_a_site(self):
        client = Mock()
        client.farm_enemy = None
        site = {"native_tracking": "浮蝶", "id": "spawn", "x": 20, "y": 10}
        with (
            patch.object(farm_tracking, "leave_tracking"),
            patch.object(
                farm_tracking, "approach_tracked", return_value=Result.ENCOUNTER
            ),
            patch.object(farm, "flight_mode", return_value="on_foot"),
            patch.object(farm, "inspect_scene", return_value=(False, [], False, [])),
            patch.object(farm, "fighting", return_value=True),
            patch.object(farm, "scan_site", side_effect=AssertionError),
        ):
            outcome = farm.visit(client, Mock(), site, Mock(), False)
        self.assertEqual(
            outcome, {"status": "unresolved", "reason": "encounter_unconfirmed"}
        )

    def test_quest_encounter_preempts_even_an_at_pin_fix(self):
        with (
            patch.dict(sys.modules, {"azp.minimap": Mock()}),
            patch("azur_cloud.observed_hud", return_value={"in_combat": True}),
            patch(
                "azur.quests.navigation.minimap_position", side_effect=AssertionError
            ),
        ):
            self.assertIs(
                QuestApproach.advance(Mock(), Mock(), "frame", False), Result.ENCOUNTER
            )

    def test_quest_requires_landing_and_a_fresh_prompt(self):
        client = Mock(quest_landing_due=True)
        with (
            patch("azur.quests.panel.flight_mode", return_value="unknown"),
            patch("azur.quests.panel.land_on_foot", side_effect=[False, True]),
        ):
            with self.assertRaises(QuestNavigationBlocked):
                ready_for_field_action(client, "airborne")
            self.assertTrue(client.quest_landing_due)
            self.assertFalse(ready_for_field_action(client, "old prompt"))
        with patch("azur.quests.panel.observed_hud", return_value={"is_flying": False}):
            self.assertTrue(ready_for_field_action(client, "new prompt"))
        client.click.assert_not_called()

    def test_coordinate_encounter_preempts_the_arrival_radius(self):
        import azur_navigation as nav
        from azur_cloud import stable_field

        atlas = SimpleNamespace(map={"Id": "101000"})
        with (
            patch.dict(sys.modules, {"azp": Mock()}),
            patch.object(nav, "field", return_value="hp bar"),
            patch.object(nav, "minimap_position", return_value=None),
            patch.object(nav, "stable_field", wraps=stable_field),
        ):
            result = nav.approach(
                Mock(),
                atlas,
                {"id": "p", "x": 1, "y": 1},
                ground_only=True,
                position_radius_px=22,
                ground_fix=lambda *_: ([1, 1], 15),
                encounter_visible=lambda frame, loc: frame == "hp bar",
            )
        self.assertIs(result, Result.ENCOUNTER)

    def test_quest_stall_uses_shared_climb_and_keeps_moving(self):
        import numpy as np
        import azur.quests.navigation as navigation

        with tempfile.TemporaryDirectory() as tmp:
            route = QuestApproach(
                (
                    SimpleNamespace(map={"Id": "101000"}),
                    1,
                    {"reference_px": [0, 0], "target_px": [40, 0]},
                ),
                Path(tmp) / "trace.jsonl",
            )
            route.travel_checked = True
            route.stalls = 2
            client = Mock()
            with (
                patch.dict(
                    sys.modules,
                    {
                        "azp.minimap": Mock(
                            estimate_player_heading=Mock(return_value=0.0)
                        )
                    },
                ),
                patch("azur_cloud.observed_hud", return_value={"in_combat": False}),
                patch.object(
                    navigation,
                    "minimap_position",
                    return_value=(np.asarray([0, 0]), 15),
                ),
                patch.object(navigation, "climb", return_value=True) as shared_climb,
            ):
                self.assertIs(route.advance(client, "in flight", True), Result.MOVING)
            shared_climb.assert_called_once_with(
                client, navigation.FLIGHT_RECOVERY_CLIMBS[0]
            )

    def test_quest_entry_reports_B_during_connection(self):
        import azur_quests

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            manifest = (
                root / "AzurAssistant/AzurAssistant/assets/realtime/manifest.json"
            )
            manifest.parent.mkdir(parents=True)
            manifest.write_text("{}")
            event = {"stage": "quest", "screenshot": "marked.png"}
            with (
                patch("azur.quests.resources.source_root", return_value=root),
                patch(
                    "azur.session.connect",
                    side_effect=minimap_watch.MinimapSighting(event),
                ) as connect,
            ):
                report = azur_quests.main(["--directory", str(root), "--execute"])
            self.assertTrue(connect.call_args.kwargs["quest"])
            self.assertEqual(
                report,
                {"status": "paused", "reason": "minimap_sighting", "sighting": event},
            )

    def test_no_arrival_on_unverified_farm_landing(self):
        with (
            patch("azur_cloud.world", return_value=True),
            patch("azur.farm_combat.fighting", return_value=False),
            patch("azur.takeoff.mount_mode", return_value="flying"),
            patch.object(farm_tracking, "farm_takeoff", return_value=True),
            patch.object(farm_tracking, "climb", return_value=True),
            patch.object(
                farm_tracking, "fly_to_marker", return_value=Result.ABOVE_TARGET
            ),
            patch.object(farm_tracking, "land_for_farm", return_value=False),
            patch("azur_cloud.output"),
        ):
            self.assertIs(
                farm_tracking.fly_over_blockage(
                    Mock(), Mock(), {"id": "p", "x": 1, "y": 1}
                ),
                Result.LANDING_UNCONFIRMED,
            )

    def test_uncertain_flight_handoff_stops_before_map_or_site_actions(self):
        with (
            patch.object(farm_tracking, "leave_tracking"),
            patch.object(
                farm_tracking, "approach_tracked", return_value=Result.BLOCKED
            ),
            patch.object(
                farm_tracking,
                "fly_over_blockage",
                return_value=Result.LANDING_UNCONFIRMED,
            ),
            patch.object(farm, "farm_position", side_effect=AssertionError),
            patch.object(farm, "scan_site", side_effect=AssertionError),
        ):
            result = farm.visit(
                Mock(),
                Mock(),
                {"id": "p", "native_tracking": "浮蝶", "x": 1, "y": 1},
                Mock(),
                False,
            )
        self.assertEqual(
            result, {"status": "unresolved", "reason": "landing_unconfirmed"}
        )

    def test_B_on_last_frame_preempts_quest_interaction_and_movement(self):
        from threading import RLock

        protocol = SimpleNamespace(
            WM_KEYDOWN=256,
            WM_KEYUP=257,
            WM_LBUTTONDOWN=513,
            WM_LBUTTONUP=514,
            WM_RBUTTONDOWN=516,
            WM_RBUTTONUP=517,
        )
        for key in ("f", "w"):
            with (
                self.subTest(key=key),
                patch.dict(sys.modules, {"azp.cloud_protocol": protocol}),
            ):
                client = minimap_watch.MonitoredSession.__new__(
                    minimap_watch.MonitoredSession
                )
                client.bound = SimpleNamespace(hwnd=31)
                client.frame_lock = RLock()
                client.check = Mock()
                client.attack_check = None
                client.watch = Mock()
                client.raw = Mock()
                client.frame = Mock(
                    side_effect=minimap_watch.MinimapSighting({"stage": "quest"})
                )
                with self.assertRaises(minimap_watch.MinimapSighting):
                    client.post(31, 256, ord(key.upper()), 0)
                client.raw._post.assert_not_called()

    def test_single_B_frame_interrupts_climb_and_descent_with_task_specific_exit(self):
        from PIL import Image

        for watcher in (minimap_watch.MinimapWatch, minimap_watch.FarmWatch):
            for phase in ("climb", "descent"):
                with (
                    self.subTest(watcher=watcher.__name__, phase=phase),
                    tempfile.TemporaryDirectory() as tmp,
                    ExitStack() as stack,
                ):
                    client = Mock()
                    frame = Image.new("RGB", (100, 100))
                    detector = Mock()
                    detector.find.side_effect = [
                        None,
                        {
                            "source": "community_minimap_candidate",
                            "bbox": [2, 3, 9, 10],
                        },
                    ]
                    watch = watcher(Path(tmp), detector)
                    watch.identity = {"hwnd": 1, "pid": 2, "created": "bound"}

                    def capture():
                        watch.observe(frame, client.release, client.pause)
                        return frame

                    client.frame.side_effect = capture
                    stack.enter_context(
                        patch.dict(
                            sys.modules,
                            {
                                "azp.vision": Mock(
                                    check_hud_state=Mock(
                                        return_value={
                                            "in_world_hud": True,
                                            "is_flying": True,
                                            "in_combat": False,
                                            "loading": False,
                                            "confirm_dialog": False,
                                            "hazard_vignette": False,
                                        }
                                    )
                                )
                            },
                        )
                    )
                    stack.enter_context(
                        patch.object(minimap_watch, "world", return_value=True)
                    )
                    stack.enter_context(
                        patch.object(
                            minimap_watch,
                            "record",
                            return_value={"id": "test", "marked_image": "marked.png"},
                        )
                    )
                    close = stack.enter_context(
                        patch.object(
                            minimap_watch, "_close", return_value={"status": "closed"}
                        )
                    )
                    stack.enter_context(patch.object(minimap_watch, "output"))
                    stack.enter_context(
                        patch.object(flight, "flight_mode", return_value="flying")
                    )
                    with self.assertRaises(minimap_watch.MinimapSighting):
                        if phase == "climb":
                            flight.climb(client, 1)
                        else:
                            flight.land_on_foot(client)
                    client.release.assert_called_once()
                    client.click.assert_not_called()
                    client.key.assert_not_called()
                    self.assertEqual(close.call_count, int(watch.close_on_hit))
                    event = read(Path(tmp) / "state/azur/latest-sighting.json", {})
                    self.assertEqual(event["stage"], watch.stage)
                    self.assertTrue(stops(Path(tmp))[1].is_file())
