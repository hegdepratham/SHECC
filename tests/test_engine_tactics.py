"""Engine search & evaluation tactics regression tests.

Runs 12 tactical positions (mates-in-1, hanging captures, knight fork, promotion)
against the compiled C++20 UCI engine (`chess_clone.exe` on Windows or `chess_clone`
on Linux/macOS) so search or eval regressions fail CI immediately.
"""

from pathlib import Path
import unittest

import chess
import chess.engine

ROOT_DIR = Path(__file__).resolve().parent.parent

# (name, fen, expected_best_ucis, search_depth)
TACTIC_CASES: list[tuple[str, str, set[str], int]] = [
    ("white_back_rank_mate", "6k1/5ppp/8/8/8/8/5PPP/4R1K1 w - - 0 1", {"e1e8"}, 3),
    ("black_back_rank_mate", "6k1/5ppp/8/8/8/8/r4PPP/6K1 b - - 0 1", {"a2a1"}, 3),
    ("scholars_mate_in_1", "r1bqkb1r/pppp1ppp/2n2n2/4p2Q/2B1P3/8/PPPP1PPP/RNB1K1NR w KQkq - 4 4", {"h5f7"}, 3),
    ("fools_mate_in_1", "rnbqkbnr/pppp1ppp/8/4p3/6P1/5P2/PPPPP2P/RNBQKBNR b KQkq - 0 2", {"d8h4"}, 3),
    ("queen_mate_in_1", "7k/5Q2/6K1/8/8/8/8/8 w - - 0 1", {"f7g7", "f7f8", "f7h7"}, 3),
    ("smothered_mate_in_1", "6rk/6pp/8/6N1/8/8/8/6K1 w - - 0 1", {"g5f7"}, 3),
    ("rook_king_mate_in_1", "3k4/8/3K4/8/8/8/8/R7 w - - 0 1", {"a1a8"}, 3),
    ("ladder_mate_in_1", "6k1/R7/8/8/8/8/1R6/6K1 w - - 0 1", {"b2b8"}, 3),
    ("capture_hanging_queen", "r1b1kbnr/pppp1ppp/2n5/4q3/4P3/2N2N2/PPPP1PPP/R1BQKB1R w KQkq - 0 5", {"f3e5"}, 3),
    ("capture_hanging_rook", "4k3/8/8/8/8/2r5/8/2R1K3 w - - 0 1", {"c1c3"}, 3),
    ("knight_royal_fork", "r3k3/8/8/1N6/8/8/8/4K3 w - - 0 1", {"b5c7"}, 4),
    ("pawn_promotion_mate_in_2", "6k1/4P3/5K2/8/8/8/8/8 w - - 0 1", {"f6g6"}, 3),
]


def _resolve_engine_bin() -> Path | None:
    for name in ("chess_clone.exe", "chess_clone"):
        cand = ROOT_DIR / name
        if cand.exists():
            return cand
    return None


class TestEngineTactics(unittest.TestCase):
    def test_engine_solves_known_tactics(self) -> None:
        exe = _resolve_engine_bin()
        if exe is None:
            self.skipTest("chess_clone binary not built")

        with chess.engine.SimpleEngine.popen_uci(str(exe), cwd=str(ROOT_DIR)) as eng:
            opts = getattr(eng, "options", {})
            cfg: dict = {}
            if "UseBook" in opts:
                cfg["UseBook"] = False
            if "Temperature" in opts:
                cfg["Temperature"] = 0
            if "Deterministic" in opts:
                cfg["Deterministic"] = True
            if "PlayMode" in opts:
                cfg["PlayMode"] = "engine"
            if cfg:
                eng.configure(cfg)

            for name, fen, expected, depth in TACTIC_CASES:
                board = chess.Board(fen)
                with self.subTest(tactic=name):
                    res = eng.play(board, chess.engine.Limit(depth=depth))
                    self.assertIsNotNone(res.move, f"{name}: engine returned no move")
                    self.assertIn(
                        res.move.uci(),
                        expected,
                        f"{name}: got {res.move.uci()}, expected one of {sorted(expected)}",
                    )


if __name__ == "__main__":
    unittest.main()
