import sys
import tempfile
import unittest
import datetime as dt
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import endfield_cloud as cloud
from runner import game_day
from supervised_evidence import save, sha


class LoginGiftReview(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = self.root = Path(temp.name).resolve()
        self.day = game_day(dt.datetime.now(dt.timezone.utc))
        self.file = root / "state" / f"endfield-celebration-daily-{self.day}.json"
        self.review = root / "evidence" / (self.file.stem + ".review.json")
        self.file.parent.mkdir()
        self.review.parent.mkdir()
        folder = root / "runs" / ("endfield-supervised-" + "a"*32)
        folder.mkdir(parents=True)
        self.frames = [folder / (x + ".png") for x in ("before","confirmed","after")]
        from PIL import Image
        for i, image in enumerate(self.frames):
            if i == 2:
                save(self.file, dict(status="reserved_no_replay", before=str(self.frames[0]),
                                     check=str(self.frames[1]), pid=11), exclusive=True)
            Image.new("RGB",(1280,720),(10+i,40,90)).save(image)
        self.data = dict(scope="anniversary-free-login-only", game_day=self.day, pid=11,
                         reviewed_same_account=True, no_other_input=True, reward_seen=True,
                         free_claim_twice_seen=True, frames=[sha(p.read_bytes()) for p in self.frames],
                         reservation_sha256=sha(self.file.read_bytes()))

    def valid(self, step="regional-tickets"):
        return cloud.reviewed_login_gift(self.root,self.day,self.file,step)

    def test_keeps_original_and_owns_claim(self):
        self.assertFalse(self.valid())
        save(self.review,self.data)
        self.assertTrue(self.valid())
        self.assertFalse(self.valid("celebration-daily"))
        self.assertFalse(self.valid("unknown-scope"))
        self.assertEqual(sha(self.file.read_bytes()),self.data["reservation_sha256"])
        self.assertEqual(cloud.prior_attempts(self.root,self.day,"regional-tickets"),[])
        self.assertIn(self.file,cloud.prior_attempts(self.root,self.day,"celebration-daily"))
        other = self.file.with_name(f"endfield-other-{self.day}.json")
        save(other, dict(status="reserved_no_replay"))
        self.assertIn(other,cloud.prior_attempts(self.root,self.day,"regional-tickets"))

    def test_broken_evidence_stays_blocked(self):
        for key,value in (("game_day","2000-01-01"),("pid",12),("reviewed_same_account",False),
                          ("no_other_input",False),("reward_seen",False),("free_claim_twice_seen",False),
                          ("reservation_sha256","changed"),("frames",[]),("scope","other")):
            with self.subTest(key=key):
                save(self.review,{**self.data,key:value})
                self.assertFalse(self.valid())
        save(self.review,self.data)
        self.frames[2].write_bytes(self.frames[0].read_bytes())
        self.assertFalse(self.valid())
        self.frames[2].unlink()
        self.assertFalse(self.valid())
