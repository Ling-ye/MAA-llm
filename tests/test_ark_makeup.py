import datetime as dt
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from ark_fallback import makeup_source,makeup_journal
from ark_friend_navigation import check_no_input_recovery
from supervised_evidence import seal,sha,save
import mumu_daily
import runner
import contextlib
import io
from types import SimpleNamespace

NOW=dt.datetime.fromisoformat("2026-12-27T12:40:00+08:00")
DAY="2026-12-27"

class MakeupTests(unittest.TestCase):
    def test_makeup_bound_and_natural(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); (root/"state").mkdir()
            path=root/"state"/f"arknights-{DAY}.json"
            row={"stage_review":{"stage":"PR-C-2","group":"C","sanity":129},
                 "started":"2026-12-27T05:40:32+08:00","ended":"2026-12-27T05:47:50+08:00"}
            path.write_text(json.dumps(row))
            digest=sha(path.read_bytes())
            proof={"stage":"PR-C-2","group":"C","sanity":90,"runs":2,"captured_at":NOW.isoformat()}
            with patch("ark_fallback.audit",return_value={"status":"drops_verified","sanity_cost":108}):
                self.assertEqual(makeup_source(root,proof,digest,NOW)["makeup_of"],digest)
                self.assertNotEqual(makeup_journal(root,DAY),path)
                self.assertEqual(sha(path.read_bytes()),digest)
                for bad in ({"sanity":100,"runs":2},{"stage":"PR-A-2"},{"captured_at":"2026-12-27T05:30:00+08:00"},{"runs":3}):
                    with self.assertRaises(Exception): makeup_source(root,{**proof,**bad},digest,NOW)
                with self.assertRaises(Exception): makeup_source(root,proof,"0"*64,NOW)
            with patch("ark_fallback.audit",return_value={"status":"partial"}):
                with self.assertRaises(Exception): makeup_source(root,proof,digest,NOW)
    def test_second_batch_never_replays_existing_makeup(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); (root/"state").mkdir()
            original=root/"state"/f"arknights-{DAY}.json"; original.write_text("original")
            digest=sha(original.read_bytes())
            second=makeup_journal(root,DAY)
            config=root/"arknights.json"
            c=runner.read_json(Path(__file__).with_name("safe-config.json")); c["ready"]=True
            base={"stage":"PR-C-2","runs":2,"makeup_of":digest}
            args=SimpleNamespace(config=str(config),chip_home_probe="fresh",chip_makeup_of=digest,
                                 launch_emulator=False,execute=True,stage_reviewed=True)
            def load(_): return dict(c)
            with patch.object(runner,"ROOT",root),patch.object(runner,"load_config",side_effect=load), \
                 patch.object(runner,"config_path",return_value=config),patch.object(runner,"game_day",return_value=DAY), \
                 patch("ark_fallback.prepare",return_value=base),patch.object(runner,"preflight",side_effect=AssertionError("no input")):
                for status in ("blocked_or_partial","automation_completed_unverified"):
                    second.write_text(json.dumps({"status":status}))
                    if status=="blocked_or_partial":
                        with self.assertRaisesRegex(RuntimeError,"Previous attempt exists"): runner.run(args)
                    else:
                        with contextlib.redirect_stdout(io.StringIO()): self.assertEqual(runner.run(args),0)
                    self.assertEqual(sha(original.read_bytes()),digest)
                    self.assertEqual(json.loads(second.read_bytes())["status"],status)
    def test_ark_review_preserves_explicit_full_probe(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); (root/"evidence/guest").mkdir(parents=True)
            shot=root/"evidence/guest/home.png"; shot.write_bytes(b"png")
            pr=root/"evidence/guest/home.json"; pr.write_bytes(b"proof")
            binding={"serial":"127.0.0.1:16384","vm_index":0}
            image={"path":"evidence/guest/home.png","sha256":sha(shot.read_bytes()),"captured_at":NOW.isoformat()}
            review=dict.fromkeys(("supervised exact_mumu_instance_reviewed adb_device official_package_reviewed decoded_fresh_guest_frame no_unhandled_prompt cross_transport_history_reviewed correct_account_home_reviewed expected_foreground_package_reviewed").split(),True)
            review.update(game="arknights",item="friend-visit",day=DAY,transport="mumu",package=mumu_daily.PACKAGES["arknights"],maa_version=mumu_daily.VERSIONS["arknights"],desktop_state="unknown",facts={},screens={"primary":image},probe_proof=str(pr),**binding)
            with patch.object(mumu_daily,"evidence",return_value=image),patch("mumu_guest.proof",return_value={"frame":image,"captured_at":NOW.isoformat(),"identity":binding}):
                state=mumu_daily.frame(root,review,"arknights","friend-visit",NOW,binding)
                self.assertEqual(state["guest_identity"],binding)
                self.assertEqual(state["guest_proof"]["sha256"],sha(pr.read_bytes()))
    def test_friend_recovery_retains_reservation_and_refuses_latches(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); (root/"state/guest-steps").mkdir(parents=True)
            home=root/"home.png"; home.write_bytes(b"home")
            binding={"serial":"127.0.0.1:16384","vm_index":0}
            old=seal({"schema":1,"status":"reserved","game":"arknights","item":"friend-visit","period":DAY,
                      "history":[],"before":{"binding":binding,"at":"2026-12-27T05:29:00+08:00",
                      "screens":{"primary":{"path":"home.png","sha256":sha(home.read_bytes())}}}})
            screens={k:{"path":"home.png","captured_at":NOW.isoformat()} for k in ("primary","daily")}
            obs={"day":DAY,"binding":binding,"screens":screens,"guest_proof":True,"guest_identity":binding,
                 "facts":{"reviewed_receipt_sha256":old["integrity_sha256"],"reviewed_no_other_input":True,"visit_task_zero_of_one":True,"existing_friend_only":True,"no_social_changes":True,"current_exact_item_eligible":True}}
            with patch("ark_friend_navigation.screen_masks"),patch("ark_friend_navigation.destination",return_value=("friends",(0,0))):
                check_no_input_recovery(root,old,obs)
                for bad in ({"guest_proof":False},{"day":"2026-12-28"}):
                    with self.assertRaises(Exception): check_no_input_recovery(root,old,{**obs,**bad})
                path=mumu_daily.path_for(root,"arknights","friend-visit",NOW)
                path.parent.mkdir(parents=True)
                save(path,old)
                with patch("mumu_daily.frame",return_value=obs), patch("mumu_daily.current_items",return_value=[]):
                    result=mumu_daily.mutate(root,"arknights","friend-visit","recover-friend-no-input",{},None,NOW,
                                              authorize=lambda _:None,bind=lambda _:binding)
                    self.assertEqual(result["status"],"reserved")
                    self.assertFalse(result["game_action_performed"])
                    record=json.loads(path.read_bytes())
                    self.assertEqual(record["history"],[old])
                    with self.assertRaises(Exception):
                        mumu_daily.mutate(root,"arknights","friend-visit","recover-friend-no-input",{},None,NOW,
                                          authorize=lambda _:None,bind=lambda _:binding)
                (root/"state/guest-steps"/f"ark-{DAY}-friend-friends.json").write_text("{}")
                with self.assertRaises(Exception): check_no_input_recovery(root,old,obs)

if __name__=="__main__": unittest.main()
