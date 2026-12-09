import importlib.util
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import azur_workflow
from azur import egg_body, eggs, seed_priority as seeds, travelogue as book
from azur_cloud import InputPaused, ScreenTimeout


def ledger():
    journal = Mock(rows={})
    journal.save.side_effect = lambda key, **fields: fields
    journal.submit.side_effect = lambda key, before, op: op()[0]
    return journal


class TravelogueTests(unittest.TestCase):
    def test_tasks_level_up_then_claim_newly_unlocked_rewards(self):
        panels = {
            "start": ("rewards-tab","tasks-label","empty-unlocked"),
            "task": ("tasks-tab","claim-all","rewards-label"),
            "level": ("level-title","level-emblem"),
            "unlocked": ("rewards-tab","claim-all","tasks-label"),
            "done": ("tasks-tab","empty-unlocked","rewards-label"),
            "reward": ("reward-title","reward-dismiss"),
            "end": ("rewards-tab","empty-unlock-label","tasks-label"),
        }
        screen = "start"
        actions = {("start","tasks-label"):"task", ("task","claim-all"):"level",
                   ("level",(960,920)):"unlocked", ("unlocked","tasks-label"):"done",
                   ("done","rewards-label"):"unlocked", ("unlocked","claim-all"):"reward",
                   ("reward","reward-dismiss"):"end"}
        def click(target):
            nonlocal screen
            screen = actions[screen,target]
        def control(frame,name):
            return name if name in ("title","close",*panels[frame]) else None
        def wait(check, **_):
            self.assertTrue(check(screen), screen)
            return screen
        client = Mock()
        client.click.side_effect = click
        client.frame.side_effect = lambda: screen
        client.wait.side_effect = wait
        journal = ledger()
        with patch.object(book,"enter",return_value=screen), patch.object(book,"exit_to_field"), \
                patch.object(book,"control",side_effect=control):
            result = book.travelogue(client,journal)
        self.assertEqual([result[t]["status"] for t in ("tasks","rewards")], ["verified"]*2)
        self.assertEqual([c.args[0] for c in journal.submit.call_args_list],
                         ["travelogue/tasks","travelogue/rewards"])
        self.assertEqual(screen,"end")

    def test_empty_or_ambiguous_pass_does_not_authorize_claim(self):
        for controls, expected in [
            ({"tasks-tab","empty-unlocked"}, ("tasks", None)),
            ({"tasks-tab","claim-all","empty-unlocked"}, None),
            ({"tasks-tab","rewards-tab","claim-all"}, None),
            ({"tasks-tab"}, None),
        ]:
            def control(_,name):
                return name if name in {"title","close",*controls} else None
            with self.subTest(controls=controls), patch.object(book,"control",side_effect=control):
                self.assertEqual(book.page("frame"),expected)
                if expected:
                    client = Mock()
                    self.assertEqual(book.claim_tab(client,ledger(),"frame","tasks")[0]["status"],"nothing_available")
                    client.click.assert_not_called()


class SeedTests(unittest.TestCase):
    def test_missing_crop_keeps_available_one_star_seeds_at_front_across_pages(self):
        # Two rows per viewport, one-row scroll. Non-priority and higher-grade
        # wheat remain in the queue and share the same (non-target) classification.
        items = [None,"金麦",None,None,None,None,None,"云棉",None]
        offset = 0
        client = Mock()
        def view(_):
            return {(x,y):name for (x,y),name in
                    zip([(x,y) for y in (303,410) for x in (378,482,586)],items[offset:offset+6])}
        def scroll(_,frame,direction):
            nonlocal offset
            old = offset
            offset = max(0,min(len(items)-6,offset-direction*3))
            return frame, offset != old
        def drag(_,source,dest):
            positions = list(view(None))
            items.insert(offset+positions.index(dest),items.pop(offset+positions.index(source)))
        def wait(check, **_):
            self.assertTrue(check("frame"))
            return "frame"
        client.frame.return_value = "frame"
        client.wait.side_effect = wait
        with patch.object(seeds,"open_seed_warehouse",return_value="frame"), patch.object(seeds,"end_panel"), \
                patch.object(seeds,"warehouse",return_value=True), patch.object(seeds,"high_star",return_value=False), \
                patch.object(seeds,"seed_view",side_effect=view), patch.object(seeds,"scroll",side_effect=scroll), \
                patch.object(seeds,"drag",side_effect=drag):
            result = seeds.prioritize_seeds(client,ledger())
        self.assertEqual(result,{"status":"verified","first":["云棉","金麦"],"not_in_queue":["月麻"],"high_star":False})
        self.assertEqual(items[:2],["云棉","金麦"])
        client.click.assert_not_called()


class EggTests(unittest.TestCase):
    @unittest.skipUnless(importlib.util.find_spec("cv2"),"requires OpenCV")
    def test_local_body_template_requires_shape_and_pattern(self):
        from PIL import Image,ImageDraw
        with tempfile.TemporaryDirectory() as tmp, patch.object(egg_body,"runtime_root",return_value=Path(tmp)):
            folder=Path(tmp)/"config/azur/egg-bodies"
            folder.mkdir(parents=True)
            ref=Image.new("RGBA",(62,70)); draw=ImageDraw.Draw(ref)
            draw.ellipse((2,1,59,68),fill=(210,160,110,255))
            draw.arc((8,11,48,56),25,263,fill=(166,113,75,255),width=5)
            ref.save(folder/"verified.png")
            frame=Image.new("RGB",(1280,720),(40,68,36))
            self.assertIsNone(egg_body.body_point(frame))
            frame.paste(ref,(781,389),ref)
            x,y=egg_body.body_point(frame)
            self.assertAlmostEqual(x,812,delta=3)
            self.assertAlmostEqual(y,458,delta=3)

    @unittest.skipUnless(importlib.util.find_spec("cv2"),"requires OpenCV")
    def test_clamped_view_can_still_verify_a_nest_inside_its_canvas(self):
        import numpy as np
        frame = Mock(size=(640,360))
        # Twice the atlas pixels per native screenshot pixel, with a world offset.
        matrix = np.array([[2.,0,100],[0,2.,200]])
        points = {(500,500),(110,500),(500,900)}
        self.assertEqual(eggs.points_in_canvas(frame,matrix,points),{(500,500)})

    def test_flight_stops_to_inspect_a_marker_refreshed_between_viewpoints(self):
        client,atlas,refresh = Mock(),Mock(),Mock(confirmed_switches=0)
        def observe(frame,*_):
            refresh.confirmed_switches+=1
            return frame
        refresh.observe.side_effect=observe
        def fly(c,a,site,**options):
            options["on_navigation_frame"]("airborne",a,[10,20])
            self.fail("continued flying past the new egg")
        with patch.object(eggs,"approach",side_effect=fly),patch.object(eggs,"words",return_value=[]), \
                patch.object(eggs,"field_eggs",return_value=[{"distance_m":55}]):
            self.assertEqual(eggs.fly_to_view(client,atlas,{"x":40,"y":50},20,refresh),"egg_along_route")
        client.release.assert_called_once()

    def test_refresh_reads_the_two_confirmed_airborne_switches(self):
        client, atlas, refresh = Mock(), Mock(), Mock(confirmed_switches=4)
        def observe(*_):
            refresh.confirmed_switches += 1
        refresh.observe.side_effect = observe
        refresh.flight_sample.side_effect = lambda frame:(frame,{"flying":True})
        with patch.object(eggs,"position",return_value=([10,30],42)), patch.object(eggs,"field"), \
                patch.object(eggs,"open_map"),patch.object(eggs,"registered"),patch.object(eggs.time,"sleep"), \
                patch.object(eggs,"words",return_value=[]), \
                patch.object(eggs,"minimap_eggs",side_effect=([[42,47]],[[43,46]])), \
                patch.object(eggs,"field_eggs",return_value=[{"distance_m":55}]),patch.object(eggs,"visible_eggs",return_value=[]):
            sample,_ = eggs.refresh_egg_view(client,atlas,refresh)
        self.assertEqual(sample["confirmed_air_switches"],2)
        self.assertEqual(sample["pins"],[[42,47]])
        self.assertEqual(sample["field_distances_m"],[55])

    def test_hostile_group_objective_preempts_switch_or_forward_input(self):
        client,refresh=Mock(),Mock()
        with patch.object(eggs,"words",return_value=[{"text":"挑战目标","score":.99},{"text":"清理群落内的奇波0/2","score":.98}]):
            with self.assertRaises(eggs.EggEncounter):
                eggs.observe_flight(client,"frame","atlas",[1,2],refresh)
        client.release.assert_called_once()
        refresh.observe.assert_not_called()

    def test_existing_visible_marker_can_be_further_than_discovery_range(self):
        from types import SimpleNamespace
        valid={"distance_m":92,"score":.84,"distance_text":"92"}
        modules={"azp.screen_semantics":SimpleNamespace(detect_floating_markers=lambda *a,**k:[
                     {"distance_m":1,"score":.774,"distance_text":"1"},valid]),
                 "azp.ocr_engine":SimpleNamespace(get_ocr=Mock()),"numpy":Mock()}
        with patch.dict(sys.modules,modules),patch.object(eggs,"icon_centers",return_value=[]):
            self.assertEqual(eggs.field_eggs(Mock()),[valid])

    def test_turning_to_elevated_egg_is_not_a_stalled_forward_move(self):
        def mark(distance,x):
            return [{"distance_m":distance,"x":x,"y":620 if distance<=2 else 230,"err_x":x-960,"steer_dx":100}]
        reads = [mark(92,1300)]*7+[mark(92,990),mark(86,980),mark(2,960)]
        client=Mock()
        with patch.object(eggs,"minimap_position",return_value=None), \
                patch.object(eggs,"observe_flight",side_effect=lambda c,f,*args:f),patch.object(eggs,"check_encounter"), \
                patch("azur.takeoff.mount_mode",return_value="flying"), \
                patch.object(eggs,"field_eggs",side_effect=reads),patch.object(eggs.time,"sleep"):
            self.assertEqual(eggs.chase_egg(client,Mock(),[1,2],Mock()),"near_egg")
        self.assertEqual(client.backend.turn_camera.call_count,7)
        self.assertEqual(client.backend.hold_keys.call_args.args[0],["w","space"])

    def test_only_on_foot_egg_prompt_can_authorize_interaction(self):
        from types import SimpleNamespace
        modules={"azp.flight":SimpleNamespace(detect_mount_state=lambda *_:"flying"),
                 "azp.screen_semantics":SimpleNamespace(read_interact_prompt=lambda _:{"has_interact_f":True,"primary":"神秘的蛋？？"})}
        hud={"in_world_hud":True,"is_flying":True,"loading":False,"confirm_dialog":False,"in_combat":False,"hazard_vignette":False}
        with patch.dict(sys.modules,modules), patch.object(eggs,"observed_hud",return_value=hud):
            self.assertIsNone(eggs.selected_egg("frame"))
            modules["azp.flight"].detect_mount_state=lambda *_:"on_foot"
            hud["is_flying"]=False
            self.assertEqual(eggs.selected_egg("frame"),"神秘的蛋？？")

    def test_dismount_waits_for_blinking_near_marker_then_waits_for_foot(self):
        client=Mock()
        batches=iter((("blink","near"),("foot",),("foot",)))
        def wait(predicate,**_):
            return next(f for f in next(batches) if predicate(f))
        client.wait.side_effect=wait
        with patch("azur.takeoff.mount_mode",side_effect=lambda f:"on_foot" if f=="foot" else "flying"), \
                patch.object(eggs,"nearby_egg",side_effect=lambda f:{"distance_m":3,"y":640,"err_x":-60} if f=="near" else None), \
                patch.object(eggs,"selected_egg",side_effect=lambda f:"神秘的蛋？？" if f=="foot" else None):
            self.assertEqual(eggs.dismount_at_egg(client),"foot")
        client.key.assert_called_once_with("t")
        client.backend.hold_keys.assert_not_called()

    def test_tree_landing_aligns_only_with_a_fresh_nearby_nest(self):
        client,atlas=Mock(),Mock(map={"Id":"100000"})
        def wait(check,**_):
            self.assertTrue(check("air"))
            return "air"
        client.wait.side_effect=wait
        with patch.object(eggs,"position",side_effect=[([0,0],50),([12,0],60)]),patch.object(eggs,"field"), \
                patch.object(eggs,"minimap_eggs",return_value=[[12,0]]),patch.object(eggs,"approach") as align, \
                patch.object(eggs,"field_eggs",return_value=[{"distance_m":3,"y":850}]), \
                patch.object(eggs,"face_puzzle",return_value=True),patch.object(eggs,"check_encounter"), \
                patch("azur.takeoff.mount_mode",return_value="flying"):
            eggs.center_above_nest(client,atlas)
        self.assertEqual(align.call_args.args[2]["x"],12)
        client.key.assert_not_called()

    def test_species_egg_requires_the_actual_obtained_card(self):
        title={"text":"获得！","center":(963,284),"score":.98}
        name={"text":"火花雀蛋","center":(960,733),"score":.99}
        with patch.object(eggs,"words",return_value=[title,name]):
            self.assertEqual(eggs.showcase("card"),"火花雀蛋")
        with patch.object(eggs,"words",return_value=[name]):
            self.assertIsNone(eggs.showcase("shop"))

    def test_named_card_verifies_one_egg_even_beside_another_interaction(self):
        client = Mock()
        client.frame.return_value = "before"
        frames = iter(("obtained","back"))
        def wait(check,**_):
            frame = next(frames)
            self.assertTrue(check(frame))
            return frame
        client.wait.side_effect = wait
        selected = lambda f:"神秘的蛋？？" if f in ("before","back") else None
        with patch.object(eggs,"pickup_lines",return_value=set()),patch.object(eggs,"world",side_effect=lambda f:f=="back"), \
                patch.object(eggs,"showcase",side_effect=lambda f:"火花雀蛋" if f=="obtained" else None):
            result = eggs.collect(client,ledger(),"egg/example",[4,6],"before",selected)
        self.assertEqual((result["egg"],result["egg_prompt_after"]),("火花雀蛋","神秘的蛋？？"))
        client.key.assert_called_once_with("f")

    def test_live_pickup_dismounts_before_f_and_preserves_unresolved_receipt(self):
        xy = [10,20]
        client, atlas, refresh = Mock(), Mock(map={"Id":"100000"}), Mock()
        events = []
        for unknown in (False,True):
            journal = ledger()
            events.clear()
            def pickup(client,journal,key,where,frame):
                events.append("pickup")
                self.assertEqual(where,xy)
                if unknown:
                    journal.rows[key] = {"status":"pending","evidence":"test-receipt"}
                    raise ScreenTimeout("no receipt")
                return {"status":"verified"}
            with patch.object(eggs,"chase_egg",return_value="near_egg"), patch.object(eggs,"center_above_nest"), \
                    patch.object(eggs,"dismount_at_egg",side_effect=lambda c,**kw:events.append("dismount")), \
                    patch.object(eggs,"position",return_value=(xy,14)), patch.object(eggs,"field"), \
                    patch.object(eggs,"collect",side_effect=pickup):
                out = eggs.collect_nearby(client,atlas,refresh,journal,xy,xy)
            self.assertEqual(events,["dismount","pickup"])
            self.assertEqual(bool(out.get("interrupted")),unknown)
            if unknown:
                self.assertEqual(out["evidence"],"test-receipt")

    def test_three_maps_and_empty_map_canvas_still_requires_flight_check(self):
        result,code = azur_workflow.main(["world","--stage","egg"])
        self.assertEqual((code,result["maps"],result["input_sent"]),(0,["100000","101000","200000"],False))
        atlas = Mock(map={"Id":"200000"})
        for gaps, flight_status, expected in (([],"scanned","scanned"), ([(100,30)],"scanned","partial"),
                                               ([],"flight_unavailable","partial")):
            j = ledger()
            with patch.object(eggs,"Journal",return_value=j), patch.object(eggs,"flight_sites",return_value=set()), \
                    patch.object(eggs,"survey",return_value=([],3,gaps)), \
                    patch.object(eggs,"fly_survey",return_value={"status":flight_status,"pickups":[]}) as fly:
                c = Mock()
                out = eggs.gather_eggs(c,atlas,None)
                self.assertEqual(out["status"],expected)
                fly.assert_called_once_with(c,atlas,[],None,j)

    def test_disappeared_map_hint_is_not_used_for_travel(self):
        atlas = Mock(map={"Id":"100000"})
        with patch.object(eggs,"Journal",return_value=ledger()), patch.object(eggs,"flight_sites",return_value=set()), \
                patch.object(eggs,"survey",return_value=([[10,20]],2,[])), \
                patch.object(eggs,"select_map"), patch.object(eggs,"tile_view",return_value=("frame",object())), \
                patch.object(eggs,"visible_eggs",return_value=[]), \
                patch.object(eggs,"fly_survey",return_value={"status":"scanned","pickups":[]}) as fly:
            result = eggs.gather_eggs(Mock(),atlas,None)
        self.assertEqual(fly.call_args.args[2],[])
        self.assertEqual(result["status"],"partial")

    def test_egg_survey_starts_and_counts_center_instead_of_patrol_exclusion(self):
        from azur.patrol_area import CITY_CENTER, CITY_MAP

        client, atlas = Mock(), Mock()
        atlas.map = {"Id": CITY_MAP}
        sample = {"position": CITY_CENTER, "adventure_pins": [], "minimap_pins": [],
                  "minimap_unlocalized": False, "field_distances_m": []}
        with patch.object(eggs, "flight_sites", return_value=[CITY_CENTER]), \
                patch.object(eggs, "field"), patch.object(eggs, "open_map"), \
                patch.object(eggs, "map_fit", return_value=True), \
                patch.object(eggs, "position", return_value=(CITY_CENTER, 20)), \
                patch.object(eggs, "travel") as transfer, \
                patch.object(eggs, "refresh_egg_view", return_value=(sample, None)), \
                patch("azur.rare.Refresh") as preflight:
            result = eggs.fly_survey(client, atlas, [], 1, Mock())
        self.assertEqual((result["status"], result["unvisited_sites"], result["excluded_sites"]),
                         ("scanned", 0, 0))
        self.assertEqual(result["samples"], [sample])
        transfer.assert_not_called()
        preflight.assert_called_once_with(client, atlas, landing=None, destination=CITY_CENTER,
                                          avoid_patrol_city=False)

    def test_mount_restriction_requires_the_games_own_message(self):
        client=Mock()
        client.wait.side_effect=lambda predicate,**kw:"notice" if predicate("notice") else self.fail()
        hud={"in_world_hud":True,"is_flying":False,"loading":False,"confirm_dialog":False,"in_combat":False,
             "hazard_vignette":False}
        with patch("azur.takeoff.mount_mode",return_value="unknown"),patch.object(eggs,"observed_hud",return_value=hud), \
                patch.object(eggs,"words",return_value=[{"text":"当前场景无法骑乘","score":.99}]):
            self.assertTrue(eggs.village_mount_restriction(client,"world"))
        client.key.assert_called_once_with("t")

    def test_require_new_egg_receipt_not_old_or_unrelated_loot(self):
        client = Mock()
        client.frame.return_value = "before"
        pickups = {"before":{"奇波蛋×1"}, "gone":{"奇波蛋×1","金币×10"},
                   "after":{"奇波蛋×1","普通奇波蛋·火×1"}}
        def wait(predicate, **_):
            self.assertFalse(predicate("gone"))
            self.assertTrue(predicate("after"))
            return "after"
        client.wait.side_effect = wait
        with patch.object(eggs,"pickup_lines",side_effect=lambda f: pickups[f].copy()), \
                patch.object(eggs,"selected_egg",side_effect=lambda f:"神秘的蛋" if f=="before" else None), \
                patch.object(eggs,"world",return_value=True), patch.object(eggs,"showcase",return_value=None):
            out = eggs.collect(client,ledger(),"egg/example",[90,40],"before")
        self.assertEqual(out["egg"],["普通奇波蛋·火×1"])
        client.key.assert_called_once_with("f")
        for label in ("调查","孵化","普通奇波蛋商店","奇波蛋巢穴","购买奇波蛋"):
            self.assertFalse(eggs.egg_name(label))
        self.assertTrue(eggs.egg_name("奇特的恩赞奇波蛋"))

    def test_unresolved_pickup_blocks_new_maps_and_takeover_propagates(self):
        journal = Mock(rows={"egg/100000/12-34":{"status":"pending"}})
        journal.require_resolved.side_effect = RuntimeError("unresolved")
        with patch.object(eggs,"Journal",return_value=journal), patch.object(eggs,"survey") as survey:
            with self.assertRaisesRegex(RuntimeError,"unresolved"):
                eggs.gather_eggs(Mock(),Mock(map={"Id":"101000"}),None)
            survey.assert_not_called()
        with patch.object(eggs,"Journal",return_value=ledger()), patch.object(eggs,"flight_sites",return_value=set()), \
                patch.object(eggs,"survey",side_effect=InputPaused("azur_STOP")), patch.object(eggs,"fly_survey") as travel:
            with self.assertRaises(InputPaused):
                eggs.gather_eggs(Mock(),Mock(map={"Id":"101000"}),None)
            travel.assert_not_called()

    @unittest.skipUnless(importlib.util.find_spec("cv2") and
                         (eggs.MARKERS / "tex_icon_mapnode_kiboegg.webp").is_file(), "requires prepared egg sprite and OpenCV")
    def test_project_pin_centers_and_reject_pale_terrain(self):
        import numpy as np
        from PIL import Image
        frame = Image.new("RGB",(1280,720),(217,205,171))
        matrix = np.array([[2.,0,50],[0,2.,10]])
        self.assertEqual(eggs.visible_eggs(frame,matrix),[])
        with Image.open(eggs.MARKERS / "tex_icon_mapnode_kiboegg.webp") as resource:
            icon = resource.convert("RGBA").resize((27,32))
        for x in (440,590):
            frame.paste(icon,(x,310),icon)
        hits = sorted(eggs.visible_eggs(frame,matrix))
        self.assertEqual(len(hits),2)
        for (x,y), left in zip(hits,(440,590)):
            self.assertAlmostEqual(x,(left+13.5)*2+50,delta=3)
            self.assertAlmostEqual(y,326*2+10,delta=3)
