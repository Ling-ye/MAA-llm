import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
import workflow as w


class WorkflowTest(unittest.TestCase):
    def setUp(self):
        self.path = w.PROJECT/"config.example"/"daily-workflows.json"

    def test_regional_tickets_on_existing_profile_uses_cloud_adapter(self):
        data = json.loads(self.path.read_text("utf8"))
        steps = data["games"]["endfield"]["steps"]
        steps[:] = [s for s in steps if s["id"] != "regional-tickets"]
        with tempfile.TemporaryDirectory() as directory:
            original = Path(directory) / "profile.json"
            original.write_text(json.dumps(data), encoding="utf8")
            steps = w.load_workflows(original, "endfield")["games"]["endfield"]["steps"]
        ids = [s["id"] for s in steps]
        self.assertEqual(ids[ids.index("launch") + 1], "regional-tickets")
        step = steps[ids.index("regional-tickets")]
        args = argparse.Namespace(home_evidence="current.png")
        self.assertEqual(w.step_command("endfield", step, args, "execute"),
                         ["endfield_cloud.py", "regional-tickets", "--execute", "--home-evidence", "current.png"])

    def test_quick_transfer_only_submits_reserved_frame(self):
        args = argparse.Namespace(home_evidence="reserved.png",review="offer.json")
        step = dict(adapter="cloud",id="transfer-TestArea")
        with patch("endfield_daily_scope.enabled",return_value=False),self.assertRaises(ValueError):
            w.step_command("endfield",step,args,"submit-reserved")
        with patch("endfield_daily_scope.enabled",return_value=True):
            cmd = w.step_command("endfield",step,args,"submit-reserved")
            self.assertEqual(cmd,["endfield_cloud.py","regional-depot-submit","--step","transfer-TestArea",
                                  "--execute","--home-evidence","reserved.png"])
            self.assertIn("--reserve-fill",w.step_command("endfield",step,args,"reserve-fill"))
            for mode in ("execute","submit-reserved"):
                with self.assertRaises(ValueError):
                    w.step_command("endfield",step,argparse.Namespace(),mode)
            with self.assertRaises(ValueError):
                w.step_command("endfield",dict(step,id="elastic-buy"),args,"submit-reserved")

    def test_cultural_verify_uses_cloud_runtime(self):
        import contextlib, io
        sid = "gift-regular-breeze_of_kjersch"
        with (tempfile.TemporaryDirectory() as directory, patch.dict(os.environ,{"MAA_RUNTIME_ROOT":directory}),
              patch("endfield_daily_scope.enabled",return_value=True), patch("maa_source.checkout",return_value=Path(directory)),
              patch.object(w,"invoke",return_value=(0,{})) as invoke, contextlib.redirect_stdout(io.StringIO())):
            self.assertEqual(w.main(["step","--game","endfield","--step",sid,"--mode","verify","--config",str(self.path),
                                     "--home-evidence","balance.png"]),0)
            argv=invoke.call_args[0][0]
            self.assertEqual(argv[0],str(Path(directory)/".venv-runtime/Scripts/python.exe"))
            self.assertIn("cultural-verify",argv)
            self.assertIn(sid,argv)

    def test_autonomous_plan_has_mail_and_squad_order_once(self):
        import contextlib, io
        out=io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(w.main(["plan","--game","gf2","--config",str(self.path),"--gf2-profile","autonomous"]),0)
        result=json.loads(out.getvalue())
        ids=[s["id"] for s in result["steps"]]
        self.assertEqual(ids[ids.index("squad-duty")+1],"squad-duty-order")
        self.assertLess(ids.index("native-mail"),ids.index("daily-rewards"))
        self.assertEqual(ids.count("native-mail"),1)
        self.assertNotIn("native-mail",[s["id"] for s in result["native_alternatives"]])

    def test_every_configured_step_has_a_fixed_preview(self):
        cfg = w.load_workflows(self.path)
        for game, metadata in cfg["games"].items():
            for step in metadata["steps"]:
                with self.subTest(game=game,step=step["id"]):
                    cmd = w.step_command(game, step, argparse.Namespace(), "preview")
                    self.assertTrue((w.PROJECT/"scripts"/cmd[0]).is_file())
                    self.assertNotIn("--execute",cmd)

    def test_config_cannot_select_arbitrary_command(self):
        data = json.loads(self.path.read_text())
        data["games"]["endfield"]["steps"][0]["adapter"] = "powershell.exe"
        with tempfile.TemporaryDirectory() as d:
            p = Path(d)/"config.json"
            p.write_text(json.dumps(data))
            with self.assertRaisesRegex(ValueError,"Unknown Endfield"):
                w.load_workflows(p)

    def test_click_or_unknown_failure_does_not_retry(self):
        for result in ({"status":"failed","submission_attempted":True},
                       {"status":"failed"}, {"game_action_performed":False}):
            with self.subTest(result=result):
                calls = []
                def run(*args, **kw):
                    calls.append(kw)
                    return subprocess.CompletedProcess(args, 2, json.dumps(result), "")
                code,out = w.invoke(["test"], {"delay_seconds":0}, False, run)
                self.assertEqual((code,out["attempts"],len(calls)), (2,1,1))

    def test_definite_pre_submit_failure_retries_once(self):
        no_submit = json.dumps({"retryable_pre_submission":True,"submission_attempted":False,
                                "game_action_performed":False})
        replies = iter([(2,no_submit),(0,'{"status":"succeeded"}')])
        def run(*args, **kw):
            code,out = next(replies)
            return subprocess.CompletedProcess(args,code,out,"")
        code,result = w.invoke(["test"],{"delay_seconds":0},False,run)
        self.assertEqual((code,result["attempts"]), (0,2))

    def test_timeout_retries_read_only_not_write(self):
        calls = []
        def run(*args, **kw):
            calls.append(kw)
            if "timeout" not in kw or len(calls) == 1:
                raise subprocess.TimeoutExpired("test",30)
            return subprocess.CompletedProcess(args,0,"{}","")
        code,out = w.invoke(["test"],{"delay_seconds":0,"read_only_retries":1},True,run)
        self.assertEqual((code,out["attempts"]), (0,2))
        with self.assertRaises(subprocess.TimeoutExpired):
            w.invoke(["test"],{"delay_seconds":0},False,run)
        self.assertEqual(len(calls),3)

    def test_gf2_native_route_does_not_take_coordinates_or_verify_own_success(self):
        step = w.GF_NATIVE["native-dispatch"]
        self.assertEqual(w.step_command("gf2", step, argparse.Namespace(),"preview"),
                         ["gf2_native.py","plan","--phase","dispatch"])
        self.assertEqual(w.step_command("gf2", step, argparse.Namespace(),"execute"),
                         ["gf2_native.py","run","--phase","dispatch","--execute"])
        for game, args, mode, row in [
            ("gf2",argparse.Namespace(xy=[600,400]),"execute",step),
            ("gf2",argparse.Namespace(),"verify",step),
            ("gf2",argparse.Namespace(),"execute",dict(step,phase="use-stamina-keys")),
        ]:
            with self.assertRaises(ValueError):
                w.step_command(game,row,args,mode)

    def test_native_phase_blocks_legacy_same_day_overlap_only(self):
        import datetime as dt
        from gf2_native import journal_root
        from mumu_guest import guard_native_overlap
        from runner import game_day
        from supervised_evidence import Blocked
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            time = dt.datetime(2026, 12, 4, 8, tzinfo=dt.timezone.utc)
            path = journal_root(root)/game_day(time)/"dispatch.json"
            path.parent.mkdir(parents=True)
            path.write_text('{"status":"native_effect_verified"}')
            for item in ("dispatch-collect", "dispatch-redispatch"):
                with self.assertRaises(Blocked):
                    guard_native_overlap(root,item,time)
            guard_native_overlap(root,"tea",time)
            guard_native_overlap(root,"dispatch-collect",time + dt.timedelta(days=1))

    def test_gf2_ledger_does_not_turn_into_game_action(self):
        with self.assertRaisesRegex(ValueError,"reviewed guest operation"):
            w.step_command("gf2", {"id":"tea","adapter":"gf2-ledger"}, argparse.Namespace(), "execute")

    def test_live_gf2_delegates_to_guest_route_without_host_desktop(self):
        with tempfile.TemporaryDirectory() as temp, patch.dict(os.environ, {"MAA_RUNTIME_ROOT": temp}), \
             patch("project_paths.install_path", return_value=Path(temp)), \
             patch.object(w, "observe_handoff", side_effect=AssertionError("Host desktop gate")), \
             patch.object(w, "invoke", return_value=(0, {"status": "guest_frame_verified"})) as invoke, \
             patch("builtins.print"):
            self.assertEqual(w.main(["step", "--game", "gf2", "--step", "autonomous-cycle", "--mode", "execute",
                                     "--reviewed-settings", "--config", str(self.path)]), 0)
        argv=invoke.call_args.args[0]
        self.assertEqual(argv[1:5],["-E","-B","-X","utf8"])
        self.assertEqual(Path(argv[5]).name,"gf2_cycle.py")

    def test_wrong_shell_cannot_treat_empty_process_list_as_clear(self):
        def enumerate_processes(session, shell_pid):
            self.fail("Do not enumerate from the wrong shell")
        out = w.observe_handoff("gf2",lambda:(1,0,42),enumerate_processes)
        self.assertEqual((out["status"],out["enumeration_succeeded"]),("unverified",False))

    def test_native_stdout_diagnostic_preserves_structured_report(self):
        def run(*args, **kwargs):
            return subprocess.CompletedProcess(args, 0, 'native log\nMAA_WORKFLOW_RESULT={"status":"page_reached"}\n', '')
        rc, doc = w.invoke(["endfield_cloud.py","--workflow-output"],{"delay_seconds":0},False,run)
        self.assertEqual((rc, doc["result"], doc["diagnostics"]), (0,{"status":"page_reached"},"native log"))

    def test_cloud_rdp_only_the_callers_single_active_unlocked_desktop(self):
        with patch.object(w, "windows_sessions", return_value=(10,1,345)), patch(
                "project_paths.settings", return_value={"cloud_desktop":"verified-rdp"}), patch(
                "gf2_locked.process_session", return_value=1) as shell_session:
            for active, caller_state, valid in [
                ([(1,2)], {"id":1,"connection_state":0,"state":"unlocked"}, True),
                ([(1,2)], {"id":1,"connection_state":0,"state":"locked"}, False),
                ([(2,2)], {"id":1,"connection_state":0,"state":"unlocked"}, False),
                ([(1,2),(3,2)], {"id":1,"connection_state":0,"state":"unlocked"}, False),
                ([(1,0)], {"id":1,"connection_state":0,"state":"unlocked"}, False),
            ]:
                with self.subTest(active=active, caller=caller_state), patch.object(
                        w,"active_wts_desktops",return_value=active), patch("gf2_locked.host_session",return_value=caller_state):
                    if valid:
                        self.assertEqual(w.cloud_windows_sessions(),(1,1,345))
                        shell_session.assert_called_with(345)
                    else:
                        with self.assertRaises(ValueError):
                            w.cloud_windows_sessions()

    def test_gf2_dedicated_guest_accepts_only_retained_same_owner_session(self):
        with patch.object(w, "windows_sessions", return_value=(2, 1, 345)), patch(
                "gf2_locked.guest_host_session",
                return_value={"id": 1, "connection_state": 4, "state": "disconnected"}):
            with patch("gf2_locked.process_session", return_value=1), patch.object(
                    w, "active_wts_desktops", return_value=[]):
                self.assertEqual(w.gf2_guest_windows_sessions(), (1, 1, 345))
            with patch("gf2_locked.process_session", return_value=1), patch.object(
                    w, "active_wts_desktops", return_value=[(2, 0)]):
                self.assertEqual(w.gf2_guest_windows_sessions(), (2, 1, 345))
            with patch("gf2_locked.process_session", return_value=2):
                self.assertEqual(w.gf2_guest_windows_sessions(), (2, 1, 345))

    def test_gf2_active_rdp_requires_verified_session(self):
        state = {"id": 1, "connection_state": 0, "state": "unlocked"}
        with patch.object(w, "windows_sessions", return_value=(3, 1, 42)), patch(
                "gf2_locked.guest_host_session", return_value=state), patch(
                "gf2_locked.host_session", return_value=state), patch(
                "gf2_locked.process_session", return_value=1), patch(
                "project_paths.settings", return_value={"cloud_desktop":"verified-rdp"}):
            with patch.object(w, "active_wts_desktops", return_value=[(1, 2)]):
                self.assertEqual(w.gf2_guest_windows_sessions(), (1, 1, 42))
            with patch.object(w, "active_wts_desktops", return_value=[(1, 2), (3, 0)]):
                self.assertEqual(w.observe_handoff("gf2")["status"], "unverified")

    def test_remote_caller_without_cloud_opt_in_cannot_clear_handoff(self):
        with patch.object(w,"windows_sessions",return_value=(10,1,345)), patch("project_paths.settings",return_value={}):
            self.assertEqual(w.observe_handoff("endfield")["status"], "unverified")

    def test_only_verified_target_session_inventory_clears(self):
        for session, shell_visible, processes, expected in [
            (1,True,[],"clear"),
            (1,False,[],"unverified"),
            (0,True,[],"unverified"),
            (1,True,[{"Name":"MaaEnd","Id":12,"SessionId":1,"MainWindowTitle":""},
                {"Name":"Games","Id":15,"SessionId":1,"MainWindowTitle":""}],"occupied"),
        ]:
            with self.subTest(session=session, expected=expected):
                out = w.observe_handoff("gf2",lambda:(1,1,42),
                                        lambda *_:{"SessionId":session,"ShellVisible":shell_visible,"Processes":processes},
                                        lambda _:False)
                self.assertEqual(out["status"],expected)
                if expected == "occupied":
                    self.assertEqual(out["conflicts"],["MaaEnd"])
                    self.assertEqual(out["processes"][0]["pid"],12)

    def test_idle_endfield_helpers_can_remain_but_active_game_or_worker_blocks(self):
        def inventory(names):
            return lambda *_:{"SessionId":1,"ShellVisible":True,"Processes":[
                {"Name":name,"Id":i+12,"SessionId":1,"MainWindowTitle":""}
                for i,name in enumerate(names)]}
        a = w.observe_handoff("gf2",lambda:(1,1,42),inventory(["Games","MaaEnd"]),lambda _:True)
        self.assertEqual(a["status"],"clear")
        self.assertEqual([p["disposition"] for p in a["processes"]],["launcher_only","idle_verified"])
        for active in ("Endfield","go-service","cpp-algo"):
            b = w.observe_handoff("gf2",lambda:(1,1,42),inventory(["Games","MaaEnd",active]),lambda _:True)
            self.assertIn(active,b["conflicts"])
        def unreachable(_):
            raise OSError("unreachable")
        b = w.observe_handoff("gf2",lambda:(1,1,42),inventory(["MaaEnd"]),unreachable)
        self.assertEqual(b["processes"][0]["disposition"],"task_state_unverified")
        self.assertEqual(b["status"],"occupied")

    def test_failed_or_changed_session_inventory_is_unverified(self):
        def failed(session, shell_pid):
            raise OSError("denied")
        changing = iter([(1,1,42),(2,1,42)])
        changed = w.observe_handoff("gf2",lambda:next(changing),
                                    lambda *_:{"SessionId":1,"ShellVisible":True,"Processes":[]})
        for result in (w.observe_handoff("gf2",lambda:(1,1,42),failed), changed):
            self.assertEqual((result["status"],result["enumeration_succeeded"]),("unverified",False))

if __name__ == "__main__":
    unittest.main()
