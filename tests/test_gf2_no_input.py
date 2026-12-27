import datetime as dt
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from gf2_no_input import check_no_input
from supervised_evidence import Blocked, save, seal, sha

class RejectedClaimTest(unittest.TestCase):
    def test_only_original_no_input(self):
        from mumu_daily import VERSIONS, PACKAGES
        day="2026-12-27"
        now=dt.datetime.fromisoformat(day+"T04:00:00+00:00")
        with tempfile.TemporaryDirectory() as d:
            root=Path(d); folder=root/"state/guest-steps"; folder.mkdir(parents=True)
            p=root/"probe.json";p.write_bytes(b"p")
            frame=root/"frame.png";frame.write_bytes(b"f")
            identity={"game":"gf2","pid":3}
            proof={"integrity_sha256":"a"*64,"identity":identity,"frame":{"sha256":sha(frame.read_bytes())}}
            old=seal({"game":"gf2","item":"daily-free-box","period":day,"status":"unknown","history":[],
                      "reason":"pre-input rejection, no click sent; no replay",
                      "finished_at":day+"T03:00:10+00:00","before":{"day":day,"at":day+"T03:00:00+00:00",
                      "maa_version":VERSIONS["gf2"],"package":PACKAGES["gf2"],"binding":{},"guest_identity":identity,
                      "guest_proof":{"path":"probe.json","sha256":sha(p.read_bytes())},
                      "screens":{"primary":{"path":"frame.png","sha256":sha(frame.read_bytes())}}}})
            nav={"game":"gf2","probe_sha256":"b"*64,"item":None,"submitted_at":day+"T03:01:00+00:00"}
            save(folder/("b"*64+".json"),nav)
            with patch("mumu_guest.proof",return_value=proof),patch("mumu_guest.guard_replay"):
                self.assertEqual(check_no_input(root,old,now),proof)
                for mod in ({"status":"verified"},{"item":"tea"},{"reason":"unknown after input"},{"history":[old]}):
                    with self.assertRaises(Blocked):check_no_input(root,seal({**old,**mod}),now)
                save(folder/("b"*64+".json"),{**nav,"item":"daily-free-box"})
                with self.assertRaisesRegex(Blocked,"submission exists"):check_no_input(root,old,now)
                save(folder/("b"*64+".json"),nav)
                save(folder/f"gf2-{day}-daily-free-box.json",nav)
                with self.assertRaisesRegex(Blocked,"submission exists"):check_no_input(root,old,now)
