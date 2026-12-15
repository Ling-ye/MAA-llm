import sys
import unittest
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from gf2_prewar import check_recovery, check_row
from supervised_evidence import Blocked, save


class PrewarTest(unittest.TestCase):
    def test_only_unrelated_animation_can_change(self):
        from PIL import Image, ImageDraw
        def frame(change=None):
            im = Image.new("RGB", (1920,1080))
            draw = ImageDraw.Draw(im)
            draw.rectangle((1660,534,1825,580), fill=(165,65,65))
            draw.rectangle((1720,550,1760,564), fill="white")
            if change:
                draw.rectangle(change, fill="gray")
            data = BytesIO()
            im.save(data, "PNG")
            return data.getvalue()
        original = frame()
        check_row(original, frame((620,300,980,480)), (1745,557))
        for box in ((150,510,300,570), (1160,530,1250,580), (1660,534,1825,580)):
            with self.assertRaises(Blocked):
                check_row(original, frame(box), (1745,557))
        with self.assertRaises(Blocked):
            check_row(original, original, (1745,700))

    def test_only_reviewed_preinput_rejection_without_submission(self):
        old = {"facts":{"slot":5}, "binding":{}, "day":"2026-01-10", "maa_version":"v2.8.6",
               "guest_proof":{"path":"original"}, "guest_identity":{"pid":1},
               "screens":{"primary":{"sha256":"abc"}}, "at":"2026-01-10T07:00:00Z"}
        prior = {"status":"unknown", "before":old, "finished_at":"2026-01-10T07:00:10Z"}
        obs = {**old, "facts":{"reviewed_preinput_rejection":True,"slot":5},
               "screens":{"primary":{"captured_at":"2026-01-10T07:01:00Z"}}}
        proof = {"frame":{"sha256":"abc"}, "identity":{"pid":1}, "integrity_sha256":"a"*64}
        with TemporaryDirectory() as folder, patch("mumu_guest.proof", return_value=proof):
            root = Path(folder)
            directory = root/"state/guest-steps"
            directory.mkdir(parents=True)
            step = dict(game="gf2", probe_sha256="b"*64, submitted_at=old["at"], item=None)
            path = directory/("b"*64+".json")
            save(path, step)
            check_recovery(root, prior, obs)
            for result in ({**prior, "history":[prior]}, {**prior, "status":"verified"}):
                with self.assertRaises(Blocked):
                    check_recovery(root, result, obs)
            save(path, {**step, "item":"prewar-signin"})
            with self.assertRaises(Blocked):
                check_recovery(root, prior, obs)


    def test_rejection_evidence_only_releases_independent_work(self):
        import json
        from gf2_prewar import check_before_input, rejected_without_input, rejection_path
        with TemporaryDirectory() as folder:
            root = Path(folder)
            steps = root / "state/guest-steps"
            steps.mkdir(parents=True)
            save(root/"probe.json", {"frame":{"sha256":"abc"}, "identity":{"pid":1}})
            probe = json.loads((root/"probe.json").read_bytes())
            digest = probe["integrity_sha256"]
            rec = {"item":"prewar-signin", "status":"unknown",
                   "before":{"facts":{"confirm_xy":[1745,557]}, "guest_proof":{"path":"probe.json"},
                             "day":"2026-01-10", "guest_identity":{"pid":1},
                             "screens":{"primary":{"sha256":"abc"}}}}
            self.assertFalse(rejected_without_input(root, rec))
            navigation = dict(game="gf2", probe_sha256="b"*64, submitted_at="2026-01-10T07:00:00Z", item=None)
            save(steps/("b"*64+".json"), navigation)
            with patch("gf2_prewar.check_row", side_effect=Blocked("changed")), self.assertRaises(Blocked):
                check_before_input(root, probe, b"", b"", [1745,557])
            self.assertTrue(rejected_without_input(root, rec))
            self.assertFalse(rejected_without_input(root, {**rec, "status":"reserved"}))
            with self.assertRaisesRegex(Blocked, "already|rejected"):
                check_before_input(root, probe, b"", b"", [1745,557])
            save(steps/("b"*64+".json"), {**navigation, "item":"prewar-signin"})
            with self.assertRaisesRegex(Blocked, "submission exists"):
                rejected_without_input(root, rec)
            rejection_path(root, digest).write_text("{}")
            with self.assertRaisesRegex(Blocked, "Invalid prewar"):
                rejected_without_input(root, rec)
