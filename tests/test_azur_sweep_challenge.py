import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from azur import sweep_challenge as ch
from azur.quests.completion import waypoint_observer
from azur.quests.boss_retreat import _clear
from azur.sweep import Survey, fly, guarded_fly, record_landings
from azur.session import Sighting


class ChallengeTests(unittest.TestCase):
    def test_safety_move_excludes_recent_and_unsafe_when_all_used(self):
        from azur.sweep import safe_reposition
        nodes = [dict(Name=n+"·星脉节点",ArrivalMapId=self.s.key,LandingX=x,LandingY=1000)
                 for n,x in zip("ABCD",[1000,2000,3000,4000])]
        self.s.add_challenge([3000,1000])
        self.atlas.map["Teleports"]=nodes
        self.s.plan.used_nodes.update(n["Name"] for n in nodes)
        with patch("azur_navigation.travel_to_node") as submit:
            safe_reposition(self.client,self.atlas,self.s,[1000,1000],[dict(node=n["Name"]) for n in nodes[:2]])
        submit.assert_called_once_with(self.client,self.atlas,nodes[3])
        self.assertFalse(self.client.survey_node_allowed(nodes[3]))

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "transit.json"
        self.s = Survey("100000", self.path.parent, [])
        self.ledger = {}
        self.client = Mock(survey_node_allowed=self.s.plan.allowed)
        self.client.quest_travel_observer = record_landings(self.s, waypoint_observer(self.path, self.ledger))
        self.atlas = SimpleNamespace(map={"Id": self.s.key})
        self.report = Mock()

    def test_map_filter_and_route_keep_cells(self):
        rows = [
            dict(t=7, sub=1, n=name, x=1200 + 1000 * i, y=1500)
            for i, name in enumerate(("解救奇波", "怪物宝箱挑战", "奇波群落", "管道连通"))
        ]
        rows.append(dict(rows[0], t=9))
        points = ch.challenge_locations(rows)
        self.assertEqual(len(points), 3)
        self.s.add_challenge(points[0])
        start, end = (620, 1500), (1800, 1500)
        via = self.s.route(start, end)
        self.assertTrue(via)
        self.assertTrue(all(_clear(a, b, self.s.hazards) for a, b in zip([start, *via], [*via, end])))
        self.assertTrue(self.s.unsafe(points[0]))
        self.assertEqual(self.s.total, int(self.s.open.sum()))
        self.assertFalse(
            self.s.plan.safe_node(
                dict(
                    Name="A",
                    ArrivalMapId=self.s.key,
                    LandingX=1200 + 55 * self.s.scale,
                    LandingY=1500,
                    ArrivalRadius=35,
                )
            )
        )

    def test_challenge_not_normal_quest_and_no_revive(self):
        with (
            patch.object(ch, "panel", return_value="挑战目标解数奇波0/1带奇波到安全处0/1重新挑战"),
            patch.object(
                ch,
                "observed_hud",
                return_value=dict(
                    loading=False,
                    confirm_dialog=False,
                    in_world_hud=True,
                    in_combat=False,
                    hazard_vignette=False,
                ),
            ),
            patch.object(ch, "words", return_value=[{"text": "复活"}]),
        ):
            self.assertTrue(ch.active(None))
            self.assertFalse(ch.playable(None))
            self.assertFalse(ch.clear_landing(None))
        with patch.object(ch, "panel", return_value="装备打造重新挑战"):
            self.assertFalse(ch.active(None))

    def test_guard_stops_descent_even_before_combat_flag(self):
        from PIL import Image, ImageDraw

        image = Image.new("RGB", (1280, 720))
        draw = ImageDraw.Draw(image)
        draw.rectangle((67, 290, 124, 292), fill=(82, 225, 240))
        self.assertTrue(ch.prompt_hint(image))
        guard = ch.ChallengeWatch(self.client, self.ledger)
        with patch.object(ch, "active", return_value=True):
            with self.assertRaises(ch.ChallengeEntered):
                guard(image)
        self.client.release.assert_called_once()
        self.client.key.assert_not_called()

    def test_sighting_has_priority_over_challenge_escape(self):
        with patch("azur.sweep.fly", side_effect=Sighting()), self.assertRaises(Sighting):
            guarded_fly(self.client, self.s, self.report, False, self.ledger)
        self.assertIsNone(self.client.survey_guard)
        self.client.frame.assert_not_called()

    def test_failed_height_probe_forces_panel_check_and_detaches_guard(self):
        with (
            patch("azur.sweep.fly", side_effect=RuntimeError("unsafe")),
            patch.object(ch, "active", return_value=True),
            self.assertRaises(ch.ChallengeEntered),
        ):
            guarded_fly(self.client, self.s, self.report, False, self.ledger)
        self.assertIsNone(self.client.survey_guard)
        self.client.key.assert_not_called()

    def test_reuse_retreat_location_without_selecting_another_waypoint(self):
        self.s.low = True
        landing = {"node": "A", "position": [3000, 1700]}
        with (
            patch("azur.sweep.Atlas", return_value=self.atlas),
            patch("azur.sweep.prepare_team") as prepare,
            patch("azur.sweep.Pilot"),
            patch("azur.sweep.field"),
            patch("azur.sweep.position", return_value=(landing["position"], 20)),
            patch("azur.sweep.patrol_travel") as travel,
        ):
            fly(self.client, self.s, self.report, escaped=landing)
        travel.assert_not_called()
        prepare.assert_called_once_with(self.client, self.atlas, landing, landing["position"], self.report)

    def test_pending_transfer_suppresses_nested_guard(self):
        guard = ch.ChallengeWatch(self.client, {"pending_quest_travel": {"node": "A"}})
        with patch.object(ch, "active") as active:
            guard(None, force=True)
        active.assert_not_called()

    def attempt(self, *, pending=False, clear=True, frozen=False):
        first = Mock()
        first.tobytes.return_value = b"one"
        self.client.frame.return_value.tobytes.return_value = b"one" if frozen else b"two"

        def jump(c, atlas, loc, allowed_node):
            node = dict(
                Name="A·星脉节点", ArrivalMapId=self.s.key, LandingX=2500, LandingY=2100, ArrivalRadius=30
            )
            self.s.plan.used_nodes.add(node["Name"])
            self.assertTrue(allowed_node(node))
            self.assertFalse(allowed_node(dict(node, LandingX=2010)))
            self.assertFalse(allowed_node(dict(node, ArrivalMapId="101000")))
            c.quest_travel_observer(node["Name"])
            if pending:
                raise RuntimeError("unverified")
            landed = [2500, 2100]
            c.quest_travel_observer(node["Name"], landed)
            return dict(node=node["Name"], position=landed)

        with (
            patch.object(ch, "playable", return_value=True),
            patch.object(ch, "position", return_value=([2000, 2100], 104)),
            patch.object(ch, "travel", side_effect=jump),
            patch.object(ch, "field", return_value=first),
            patch.object(ch, "clear_landing", return_value=clear),
            patch.object(ch.time, "sleep"),
        ):
            ch.escape(self.client, self.atlas, self.s, self.path, self.ledger, self.report)

    def test_direct_map_transfer_and_two_fresh_clear_frames(self):
        self.attempt()
        self.client.key.assert_called_once_with("m")
        self.assertEqual(len(self.ledger["challenge_exits"]), 1)
        self.assertTrue(self.s.unsafe([2000, 2100]))
        self.assertNotIn("pending_challenge_exit", self.ledger)
        self.assertEqual(self.s.samples, 0)

    def test_pending_submission_blocks_another_map_input(self):
        with self.assertRaisesRegex(RuntimeError, "unverified"):
            self.attempt(pending=True)
        receipt = json.loads(self.path.read_text("utf-8-sig"))
        self.assertIn("pending_quest_travel", receipt)
        self.assertIn("pending_challenge_exit", receipt)
        with self.assertRaisesRegex(RuntimeError, "Unresolved"):
            self.attempt()
        self.client.key.assert_called_once_with("m")

    def test_landing_alone_does_not_confirm_escape(self):
        with self.assertRaisesRegex(RuntimeError, "combat"):
            self.attempt(clear=False)
        self.assertIn("pending_challenge_exit", json.loads(self.path.read_text("utf-8-sig")))
        self.assertNotIn("challenge_exits", self.ledger)

    def test_frozen_landing_does_not_confirm_escape(self):
        with self.assertRaisesRegex(RuntimeError, "fresh"):
            self.attempt(frozen=True)
        self.assertIn("pending_challenge_exit", self.ledger)
