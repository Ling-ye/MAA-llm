import contextlib
import datetime as dt
import io
import json
from pathlib import Path
import struct
import sys
import tempfile
import unittest
from unittest.mock import patch
import zlib

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import mumu_guest as g



class DutyDeploymentTests(unittest.TestCase):
    def test_weekly_dispatch_map_can_pulse_but_reward_cannot_change(self):
        from PIL import Image, ImageDraw
        def frame(change=None,badge=True):
            image=Image.new("RGB",(1920,1080),(25,40,60))
            draw=ImageDraw.Draw(image)
            if badge:
                draw.rectangle((652,783,672,804),fill=(250,119,56))
            if change:
                draw.rectangle(change,fill="white")
            data=io.BytesIO()
            image.save(data,format="PNG")
            return data.getvalue()
        original=frame()
        g.same_weekly_dispatch(original,frame((435,660,470,679)))
        for other in (frame((74,748,85,761)),frame((627,815,641,827)),
                      frame((1650,812,1668,832)),frame(badge=False)):
            with self.assertRaises(g.Blocked):
                g.same_weekly_dispatch(original,other)
        with self.assertRaises(g.Blocked):
            g.same_weekly_dispatch(frame(badge=False),frame(badge=False))

    def test_objective_only_ignores_background_with_identical_bright_text(self):
        from PIL import Image,ImageDraw
        original=Image.new("RGB",(1920,1080),(88,68,44))
        ImageDraw.Draw(original).rectangle((110,155,178,183),fill="white")
        moved=original.copy()
        ImageDraw.Draw(moved).rectangle((200,157,208,181),fill=(145,86,44))
        self.assertTrue(g.unchanged_duty_objective(original,moved))
        moved.putpixel((157,170),(50,50,50))
        self.assertFalse(g.unchanged_duty_objective(original,moved))
    def test_daily_supply_only_timer_digits_may_change(self):
        from PIL import Image, ImageDraw
        def frame(box):
            im = Image.new("RGB", (1920,1080), (20,20,20))
            draw = ImageDraw.Draw(im)
            draw.rectangle((1585,350,1790,410), fill=(150,68,68))
            draw.rectangle((1670,365,1685,390), fill="white")
            draw.rectangle(box, fill="blue")
            buf = io.BytesIO()
            im.save(buf, format="PNG")
            return buf.getvalue()
        first = frame((1695,320,1710,335))
        second = frame((1725,322,1740,340))
        g.check_first_daily_supply(first, second, first)
        for box in ((1644,371,1680,391), (822,220,832,244), (100,770,122,787), (1664,346,1669,350)):
            with self.assertRaises(g.Blocked):
                g.check_first_daily_supply(first, second, frame(box))


    def test_only_motion_outside_reviewed_duty_controls_is_tolerated(self):
        from PIL import Image, ImageDraw

        def screen(change=None):
            im = Image.new("RGB", (1920,1080), (80,80,80))
            draw = ImageDraw.Draw(im)
            draw.rectangle((740,920,1170,990), fill=(247,189,64))
            for x,y in ((155,165),(800,52),(1400,44),(1390,319),(902,951)):
                draw.rectangle((x,y,x+15,y+15), fill="white")
                draw.rectangle((x+16,y,x+31,y+15), fill="black")
            if change:
                draw.rectangle(change, fill="red")
            buf = io.BytesIO()
            im.save(buf, format="PNG")
            return buf.getvalue()

        original = screen()
        moving = screen((380,300,455,359))
        g.check_duty_deployment(original, moving, moving)
        for box in ((150,160,165,180),(790,50,820,65),(1380,40,1410,65),
                    (1390,300,1435,340),(890,945,939,962),(790,920,827,961)):
            with self.assertRaises(g.Blocked):
                g.check_duty_deployment(original, moving, screen(box))


class AnniversaryTitleTests(unittest.TestCase):
    def test_foreground_survives_animation_but_not_translation_or_wrong_text(self):
        w, h = 130, 51
        mask = g.TITLE_ANNIVERSARY_MASK
        pixels = {i for i in range(w*h) if mask >> i & 1}

        def make(points, bg=65, fg=252):
            return g.title_text(w, h, [fg if i in points else bg for i in range(w*h)])

        original = make(pixels)
        noise = {i for i in sorted(pixels)[10:25]}
        varying = make(pixels - noise, bg=128)
        self.assertTrue(g.same_control(g.TITLE_TEXT, original, varying))
        self.assertFalse(g.reviewed_start_text(make({i + 1 for i in pixels})))
        wrong = {i//w*w + (w-1-i%w) for i in pixels}
        self.assertFalse(g.reviewed_start_text(make(wrong)))
        with self.assertRaisesRegex(g.Blocked, "distinct bright"):
            make(pixels, fg=180)


def png(color):
    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data))
    row = b"\x00" + b"\x00\x01\x02\x04\x05\x06" * 80 + bytes((color, 3, 4, color, 6, 8)) * 80
    return g.PNG + chunk(b"IHDR", struct.pack(">IIBBBBB", 320, 180, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(row * 180)) + chunk(b"IEND", b"")


def glyph_png(background=180, dx=0, kind="left"):
    def chunk(tag,data):
        return struct.pack(">I",len(data))+tag+data+struct.pack(">I",zlib.crc32(tag+data))
    rows=[]
    for y in range(180):
        row=bytearray(b"\0")
        for x in range(320):
            k=background+((x//12+y//18)%9)
            if 24 <= y <= 64:
                slope=abs(y-44)
                if (kind=="left" and abs(x-(42+dx+slope))<=4 or
                    kind=="right" and abs(x-(64+dx-slope))<=4 or
                    kind=="cross" and min(abs(x-(44+dx+slope)),abs(x-(64+dx-slope)))<=4):
                    k=45
            row.extend((k,k,k))
        rows.append(row)
    return (g.PNG+chunk(b"IHDR",struct.pack(">IIBBBBB",320,180,8,2,0,0,0))+
            chunk(b"IDAT",zlib.compress(b"".join(rows)))+chunk(b"IEND",b""))


class CommissionTextTest(unittest.TestCase):
    def test_stable_bright_shape_allows_boundary_noise_but_not_dimmed_or_moved(self):
        # Generic synthetic two-component mask, not game artwork. Calibrate this
        # fixture locally only; production keeps independent reviewed digests.
        w, h = 87, 50
        pixels = [0] * (w * h)
        core = [y*w+x for y in range(8, 33) for x in
                (*range(17, 25), *range(64, 71))]
        for i in core:
            pixels[i] = 205
        for x in range(25, 30):
            pixels[9*w+x] = 195
        expected_bright = g.pixel_mask_digest(core)
        expected_coarse = g.occupied_tiles_digest(
            (i for i, v in enumerate(pixels) if v>=195), w, h)
        varied = pixels.copy()
        varied[9*w+25] = 194
        varied[10*w+25] = 195
        with patch.object(g,"COMMISSION_BRIGHT_CORE",expected_bright), patch.object(
            g,"COMMISSION_COARSE",expected_coarse
        ):
            first = g.commission_text(w,h,pixels)
            second = g.commission_text(w,h,varied)
            self.assertNotEqual(first["digest"],second["digest"])
            self.assertTrue(g.same_control(g.COMMISSION_TEXT,first,second))
            dimmed = [int(v*0.6) for v in pixels]
            shifted = [0] + pixels[:-1]
            wrong_shape = pixels.copy()
            wrong_shape[8*w+18] = 0
            wrong_shape[9*w+23] = 200
            for blocked in (dimmed,shifted,wrong_shape,pixels[:-1]):
                with self.assertRaises(g.Blocked):
                    g.commission_text(w,h,blocked)


class GuestCliTests(unittest.TestCase):
    def test_prewar_dismiss_needs_exact_original_and_is_single_use(self):
        from mumu_daily import game_day
        try:
            from PIL import Image, ImageDraw
        except ImportError:
            self.skipTest("needs Pillow for synthetic PNG")
        pic = Image.new("RGB", (1920,1080), "#112233")
        draw = ImageDraw.Draw(pic)
        draw.rectangle((830,922,1070,962), fill="white")
        draw.rectangle((1670,799,1810,866), fill="#b83333")
        draw.rectangle((1725,820,1750,841), fill="white")
        out = io.BytesIO()
        pic.save(out, format="PNG")
        self.image = out.getvalue()
        _, start = self.cli("probe")
        first = self.root / start["probe"]
        meta = g.load(first)
        name = "prewar-signin"
        xy = [1740,832]
        before = dict(day=game_day(g.utcnow()), facts=dict(slot=7,confirm_xy=xy),
                      binding={k:self.cfg[k] for k in ("vm_index","serial")},
                      guest_identity=meta["identity"],
                      guest_proof={"path":start["probe"],"sha256":g.sha(first.read_bytes())})
        with patch("mumu_daily.load_record", return_value={"status":"reserved","before":before}), patch(
                "mumu_daily.current_items",return_value=[name]):
            code, res = self.cli("tap","--probe-proof",start["probe"],"--reviewed-frame",
                                 "--xy","1740","832","--item",name)
            self.assertEqual(code,0,res)
            _, anchor = self.cli("probe","--anchor","810","908","1110","982")
            def close():
                return self.cli("tap","--probe-proof",anchor["probe"],"--reviewed-frame",
                                "--xy","960","945","--navigation")
            before["facts"]["confirm_xy"] = [1740,610]
            self.expect_blocked(close(),"exact submitted")
            before["facts"]["confirm_xy"] = xy
            before["facts"]["slot"] = 6
            self.expect_blocked(close(),"exact submitted")
            before["facts"]["slot"] = 7
            self.assertEqual(close()[0],0)
            self.expect_blocked(close(),"exact submitted")
            self.assertEqual(len(self.inputs),2)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.cfg = dict(serial="127.0.0.1:5555", vm_index=1, adb_path="adb.exe", mumu_cli="mumu-cli.exe")
        self.package = g.PACKAGES["gf2"]
        self.vm = dict(is_android_started=True, adb_host_ip="127.0.0.1", adb_port=5555)
        self.resumed = self.focus = self.package + "/.MainActivity"
        self.pid = b"47\n"
        self.device = b"device\n"
        self.boot = b"00000000-0000-4000-8000-000000000123\n"
        self.image = png(10)
        self.calls = []
        self.auth = []
        self.inputs = []
        self.post_input = None
        self.on_capture = None

    def command(self, argv):
        self.calls.append(tuple(argv))
        if argv[0] == "mumu-cli.exe":
            self.assertEqual(argv, ["mumu-cli.exe", "info", "-v", "1"])
            return json.dumps(self.vm).encode()
        self.assertEqual(argv[:3], ["adb.exe", "-s", self.cfg["serial"]])
        cmd = argv[3:]
        if cmd == ["get-state"]:
            return self.device
        if cmd == ["shell", "pm", "path", self.package]:
            return b"package:/data/app/fixture/base.apk\n"
        if cmd == ["shell", "dumpsys", "activity", "activities"]:
            return f"topResumedActivity=ActivityRecord{{foo u0 {self.resumed} t2}}\n".encode()
        if cmd == ["shell", "dumpsys", "window", "displays"]:
            return f"mCurrentFocus=Window{{123 u0 {self.focus}}}\n".encode()
        if cmd == ["shell", "pidof", self.package]:
            return self.pid
        if cmd == ["shell", "cat", "/proc/sys/kernel/random/boot_id"]:
            return self.boot
        if cmd == ["exec-out", "screencap", "-p"]:
            if self.on_capture:
                self.on_capture()
            return self.image
        if cmd[:3] in (["shell", "input", "tap"], ["shell", "input", "swipe"]):
            self.inputs.append(tuple(cmd))
            if self.post_input:
                self.post_input()
            return b""
        self.fail(f"Unexpected child command: {cmd!r}")

    def cli(self, *args, game="gf2"):
        output = io.StringIO()
        with contextlib.redirect_stdout(output), patch.object(g.time, "sleep"):
            code = g.main([*args, "--game", game], root=self.root,
                          load_config=lambda _: self.cfg, command=self.command,
                          authorize=self.auth.append)
        return code, json.loads(output.getvalue())

    def probe(self):
        code, result = self.cli("probe")
        self.assertEqual(code, 0, result)
        self.assertFalse(result["game_action_performed"])
        self.assertEqual(result["frame"]["raw_size"], [320, 180])
        return result

    def tap(self, result, *options):
        return self.cli("tap", "--probe-proof", result["probe"], "--reviewed-frame",
                        "--xy", "11", "22", *options)

    def expect_blocked(self, result, why):
        code, response = result
        self.assertEqual(code, 2, response)
        self.assertEqual(response["status"], "blocked")
        self.assertFalse(response["game_action_performed"])
        self.assertIn(why, response["reason"])

    def test_relic_supply_native_once_even_with_fresh_probe(self):
        from gf2_calendar import RELIC_SUPPLY
        moment = dt.datetime(2026, 12, 18, 10, tzinfo=dt.timezone.utc)
        row = {"status":"reserved", "before":{"facts":{"control":"领取","price":0,"depth":2},
               "binding":{k:self.cfg[k] for k in ("vm_index","serial")}}}
        def reviewed():
            probe = self.probe()
            data = (self.root / probe["probe"]).read_bytes()
            meta = json.loads(data)
            row["before"].update(guest_identity=meta["identity"], guest_proof={"sha256":g.sha(data)},
                                 screens={"primary":meta["frame"]})
            return probe
        def run(probe):
            return self.cli("source-free-claim","--probe-proof",probe["probe"],"--reviewed-frame",
                            "--item",RELIC_SUPPLY)
        with patch.object(g, "utcnow", return_value=moment), patch(
                "mumu_daily.load_record", return_value=row), patch("gf2_reward_claim.prepare") as prepare:
            first = reviewed()
            self.expect_blocked(self.tap(first,"--item",RELIC_SUPPLY), "native recognition")
            submit = unittest.mock.Mock()
            prepare.return_value = (submit, {"entry":"fixture"})
            self.assertEqual(run(first)[0], 0)
            self.expect_blocked(run(reviewed()), "already submitted")
            submit.assert_called_once_with()
            prepare.assert_called_once()
            self.assertEqual(self.inputs, [])

    def test_source_claim_reuses_reservation_and_never_falls_back_to_coordinates(self):
        probe = self.probe()
        frame = json.loads((self.root / probe["probe"]).read_text("utf8"))
        before = {"binding":{k:self.cfg[k] for k in ("vm_index","serial")},
                  "guest_identity":frame["identity"],"facts":{"daily_activity_rewards_only":True},
                  "screens":{"primary":{"sha256":frame["frame"]["sha256"]}}}
        args = ("source-daily-reward","--probe-proof",probe["probe"],"--reviewed-frame","--item","daily-rewards")
        with patch("mumu_daily.load_record", return_value=None), patch("gf2_source.prepare_reward") as prepare:
            self.expect_blocked(self.cli(*args), "reservation")
            prepare.assert_not_called()
        with patch("mumu_daily.load_record", return_value={"status":"reserved","before":before}), patch(
                "gf2_source.prepare_reward") as prepare:
            calls=[]
            def submit():
                entries=list((self.root/"state/guest-steps").glob("*-source-daily-reward.json"))
                self.assertEqual(len(entries),1)
                self.assertEqual(json.loads(entries[0].read_text("utf8"))["source"]["entry"],"fixture")
                calls.append(True)
            prepare.return_value = (submit,{"entry":"fixture"})
            code,result=self.cli(*args)
            self.assertEqual((code,result["status"]),(0,"input_sent_effect_unverified"))
            next_frame=self.probe()
            self.expect_blocked(self.cli("source-daily-reward","--probe-proof",next_frame["probe"],"--reviewed-frame",
                                         "--item","daily-rewards"),"already submitted")
            self.assertEqual(calls,[True])
            self.assertEqual(self.inputs,[])

    def test_activity_confirmation_matches_exact_probe_and_point(self):
        import mumu_daily as d
        from gf2_zero_stamina import scope_key
        result = self.probe()
        probe = self.root / result["probe"]
        doc = json.loads(probe.read_text(encoding="utf-8"))
        at = g.stamp(doc["captured_at"])
        item = scope_key(dict(mode="event-stage", activity="synthetic event", stage="S-1", difficulty="normal",
                              cycle="c1", attempt=1, quota_type="free-attempt"))
        bound = {key:self.cfg[key] for key in ("vm_index","serial")}
        record = dict(status="reserved", before=dict(binding=bound, guest_identity=doc["identity"],
                      guest_proof={"sha256":g.sha(probe.read_bytes())}, facts=dict(
                      entry_tap_xy=[11,22], window_start=(at-dt.timedelta(seconds=1)).isoformat(),
                      window_end=(at+dt.timedelta(hours=1)).isoformat())))
        with patch.object(d, "load_record",return_value=record):
            bad = self.cli("tap", "--probe-proof", result["probe"], "--reviewed-frame",
                           "--xy","12","22","--item",item)
            self.expect_blocked(bad,"exact entry tap")
            code, response = self.tap(result, "--item", item)
            self.assertEqual(code,0,response)
            self.assertTrue(response["game_action_performed"])
            self.expect_blocked(self.tap(result,"--item",item),"File exists")
        self.assertEqual(len(self.inputs),1)

    def test_probe_tap_new_proof_and_one_shot(self):
        before = self.probe()
        self.assertEqual(self.auth, [])
        self.assertEqual(self.inputs, [])
        self.post_input = lambda: setattr(self, "image", png(30))
        code, after = self.tap(before, "--navigation")
        self.assertEqual(code, 0, after)
        self.assertEqual(after["status"], "input_sent_effect_unverified")
        self.assertNotEqual(after["probe"], before["probe"])
        self.assertNotEqual(after["frame"]["sha256"], before["frame"]["sha256"])
        self.assertEqual(self.inputs, [("shell", "input", "tap", "11", "22")])
        self.assertEqual(self.auth, ["gf2"])
        self.image = png(10)
        self.expect_blocked(self.tap(before, "--navigation"), "exists")
        self.assertEqual(len(self.inputs), 1)

    def test_invalid_native_and_stop_avoid_any_command(self):
        self.expect_blocked(self.cli("probe", game="endfield"), "not a MuMu guest")
        (self.root / "STOP").touch()
        self.expect_blocked(self.cli("probe"), "STOP")
        self.assertFalse(self.calls)

    def test_stop_between_capture_and_input(self):
        before = self.probe()
        self.on_capture = lambda: (self.root / "STOP").touch()
        self.expect_blocked(self.tap(before, "--navigation"), "STOP")
        self.assertFalse(self.inputs)

    def test_identity_changes_and_focus_overlay(self):
        self.vm["adb_port"] = 5556
        self.expect_blocked(self.cli("probe"), "different serial")
        self.assertEqual(len(self.calls), 1)
        self.vm["adb_port"] = 5555
        self.device = b"offline\n"
        self.expect_blocked(self.cli("probe"), "not already online")
        self.device = b"device\n"
        self.focus = "com.android.systemui/.GrantPermissionsActivity"
        self.expect_blocked(self.cli("probe"), "both resumed and focused")
        self.focus = self.resumed
        self.on_capture = lambda: setattr(self, "pid", b"48\n")
        self.expect_blocked(self.cli("probe"), "changed during capture")
        self.assertFalse(self.inputs)

    def test_different_resumed_package_and_ambiguous_pid_block(self):
        target = self.resumed
        self.resumed = "com.example.other/.Main"
        self.expect_blocked(self.cli("probe"), "both resumed and focused")
        self.resumed = target
        self.pid = b"47 48\n"
        self.expect_blocked(self.cli("probe"), "process or boot identity ambiguous")
        self.assertFalse(self.inputs)

    def test_forged_changed_and_stale_proof_block_before_input(self):
        before = self.probe()
        receipt = self.root / before["probe"]
        picture = self.root / before["frame"]["path"]
        evidence = picture.read_bytes()
        picture.write_bytes(png(60))
        self.expect_blocked(self.tap(before, "--navigation"), "PNG changed")
        picture.write_bytes(evidence)
        at = dt.datetime.fromisoformat(before["captured_at"]) + dt.timedelta(seconds=g.TTL + 1)
        with patch.object(g, "utcnow", return_value=at):
            self.expect_blocked(self.tap(before, "--navigation"), "expired")
        self.image = png(15)
        self.expect_blocked(self.tap(before, "--navigation"), "state or frame changed")
        self.image = evidence
        body = json.loads(receipt.read_text(encoding="utf-8"))
        body["identity"]["pid"] = 10
        receipt.write_text(json.dumps(body), encoding="utf-8")
        self.expect_blocked(self.tap(before, "--navigation"), "invalid guest probe integrity")
        self.assertFalse(self.inputs)

    def test_requires_exact_scope_and_raw_bounds(self):
        before = self.probe()
        self.expect_blocked(self.tap(before), "choose non-spending navigation")
        self.expect_blocked(self.tap(before, "--item", "tea"), "matching reservation")
        self.expect_blocked(self.cli("swipe", "--probe-proof", before["probe"], "--reviewed-frame",
                                     "--navigation", "--xy", "11", "22", "320", "100", "700"),
                            "outside guest frame")
        self.assertFalse(self.inputs)

    def test_uncertain_post_input_returns_unknown_and_keeps_reservation(self):
        before = self.probe()
        self.post_input = lambda: setattr(self, "focus", "com.android.systemui/.PermissionPrompt")
        code, after = self.tap(before, "--navigation")
        self.assertEqual(code, 3, after)
        self.assertEqual(after["status"], "unknown_after_submission")
        self.assertIsNone(after["game_action_performed"])
        self.assertTrue(after["do_not_retry"])
        self.focus, self.post_input = self.resumed, None
        self.expect_blocked(self.tap(before, "--navigation"), "unconfirmed")
        self.expect_blocked(self.tap(self.probe(), "--navigation"), "unconfirmed")
        self.assertEqual(len(self.inputs), 1)

    def test_uncertain_navigation_needs_new_visual_ack_before_different_step(self):
        before = self.probe()
        self.post_input = lambda: setattr(self, "focus", "com.android.systemui/.PermissionPrompt")
        code, _ = self.tap(before,"--navigation")
        self.assertEqual(code,3)
        self.focus,self.post_input = self.resumed,None
        self.expect_blocked(self.cli("acknowledge","--probe-proof",before["probe"],
                            "--reviewed-frame","--reason","synthetic result reviewed"),"newly verified")
        after = self.probe()
        code,outcome = self.cli("acknowledge","--probe-proof",after["probe"],"--reviewed-frame",
                                "--reason","synthetic result reviewed")
        self.assertEqual(code,0,outcome)
        self.assertFalse(outcome["game_action_performed"])
        self.assertEqual(len(self.inputs),1)
        self.expect_blocked(self.tap(before,"--navigation"),"exists")
        code,_ = self.tap(self.probe(),"--navigation")
        self.assertEqual(code,0)

    def test_exact_navigation_anchor_accepts_outside_change_only(self):
        code,before = self.cli("probe","--anchor","4","4","100","60")
        self.assertEqual(code,0,before)
        self.image = png(30)  # change only far to the right of the reviewed rectangle
        code,after = self.tap(before,"--navigation")
        self.assertEqual(code,0,after)
        self.assertEqual(len(self.inputs),1)
        code,before = self.cli("probe","--anchor","160","4","260","60")
        self.assertEqual(code,0,before)
        self.image = png(31)
        self.expect_blocked(self.cli("tap","--probe-proof",before["probe"],"--reviewed-frame",
                           "--navigation","--xy","200","20"),"navigation anchor changed")
        self.assertEqual(len(self.inputs),1)

    def glyph_probe(self):
        self.image=glyph_png()
        code,result=self.cli("probe","--anchor","12","8","112","88","--anchor-profile","dark-glyph")
        self.assertEqual(code,0,result)
        self.assertEqual(result["navigation_anchor"]["profile"],"dark-glyph")
        return result

    def glyph_tap(self, proof, x=47, y=44, options=("--navigation",)):
        return self.cli("tap","--probe-proof",proof["probe"],"--reviewed-frame","--xy",str(x),str(y),*options)

    def test_dark_control_with_changed_background_checks_two_live_frames(self):
        before=self.glyph_probe()
        seq=iter((glyph_png(150),glyph_png(210),glyph_png(195,kind="right")))
        self.on_capture=lambda:setattr(self,"image",next(seq))
        code,result=self.glyph_tap(before)
        self.assertEqual(code,0,result)
        self.assertEqual(len(self.inputs),1)
        self.assertNotEqual(result["frame"]["sha256"],before["frame"]["sha256"])

    def test_dark_control_rejects_shift_removed_and_wrong_controls(self):
        before=self.glyph_probe()
        for label,im,text in (
            ("one-pixel shift", glyph_png(190,dx=1), "dark control shifted"),
            ("five-pixel shift", glyph_png(190,dx=5), "dark control shifted"),
            ("wrong arrow", glyph_png(210,kind="right"), "dark control shifted"),
            ("removed", glyph_png(195,kind="none"), "isolated contrasting dark control"),
        ):
            with self.subTest(label=label):
                self.image=im
                self.expect_blocked(self.glyph_tap(before),text)
                self.assertFalse(self.inputs)

    def test_second_glyph_mismatch_and_tap_outside_never_submit(self):
        before=self.glyph_probe()
        seq=iter((glyph_png(170),glyph_png(210,kind="right")))
        self.on_capture=lambda:setattr(self,"image",next(seq))
        self.expect_blocked(self.glyph_tap(before),"second fresh frame")
        self.on_capture=None
        self.image=glyph_png(175)
        self.expect_blocked(self.glyph_tap(before, x=103),"visible control bounds")
        self.assertFalse(self.inputs)

    def test_glyph_profile_never_swipes_or_mutates_reserved_item(self):
        before=self.glyph_probe()
        self.expect_blocked(self.cli("swipe","--probe-proof",before["probe"],"--reviewed-frame",
                            "--navigation","--xy","47","44","58","53","700"),"only one non-spending navigation tap")
        with patch("mumu_daily.load_record",return_value={"status":"reserved","before":{
            "binding":{"vm_index":1,"serial":"127.0.0.1:5555"}}}):
            self.expect_blocked(self.glyph_tap(before,options=("--item","tea")),"non-spending navigation only")
        self.assertFalse(self.inputs)

    def test_png_checksum_and_format_not_just_signature(self):
        self.image = self.image[:-1] + bytes([self.image[-1] ^ 1])
        self.expect_blocked(self.cli("probe"), "checksum mismatch")
        self.assertFalse(self.inputs)


if __name__ == "__main__":
    unittest.main()
