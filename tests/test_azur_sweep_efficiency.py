import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from azur.sweep import Survey, Pilot, TrialEnd, checkpoint, prepare_team, record_landings
from azur.sweep_plan import recent_failures, probe_reason
from azur.rare import Refresh


class EfficiencyTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.area = Survey("100000", self.root, [])
        self.scale = self.area.scale

    def test_reverse_or_restart_cannot_repeat_a_section(self):
        s = self.area
        key, a, b = s.plan.target([100, 400])
        s.append(dict(event="strip_start", section=key, xy=a, target=b))
        self.assertNotEqual(s.plan.target(b)[0], key)
        loaded = Survey("100000", self.root, [])
        self.assertNotEqual(loaded.plan.target(b)[0], key)
        self.assertEqual(loaded.total, int(loaded.open.sum()))
        loaded.append(dict(event="strip_pass_end", xy=a))
        self.assertFalse(loaded.plan.claimed)

    def test_failed_neighbourhood_does_not_change_coverage(self):
        s = self.area
        _, a, _ = s.plan.target([300, 200])
        for _ in range(2):
            s.plan.remember(dict(event="strip_end", gain=0, xy=a))
        import math

        self.assertGreaterEqual(math.dist(a, s.plan.target(a)[1]) / self.scale, 110)
        self.assertEqual(s.total, int(s.open.sum()))

    def test_short_flight_and_used_or_bad_nodes_never_teleport(self):
        start = [500, 1000]
        near = [start[0] + 100 * self.scale, 1000]
        far = [start[0] + 700 * self.scale, 1000]

        def node(x):
            return dict(Name="node", LandingX=x, LandingY=1000, ArrivalMapId="100000")

        plan = self.area.plan
        self.assertIsNone(plan.transfer(start, near, [node(near[0])]))
        self.assertIsNone(plan.transfer(start, far, [node(near[0])]))
        self.assertIsNotNone(plan.transfer(start, far, [node(far[0])]))
        plan.bad_landings.add("node")
        self.assertIsNone(plan.transfer(start, far, [node(far[0])]))
        plan.bad_landings.clear()
        plan.remember(dict(event="landing_used", node="node"))
        self.assertIsNone(plan.transfer(start, far, [node(far[0])]))

    def test_mandatory_transfer_keeps_both_ledger_and_plan(self):
        from azur_navigation import travel

        s = self.area
        record = Mock()
        update = record_landings(s, record)
        update("A")
        self.assertFalse(s.plan.used_nodes)
        update("A", [120, 120])
        self.assertEqual(record.call_count, 2)
        self.assertEqual(Survey(s.key, self.root, []).plan.used_nodes, {"A"})
        client = SimpleNamespace(survey_node_allowed=s.plan.allowed)
        s.plan.bad_landings.add("B")
        nodes = [
            dict(Name=n, ArrivalMapId=s.key, LandingX=100 + i, LandingY=120)
            for i, n in enumerate(("A", "B", "C"))
        ]
        atlas = SimpleNamespace(map={"Id": s.key, "Teleports": nodes})
        with patch("azur_navigation.travel_to_node") as submit:
            travel(client, atlas, [100, 120])
        submit.assert_called_once_with(client, atlas, nodes[2])

    def test_failed_landing_does_not_create_a_receipt(self):
        update = record_landings(self.area, Mock(side_effect=RuntimeError("not submitted")))
        with self.assertRaises(RuntimeError):
            update("A", [100, 200])
        self.assertFalse(self.area.plan.used_nodes)

    def test_last_gaps_keep_their_hover_targets_across_restart(self):
        s = self.area

        def sparse(area):
            area.scope = "reviewed_perimeter_plus_margin"
            area.open[:] = False
            area.open[30, 30] = area.open[80, 80] = True

        sparse(s)
        section, entry, end = s.plan.target([100, 100])
        self.assertEqual(entry, end)
        s.append(dict(event="strip_start", section=section, entry=entry, xy=entry))
        resumed = Survey(s.key, self.root, [])
        sparse(resumed)
        self.assertNotEqual(resumed.plan.target(entry)[0], section)
        self.assertEqual(int(resumed.open.sum()), 2)

    def test_only_abandon_a_dry_section_after_three_failed_measurements(self):
        s = self.area
        start = dict(event="strip_start", section=[0, 1])
        miss = dict(event="height_check", stable_pairs=1, xy=[500, 500])
        s.ingest(start)
        for _ in range(2):
            s.ingest(miss)
        self.assertFalse(s.plan.stalled())
        s.ingest(dict(miss, stable_pairs=2))
        self.assertFalse(s.plan.stalled())
        for _ in range(3):
            s.ingest(miss)
        self.assertTrue(s.plan.stalled())
        s.ingest(dict(start, section=[0, 2]))
        self.assertFalse(s.plan.stalled())
        s.ingest(
            {
                "event": "sample",
                "map": s.key,
                "from": 1,
                "to": 2,
                "flying": True,
                "xy": [500, 500],
                "inliers": 17,
            }
        )
        for _ in range(3):
            s.ingest(miss)
        self.assertFalse(s.plan.stalled())

    def test_controlled_end_is_not_a_failed_landing(self):
        reuse = dict(phase="team_reused", map="100000", node="A", maps={"100000": dict(remaining=50)})
        complete = dict(reuse, phase="trial_stopped")
        stuck = dict(reuse, phase="alternate_landing")
        self.assertFalse(recent_failures([reuse, complete, dict(reuse, phase="locating"), reuse, stuck]))
        self.assertEqual(recent_failures([reuse, stuck, reuse, stuck]), {("100000", "A")})

    def test_low_gain_arrivals_count_on_the_right_map(self):
        def event(phase, remaining):
            return dict(phase=phase, map="100000", node="A", maps={"100000": dict(remaining=remaining)})

        rows = [event("formation", 150), event("alternate_landing", 150)]
        self.assertFalse(recent_failures(rows))
        rows.extend([event("formation", 150), event("partial", 148)])
        self.assertEqual(recent_failures(rows), {("100000", "A")})

    def test_calibration_trigger_never_grants_coverage(self):
        s = self.area
        p = [1200, 1200]
        self.assertEqual(probe_reason(s, p, None, 0), "measure")
        self.assertEqual(probe_reason(s, p, [1230, 1200], 1), "same_site")
        self.assertEqual(probe_reason(s, p, [1320, 1200], 0), "same_site")
        at_80m = [p[0] + 80 * s.scale, p[1]]
        self.assertEqual(probe_reason(s, p, at_80m, 0), "measure")
        self.assertEqual(probe_reason(s, p, at_80m, 1), "same_site")
        self.assertEqual(probe_reason(s, p, [p[0] + 106 * s.scale, p[1]], 1), "measure")
        s.open[:] = False
        self.assertEqual(probe_reason(s, p, None, 0), "covered")
        self.assertEqual(s.samples, 0)

    def test_stale_proof_not_credited_even_after_skip(self):
        s = self.area
        s.low = True
        pilot = Pilot(Mock(), Mock(), s, Mock(), [1200, 1200], Mock())
        pilot.surface = dict(at=time.monotonic() - 13, xy=pilot.loc, stable_pairs=2)
        pilot.record_switch({"xy": pilot.loc, "event": "sample"})
        self.assertEqual(s.samples, 0)
        self.assertIn("height_unverified", s.track.read_text("utf8"))

    def test_failed_ground_check_does_not_trigger_an_automatic_ascent(self):
        pilot = Pilot(Mock(), Mock(), self.area, Mock(), [1200, 1200], Mock())
        pilot.fix = Mock(return_value=10)
        with (
            patch(
                "azur.sweep_height.probe", return_value=(Mock(), dict(event="height_check", stable_pairs=0))
            ),
            patch("azur.flight.climb") as climb,
        ):
            pilot.level()
            climb.assert_not_called()
        self.assertIsNone(pilot.surface_proof())

    def test_short_clearance_follows_only_confirmed_surface(self):
        pilot = Pilot(Mock(), Mock(), self.area, Mock(), [1200, 1200], Mock())
        pilot.fix = Mock(return_value=10)
        with (
            patch(
                "azur.sweep_height.probe", return_value=(Mock(), dict(event="height_check", stable_pairs=2))
            ),
            patch("azur.flight.climb", return_value=True) as climb,
        ):
            pilot.level()
            climb.assert_called_once_with(pilot.client, 0.6)
        self.assertIsNotNone(pilot.surface_proof())

    def test_changed_session_or_portrait_invalidates_reuse(self):
        import numpy as np

        client = Mock(window=SimpleNamespace(hwnd=1, pid=3))
        team = Refresh.__new__(Refresh)
        team.client = client
        team.owner = (1, 3)
        team.team = {0: "a", 1: "b"}
        team.read_hud = lambda im: (90, 150, 0)
        client.frame.return_value.convert.return_value = np.zeros((120, 220, 3), dtype=np.uint8)
        mod = Mock()
        with (
            patch("azur.rare.ok_module", return_value=mod),
            patch("azur.takeoff.mount_mode", return_value="flying"),
            patch("azur.rare.time.sleep"),
        ):
            mod.portrait_score.return_value = 0.93
            self.assertTrue(team.same_team(client))
            mod.portrait_score.return_value = 0.5
            self.assertFalse(team.same_team(client))
            client.window.pid = 4
            self.assertFalse(team.same_team(client))
        self.assertFalse(team.same_team(Mock()))

    def test_verified_airborne_transfer_skips_team_menu(self):
        c = Mock()
        cached = c.survey_team
        cached.same_team.return_value = True
        with (
            patch("azur.sweep.field"),
            patch("azur.takeoff.mount_mode", return_value="flying"),
            patch("azur.rare.Refresh") as init,
        ):
            self.assertIs(
                prepare_team(c, SimpleNamespace(map={"Id": "100000"}), None, [0, 0], Mock()), cached
            )
        init.assert_not_called()
        cached.ensure_flight.assert_not_called()
        cached.flight_sample.assert_called_once()

    def test_expired_trial_releases_inputs(self):
        c = Mock(survey_deadline=0)
        with self.assertRaises(TrialEnd):
            checkpoint(c)
        c.release.assert_called_once()

    def test_failed_pairs_stop_before_impossible_last_attempt(self):
        from azur.sweep_height import probe

        c = Mock()
        with (
            patch("azur.sweep_height.mount_mode", return_value="flying"),
            patch("azur.sweep_height.time.sleep"),
            patch("azur.sweep_height.time.monotonic", side_effect=range(0, 200, 5)),
        ):
            _, event = probe(c, attempts=4)
        self.assertEqual(event["stable_pairs"], 0)
        self.assertEqual(event["probes"], 3)
        self.assertEqual(c.backend.key_down.call_count, 3)
