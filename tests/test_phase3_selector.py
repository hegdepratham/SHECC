import subprocess
import sys
import unittest
from collections import Counter
from pathlib import Path

import chess
import chess.engine

ROOT_DIR = Path(__file__).resolve().parent.parent
TOOLS_DIR = ROOT_DIR / "tools"
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

from evaluate_clone import FEATURE_NAMES  # noqa: E402
from move_selector import (  # noqa: E402
    PersonalityMoveSelector,
    SelectorConfig,
    normalize_centipawns_to_probs,
)


class TestPhase3Selector(unittest.TestCase):
    def test_uci_seed_deterministic_and_multipv(self) -> None:
        exe = ROOT_DIR / "chess_clone.exe"
        if not exe.exists():
            exe = ROOT_DIR / "chess_clone"
        if not exe.exists():
            self.skipTest("chess_clone binary not built")

        with chess.engine.SimpleEngine.popen_uci(str(exe), cwd=str(ROOT_DIR)) as eng:
            # Verify MultiPV option works natively
            b = chess.Board()
            infos = eng.analyse(b, chess.engine.Limit(depth=4), multipv=4)
            self.assertEqual(len(infos), 4)

            # Verify Seed reproducibility on non-book position
            b_mid = chess.Board("r1bq1rk1/ppp2ppp/2np1n2/2b1p3/2B1P3/2NP1N2/PPP2PPP/R1BQ1RK1 w - - 4 7")
            eng.configure({"PlayMode": "clone", "CloneStrength": 100, "Seed": 12345, "Deterministic": False})
            eng.send_line if hasattr(eng, "send_line") else None
            m1 = eng.play(b_mid, chess.engine.Limit(depth=4)).move
            eng.configure({"Seed": 12345})
            m2 = eng.play(b_mid, chess.engine.Limit(depth=4)).move
            self.assertEqual(m1, m2)

            # Verify Deterministic=True always picks argmax cleanly
            eng.configure({"Deterministic": True, "PlayMode": "stronger_self"})
            ms1 = eng.play(b_mid, chess.engine.Limit(depth=4)).move
            ms2 = eng.play(b_mid, chess.engine.Limit(depth=4)).move
            self.assertEqual(ms1, ms2)

    def test_cp_normalization_and_mode_separation(self) -> None:
        b = chess.Board()
        legal = list(b.legal_moves)
        cp_by_uci = {"e2e4": 30.0, "d2d4": 28.0, "g1f3": 20.0, "a2a3": -120.0}
        probs_q, deltas = normalize_centipawns_to_probs(legal, cp_by_uci, tau_cp=30.0)
        self.assertAlmostEqual(sum(probs_q), 1.0, places=6)
        self.assertEqual(deltas["e2e4"], 0.0)
        self.assertEqual(deltas["a2a3"], 150.0)

        # Build selector where human strongly prefers d2d4 in book while engine slightly prefers e2e4
        weights = [1.0] + [0.0] * (len(FEATURE_NAMES) - 1)
        book = {"rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq -": Counter({"d2d4": 50, "e2e4": 2})}
        sel = PersonalityMoveSelector(weights, book)

        res_clone = sel.score_moves(b, 0, SelectorConfig(mode="clone", clone_strength=100, deterministic=True), cp_by_uci)
        res_engine = sel.score_moves(b, 0, SelectorConfig(mode="engine", clone_strength=0, deterministic=True), cp_by_uci)
        res_stronger = sel.score_moves(
            b, 0, SelectorConfig(mode="stronger_self", clone_strength=100, deterministic=True),
            cp_by_uci={"e2e4": 180.0, "d2d4": 0.0},  # simulate d2d4 being a 180cp mistake
        )
        self.assertEqual(res_clone.selected_move.uci(), "d2d4")
        self.assertEqual(res_engine.selected_move.uci(), "e2e4")
        self.assertEqual(res_stronger.selected_move.uci(), "e2e4")
        self.assertAlmostEqual(sum(res_clone.probabilities), 1.0, places=6)

    def test_seeded_sampling_reproducibility(self) -> None:
        b = chess.Board()
        weights = [1.0] + [0.0] * (len(FEATURE_NAMES) - 1)
        book = {"rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq -": Counter({"e2e4": 10, "d2d4": 10, "c2c4": 5})}
        sel = PersonalityMoveSelector(weights, book)
        cfg1 = SelectorConfig(mode="clone", clone_strength=100, deterministic=False, seed=77)
        cfg2 = SelectorConfig(mode="clone", clone_strength=100, deterministic=False, seed=77)
        r1 = sel.score_moves(b, 0, cfg1, cp_by_uci={"e2e4": 25.0, "d2d4": 25.0, "c2c4": 15.0})
        r2 = sel.score_moves(b, 0, cfg2, cp_by_uci={"e2e4": 25.0, "d2d4": 25.0, "c2c4": 15.0})
        self.assertEqual(r1.selected_move, r2.selected_move)


if __name__ == "__main__":
    unittest.main()
