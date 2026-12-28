import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import launch_memory as memory
from runner import exclusive_lock, game_lock


class LaunchTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.policy_reader = memory.policy
        settings = patch.object(memory, "policy", return_value={
            "reserve_mib": 1024, "launch_mib": dict.fromkeys(memory.GAMES, 2048)})
        settings.start()
        self.addCleanup(settings.stop)

    def test_parallel_starts_cannot_spend_the_same_memory_twice(self):
        def launch(game):
            try:
                memory.before_launch(self.root, game)
                return True
            except RuntimeError as exc:
                self.assertIn("waiting_memory", str(exc))
                return False
        with patch.object(memory, "available_mib", return_value=5120):
            with ThreadPoolExecutor(max_workers=4) as pool:
                self.assertEqual(sum(pool.map(launch, memory.GAMES)), 2)
            self.assertEqual(memory.snapshot(self.root)["budget_mib"], 1024)
            with patch("launch_memory.time.time", return_value=9999999999):
                self.assertEqual(memory.snapshot(self.root)["budget_mib"], 5120)

    def test_unknown_memory_serializes_and_stop_remains_authoritative(self):
        with patch.object(memory, "available_mib", return_value=None), patch.object(memory, "other_client") as busy:
            busy.return_value = True
            with self.assertRaisesRegex(RuntimeError, "waiting_memory"):
                memory.before_launch(self.root, "gf2")
            busy.return_value = False
            memory.before_launch(self.root, "gf2")
            with self.assertRaisesRegex(RuntimeError, "waiting_memory"):
                memory.before_launch(self.root, "azur")
            (self.root / "STOP").touch()
            with self.assertRaisesRegex(RuntimeError, "STOP"):
                memory.before_launch(self.root, "azur")

    def test_bad_config_does_not_silently_disable_reserve(self):
        # Check the file reader independently of the deterministic launch fixtures.
        with patch("launch_memory.read_json", return_value={
                "reserve_mib": True, "launch_mib": dict.fromkeys(memory.GAMES, 2048)}):
            with self.assertRaises(ValueError):
                self.policy_reader()

    def test_separate_reserves_and_mixed_group(self):
        settings = {"reserve_mib":3072, "reserve_by_game_mib":{"azur":1024},
                    "launch_mib":dict(zip(memory.GAMES,[3072,3072,1024,1024]))}
        for game,threshold in zip(memory.GAMES,[6144,6144,4096,2048]):
            self.assertEqual(memory.choose([(game,False)],settings,threshold)[0],[game])
            self.assertFalse(memory.choose([(game,False)],settings,threshold-1)[0])
        for pair in (["azur","gf2"],["gf2","azur"]):
            self.assertEqual(memory.choose([(g,False) for g in pair],settings,7167)[0],pair[:1])
        self.assertFalse(memory.choose([("azur",False)],settings,3500,reserve=3072)[0])

    def test_explicit_ark_exemption_keeps_other_games_budgeted(self):
        config = {"reserve_mib": 3072, "launch_mib": dict(zip(memory.GAMES, [3072,3072,1024,1024])),
                  "unrestricted_games": ["arknights"]}
        with patch.object(memory, "policy", return_value=config), patch.object(memory, "available_mib", return_value=1000):
            self.assertEqual(memory.choose([("arknights",False),("gf2",False)],config,1000)[0], ["arknights"])
            memory.before_launch(self.root,"arknights")
            self.assertEqual(memory.snapshot(self.root)["budget_mib"],0)
            with self.assertRaisesRegex(RuntimeError,"waiting_memory"):
                memory.before_launch(self.root,"gf2")
            (self.root/"STOP").touch()
            with self.assertRaisesRegex(RuntimeError,"STOP"):
                memory.before_launch(self.root,"arknights")
        self.assertFalse(memory.choose([("gf2",False)],config,6143)[0])
        self.assertEqual(memory.choose([("arknights",False),("gf2",False)],config,9216)[0], ["arknights","gf2"])

    def test_exemption_configuration_is_explicit_and_validated(self):
        config = {"reserve_mib": 3072, "launch_mib": dict.fromkeys(memory.GAMES, 3072),
                  "unrestricted_games": ["arknights"]}
        with patch("launch_memory.read_json", return_value=config):
            self.assertEqual(self.policy_reader()["unrestricted_games"], ["arknights"])
        for invalid in (True, "arknights", ["unknown"], ["arknights","arknights"], [{}]):
            with patch("launch_memory.read_json", return_value={**config,"unrestricted_games":invalid}):
                with self.assertRaises(ValueError):
                    self.policy_reader()

    def test_temporary_endfield_reserve_is_consumed_once(self):
        import os
        with patch.dict(os.environ,MAA_ENDFIELD_RESERVE_MIB="1024"), patch.object(
                memory,"available_mib",return_value=2200), patch.object(memory,"policy",return_value={
                "reserve_mib":3072,"launch_mib":dict.fromkeys(memory.GAMES,1024)}):
            memory.before_launch(self.root,"endfield")
            self.assertNotIn("MAA_ENDFIELD_RESERVE_MIB",os.environ)
            with patch("launch_memory.time.time",return_value=9999999999), self.assertRaisesRegex(RuntimeError,"waiting_memory"):
                memory.before_launch(self.root,"endfield")

    def test_native_ark_profile_cannot_alias_other_guest(self):
        from runner import check_ark_instance
        gf = {"enabled": True, "serial": "127.0.0.1:12345", "vm_index": 1}
        ark = {"enabled": True, "serial": "127.0.0.1:12346", "vm_index": 0}
        with patch("runner.read_json", return_value={"emulators": {"gf2": gf}}):
            check_ark_instance(ark)
            for key in ("serial", "vm_index"):
                with self.assertRaises(ValueError):
                    check_ark_instance({**ark, key: gf[key]})

    def test_game_locks_overlap_but_still_exclude_desktop_and_duplicates(self):
        gate = self.root / "state/pipeline.lock"
        with game_lock(self.root, "gf2"), game_lock(self.root, "arknights"), game_lock(self.root, "endfield"):
            with self.assertRaises(RuntimeError), game_lock(self.root, "gf2"):
                self.fail("duplicate controller")
            with self.assertRaises(RuntimeError), exclusive_lock(gate):
                self.fail("desktop conflict")
        with exclusive_lock(gate):
            with self.assertRaises(RuntimeError), game_lock(self.root, "arknights"):
                self.fail("desktop conflict")
