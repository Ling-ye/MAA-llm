"""Offline regressions for restoring a dorm attempt proven to send no click."""

import json
from datetime import datetime, timezone
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from gf2_dorm_recovery import (
    failed_dorm_trace,
    recover_dorm_no_submission,
    same_dorm_guest,
)
from gf2_native import guard_pending
from maa_source import PINS
from supervised_evidence import Blocked, save, sha

RESERVED = datetime(2026, 12, 11, 3, 17, 14, 733605, tzinfo=timezone.utc)
NOW = datetime(2026, 12, 11, 3, 20, tzinfo=timezone.utc)
TASK = {
    "entry": "DotGF2Guarded",
    "uuid": "task-uuid",
    "hash": "pipeline",
    "task_id": 200000015,
}
GUEST = {
    "game": "gf2",
    "package": "com.Sunborn.SnqxExilium",
    "serial": "127.0.0.1:16416",
    "vm_index": 1,
    "boot": "original",
    "pid": 100,
}


def line(event, payload=None, *, pid=10056, second=15):
    data = TASK if payload is None else {"task_id": TASK["task_id"], **payload}
    return (
        f"[2026-12-11 11:17:{second:02d}.800][INF][Px{pid}][Tx4]"
        f"[msg={event}] [details={json.dumps(data)}]"
    )


def trace():
    return [
        line("Tasker.Task.Starting"),
        line("Node.Action.Starting", {"name": "DotGF2Guarded"}),
        line(
            "Node.Action.Succeeded",
            {"name": "DotGF2Guarded", "action_details": {"action": "DoNothing"}},
        ),
        line("Node.Recognition.Failed", {"name": "DotGF2dorm"}, second=17),
        line("Tasker.Task.Failed", second=19),
    ]


class DormRecoveryTests(unittest.TestCase):
    def test_complete_trace_required_and_click_cannot_be_hidden(self):
        original = trace()
        self.assertEqual(
            failed_dorm_trace(original, RESERVED)[:2], (10056, TASK["task_id"])
        )
        click = [
            line("Node.Action.Starting", {"name": "DotGF2dorm"}),
            line("Node.Action.Failed", {"name": "DotGF2dorm"}),
        ]
        for invalid in (
            original[1:],
            original[:-1],
            original[:-1] + click + original[-1:],
            original + [value.replace("Px10056", "Px13241") for value in original],
            original[:-1] + [line("Tasker.Task.Failed", pid=23131)],
            [value.replace("11:17:", "11:18:") for value in original],
        ):
            self.assertIsNone(failed_dorm_trace(invalid, RESERVED))

    def test_restart_preserves_exact_emulator_binding(self):
        self.assertTrue(
            same_dorm_guest(GUEST, {**GUEST, "boot": "rebooted", "pid": 201})
        )
        for key in ("game", "package", "serial", "vm_index"):
            self.assertFalse(same_dorm_guest(GUEST, {**GUEST, key: None}))

    def test_audited_no_click_unblocks_original_but_never_an_uncertain_retry(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            day = root / "state/gf2-native/2026-12-11"
            evidence = day / "dorm-guarded-evidence"
            evidence.mkdir(parents=True)
            proof = evidence / "before.png"
            proof.write_bytes(b"offline-test")
            old = day / "dorm-guarded.json"
            original = {
                "status": "effect_unverified",
                "phase": "dorm",
                "game_day": day.name,
                "source_commit": PINS["gf2"][2],
                "guest": GUEST,
                "before": {"state": "ready"},
                "reason": "MaaFramework task failed",
                "do_not_retry": True,
                "game_action_performed": None,
                "before_image": {
                    "path": proof.relative_to(root).as_posix(),
                    "captured_at": RESERVED.isoformat(),
                    "sha256": sha(proof.read_bytes()),
                },
            }
            save(old, original)
            raw = old.read_bytes()
            source = root / "cache/gf2-native/debug/maafw.log"
            source.parent.mkdir(parents=True)
            source.write_text("\n".join(trace()), encoding="utf8")
            with self.assertRaises(Blocked):
                guard_pending(root, NOW)
            self.assertEqual(
                recover_dorm_no_submission(root, old)["status"],
                "preview_dorm_no_submission",
            )
            self.assertFalse((day / "dorm-no-submit.json").exists())
            self.assertEqual(
                recover_dorm_no_submission(root, old, execute=True)["status"],
                "verified_dorm_no_submission",
            )
            self.assertEqual(old.read_bytes(), raw)
            guard_pending(root, NOW)
            retry = day / "dorm-confirmed-no-input-retry.json"
            save(retry, {**original, "reason": "Retry may have sent a click"})
            with self.assertRaises(Blocked):
                guard_pending(root, NOW)
            (evidence / "native-no-submit.log").write_text("altered", encoding="utf8")
            with self.assertRaises(Blocked):
                guard_pending(root, NOW)
