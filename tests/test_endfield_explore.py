import datetime as dt
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import endfield_explore as ex
import endfield_cloud as cli
from endfield_explore_cloud import View, cloud_seconds, position, allowed_failure
from endfield_atlas import Target, normalize, project, relations, kind_of
from endfield_extras import explore_prompt
from runner import atomic_json


def target(k="宝箱", uid="one", **extra):
    return Target("WL_10", uid, k, (24, 52), 8.5, -1, "Wuling_Base", **extra)


def frame(prompts=(), result="", dialog="", **kwargs):
    return View(True, False, list(prompts), result, dialog, {}, **kwargs)


class Sim:
    def __init__(self, folder):
        self.folder = folder
        self.actions = []
        self.counter = 0
        self.view = frame(["开启储藏箱"])
        self.response = frame(result="获得道具")
        self.moved = True
        self.near = True

    def save(self, name):
        self.counter += 1
        path = self.folder / (str(self.counter) + name + ".png")
        path.write_bytes(path.name.encode())
        return path

    def walk(self, p, steps):
        self.actions.append("move")
        return self.moved

    def inspect(self, p):
        return self.view

    def chest_side(self, p, view):
        return view

    def final_approach(self, p, view):
        return view

    def arrived(self, p, view):
        return self.near

    def interact(self, p, v):
        self.actions.append("interact")
        if isinstance(self.response, Exception):
            raise self.response
        return self.response

    def assistance(self, p):
        self.actions.append("review")

    def turn_and_scan(self, p):
        return self.view


class Maps(unittest.TestCase):
    def test_real_tier_only_for_matching_origin(self):
        from endfield_explore_cloud import route_origin, navigation_params, movement_overrides

        zone = "Wuling_Base"
        tier = "Wuling_L2"
        live = dict(status=0, mapName=tier, x=12, y=13)
        planes = {tier: (2, 3, 1, 8)}
        self.assertEqual(route_origin(zone, (27, 21), live, planes), (tier, [12, 13]))
        self.assertEqual(route_origin(zone, (26, 21), live, planes), (zone, [26, 21]))
        self.assertFalse(navigation_params(zone, [])["zip"])
        override = movement_overrides({})
        self.assertEqual(override["MapNavigatorObstacleDevice"]["next"], [])
        self.assertFalse(override["__MapNavigatorObstacleDevice_Interact"]["enabled"])

    def test_stand_only_on_one_walkable_surface(self):
        from endfield_explore_cloud import stand_height, nearby_stands

        point = target()
        deck = {"on_surface": True, "thin": False, "height": 8}

        def probe(*decks):
            return stand_height({"ok": True, "decks": list(decks)}, point)

        self.assertEqual(probe(deck), 8)
        for other in (dict(thin=True), dict(on_surface=False), dict(height=1), dict(height=10)):
            self.assertIsNone(probe({**deck, **other}))
        self.assertIsNone(probe(deck, dict(deck, height=7)))
        candidates = list(nearby_stands(point, (20, 52)))
        self.assertEqual(candidates[:2], [point.xy, (22.35, 52)])
        self.assertEqual(len(set(candidates)), 9)

    def test_replan_from_walkable_near_side(self):
        from endfield_explore_cloud import Cloud
        from unittest.mock import Mock

        point = target()
        game = Cloud.__new__(Cloud)
        game.event = Mock()
        game.preview = Mock()
        game.observe = Mock()
        game.observe.side_effect = [
            {"ok": True, "zones": [dict(name="map02base", zone_id=2, is_tier=False)]},
            {"ok": True, "decks": []},
            {"ok": True, "decks": [dict(on_surface=True, thin=False, height=8)]},
        ]
        game.answer = {"diagnostics": [{"planned_points": [[22.35, 52, 8]]}]}
        game.preview.return_value = 20
        path, length = Cloud.stand_route(game, point, ex.plan_route(point)[0][1][0], (4, 52))
        self.assertEqual(path[0]["target"], [22.35, 52])
        self.assertEqual(path[0]["target_deck_y"], 8)
        self.assertEqual(length, 20)
        self.assertEqual(game.route_query["zone_id"], 2)

    def test_final_step_needs_flat_direct_corridor(self):
        from endfield_explore_cloud import flat_approach

        def valid(path, **kwargs):
            return flat_approach(
                dict(ok=True, diagnostics=[dict(planned_points=path)], **kwargs), (21, 52), (24, 52), 8.5
            )

        start, end = [21, 52, 8], [24, 52, 8]
        self.assertTrue(valid([start, end]))
        self.assertFalse(valid([start, end], rope_segments=[1]))
        for path in (
            [start, [22, 54, 8], end],
            [start, [24, 52, 12]],
            [start, [24, 52, None]],
            [],
            [start, [22, 52, 8]],
        ):
            self.assertFalse(valid(path))

    def test_final_step_stops_for_prompt_drift_or_no_progress(self):
        from endfield_explore_cloud import Cloud
        from unittest.mock import Mock

        point = target()
        game = Mock()
        game.atlas.planes = {point.zone: (1, 0, 1, 0)}

        def scene(x, **kw):
            v = frame(**kw)
            v.location = dict(status=0, mapName=point.zone, x=x, y=52, camRot=90)
            return v

        game.preview.return_value = 3
        game.answer = dict(ok=True, diagnostics=[dict(planned_points=[[21, 52, 8], [24, 52, 8]])])
        for second in (
            scene(21, prompts=["打开"]),
            scene(21, dialog="接取任务"),
            scene(22),
            scene(21, puzzle=True),
        ):
            game.inspect.return_value = second
            self.assertIs(Cloud.final_approach(game, point, scene(21)), second)
            game.take_step.assert_not_called()
        game.inspect.return_value = scene(21)
        game.take_step.return_value = scene(21)
        Cloud.final_approach(game, point, scene(21))
        game.take_step.assert_called_once()
        self.assertEqual(game.take_step.call_args.args[1][0], "W")

    def test_complete_requires_each_floor_and_each_counter(self):
        from dataclasses import replace

        rows = [target(), target("塔晶", "two")]
        after = {"zone": rows[0].zone, "area_confirmed": True, "progress": ["储藏箱1/1"]}
        survey = {"after": after}
        self.assertFalse(ex.complete_counters(rows, survey))
        after["progress"].append("塔晶1/1")
        self.assertTrue(ex.complete_counters(rows, survey))
        rows.append(replace(target("醚质", "three"), zone="upper"))
        self.assertFalse(ex.complete_counters(rows, survey))
        upper = dict(after, zone="upper", progress=["醚质2/2"])
        survey["zones"] = {"upper": upper}
        self.assertFalse(ex.complete_counters(rows, survey))
        upper["progress"] = ["醚质1/1"]
        self.assertTrue(ex.complete_counters(rows, survey))
        upper["area_confirmed"] = False
        self.assertFalse(ex.complete_counters(rows, survey))

    def test_airborne_item_must_match_same_floor(self):
        from endfield_explore_cloud import pickup_floor

        p = target("塔晶")

        def route(x, y, h):
            return {"ok": True, "diagnostics": [{"planned_points": [[x, y, h]]}]}

        self.assertTrue(pickup_floor(route(24, 52, 5.5), p))
        self.assertFalse(pickup_floor(route(24, 52, -8), p))
        self.assertFalse(pickup_floor(route(24, 52, 12), p))
        self.assertFalse(pickup_floor(route(32, 52, 8.5), p))
        self.assertFalse(pickup_floor({"ok": True}, p))

    def test_island_and_motion(self):
        from endfield_explore_cloud import stagnant_minimap
        import numpy as np

        island = Target(
            "WL_4",
            "a",
            "传送点",
            (0, 0),
            0,
            0,
            "Wuling_Base",
            entry="SceneEnterWorldWulingMarkerStoneLakeIslet",
        )
        shore = Target("WL_4", "b", "传送点", (350, 0), 0, 0, "Wuling_Base", entry="go")
        p = Target("WL_4", "c", "宝箱", (135, 0), 0, 0, "Wuling_Base")
        self.assertEqual(ex.route_anchors(p, [island, shore]), [shore])
        image = np.zeros((180, 180, 3), dtype=np.uint8)
        samples = []
        for i in range(8):
            image[100:113, 100:113] = i * 24
            self.assertEqual(stagnant_minimap(samples, image), i == 7)
        for i in range(1, 10):
            image[:] = i * 24
            self.assertFalse(stagnant_minimap(samples, image))

    def test_axes_height_separate(self):
        row = normalize(["123", -4, 6, 17, 2, "aurylene"])
        self.assertEqual(project(row[1], (2, 2, 1, -3), (1, 4, 2, 4)), (6, 6))
        self.assertEqual(row[2:4], (17, 2))

    def test_bad_marker(self):
        for name in ("../x", "a/b"):
            with self.assertRaises(ValueError):
                normalize([name, 1, 2, 3, 0, "aurylene"])
        with self.assertRaises(ValueError):
            project([1, 2], (1, 0, 1, 0), (1, 0, 1, 0))

    def test_base_and_tier(self):
        planes = {"Wuling_Base": (1, 0, 1, 0), "Wuling_L10_1": (1, 100, 1, 300)}
        loc = {"status": 0, "mapName": "Wuling_L10_1", "x": 10, "y": 2}
        self.assertEqual(position(loc, planes), ("Wuling_Base", (110, 302)))
        self.assertIsNone(position(dict(loc, status=3), planes))
        self.assertIsNone(position(dict(loc, mapName="Unknown"), planes))

    def test_types(self):
        for name in ("gather", "regular_ore", "protocol_space", "mission", "wood"):
            self.assertIsNone(kind_of(name, {}))
        self.assertEqual(kind_of("talosite", {}), "塔晶")
        self.assertEqual(kind_of("x", {"x": {"category": {"sub": "archives"}}}), "情报档案")

    def test_path_shapes(self):
        with tempfile.TemporaryDirectory() as temp:
            file = Path(temp) / "data.json"
            atomic_json(
                file,
                [
                    ["u", "a", [], [[3, 4]]],
                    ["r", "b", "c"],
                    ["b", "b", [], [], [[0, [[0, 1]]], [1, [[1, 2]], [2, 3]], [2, [[[3, 4]]]]]],
                ],
            )
            routes, keys, links = relations(file)
            self.assertEqual(routes["b"], [[0, 1], [2, 3], [1, 2], [2, 3], [3, 4]])
            self.assertEqual(links, {"b": "c"})
            self.assertEqual(keys["a"], [[3, 4]])

    def test_butterfly_includes_height_and_branch_returns(self):
        segments = [[0, [0, 9, 1], [3, 9, 2]], [1, [3, 9, 2], [5, 7, 2]], [1, [3, 9, 2], [6, 8, 3]]]
        with tempfile.TemporaryDirectory() as temp:
            file = Path(temp) / "data.json"
            atomic_json(file, [["b", "b", [], [], [], ["map", segments, []]]])
            self.assertEqual(relations(file)[0]["b"], [(0, 9, 1), (3, 9, 2), (5, 7, 2), (3, 9, 2), (6, 8, 3)])
        guide = target("引路蝴蝶", "g", path=((26, 53), (32, 54)), decks=(9, 8))
        self.assertEqual([s["target_deck_y"] for s in ex.plan_route(guide)[0][1]], [8.5, 9, 8])

    def test_navmesh_height_and_keys(self):
        steps = ex.plan_route(target(unlock=((4, 5), (8, 9))))
        self.assertEqual(steps[0][1][-1]["target_deck_y"], 8.5)
        self.assertEqual(len(steps[0][1]), 3)
        with self.assertRaises(ValueError):
            ex.plan_route(target(), target("传送点"))


class Safety(unittest.TestCase):
    def test_crystal_requires_two_clear_views_after_turn(self):
        from endfield_explore_cloud import Cloud
        from unittest.mock import Mock

        game = Mock()
        point = target("塔晶")
        visible = frame(["收集"])
        game.arrived.return_value = True
        game.collectible_crystal.side_effect = [False, False, True, True]
        game.turn_and_scan.return_value = game.inspect.return_value = visible
        self.assertIs(Cloud.reveal_crystal(game, point, visible), visible)
        self.assertEqual(game.turn_and_scan.call_count, 2)
        game.inspect.assert_called_once_with(point)
        game.send_once.assert_not_called()
        game.turn_and_scan.reset_mock()
        other = frame(["收集", "使用"])
        self.assertIs(Cloud.reveal_crystal(game, point, other), other)
        game.turn_and_scan.assert_not_called()

    def test_indoor_location_alone_cannot_confirm_teleport(self):
        from unittest.mock import Mock
        from endfield_explore_cloud import Cloud

        g = Mock()
        g.atlas.names = {"WL_16": "遂明"}
        t = Target("WL_16", "a", "传送点", (233, 210), 0, 0, "IndieDg016Base", entry="ExploreIndoorAnchor")
        g.task.return_value = True
        g.inspect.return_value = View(False, False, [], "", "远程传输", {})
        good = ["//遂明", "协议传送点遂明", "传送"]
        g.observe.side_effect = [good, ["//遂明", "协议传送点遂明", "追踪"]]
        self.assertFalse(Cloud.indoor(g, t))
        self.assertEqual(g.task.call_args.args[0], "ExploreIndoorAnchor")
        spec = g.task.call_args.args[1]["ExploreIndoorAnchor"]
        self.assertNotIn("state", spec["custom_recognition_param"])
        self.assertEqual(spec["next"], [])
        g.observe.side_effect = [good, good]
        self.assertTrue(Cloud.indoor(g, t))
        self.assertEqual(g.task.call_args.args[0], "__ScenePrivateMapTeleportConfirm")

    def test_recover_only_matching_map_and_teleport(self):
        from endfield_explore_cloud import teleport_panel

        panel = View(False, False, [], "", "协议源石对物质进行空间性质的远程传输", {})
        names = ["枢纽区", "首墩"]
        good = ["四号谷地/枢纽区", "协议传送点枢纽区", "传送"]
        self.assertTrue(teleport_panel(panel, good, names))
        panel.dialog += "待建设区"
        self.assertTrue(teleport_panel(panel, good, names))
        self.assertTrue(panel.cost)
        for i, text in enumerate(("首墩", "其他设施枢纽区", "追踪")):
            fields = good.copy()
            fields[i] = text
            self.assertFalse(teleport_panel(panel, fields, names))
        panel.dialog += "购买"
        self.assertFalse(teleport_panel(panel, good, names))

    def test_vertical_jump_only_for_stable_orb_at_the_marker(self):
        from endfield_explore_cloud import vertical_orb

        p = target("醚质")
        v = frame()
        v.location = {"status": 0, "mapName": p.zone, "x": 23.85, "y": 52.26}
        w = frame()
        w.location = dict(v.location)

        def allowed():
            return vertical_orb(p, v, w, {p.zone: (1, 0, 1, 0)}, (703, 324), (707, 331))

        self.assertTrue(allowed())
        w.location["y"] = 52.95
        self.assertFalse(allowed())
        w.location = dict(v.location)
        w.prompts = ["使用"]
        self.assertFalse(allowed())
        w.prompts = []
        w.combat = True
        self.assertFalse(allowed())

    def test_ledge_requires_two_centred_orbs_and_forward_bearing(self):
        from endfield_explore_cloud import aligned_orb

        p = target("醚质")
        v = frame()
        v.location = {"status": 0, "mapName": p.zone, "x": 24.11, "y": 53.345, "camRot": 350}

        def allowed(first=(674, 298), second=(675, 301)):
            return aligned_orb(p, v, v, {p.zone: (1, 0, 1, 0)}, first, second)

        self.assertTrue(allowed())
        self.assertFalse(allowed(second=None))
        self.assertFalse(allowed((814, 266), (810, 266)))
        self.assertFalse(allowed((676, 296), (599, 300)))
        v.location["camRot"] = 180
        self.assertFalse(allowed())
        v.location["camRot"] = 350
        v.prompts = ["交付"]
        self.assertFalse(allowed())

    def test_visible_orb_can_use_diagonal_only_with_stable_bearing(self):
        from endfield_explore_cloud import pickup_step

        p = target("醚质")
        planes = {p.zone: (1, 0, 1, 0)}
        v = frame()
        v.location = {"status": 0, "mapName": p.zone, "x": 23.53, "y": 53.305, "camRot": 346.12}
        self.assertIsNone(pickup_step(p, v, v, planes))
        keys, duration = pickup_step(p, v, v, planes, visible=True)
        self.assertEqual(keys, "WD")
        self.assertLess(duration, 0.21)
        w = frame()
        w.location = dict(v.location, camRot=15)
        self.assertIsNone(pickup_step(p, v, w, planes, visible=True))
        v.prompts = ["对话"]
        self.assertIsNone(pickup_step(p, v, v, planes, visible=True))

    def test_landing_history_needs_distinct_stable_teleports(self):
        a = target("传送点", "a", entry="SceneEnterWorldTest")
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            run = root / "runs" / "endfield-explore-demo"
            run.mkdir(parents=True)

            def write(landings):
                with (run / "events.jsonl").open("w", encoding="utf8") as stream:
                    for xy in landings:
                        print(json.dumps(dict(action="terminal", entry=a.entry, ok=True)), file=stream)
                        for _ in range(3):
                            print(
                                json.dumps(
                                    dict(action="scene", world=True, combat=False, position=[a.zone, xy])
                                ),
                                file=stream,
                            )

            write([[18, 52]])
            self.assertFalse(ex.landing_history(root, [a]))
            write([[18, 52], [18.1, 52]])
            self.assertEqual(ex.landing_history(root, [a])[a.key], (18, 52))
            write([[18, 52], [24, 52]])
            self.assertFalse(ex.landing_history(root, [a]))

    def test_circuit_title_and_completion_must_agree(self):
        from endfield_explore_cloud import circuit_stage

        self.assertEqual(circuit_stage("源石电路模块 1/2", "模块已修复", "-点击任意处继续-"), (1, 2, True))
        self.assertEqual(circuit_stage("源石电路模块 2/2", "模块已修复", "确认提交"), (2, 2, False))
        self.assertIsNone(circuit_stage("源石电路模块 2/1", "模块已修复", "点击任意处继续"))
        self.assertIsNone(circuit_stage("其他提示1/2", "模块已修复", "点击任意处继续"))

    def test_two_circuit_modules_require_both_confirmations_and_rewards(self):
        from endfield_explore_cloud import Cloud
        from unittest.mock import Mock

        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        game = Mock(root=Path(temp.name))
        game.inspect.return_value = View(False, False, [], "", "", {}, puzzle=True)
        game.task.return_value = game.wait.return_value = game.safe_world.return_value = True
        game.reward_frames.return_value = [("a", "获得嵌晶玉×30"), ("b", "获得折金票×50")]
        first, second = (1, 2, True), (2, 2, True)
        p = target("电路拼图")
        with patch("time.sleep"):
            game.observe.side_effect = [first, first, (2, 2, False), second, second]
            ok, proof = Cloud.solve_circuit(game, p, "修复")
            self.assertTrue(ok)
            self.assertEqual(proof[-2:], ["a", "b"])
            game.send_once.assert_called_once_with(p, "修复")
            self.assertEqual(game.task.call_count, 2)
            self.assertEqual(game.ctl.post_click.call_count, 2)
            game.reset_mock()
            game.observe.side_effect = [first, first] + [(1, 2, False)] * 6
            self.assertFalse(Cloud.solve_circuit(game, p, "修复")[0])
            self.assertEqual(game.task.call_count, 1)
            self.assertEqual(game.ctl.post_click.call_count, 1)
            game.reward_frames.assert_not_called()
            game.reset_mock()
            game.observe.side_effect = [(1, 1, True)] * 2
            game.reward_frames.return_value = [("a", "获得嵌晶玉×20")]
            self.assertFalse(Cloud.solve_circuit(game, p, "修复")[0])
            game.send_once.assert_called_once_with(p, "修复")

    def test_pickup_step_requires_stable_two_frame_bearing(self):
        from endfield_explore_cloud import pickup_step

        p = target("醚质")
        planes = {"Wuling_Base": (1, 0, 1, 0)}
        v = frame()
        w = frame()
        v.location = {"status": 0, "mapName": "Wuling_Base", "x": 24, "y": 53.5, "camRot": 0}
        w.location = dict(v.location)
        self.assertEqual(pickup_step(p, v, w, planes)[0], "W")
        for heading, expected in [(90, "A"), (180, "S"), (270, "D")]:
            w.location["camRot"] = heading
            self.assertEqual(pickup_step(p, w, w, planes)[0], expected)
            self.assertIsNone(pickup_step(p, v, w, planes))
        for extra in [dict(camRot=None), dict(camRot=45), dict(status=1), dict(y=60), dict(y=52.3)]:
            w.location = dict(v.location, **extra)
            self.assertIsNone(pickup_step(p, v, w, planes))
        v.prompts = ["收集"]
        self.assertIsNone(pickup_step(p, v, v, planes))

    def test_crystal_needs_separate_shards(self):
        from endfield_explore_cloud import crystal_icon
        import numpy as np

        image = np.zeros((720, 1280, 3), dtype=np.uint8)
        image[350:368, 710:726] = 255
        image[324:338, 658:704] = 255
        self.assertFalse(crystal_icon(image))
        image[350:364, 734:780] = 255
        self.assertTrue(crystal_icon(image))
        image[350:368, 710:726] = 0
        self.assertFalse(crystal_icon(image))

    def test_locked_anchor_needs_exact_context(self):
        from endfield_explore_cloud import locked_anchor_panel

        v = View(False, False, [], "", "与传送点交互后开启传送", {})
        labels = ["武陵/祀的画", "协议传送点祀的画", "追踪"]
        self.assertTrue(locked_anchor_panel(v, labels, "祀的画"))
        self.assertFalse(locked_anchor_panel(v, labels, "景玉谷"))
        self.assertFalse(locked_anchor_panel(v, [*labels[:2], "传送"], "祀的画"))
        v.dialog += "消耗"
        self.assertFalse(locked_anchor_panel(v, labels, "祀的画"))

    def test_pickup_increment_requires_scope_total_and_unit_delta(self):
        p = target("醚质")
        initial = {"area_confirmed": True, "zone": p.zone, "progress": ["醚质3/6"]}
        final = dict(initial, progress=["醚质4/6"])
        self.assertTrue(ex.pickup_increment(initial, final, p))
        for change in [
            dict(area_confirmed=False),
            dict(zone="other"),
            dict(progress=[]),
            dict(progress=["醚质4/7"]),
            dict(progress=["醚质5/6"]),
            dict(progress=["醚质3/6"]),
        ]:
            self.assertFalse(ex.pickup_increment(initial, dict(final, **change), p))

    def test_scanner_has_no_generic_tool_fallback(self):
        from endfield_explore_cloud import Cloud
        from unittest.mock import Mock
        from types import SimpleNamespace

        p = target("醚质")
        loc = {"status": 0, "mapName": "Wuling_Base", "x": 24, "y": 52}
        v = frame()
        v.location = loc
        game = Mock()
        game.atlas = SimpleNamespace(planes={"Wuling_Base": (1, 0, 1, 0)}, areas={p.area: [p]})
        game.observe.return_value = False
        self.assertFalse(Cloud.can_scan(game, p, v))
        game.observe.assert_called_once_with("scan-ready", snapshot=False)
        game.task.assert_not_called()
        game.observe.return_value = True
        self.assertTrue(Cloud.can_scan(game, p, v))
        game.atlas.areas[p.area].append(target("醚质", "nearby"))
        self.assertFalse(Cloud.can_scan(game, p, v))
        game.atlas.areas[p.area].pop()
        v.dialog = "确认提交"
        self.assertFalse(Cloud.can_scan(game, p, v))
        game.task.assert_not_called()

    def test_blue_chest_needs_both_edges(self):
        import numpy as np
        from endfield_explore_cloud import blue_chest

        image = np.zeros((720, 1280, 3), dtype=np.uint8)
        image[470:530, 310:480] = (188, 119, 30)
        image[462:469, 310:480] = 240
        self.assertFalse(blue_chest(image))
        image[532:539, 310:480] = 240
        self.assertTrue(blue_chest(image))
        image[470:530, 310:480] = (30, 119, 188)
        self.assertFalse(blue_chest(image))

    def test_only_plain_dialogue(self):
        from endfield_explore_cloud import dialogue_action

        ordinary = [True, True, False, "店员", "我来解释吧", []]
        self.assertEqual(dialogue_action(*ordinary), "next")
        for i, value in (
            (0, False),
            (1, False),
            (2, True),
            (3, ""),
            (4, "是否接取委托"),
            (4, "消耗资源"),
            (5, ["同意", "拒绝"]),
        ):
            sample = list(ordinary)
            sample[i] = value
            self.assertNotEqual(dialogue_action(*sample), "next")

    def test_no_spend(self):
        for text in ("消耗", "购买", "放置设施", "使用回收器", "重度能量淤积点", "确认复活"):
            self.assertEqual(explore_prompt("宝箱", ["打开宝箱"], text), "cost")
        for prompts in (["打开宝箱", "对话"], ["确认"], ["打开商店"]):
            self.assertEqual(explore_prompt("宝箱", prompts, ""), "observe")

    def test_pass(self):
        self.assertIsNone(cloud_seconds("正在使用畅玩卡"))
        self.assertIsNone(cloud_seconds("畅玩卡生效中，正在加速排队"))
        self.assertEqual(cloud_seconds("免费时长8分钟"), 180)
        for text in ("有畅玩卡", "免费时长0分钟", "剩余90分钟", "免费时长4分钟"):
            with self.assertRaises(RuntimeError):
                cloud_seconds(text)

    def test_counter_evidence(self):
        rows = [target(k) for k in ("宝箱", "机关宝箱", "惊喜宝箱", "装备制造模板", "塔晶", "醚质")]
        self.assertEqual(
            ex.read_counters(rows, ["0/1", "1/3", "1/1", "0/1"]),
            ["醚质0/1", "储藏箱1/3", "装备制造模板1/1", "塔晶0/1"],
        )
        for values in (["1/3"], ["0/1", "1/2", "1/1", "0/1"], ["0/1", "4/3", "1/1", "0/1"]):
            self.assertEqual(ex.read_counters(rows, values), [])
        self.assertEqual(
            ex.progress_counts(["调查点", "10/13", "醚质4/4"]), {"调查点": [10, 13], "醚质": [4, 4]}
        )
        self.assertFalse(ex.progress_counts(["调查点12/9"]))
        self.assertFalse(ex.progress_counts(["调查点12/12", "调查点3/12"]))
        self.assertFalse(ex.gaps({"after": {"progress": ["醚质1/4"]}}))
        self.assertEqual(ex.gaps({"after": {"progress": ["醚质1/4"], "area_confirmed": True}}), {"醚质": 3})

    def test_timeout(self):
        self.assertTrue(frame(dialog="连接服务器超时").danger)
        self.assertIsNone(
            ex.receipt("宝箱", frame(["打开宝箱"]), frame(result="获得道具", dialog="重试连接"))
        )

    def test_expired_window_requires_owner_and_two_notices(self):
        from endfield_explore_cloud import Cloud, idle_notice
        from unittest.mock import Mock

        game = Mock(expected=(1, 2))
        book = Mock(data={"session": {"hwnd": 1, "pid": 2}}, points={})
        notice = "长时间未操作，本次游戏已自动结束。知道了"
        self.assertTrue(idle_notice(notice))
        for text in ["长时间未操作", "知道了", "本次游戏已自动结束，重连，知道了"]:
            self.assertFalse(idle_notice(text))
        with patch("time.sleep"):
            game.observe.side_effect = [notice, "", notice, notice]
            with self.assertRaises(RuntimeError):
                Cloud.close_expired(game, book)
            game.close_window.assert_not_called()
            Cloud.close_expired(game, book)
            game.close_window.assert_called_once()
            book.points["box"] = {"status": "submitting"}
            with self.assertRaises(RuntimeError):
                Cloud.close_expired(game, book)
            book.points.clear()
            game.expected = (1, 3)
            with self.assertRaises(RuntimeError):
                Cloud.close_expired(game, book)
            game.close_window.assert_called_once()

    def test_cancel_only_confirmed_stuck_warning(self):
        from endfield_explore_cloud import Cloud
        from unittest.mock import Mock

        game = Mock()
        notice = View(False, False, [], "", "无法操控是否使用脱离卡死可能造成进度丢失取消脱离卡死", {})
        game.observe.side_effect = [frame(), notice]
        self.assertFalse(Cloud.cancel_stuck(game, notice))
        game.task.assert_not_called()
        with patch("time.sleep"):
            self.assertTrue(Cloud.cancel_stuck(game, notice))
        rule = game.task.call_args.args[1]["CancelStuck"]
        self.assertEqual(rule["expected"], ["^取消$"])
        self.assertEqual(rule["max_hit"], 1)

    def test_queue_observation_never_reissues_start(self):
        from endfield_explore_cloud import Cloud
        from unittest.mock import Mock

        game = Mock()
        game.observe.side_effect = ["畅玩卡生效中，正在加速排队", "预计等待时间", "加载", "进入游戏"]
        with (
            patch("endfield_explore_cloud.time.sleep"),
            patch("endfield_explore_cloud.handoff_time", return_value=False),
        ):
            Cloud.wait_queue(game)
        self.assertEqual(game.observe.call_count, 4)
        game.task.assert_not_called()
        game.observe.side_effect = ["连接服务器超时"]
        with patch("endfield_explore_cloud.time.sleep"), self.assertRaises(RuntimeError):
            Cloud.wait_queue(game)
        game.task.assert_not_called()

    def test_no_stealing_active_queue(self):
        from endfield_explore_cloud import Cloud
        from unittest.mock import Mock

        game = Mock()
        game.observe.return_value = "排队中 正在使用畅玩卡 开始游戏"
        with self.assertRaisesRegex(RuntimeError, "Existing queue"):
            Cloud.enter(game, None)
        game.task.assert_not_called()

    def test_identity(self):
        self.assertNotIn("123456789", ex.account_id("UID123456789"))
        with self.assertRaises(ValueError):
            ex.account_id("UID 1")

    def test_no_duplicate_reward(self):
        v = frame(["打开宝箱"], "获得物品")
        self.assertIsNone(ex.receipt("宝箱", v, frame(result="获得物品")))
        self.assertIsNone(ex.receipt("醚质", v, frame(result="塔晶×1")))
        self.assertEqual(ex.receipt("醚质", v, frame(result="醚质×1"))[0], "verified")

    def test_daily_window(self):
        for minute in (0, 44, 45, 59):
            self.assertEqual(ex.handoff_time(dt.datetime(2026, 1, 1, 4, minute, tzinfo=ex.CN)), minute >= 45)

    def test_preview_no_runtime(self):
        with (
            patch.object(cli, "shared_root", side_effect=AssertionError),
            patch.object(cli, "window", side_effect=AssertionError),
        ):
            self.assertEqual(cli.main(["explore-run"]), 2)
            self.assertEqual(cli.main(["explore-resume"]), 2)
            self.assertEqual(cli.main(["explore-pause"]), 2)
            self.assertEqual(cli.main(["explore-probe"]), 2)


class Evidence(unittest.TestCase):
    def test_exclude_previous_entry_only_with_confirmed_bounded_detour(self):
        a = target("传送点", "a", entry="SceneEnterWorldA")
        b = target("传送点", "b", entry="SceneEnterWorldB")
        options = [a, b]

        def choose(dist, prev):
            return ex.choose_entry(options, [(40, a.key, a), (dist, b.key, b)], prev)

        self.assertIs(choose(55, a.entry), b)
        self.assertIs(choose(55, None), a)
        self.assertIs(choose(500, a.entry), a)
        self.assertIs(ex.choose_entry(options, [], a.entry), a)

    def test_match_entry_in_own_movement_window(self):
        point = target()
        start = self.game.save("before")
        self.book.record(point, "moving", "start", [start])
        t = self.book.points[point.key]["time"]
        self.book.record(point, "unreachable", "stop", [start])
        log = start.parent / "events.jsonl"
        event = dict(time=t, action="task", entry="SceneEnterWorldA")
        log.write_text(json.dumps(dict(event, time="1999")) + "\n" + json.dumps(event), encoding="utf8")
        self.assertEqual(ex.previous_entry(self.book, point), "SceneEnterWorldA")
        log.write_text(json.dumps(event) + "\n" + json.dumps(event), encoding="utf8")
        self.assertIsNone(ex.previous_entry(self.book, point))

    def test_audit_covers_other_floor_images(self):
        image = self.game.save("upper")
        proof = {"image": str(image.relative_to(self.root)), "sha256": ex.digest(image)}
        self.book.data["areas"]["WL_10"] = {"zones": {"upper": proof}}
        self.assertFalse(self.book.audit())
        image.write_bytes(b"changed")
        self.assertTrue(self.book.audit())

    def test_fragment_single_touch_does_not_claim_chest(self):
        from endfield_explore_cloud import Cloud
        from types import SimpleNamespace

        point = target("机关宝箱", unlock=((26, 56), (30, 54), (41, 60)))
        self.book.record(point, "moving", "test")
        game = Cloud.__new__(Cloud)
        game.book = self.book
        game.root = self.root
        game.run = Path("run-1")
        game.atlas = SimpleNamespace(planes={point.zone: (1, 0, 1, 0)})
        location = {"status": 0, "mapName": point.zone, "x": 26, "y": 56}
        prompt = frame(["触碰"])
        prompt.location = location
        clear = frame()
        clear.location = location
        from unittest.mock import Mock

        game.save = self.game.save
        game.check = game.event = Mock()
        game.wait = Mock(return_value=True)
        game.ctl = Mock()
        game.inspect = Mock(side_effect=[prompt, clear, clear])
        with patch("time.sleep"):
            self.assertFalse(game.touch_fragment(point, 1, prompt))
            self.assertTrue(game.touch_fragment(point, 0, prompt))
            self.assertFalse(game.touch_fragment(point, 0, prompt))
        game.ctl.post_click_key.assert_called_once_with(70)
        self.assertEqual(self.book.points[point.key]["status"], "moving")
        self.assertEqual(self.book.data["fragments"][point.key]["0"]["status"], "prompt_cleared")
        for slot, needs_input in ((1, True), (2, False)):
            loc = dict(location, x=point.unlock[slot][0], y=point.unlock[slot][1])
            prompt.location = clear.location = loc
            fighting = View(True, True, [], "", "", loc)
            game.ctl.reset_mock()
            game.fight = Mock()
            game.inspect.side_effect = (
                [prompt, fighting] + ([prompt, prompt] if needs_input else []) + [clear, clear]
            )
            with patch("time.sleep"):
                self.assertTrue(game.touch_fragment(point, slot, prompt))
            game.fight.assert_called_once()
            self.assertEqual(game.ctl.post_click_key.call_count, 2 if needs_input else 1)
        self.assertTrue(ex.fragments_observed(point, self.book))
        self.assertFalse(self.book.audit())
        self.assertEqual(self.book.points[point.key]["status"], "moving")
        game.run = Path("run-2")
        prompt.location = clear.location = location
        game.inspect.side_effect = [clear]
        game.ctl.reset_mock()
        self.assertFalse(game.touch_fragment(point, 0, prompt))
        game.ctl.post_click_key.assert_not_called()
        game.inspect.side_effect = [prompt, clear, clear]
        with patch("time.sleep"):
            self.assertTrue(game.touch_fragment(point, 0, prompt))
        game.ctl.post_click_key.assert_called_once_with(70)
        self.assertEqual(self.book.data["fragment_history"][0]["proof"]["run"], "run-1")
        after = self.book.data["fragments"][point.key]["0"]["images"][1][0]
        (self.root / after).write_bytes(b"changed")
        self.assertTrue(self.book.audit())

    def test_resume_only_after_preflight_and_never_global_stop(self):
        from endfield_explore_cloud import consume_pause, preflight

        marker = self.book.directory / "STOP"
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.write_bytes(b"exploration-paused")
        with patch("endfield_explore_cloud.require_execution", side_effect=RuntimeError("disabled")):
            with self.assertRaisesRegex(RuntimeError, "disabled"):
                preflight(self.root, False, resuming=True)
        self.assertTrue(marker.is_file())
        global_stop = self.root / "STOP"
        global_stop.touch()
        with self.assertRaisesRegex(RuntimeError, "STOP"):
            consume_pause(self.root)
        self.assertTrue(marker.is_file())
        global_stop.unlink()
        marker.write_bytes(b"manual-stop")
        with self.assertRaisesRegex(RuntimeError, "STOP"):
            consume_pause(self.root)
        self.assertEqual(marker.read_bytes(), b"manual-stop")
        marker.write_bytes(b"exploration-paused")
        consume_pause(self.root)
        self.assertFalse(marker.exists())
        self.assertEqual(len(list(marker.parent.glob("resumed-*"))), 1)

    def test_incomplete_other_daily_never_releases_controller(self):
        day = "2026-01-01"
        path = self.root / "state/scheduled-daily" / (day + ".json")
        batch = {
            "game_day": day,
            "cloud_pair": "in_progress",
            "results": {game: {"reported": True} for game in ("arknights", "gf2", "endfield")},
        }
        atomic_json(path, batch)
        self.assertFalse(ex.daily_complete(self.root, day))
        batch["results"]["azur"] = {"reported": True}
        atomic_json(path, batch)
        self.assertFalse(ex.daily_complete(self.root, day))

    def test_visible_pickup_is_only_rechecked_once_and_only_for_matching_miss(self):
        import numpy as np
        from PIL import Image
        from types import SimpleNamespace
        from endfield_explore_cloud import visible_aurylene

        frame = np.zeros((720, 1280, 3), dtype=np.uint8)
        y, x = np.ogrid[:720, :1280]
        sphere = (y - 306) ** 2 + (x - 770) ** 2
        frame[sphere < 37**2] = (95, 211, 243)
        frame[sphere < 14**2] = (227, 248, 255)
        self.assertIsNotNone(visible_aurylene(frame))
        frame[294:315, 500:980] = (100, 229, 249)
        self.assertIsNone(visible_aurylene(frame))
        frame[sphere > 37**2] = 0
        frame[sphere < 14**2] = (227, 248, 255)
        point = target("醚质")
        scan = self.book.root / "runs/scan-end-local.png"
        Image.fromarray(frame[:, :, ::-1]).save(scan)
        self.book.record(point, "miss", "扫描未增加计数", [self.game.save("before"), scan])
        atlas = SimpleNamespace(targets={point.key: point})

        def review():
            return ex.visible_misses(self.book, atlas, [point.area])

        self.assertEqual(review(), {point.area: [point]})
        self.assertFalse(ex.visible_misses(self.book, atlas, ["other"]))
        self.book.data["pickup_rechecks"] = {point.key: self.book.points[point.key]["receipt"]}
        self.assertFalse(review())
        self.book.data.pop("pickup_rechecks")
        scan.write_bytes(b"changed")
        self.assertFalse(review())
        self.book.record(point, "partial", "需要人工核实", [self.game.save("hold")])
        self.assertFalse(review())

    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)
        runs = self.root / "runs"
        runs.mkdir()
        self.game = Sim(runs)
        self.book = ex.Journal(self.root)
        self.p = target()

    def visit(self):
        return ex.visit(self.game, self.book, self.p)

    def test_verified(self):
        self.assertEqual(self.visit(), "done")
        book = ex.Journal(self.root)
        self.assertEqual(book.audit(), [])
        self.assertFalse(book.eligible(self.p, True))
        self.assertEqual(self.game.actions, ["move", "interact"])
        path = self.root / book.points[self.p.key]["images"][-1][0]
        path.write_bytes(b"changed")
        self.assertTrue(book.audit())

    def test_interrupted(self):
        self.game.response = RuntimeError("disconnect")
        with self.assertRaises(RuntimeError):
            self.visit()
        self.assertEqual(self.book.points[self.p.key]["status"], "unknown")
        self.assertFalse(self.book.eligible(self.p, True))
        with self.assertRaises(ValueError):
            self.book.record(self.p, "moving", "")

    def test_no_reward_proof(self):
        self.game.response = frame()
        self.assertEqual(self.visit(), "held")
        self.assertFalse(self.book.eligible(self.p, True))

    def test_supervised_puzzle_completion_keeps_original(self):
        p = target("电路拼图")
        self.book.record(p, "unknown", "native solver inconclusive", [self.game.save("old")])
        old = self.book.points[p.key]["receipt"]
        path = self.book.directory / "attempts" / old
        original = path.read_bytes()
        import os

        frames = [self.game.save(name) for name in ("first", "second", "reward")]
        for i, file in enumerate(frames, 1):
            stamp = path.stat().st_mtime + i
            os.utime(file, (stamp, stamp))
        for proof in (None, "wrong"):
            with self.assertRaises(ValueError):
                self.book.record(p, "verified", "review", frames, reviewed_puzzle=proof)
        self.book.record(p, "verified", "review", frames, reviewed_puzzle=old)
        self.assertEqual(path.read_bytes(), original)
        self.assertEqual(self.book.points[p.key]["prior"], old)
        self.assertFalse(self.book.eligible(p, True))
        self.assertFalse(self.book.audit())

    def test_no_unsafe_input(self):
        self.game.view = frame(["购买道具"])
        with self.assertRaises(RuntimeError):
            self.visit()
        self.assertEqual(self.game.actions, [])

    def test_mismatch(self):
        self.game.near = False
        self.assertEqual(self.visit(), "miss")
        self.assertNotIn("interact", self.game.actions)

    def test_no_blind_loop(self):
        self.game.moved = False
        self.assertEqual(self.visit(), "miss")
        self.assertEqual(self.game.actions, ["move"])
        self.assertFalse(self.book.eligible(self.p))
        self.assertTrue(self.book.eligible(self.p, True))

    def test_stop_scope(self):
        for path in (self.root / "STOP", self.book.directory / "STOP"):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.touch()
            with self.assertRaises(RuntimeError):
                ex.stop(self.root)
            path.unlink()

    def test_account(self):
        self.book.bind("first")
        with self.assertRaises(ValueError):
            ex.Journal(self.root).bind("other")

    def test_daily_verified(self):
        day = "2026-01-01"
        path = self.root / "state/scheduled-daily" / (day + ".json")
        self.assertFalse(ex.daily_complete(self.root, day))
        data = {
            "game_day": day,
            "results": {g: {"reported": True} for g in ("endfield", "azur", "gf2", "arknights")},
        }
        atomic_json(path, data)
        self.assertTrue(ex.daily_complete(self.root, day))
        data["results"]["endfield"]["reported"] = False
        atomic_json(path, data)
        self.assertFalse(ex.daily_complete(self.root, day))
        atomic_json(self.root / "failed.json", {"status": "unknown"})
        self.assertFalse(allowed_failure(self.root, self.root / "failed.json", day))


class MapGame(Sim):
    def check(self):
        pass

    def safe_world(self):
        return True

    def teleport(self, a):
        self.actions.append(a.entry)
        return True

    def map_progress(self, area, book, phase):
        path = self.save("map")
        book.data["areas"][area][phase] = {
            "image": str(path.relative_to(book.root)),
            "sha256": ex.digest(path),
        }
        return True


class WholeRoute(unittest.TestCase):
    def test_short_pass_keeps_other_targets_for_full_survey(self):
        anchors = [target("传送点", "a", entry="go")]
        fixed = target("醚质", "b")
        loop = target("醚质", "c", path=((30, 52),))
        tower = target("塔晶", "d")
        box = target("宝箱", "e")
        far = Target("WL_10", "f", "塔晶", (500, 500), 8.5, 0, "Wuling_Base")
        pending = [fixed, tower, box, loop, far]
        self.assertEqual(ex.nearby_pickups(pending, anchors), [fixed, tower])
        self.assertEqual(len(pending), 5)
        from unittest.mock import Mock

        game = Mock()
        game.preview.side_effect = [None, 16]
        self.assertEqual(ex.nearby_pickups(pending, anchors, game), [tower])
        game.teleport.assert_not_called()
        self.assertEqual(len(pending), 5)

    def test_specific_point_does_not_visit_other_points(self):
        active = self.atlas.areas["sim5"][1]
        self.assertEqual(ex.sweep(self.game, self.book, self.atlas, point=active.key), "partial")
        self.assertEqual(list(self.book.points), [active.key])
        self.assertEqual(self.game.actions.count("interact"), 1)

    def test_guide_and_chest_are_one_interaction(self):
        guide = target("引路蝴蝶", "g", path=((33, 60),), leads_to="box")
        box = target(uid="box")
        self.assertEqual(ex.guide_pairs([box, guide]), {guide.key: box})
        self.assertEqual(ex.follow_guide(self.game, self.book, guide, box, None), "done")
        self.assertEqual(self.game.actions, ["move", "interact"])
        self.assertEqual(self.book.points[guide.key]["status"], "already")
        self.assertEqual(self.book.points[box.key]["status"], "verified")
        self.assertFalse(self.book.audit())
        self.assertEqual(ex.follow_guide(self.game, self.book, guide, box, None), "miss")
        self.assertEqual(self.game.actions.count("interact"), 1)

    def test_postfight_returns_only_to_box(self):
        from unittest.mock import Mock

        guide = target("引路蝴蝶", "g", path=((45, 72),), leads_to="box")
        box = target(uid="box")
        battle = frame()
        battle.combat = True
        self.game.inspect = Mock(side_effect=[frame(), battle, frame(), frame(["打开宝箱"])])
        self.game.current_position = lambda: (box.zone, (34, 52))
        self.game.walk = Mock(return_value=True)
        self.game.fight = Mock()
        self.assertEqual(ex.follow_guide(self.game, self.book, guide, box, None), "done")
        self.game.fight.assert_called_once()
        self.assertEqual(self.game.walk.call_count, 2)
        self.assertEqual(self.game.walk.call_args.args[1], ex.plan_route(box)[0][1])
        self.assertEqual(self.game.actions, ["interact"])

    def test_prompt_after_camera_scan(self):
        from types import SimpleNamespace

        p = target("暂存能量淤积点")
        box = target(uid="box")
        self.game.atlas = SimpleNamespace(areas={p.area: [p, box]})
        self.game.view = frame()
        self.game.turn_and_scan = lambda item: frame(["处理险情"])
        with patch.object(ex, "clear_hazard", return_value="done") as clear:
            self.assertEqual(ex.visit(self.game, self.book, p), "done")
        clear.assert_called_once()
        self.assertEqual(clear.call_args.args[-1].prompts, ["处理险情"])

    def test_hazard_receipts_and_duplicate_suppression(self):
        p = target("暂存能量淤积点")
        box = target(uid="box")
        from types import SimpleNamespace

        self.game.atlas = SimpleNamespace(areas={p.area: [p, box]})
        self.game.chest_ready = lambda box, v: True
        self.assertEqual(ex.linked_chest(p, [p, box]), box)
        self.assertIsNone(ex.linked_chest(p, [box, target(uid="second")]))
        self.assertIsNone(ex.linked_chest(target("能量淤积点"), [box]))
        for v in (
            frame(["处理险情"], dialog="理智消耗"),
            frame(["处理险情", "调查"]),
            frame(["处理险情"], dialog="接取委托"),
            frame(["打开"]),
        ):
            self.assertFalse(ex.hazard_prompt(self.game, p, v, "处理险情"))
        self.assertFalse(ex.box_reward("折金票×1"))
        self.assertFalse(ex.box_reward("获得物品"))
        battle = frame(dialog="暂存能量淤积点")
        battle.combat = True
        views = iter([battle, frame(["打开"]), frame()])
        self.game.inspect = lambda t: next(views)
        self.game.observe = lambda *a, **kw: ""
        self.game.fight = lambda: self.game.actions.append("fight")
        self.game.send_once = lambda t, action, **kw: self.game.actions.append(action)
        self.game.reward_frames = lambda: ((self.game.save("proof"), "获得|衍质源石×1") for _ in range(2))
        with patch("time.sleep"):
            outcome = ex.clear_hazard(self.game, self.book, p, box, frame(["处理险情"]))
        self.assertEqual(outcome, "done")
        self.assertEqual(self.game.actions, ["处理险情", "fight", "打开"])
        self.assertFalse(self.book.eligible(p, True))
        self.assertFalse(self.book.eligible(box, True))
        self.assertFalse(self.book.audit())

    def test_incident_ocr_includes_left_edge_and_requires_objective(self):
        from endfield_explore_cloud import incident_panel

        def lines(roi):
            self.assertLess(roi[0], 60)
            return [("暂存能量淤积点", (65, 180)), ("击败出现的敌人", (65, 212))]

        self.assertIn("暂存能量淤积点", incident_panel(lines))
        for label in ("重度能量淤积点击败", "暂存能量淤积点", "击败出现的敌人"):
            self.assertFalse(incident_panel(lambda roi: [(label, (65, 180))]))

    def test_battle_without_chest_prompt_never_opens_or_restarts(self):
        p = target("暂存能量淤积点")
        box = target(uid="box")
        from types import SimpleNamespace

        self.game.atlas = SimpleNamespace(areas={p.area: [p, box]})
        self.game.chest_side = lambda box, v: v
        battle = frame(dialog="暂存能量淤积点击败")
        battle.combat = True
        views = iter([battle, frame(), frame(), frame(), frame()])
        self.game.inspect = lambda _: next(views)
        self.game.fight = lambda: self.game.actions.append("fight")
        self.game.send_once = lambda t, action, **kw: self.game.actions.append(action)
        with patch("time.sleep"):
            outcome = ex.clear_hazard(self.game, self.book, p, box, frame(["处理险情"]))
        self.assertEqual(outcome, "held")
        self.assertEqual(self.game.actions, ["处理险情", "fight", "move"])
        self.assertFalse(self.book.eligible(p, True))
        self.assertEqual(len(self.book.points[p.key]["images"]), 3)
        self.assertNotIn(box.key, self.book.points)

    def test_gold_chest_needs_more_than_a_highlight(self):
        import numpy as np
        from endfield_explore_cloud import gold_chest

        image = np.zeros((720, 1280, 3), dtype=np.uint8)
        image[430:436, 410:536] = 255
        self.assertFalse(gold_chest(image))
        image[441:468, 422:520] = (20, 90, 150)
        image[441:449, 422:520] = (32, 172, 251)
        self.assertTrue(gold_chest(image))
        image[380:430, 550:610] = (245, 126, 75)
        self.assertFalse(gold_chest(image))
        self.assertFalse(gold_chest(image[:480]))

    def test_side_step_flat_stable_and_once(self):
        from endfield_explore_cloud import Cloud, chest_stands
        from types import SimpleNamespace
        from unittest.mock import Mock
        from dataclasses import replace

        point = target()
        game = Cloud.__new__(Cloud)
        game.atlas = SimpleNamespace(planes={point.zone: (1, 0, 1, 0)})
        v = frame()
        v.location = dict(mapName=point.zone, status=0, x=24.39, y=52.64, camRot=359.1)
        game.current = v
        game.frame = object()
        xy = chest_stands(point, game.current_position())[0]
        self.assertFalse(chest_stands(point, (point.zone, (27, 52))))
        game.answer = dict(ok=True, diagnostics=[dict(planned_points=[[24.39, 52.64, 8.5], [*xy, 8.4]])])
        game.preview = Mock(return_value=1.65)
        game.inspect = Mock(return_value=v)
        game.save = game.event = Mock()
        game.take_step = Mock(return_value=frame(["打开"]))
        with patch("endfield_explore_cloud.gold_chest", return_value=True):
            self.assertEqual(game.chest_side(point, v).prompts, ["打开"])
            game.take_step.assert_called_once()
            key, seconds = game.take_step.call_args.args[1]
            self.assertEqual(key, "WD")
            self.assertAlmostEqual(seconds, 0.22, delta=0.02)
            game.take_step.reset_mock()
            for changed in (
                replace(v, combat=True),
                replace(v, dialog="接取任务"),
                replace(v, prompts=["调查"]),
                replace(v, location=dict(v.location, x=25.5)),
            ):
                game.inspect.return_value = changed
                game.chest_side(point, v)
            game.inspect.return_value = v
            game.answer["diagnostics"][0]["planned_points"][-1][2] = 14.5
            game.chest_side(point, v)
            game.take_step.assert_not_called()

    def test_chest_prompt_requires_native_icon_and_unique_text(self):
        from endfield_explore_cloud import Cloud
        from unittest.mock import Mock
        from types import SimpleNamespace

        p = target()
        g = Cloud.__new__(Cloud)
        g.atlas = SimpleNamespace(planes={p.zone: (1, 0, 1, 0)})
        g.observe = Mock(return_value=False)
        g.event = Mock()
        g.frame = object()
        v = frame(["打开"])
        v.location = dict(mapName=p.zone, status=0, x=24, y=52)
        with patch("endfield_explore_cloud.gold_chest", return_value=True):
            self.assertFalse(g.chest_ready(p, v))
            g.observe.assert_called_once_with("chest-icon", snapshot=False)
            g.observe.return_value = True
            self.assertTrue(g.chest_ready(p, v))
            v.prompts = ["打开", "交付"]
            self.assertFalse(g.chest_ready(p, v))
            v.prompts = ["打开"]
            v.dialog = "开门"
            self.assertFalse(g.chest_ready(p, v))

    def test_post_battle_side_collects_once_without_retrigger(self):
        from types import SimpleNamespace
        from unittest.mock import Mock

        p = target("暂存能量淤积点")
        box = target(uid="box")
        self.game.atlas = SimpleNamespace(areas={p.area: [p, box]})
        self.game.chest_side = Mock(return_value=frame(["打开"]))
        self.game.chest_ready = Mock(return_value=True)
        self.game.observe = lambda *args, **kwargs: ""
        self.game.send_once = Mock()
        self.game.inspect = Mock(return_value=frame())
        self.game.reward_frames = lambda: ((self.game.save("loot"), "获得折金票×200") for _ in range(2))
        proofs = [self.game.save("battle"), self.game.save("hold")]
        self.book.record(p, "partial", "observed battle", proofs)
        self.assertEqual(ex.finish_hazard(self.game, self.book, p, box, proofs, frame()), "done")
        self.assertEqual(ex.finish_hazard(self.game, self.book, p, box, proofs, frame()), "held")
        self.game.send_once.assert_called_once_with(box, "打开", cleared=p)
        self.assertFalse(self.book.audit())

    def test_frozen_reward_is_not_two_frames(self):
        from unittest.mock import Mock

        box = target()
        img = self.game.save("reward")
        self.game.send_once = Mock()
        self.game.reward_frames = lambda: iter([(img, "获得折金票×100")] * 3)
        self.game.inspect = Mock(return_value=frame())
        self.assertEqual(ex.open_chest(self.game, self.book, box, self.game.save("front")), [])
        self.assertEqual(self.book.points[box.key]["status"], "partial")
        self.assertFalse(self.book.eligible(box, True))

    def test_fallback_only_previews_same_deck(self):
        from endfield_explore_cloud import Cloud
        from unittest.mock import Mock

        game = Mock()
        game.landing = None
        game.stand_route.return_value = None
        game.preview.side_effect = [None, 18]
        point = target()
        path = ex.plan_route(point)[0][1]
        approach, distance = Cloud.approach(game, point, path, (6, 52))
        self.assertEqual(distance, 18)
        self.assertEqual(approach[0]["target"], [22, 52])
        self.assertEqual(approach[0]["target_deck_y"], point.height)
        self.assertEqual(path[0]["target"], [24, 52])
        self.assertEqual(game.preview.call_count, 2)
        game.preview.side_effect = [None] * 5
        self.assertEqual(Cloud.approach(game, point, path, (6, 52)), ([], None))

    def test_offset_landing_is_replanned_from_current_position(self):
        from endfield_explore_cloud import Cloud
        from unittest.mock import Mock

        point = target("塔晶")
        path = ex.plan_route(point)[0][1]
        game = Mock()
        game.landing = Target(point.area, "a", "传送点", (17, 52), 7, 0, point.zone, entry="go")
        game.preview.side_effect = [None, 14]
        plan, distance = Cloud.approach(game, point, path, (12, 52))
        self.assertEqual(distance, 14)
        self.assertEqual([step["target_deck_y"] for step in plan], [7, point.height])
        self.assertTrue(all(step["required"] for step in plan))
        self.assertEqual(game.preview.call_args.args[-1], (12, 52))
        self.assertEqual(plan[-1], path[0])
        game.task.assert_not_called()

    def test_one_reward_frame_does_not_settle(self):
        box = target()
        self.game.send_once = lambda t, action, **kw: self.game.actions.append(action)
        self.game.reward_frames = lambda: [(self.game.save("proof"), "获得|嵌晶玉×15")]
        self.game.view = frame()
        self.assertEqual(ex.open_chest(self.game, self.book, box, self.game.save("chest")), [])
        self.assertEqual(self.book.points[box.key]["status"], "partial")
        self.assertFalse(self.book.eligible(box, True))
        self.assertEqual(self.game.actions, ["打开"])

    def setUp(self):
        from types import SimpleNamespace

        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        folder = self.root / "runs"
        folder.mkdir()
        self.game = MapGame(folder)
        self.book = ex.Journal(self.root)
        areas = {}
        for index in range(18):
            code = f"sim{index}"
            areas[code] = [
                Target(code, "a", "传送点", (20, 24), 0, 0, "Wuling_Base", entry="go" + code),
                Target(code, "t", "宝箱", (22, 24), 0, 0, "Wuling_Base"),
            ]
        self.atlas = SimpleNamespace(areas=areas, select=lambda region: list(areas))
        timer = patch.object(ex, "handoff_time", return_value=False)
        self.window = timer.start()
        self.addCleanup(timer.stop)

    def test_all_then_resume(self):
        self.assertEqual(ex.sweep(self.game, self.book, self.atlas), "partial")
        self.assertEqual(self.game.actions.count("interact"), 18)
        self.assertTrue(all(x.get("after") for x in self.book.data["areas"].values()))
        restored = ex.Journal(self.root)
        self.assertFalse(restored.audit())
        ex.sweep(self.game, restored, self.atlas, revisit=True)
        self.assertEqual(self.game.actions.count("interact"), 18)

    def test_route_misses_never_discard_remaining_points(self):
        self.atlas.select = lambda region: ["sim0"]
        rows = self.atlas.areas["sim0"]
        rows.extend(Target("sim0", str(i), "宝箱", (23 + i, 24), 0, 0, "Wuling_Base") for i in range(4))
        rows.append(Target("sim0", "journal", "情报档案", (46, 24), 0, 0, "Wuling_Base"))
        self.game.near = False
        self.assertEqual(ex.sweep(self.game, self.book, self.atlas), "partial")
        self.assertEqual(len(self.book.points), 6)
        self.assertEqual(list(self.book.points)[3], "sim0/journal")
        self.assertEqual(self.game.actions.count("move"), 6)
        self.assertNotIn("interact", self.game.actions)

    def test_yield_resume(self):
        self.window.side_effect = lambda now: "interact" in self.game.actions
        self.assertEqual(ex.sweep(self.game, self.book, self.atlas), "yield_daily")
        self.assertEqual(self.game.actions.count("interact"), 1)
        self.window.side_effect = None
        ex.sweep(self.game, ex.Journal(self.root), self.atlas, limit=1)
        self.assertEqual(self.game.actions.count("interact"), 2)
        self.assertIn("gosim1", self.game.actions)

    def test_handoff_before_new_teleport(self):
        self.window.side_effect = [False, False, True]
        self.assertEqual(ex.sweep(self.game, self.book, self.atlas, limit=1), "yield_daily")
        self.assertEqual(self.game.actions, [])
        self.assertFalse(self.book.points)

    def test_handoff_waits_for_daily_and_idle(self):
        with (
            patch("runner.game_day", return_value="2026-12-17"),
            patch.object(ex, "daily_complete", side_effect=[False, True, True]),
            patch("scheduled_daily.inventories", side_effect=[[{"game": "worker"}], []]) as check,
            patch("time.sleep") as sleep,
        ):
            ex.wait_daily(self.root, "2026-12-17")
        self.assertEqual(check.call_count, 2)
        self.assertEqual(sleep.call_count, 2)

    def test_supervisor_restores_scope_only_after_verified_exit(self):
        from types import SimpleNamespace

        calls = []

        def run(command, **kwargs):
            calls.append((command[5], tuple(command[6:])))
            result = (
                {"status": "yield_daily", "day": "2026-12-19", "closed": True}
                if len(calls) == 1
                else {"status": "partial"}
            )
            return SimpleNamespace(returncode=0, stdout="MAA_WORKFLOW_RESULT=" + json.dumps(result))

        def wait(root, day):
            self.assertEqual((root, day), (self.root, "2026-12-19"))
            self.assertEqual(len(calls), 1)
            calls.append(("waiting", ()))

        with (
            patch("endfield_cloud.shared_root", return_value=self.root),
            patch("subprocess.run", side_effect=run),
            patch.object(ex, "wait_daily", side_effect=wait),
        ):
            self.assertEqual(ex.supervise(["resume", "--execute", "--locked", "--region", "WL_2"]), 0)
        self.assertEqual([step for step, _ in calls], ["explore-resume", "waiting", "explore-run"])
        self.assertEqual(calls[0][1], calls[-1][1])
        self.assertIn("WL_2", calls[-1][1])
        self.assertIn("--locked", calls[-1][1])
        result = SimpleNamespace(
            returncode=0, stdout='MAA_WORKFLOW_RESULT={"status":"yield_daily","closed":false}'
        )
        with (
            patch("endfield_cloud.shared_root", return_value=self.root),
            patch("subprocess.run", return_value=result),
            patch.object(ex, "wait_daily") as waiting,
        ):
            with self.assertRaisesRegex(RuntimeError, "not confirmed closed"):
                ex.supervise(["run", "--execute"])
            waiting.assert_not_called()

    def test_handoff_stop_and_rollover(self):
        with (
            patch("runner.game_day", return_value="2026-12-18"),
            patch.object(ex, "daily_complete", side_effect=[False, True]) as complete,
            patch("scheduled_daily.inventories", return_value=[]),
            patch("time.sleep") as sleep,
        ):
            ex.wait_daily(self.root, "2026-12-17")
        self.assertEqual([c.args[1] for c in complete.call_args_list], ["2026-12-18"] * 2)
        sleep.assert_called_once_with(30)
        with patch("runner.game_day", return_value="2026-12-16"), self.assertRaises(RuntimeError):
            ex.wait_daily(self.root, "2026-12-17")
        (self.root / "STOP").touch()
        with self.assertRaisesRegex(RuntimeError, "STOP"):
            ex.wait_daily(self.root, "2026-12-17")

    def test_unknown_holds_route(self):
        self.game.response = frame()
        self.assertEqual(ex.sweep(self.game, self.book, self.atlas), "unknown")
        self.assertEqual(self.game.actions.count("interact"), 1)

    def test_process_ownership(self):
        from endfield_explore_cloud import other_work

        own = {"game": "worker", "pid": 10}
        parent = {"game": "worker", "pid": 11}
        other = {"game": "worker", "pid": 12}
        self.assertEqual(other_work([own, parent, other], 10, 11), [other])
        self.assertEqual(other_work([own, parent], 10), [parent])
        azp = {"game": "azur", "name": "azp-cloud", "pid": 13}
        self.assertEqual(other_work([azp, other], 10), [other])

    def test_lock_changed_before_input(self):
        from endfield_explore_cloud import Cloud

        game = object.__new__(Cloud)
        game.root = self.root
        game.locked = True
        game.session = {"id": 1, "state": "locked"}
        with patch("gf2_locked.guest_host_session", return_value={"id": 1, "state": "unlocked"}):
            with self.assertRaisesRegex(RuntimeError, "session changed"):
                game.check()
