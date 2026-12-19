import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import endfield_explore_circuit as circuit


class FullCircuitTests(unittest.TestCase):
    def setUp(self):
        self.board = {
            "W": 4,
            "H": 4,
            "HueList": [175],
            "BannedBlockList": [],
            "LockedBlockList": [[]],
            "ProjDescList": [{"XProjList": [4, 3, 4, 4], "YProjList": [4, 4, 4, 4]}],
            "PuzzleList": [{"Hue": 175, "Blocks": [[-1, 0], [0, 0], [1, 0], [2, 0]]} for _ in range(4)],
        }

    def test_uses_all_cells_once(self):
        moves = circuit.solve(self.board)
        self.assertEqual([m.piece for m in moves], list(range(4)))
        cells = set()
        for move in moves:
            self.assertFalse(move.cells & cells)
            cells.update(move.cells)
        self.assertEqual(cells, {(x, y) for x in range(4) for y in range(4)})

    def test_no_inference_on_unrelated_failures(self):
        self.assertIsNone(circuit.solve(None))
        for changed in [
            dict(HueList=[175, 60]),
            dict(BannedBlockList=[[1, 2]]),
            dict(LockedBlockList=[[[2, 2]]]),
            dict(PuzzleList=self.board["PuzzleList"][:-1]),
            dict(ProjDescList=[{"XProjList": [4, 3, 3, 4], "YProjList": [4, 4, 4, 4]}]),
        ]:
            self.assertIsNone(circuit.solve(dict(self.board, **changed)))

    def test_requires_current_single_failed_recognition_no_placement(self):
        def entry(**kwargs):
            return json.dumps(dict(caller="go/puzzle-solver/action.go", **kwargs))

        desc = entry(boardDesc=self.board)
        failure = entry(error="no solution found")
        self.assertEqual(circuit.failed_board([desc, failure]), self.board)
        for log in [
            [desc],
            [failure, desc],
            [desc, desc, failure],
            [desc, failure, entry(message="Placing puzzle piece")],
        ]:
            self.assertIsNone(circuit.failed_board(log))

    def test_reject_unlit_board(self):
        import numpy as np

        self.assertFalse(circuit.projections_full(np.zeros((720, 1280, 3), dtype=np.uint8), self.board))
