import io
import sys
import unittest
from pathlib import Path

import chess
import chess.pgn

ROOT_DIR = Path(__file__).resolve().parent.parent
TOOLS_DIR = ROOT_DIR / "tools"
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

from chess_db import ChessProfileDB  # noqa: E402
from context_model import (  # noqa: E402
    CONTEXT_FEATURE_NAMES,
    build_mistake_fingerprint,
    classify_clock_bucket,
    extract_context_move_features,
    extract_position_context,
    parse_clk_seconds,
)
from evaluate_clone import FEATURE_NAMES  # noqa: E402
from move_selector import PersonalityMoveSelector, SelectorConfig  # noqa: E402


CLK_PGN = """
[Event "Live Chess"]
[Date "2026.01.01"]
[UTCDate "2026.01.01"]
[UTCTime "10:00:00"]
[White "Hegdeptm"]
[Black "opp1"]
[Result "1-0"]
[TimeControl "180"]

1. e4 {[%clk 0:02:59.5]} e5 {[%clk 0:02:58.0]} 2. Nf3 {[%clk 0:00:25.0]} Nc6 {[%clk 0:02:50.0]} 3. Nxe5 {[%clk 0:00:08.4]} Nxe5 {[%clk 0:02:40.0]} 1-0
"""


class TestPhase4Context(unittest.TestCase):
    def test_clock_parsing_and_buckets(self) -> None:
        self.assertAlmostEqual(parse_clk_seconds("{[%clk 0:09:59.7]}"), 599.7, places=2)
        self.assertAlmostEqual(parse_clk_seconds("[%clk 1:00:05]"), 3605.0, places=2)
        self.assertIsNone(parse_clk_seconds("no clock here"))
        self.assertIsNone(parse_clk_seconds("[%clk 0:75:10]"))

        self.assertEqual(classify_clock_bucket(None), "unknown")
        self.assertEqual(classify_clock_bucket(8.5), "scramble")
        self.assertEqual(classify_clock_bucket(15.0), "low_time")
        self.assertEqual(classify_clock_bucket(45.0), "normal")

    def test_position_and_move_context_features(self) -> None:
        # Endgame pawn push + ahead material
        b_eg = chess.Board("6k1/8/8/8/8/8/4P3/4K3 w - - 0 1")
        ctx = extract_position_context(b_eg, ply=70, clk_seconds=45.0)
        self.assertEqual(ctx.phase, "endgame")
        self.assertEqual(ctx.material_state, "even")

        pawn_mv = chess.Move.from_uci("e2e4")
        king_mv = chess.Move.from_uci("e1f2")
        feats = extract_context_move_features(b_eg, [pawn_mv, king_mv], ply=70, clk_seconds=45.0)
        self.assertEqual(len(feats[0]), len(CONTEXT_FEATURE_NAMES))
        idx_eg_pawn = CONTEXT_FEATURE_NAMES.index("endgame_pawn_push")
        self.assertEqual(feats[0][idx_eg_pawn], 1.0)
        self.assertEqual(feats[1][idx_eg_pawn], 0.0)

        # Low-time forcing only fires when clk < 30s
        b_cap = chess.Board("4k3/8/8/4p3/3P4/8/8/4K3 w - - 0 1")
        cap_mv = chess.Move.from_uci("d4e5")
        idx_lt = CONTEXT_FEATURE_NAMES.index("low_time_forcing")
        f_norm = extract_context_move_features(b_cap, [cap_mv], ply=30, clk_seconds=60.0)
        f_low = extract_context_move_features(b_cap, [cap_mv], ply=30, clk_seconds=12.0)
        self.assertEqual(f_norm[0][idx_lt], 0.0)
        self.assertEqual(f_low[0][idx_lt], 1.0)

    def test_mistake_fingerprint_min_samples_and_risk_separation(self) -> None:
        obs_small = [{"bucket": "middlegame", "cp_loss": 220.0, "is_sacrifice_risk": False} for _ in range(10)]
        fp_small = build_mistake_fingerprint(obs_small, min_samples=20)
        self.assertIsNone(fp_small["overall_unforced_error_rate"])
        self.assertFalse(fp_small["buckets"]["middlegame"]["sufficient_data"])
        self.assertIsNone(fp_small["buckets"]["middlegame"]["unforced_error_rate"])

        # Mix sound sacrifice risks (cp_loss < 80, is_sacrifice_risk=True) and unforced errors (cp_loss >= 150)
        obs = (
            [{"bucket": "middlegame", "cp_loss": 35.0, "is_sacrifice_risk": True} for _ in range(6)]
            + [{"bucket": "middlegame", "cp_loss": 210.0, "is_sacrifice_risk": True} for _ in range(4)]
            + [{"bucket": "middlegame", "cp_loss": 12.0, "is_sacrifice_risk": False} for _ in range(15)]
        )
        fp = build_mistake_fingerprint(obs, min_samples=20)
        mg = fp["buckets"]["middlegame"]
        self.assertTrue(mg["sufficient_data"])
        self.assertEqual(mg["sample_count"], 25)
        self.assertAlmostEqual(mg["intentional_risk_rate"], 6 / 25, places=3)
        self.assertAlmostEqual(mg["unforced_error_rate"], 4 / 25, places=3)

    def test_selector_17_features_and_disable_mistake_imitation(self) -> None:
        b = chess.Board("4k3/8/8/8/8/8/4P3/4K3 w - - 0 1")
        legal = list(b.legal_moves)
        # Put high cp on a safe king move, huge blunder cp loss on an otherwise tempting pawn push
        cp_by_uci = {mv.uci(): 20.0 for mv in legal}
        cp_by_uci["e2e4"] = -250.0  # >=150 cp blunder relative to best
        cp_by_uci["e1f1"] = 25.0

        weights_17 = [0.0] * (len(FEATURE_NAMES) + len(CONTEXT_FEATURE_NAMES))
        idx_eg_pawn = len(FEATURE_NAMES) + CONTEXT_FEATURE_NAMES.index("endgame_pawn_push")
        weights_17[idx_eg_pawn] = 6.0  # Strongly prefers pawn push by style

        sel = PersonalityMoveSelector(weights_17, {})
        # With imitate_mistakes=False (or stronger_self), blunder e2e4 must be suppressed
        res_clean = sel.score_moves(
            b,
            ply=70,
            config=SelectorConfig(mode="clone", clone_strength=100, deterministic=True, imitate_mistakes=False),
            cp_by_uci=cp_by_uci,
        )
        self.assertNotEqual(res_clean.selected_move.uci(), "e2e4")
        self.assertEqual(res_clean.selected_move.uci(), "e2e3")

    def test_db_ingests_clock_buckets_and_confidence(self) -> None:
        db = ChessProfileDB()
        game = chess.pgn.read_game(io.StringIO(CLK_PGN))
        self.assertIsNotNone(game)
        self.assertTrue(db.ingest_game(game, source="historical"))
        style = db.build_style_dict()
        self.assertEqual(style["clock_summary"]["normal_moves"], 1)
        self.assertEqual(style["clock_summary"]["low_time_moves"], 1)
        self.assertEqual(style["clock_summary"]["scramble_moves"], 1)
        lt = style["traits_confidence"]["low_time_capture_rate"]
        self.assertEqual(lt["sample_count"], 2)
        self.assertAlmostEqual(lt["value"], 0.5, places=3)


if __name__ == "__main__":
    unittest.main()
