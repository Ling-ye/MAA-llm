import datetime as dt
import json
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
import scheduled_makeup as m

NOW=dt.datetime.fromisoformat("2026-12-27T12:40:30+08:00")
DAY="2026-12-27"
REQUEST="Sentinel_0123456789abcdef0123456789abcdef"

class TestMakeup(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        self.original,self.journal=m.paths(self.root,DAY)
        self.original.parent.mkdir(parents=True)
        self.data={"game_day":DAY,"results":{g:{"reported":True,"evidence":{"status":"partial","exit_verified":True,"game":g,"reviewed_at":"2026-12-27T05:55:00+08:00"}} for g in m.ORDER}}
        self.original.write_text(json.dumps(self.data))
        self.policy={"games":[{"label":g} for g in m.ORDER],"max_attempts":3}
        self.env=patch.dict(os.environ,{"MAA_RUNTIME_ROOT":str(self.root)});self.env.start();self.addCleanup(self.env.stop)
        self.source=m.digest(self.data["results"]["arknights"])
        self.occupied={};self.host=[];self.warming=False;self.available=8192;self.launches=[]
    def call(self,action,game="arknights",**kw):
        args=SimpleNamespace(action=action,game=game,request_id=REQUEST,requested_at="2026-12-27T12:40:02+08:00",execute=False,original_sha=None,receipt=None)
        for k,v in kw.items(): setattr(args,k,v)
        return m.step(args,self.root,self.policy,observe=lambda:self.host,targets=lambda g,h:self.occupied.get(g,[]),
                      ready=lambda g,h:[],memory_sample=lambda r:{"budget_mib":self.available,"warming":self.warming},
                      memory_policy=lambda:{"launch_mib":{"arknights":4096,"endfield":512},"reserve_mib":1024},
                      authorize=lambda g:None,launcher=lambda g:(self.launches.append(g) or {"returncode":0}),clock=NOW)
    def test_preview_claim_and_no_replay(self):
        before=self.original.read_bytes()
        result,code=self.call("preflight");self.assertEqual((result["status"],code),("makeup_ready",0))
        self.assertEqual(result["original_sha"],self.source);self.assertFalse(self.journal.exists())
        with self.assertRaises(ValueError): self.call("claim",execute=True,original_sha="wrong")
        result,code=self.call("claim",execute=True,original_sha=self.source)
        self.assertEqual(result["dispatch_claimed"],["arknights"])
        self.assertEqual(self.original.read_bytes(),before)
        self.assertEqual(self.call("claim",execute=True,original_sha=self.source)[0]["status"],"makeup_already_claimed")
        self.assertEqual(self.call("preflight",game="endfield")[0]["status"],"waiting")
        self.occupied["gf2"]=[{"pid":7}]
        self.assertEqual(self.call("launch",execute=True)[0]["status"],"waiting")
        self.assertEqual(self.launches,[])
    def test_waits_for_original_occupancy_and_memory(self):
        self.data["selected"]="gf2";self.original.write_text(json.dumps(self.data))
        self.assertEqual(self.call("preflight")[0]["status"],"waiting")
        del self.data["selected"];self.original.write_text(json.dumps(self.data))
        self.occupied["gf2"]=[{"pid":123}]
        self.assertEqual(self.call("preflight")[0]["status"],"waiting")
        self.occupied.clear(); self.warming=True
        self.assertEqual(self.call("preflight")[0]["status"],"waiting")
        self.warming=False;self.available=4000
        self.assertEqual(self.call("preflight")[0]["status"],"waiting")
        self.assertFalse(self.journal.exists())
    def test_record_fresh_only_and_preserve_original(self):
        before=self.original.read_bytes()
        self.call("claim",execute=True,original_sha=self.source)
        self.assertEqual(self.call("launch",execute=True)[0]["status"],"makeup_launch_returned_unverified")
        self.assertEqual(self.call("launch",execute=True)[0]["status"],"makeup_launch_already_requested")
        self.assertEqual(self.launches,["arknights"])
        receipt=self.root/"new.json";receipt.write_text(json.dumps({"reviewed_at":"2026-12-27T05:00:00+08:00"}))
        with self.assertRaisesRegex(ValueError,"predates"): self.call("record",execute=True,receipt=receipt)
        receipt.write_text(json.dumps({"reviewed_at":NOW.isoformat()}))
        with patch.object(m,"facts",return_value={"status":"partial","progress_evidence":None,"stamina":{},"activity_rewards":{}}),patch.object(m,"report",return_value="report"):
            self.occupied["arknights"]=[{"pid":456}]
            self.assertEqual(self.call("record",execute=True,receipt=receipt)[0]["status"],"handoff_blocked")
            self.occupied.clear()
            self.assertEqual(self.call("record",execute=True,receipt=receipt)[0]["status"],"makeup_report_pending")
        self.assertEqual(self.call("reported",execute=True)[0]["status"],"makeup_report_acknowledged")
        self.assertEqual(self.original.read_bytes(),before)
        self.assertEqual(self.call("preflight",game="endfield")[0]["status"],"makeup_ready")
    def test_launch_route_is_exact_and_unknown_never_replayed(self):
        for game in ("arknights","endfield"):
            with patch.object(m.subprocess,"run",return_value=SimpleNamespace(returncode=0,stdout="",stderr="")) as run:
                m.launch_client(game)
                cmd=run.call_args.args[0]
                self.assertEqual(Path(cmd[4]).name,"prepare_game.py")
                self.assertEqual(cmd[5:],["--game",game,"--execute"])
        self.call("claim",execute=True,original_sha=self.source)
        def unknown(game):
            self.launches.append(game)
            raise RuntimeError("launch response lost")
        # Exercise the same main route, substituting a lost launcher response.
        args=SimpleNamespace(action="launch",game="arknights",request_id=REQUEST,
            requested_at="2026-12-27T12:40:02+08:00",execute=True,original_sha=None,receipt=None)
        result,code=m.step(args,self.root,self.policy,observe=lambda:[],targets=lambda g,h:[],ready=lambda g,h:[],
            memory_sample=lambda r:{"budget_mib":8192,"warming":False},memory_policy=lambda:{"launch_mib":{"arknights":4096},"reserve_mib":1024},
            authorize=lambda g:None,launcher=unknown,clock=NOW)
        self.assertEqual((result["status"],code),("makeup_launch_unknown",2))
        self.assertEqual(self.call("launch",execute=True)[0]["status"],"makeup_launch_already_requested")
        self.assertEqual(self.launches,["arknights"])
    def test_rejects_old_request_or_completed_daily(self):
        with self.assertRaises(ValueError): self.call("preflight",requested_at="2026-12-26T12:40:00+08:00")
        self.data["results"]["arknights"]["evidence"]["status"]="complete";self.original.write_text(json.dumps(self.data))
        with self.assertRaises(ValueError): self.call("preflight")

if __name__=="__main__": unittest.main()
