"""Offline regressions for the cloud observations that blocked real task handoffs."""

import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import azur_navigation as nav
import azur_quests as quests
from azur import daily_tasks, farm_tracking


class LiveRepairTests(unittest.TestCase):
    def test_only_verified_species_tracking_is_cancelled(self):
        for selected in (None, ("幻蝶", "取消追踪", (1640, 982))):
            with self.subTest(selected=selected):
                client = Mock()
                with (
                    patch.object(farm_tracking, "drawer", return_value=selected),
                    patch.object(farm_tracking, "leave_tracking") as leave,
                    patch.object(nav, "open_map", return_value="player") as reopen,
                ):
                    result = nav.player_map_after_tracking(client, "map")
                    self.assertEqual(result, "player" if selected else "map")
                    self.assertEqual(leave.called, bool(selected))
                    self.assertEqual(reopen.called, bool(selected))
                    if selected:
                        client.click.assert_called_once_with(selected[2])
                    else:
                        client.click.assert_not_called()

    def test_collection_can_be_the_second_reward_section(self):
        top = [
            {"text": "~收获物品~", "score": 0.98},
            {"text": "耕作小屋", "score": 0.98},
        ]
        with patch.object(
            daily_tasks,
            "words",
            side_effect=[top, [{"text": "家园采集", "score": 0.94}]],
        ):
            self.assertTrue(daily_tasks.harvest_receipt("screen", "building"))
        with patch.object(daily_tasks, "words", return_value=top):
            self.assertFalse(daily_tasks.harvest_receipt("screen", "ranch"))

    def test_empty_exp_badge_requires_a_verified_station_and_blank_parchment(self):
        from PIL import Image

        for color, want in (
            ((218, 212, 202), "empty"),
            ((210, 174, 125), "available"),
            ((0, 0, 0), "unknown"),
        ):
            with (
                self.subTest(color=color),
                patch.object(
                    daily_tasks, "building_collect_target", return_value=(92, 892)
                ),
            ):
                self.assertEqual(
                    daily_tasks.building_yield_state(
                        Image.new("RGB", (1280, 720), color)
                    )[0],
                    want,
                )
        with patch.object(daily_tasks, "building_collect_target", return_value=None):
            self.assertEqual(
                daily_tasks.building_yield_state("wrong panel"), ("unknown", None)
            )

    def test_anonymous_bar_requires_a_nearby_fresh_native_target(self):
        from azur.farm_combat import target_for_bar

        site = {"id": "p", "species": ["浮蝶"], "bosses": []}
        client = SimpleNamespace(farm_enemy=None, farm_hud_fix=("浮蝶", 38, 90))
        with patch("azur.farm_combat.time.monotonic", return_value=100):
            self.assertIsNone(target_for_bar(client, site))
            client.farm_hud_fix = ("浮蝶", 8, 98)
            self.assertEqual(target_for_bar(client, site).name, "浮蝶")
            self.assertIsNone(
                target_for_bar(client, {**site, "bosses": [{"name": "森彩灵蝶"}]})
            )
            client.farm_hud_fix = ("浮蝶", 8, 79)
            self.assertIsNone(target_for_bar(client, site))

    def test_missing_gallery_portrait_searches_other_regions(self):
        from azur import farm_tracking as tr

        c = Mock()
        with (
            patch.object(tr, "pet_file"),
            patch.object(tr, "map_title", return_value=False),
            patch.object(
                tr, "region_panel", return_value=("page1", {"region": "雾叶密林"})
            ),
            patch.object(tr, "find_avatar", return_value=None) as find,
            patch.object(
                tr,
                "next_region",
                side_effect=[
                    ("page2", {"region": "狼嚎平原"}),
                    ("page1", {"region": "雾叶密林"}),
                ],
            ),
        ):
            res = tr.select_species(c, Mock(), "怯影之翼")
        self.assertEqual(res["regions_checked"], ["雾叶密林", "狼嚎平原"])
        self.assertEqual(find.call_count, 2)
        self.assertEqual(res["status"], "portrait_not_found")

    def test_blocked_terrain_map_is_closed_before_farm_flight(self):
        from azur import farm_tracking as tr

        c = Mock()
        c.frame.return_value = "terrain map"
        with (
            patch("azur_cloud.world", side_effect=lambda im: im == "field"),
            patch.object(tr, "map_title", return_value=True),
            patch("azur_cloud.field", return_value="field") as close,
            patch("azur.takeoff.mount_mode", return_value="on_foot"),
            patch("azur.farm_combat.fighting", return_value=False),
            patch.object(tr, "farm_takeoff", return_value=False) as takeoff,
        ):
            self.assertEqual(
                tr.fly_over_blockage(c, Mock(), {"id": "p"}),
                nav.NavigationResult.BLOCKED,
            )
        close.assert_called_once_with(c)
        takeoff.assert_called_once_with(c, "field")

    def test_native_combat_refusal_is_not_a_missing_journal(self):
        from azur.quests.panel import open_quest_journal, QuestNavigationBlocked

        client = Mock()
        with (
            patch("azur.quests.panel.time.sleep"),
            patch("azur.quests.panel.combat_rejects_journal", return_value=True),
            self.assertRaisesRegex(QuestNavigationBlocked, "战斗中无法查看任务"),
        ):
            open_quest_journal(client)
        client.key.assert_called_once_with("j")
        client.backend.hold_keys.assert_not_called()

    def test_range_geometry_only_selects_a_node_agreed_by_possible_targets(self):
        from azur.quests.navigation import waypoint_from_field_ranges

        atlas = SimpleNamespace(
            map={
                "Id": "m",
                "Width": 8192,
                "Height": 8192,
                "Teleports": [
                    {
                        "Id": "east",
                        "ArrivalMapId": "m",
                        "Name": "东·星脉节点",
                        "LandingX": 6200,
                        "LandingY": 4290,
                    },
                    {
                        "Id": "west",
                        "ArrivalMapId": "m",
                        "Name": "西·星脉节点",
                        "LandingX": 900,
                        "LandingY": 4000,
                    },
                ],
            }
        )
        fixes = [
            {"xy": [3195.3, 6311.7], "meters": 944},
            {"xy": [2459.4, 2479.9], "meters": 1077},
        ]
        self.assertIsNone(waypoint_from_field_ranges(atlas, fixes[:1], 3.9))
        self.assertEqual(waypoint_from_field_ranges(atlas, fixes, 3.9)["Id"], "east")
        self.assertIsNone(
            waypoint_from_field_ranges(
                atlas, fixes + [{"xy": [2878, 3547], "meters": 1234}], 3.9
            )
        )
        self.assertIsNone(
            waypoint_from_field_ranges(
                atlas, [fixes[0], {"xy": [3197, 6312], "meters": 943}], 3.9
            )
        )

    def test_failed_ground_confirmation_stops_after_one_native_dismount(self):
        from azur import flight
        from azur_cloud import ScreenTimeout

        c = Mock()
        with (
            patch.object(flight, "flight_mode", return_value="flying"),
            patch.object(flight, "descend"),
            patch.object(flight.time, "sleep"),
            patch("azur_flight_height.stationary_terrain_patches", return_value=False),
            patch("azur_flight_height.terrain_response", return_value=None),
            patch.object(
                flight, "dismount", side_effect=ScreenTimeout("not on foot")
            ) as leave,
        ):
            self.assertFalse(flight.land_on_foot(c))
        leave.assert_called_once_with(c)
        c.click.assert_not_called()

    def test_near_escort_landing_finishes_when_marker_leaves_view(self):
        from azur.quests.navigation import finish_quest_landing

        c = Mock(quest_landing_due=True)
        with (
            patch(
                "azur.flight.flight_mode",
                side_effect=["flying", "flying", "grounded_mount", "on_foot"],
            ),
            patch(
                "azur.quests.navigation.descend_at_quest", return_value="descended"
            ) as descend,
            patch("azur.quests.navigation.dismount") as leave,
        ):
            self.assertTrue(finish_quest_landing(c, {}, ("quest", "escort")))
        self.assertFalse(c.quest_landing_due)
        self.assertEqual(descend.call_count, 2)
        leave.assert_called_once_with(c)
        c.click.assert_not_called()

    def test_unknown_mode_does_not_complete_near_escort_landing(self):
        from azur.quests.navigation import finish_quest_landing

        c = Mock(quest_landing_due=True)
        with patch("azur.flight.flight_mode", return_value="unknown"):
            self.assertFalse(finish_quest_landing(c, {}, ("quest", "escort")))
        self.assertTrue(c.quest_landing_due)
        c.key.assert_not_called()

    def test_bat_plate_requires_two_legible_reads_attached_to_one_level(self):
        from PIL import Image
        from azur.farm_vision import reread_bat_plates

        rows = [
            {
                "text": "Lv.31",
                "score": 0.98,
                "center": (320, 211),
                "box": (300, 201, 340, 222),
            },
            {
                "text": "小夜",
                "score": 0.99,
                "center": (323, 237),
                "box": (306, 228, 340, 246),
            },
        ]
        for readings, expected in (
            (("小夜蟠", "小夜螺"), "小夜蝠"),
            (("小夜", "小夜"), None),
            (("小夜蟠", "影蝠"), None),
        ):
            with self.subTest(readings=readings):
                batches = []
                for factor, text in zip((2.5, 4), readings):
                    polygon = [
                        [x * factor, y * factor]
                        for x, y in ((85, 9), (128, 9), (128, 27), (85, 27))
                    ]
                    batches.append(([(polygon, text, 0.94)], None))
                engine = SimpleNamespace(
                    get_ocr=lambda: Mock(side_effect=lambda _: batches.pop(0))
                )
                with patch.dict(sys.modules, {"azp.ocr_engine": engine}):
                    hits = reread_bat_plates(Image.new("RGB", (1280, 720)), rows)
                if expected:
                    self.assertEqual(
                        [(r["text"], r["paired_level"]) for r in hits], [(expected, 31)]
                    )
                else:
                    self.assertEqual(hits, [])

    def test_retracking_does_not_substitute_a_different_quest(self):
        from azur.quests.panel import requested_escort_entry

        rows = [("吵闹的邻居", (128, 220))]
        with self.assertRaisesRegex(RuntimeError, "could not be uniquely selected"):
            requested_escort_entry(rows, "沿着飞翔的轨迹")
        target = ("沿着飞翔的轨迹", (120, 340))
        self.assertEqual(requested_escort_entry([*rows, target], target[0]), target)
        with self.assertRaises(RuntimeError):
            requested_escort_entry([target, target], target[0])

    def test_renewed_review_never_launders_uncertain_submission(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            old = root / "old.png"
            old.touch()
            pending = {
                "quest": "森林也需要护理",
                "reason": "unconfirmed interaction",
                "token": "old",
                "screenshot": str(old),
                "safe_navigation_retry": False,
                "safe_to_defer": False,
                "pid": 1,
            }
            client = Mock(window=SimpleNamespace(hwnd=9, pid=2))
            state = {"pending_visual_review": pending}
            hud = {
                k: False
                for k in ("loading", "in_combat", "hazard_vignette", "confirm_dialog")
            }
            with (
                patch("azur_cloud.world", return_value=True),
                patch("azur_cloud.observed_hud", return_value=hud),
                patch("azur.state.frame_file"),
            ):
                got = quests.refresh_visual_review(client, root, state)
            self.assertFalse(got["safe_navigation_retry"])
            self.assertFalse(got["safe_to_defer"])
            self.assertEqual(got["pid"], 2)
            self.assertNotEqual(got["token"], "old")
            self.assertEqual(state["visual_review_history"][0]["screenshot"], str(old))
            client.key.assert_not_called()
