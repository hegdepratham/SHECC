import io
import json
import sys
import tempfile
import unittest
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

import chess
import chess.pgn

ROOT_DIR = Path(__file__).resolve().parent.parent
TOOLS_DIR = ROOT_DIR / "tools"
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

from chess_db import ChessProfileDB, recency_decay_weight  # noqa: E402
from evaluate_clone import FEATURE_NAMES  # noqa: E402
from feedback_calibrator import (  # noqa: E402
    apply_auto_calibration,
    default_feedback_state,
    estimate_human_think_seconds,
    get_calibrated_selector_params,
    record_user_feedback,
)
from move_selector import PersonalityMoveSelector, SelectorConfig  # noqa: E402


LICHESS_SAMPLE_PGN = """
[Event "Rated Blitz game"]
[Site "https://lichess.org/AbCdEf12"]
[Date "2026.12.15"]
[UTCDate "2026.12.15"]
[UTCTime "14:20:00"]
[White "hptm9"]
[Black "rival_99"]
[Result "1-0"]
[WhiteElo "1080"]
[BlackElo "1050"]
[TimeControl "180+0"]
[Variant "Standard"]

1. e4 {[%clk 0:03:00]} e5 {[%clk 0:03:00]} 2. Nf3 {[%clk 0:02:58]} Nc6 {[%clk 0:02:57]} 3. Bc4 Bc5 1-0
"""


class TestPhase7V3(unittest.TestCase):
    def test_lichess_dedup_and_ingestion(self) -> None:
        db = ChessProfileDB("ptm")
        rep1 = db.ingest_pgn_with_report(LICHESS_SAMPLE_PGN, source="lichess")
        self.assertEqual(rep1.newly_added, 1)
        rep2 = db.ingest_pgn_with_report(LICHESS_SAMPLE_PGN, source="lichess")
        self.assertEqual(rep2.newly_added, 0)
        self.assertEqual(rep2.duplicates_skipped, 1)
        self.assertIn("link:https://lichess.org/AbCdEf12", db.seen_keys)

    def test_recency_decay_and_friend_10pct_cap(self) -> None:
        ref = datetime(2026, 12, 18, tzinfo=timezone.utc)
        d_new, age_new = recency_decay_weight("2026.12.17", ref_date=ref)
        d_old, age_old = recency_decay_weight("2024.12.18", ref_date=ref)
        self.assertGreater(d_new, 0.95)
        self.assertLessEqual(d_old, 0.20)
        self.assertEqual(age_new, 1)
        self.assertGreaterEqual(age_old or 0, 700)

        # Build 2 self recent games vs 30 friend games and assert friend <= 10% share!
        pgns: list[str] = []
        for idx in range(2):
            pgns.append(
                f'[Site "https://www.chess.com/game/live/200{idx}"]\n'
                f'[UTCDate "2026.12.16"]\n[White "hptm9"]\n[Black "x{idx}"]\n[WhiteElo "950"]\n[Result "1-0"]\n\n'
                "1. e4 e5 2. Nf3 Nc6 3. Bb5 a6 4. Ba4 Nf6 5. O-O Be7 1-0\n"
            )
        for idx in range(30):
            pgns.append(
                f'[Site "https://www.chess.com/game/live/300{idx}"]\n'
                f'[UTCDate "2024.06.01"]\n[White "wemetbychance_hi"]\n[Black "y{idx}"]\n[WhiteElo "650"]\n[Result "0-1"]\n\n'
                "1. d4 d5 2. c4 e6 3. Nc3 Nf6 4. Bg5 Be7 5. e3 O-O 0-1\n"
            )
        db = ChessProfileDB("ptm")
        db.ingest_pgn_text("\n".join(pgns), source="chesscom", ref_date=ref)
        style = db.build_style_dict()
        self.assertLessEqual(style["friend_share_pct"], 10.0)
        # Recent self rating (~950) shouldn't be dragged down to ~650 by friend games
        self.assertGreater(style["recent_rating"], 900.0)
        self.assertGreater(style["avg_rating"], 880.0)

    def test_queen_hang_guardrail_when_ahead_or_endgame(self) -> None:
        # Endgame position: sound move scores +450 cp, queen hang scores +90 cp (360 cp drop!)
        b = chess.Board("6k1/8/8/8/3Q4/8/4P3/4K3 w - - 0 40")
        legal = list(b.legal_moves)
        sound_mv = chess.Move.from_uci("d4e4").uci()
        hang_mv = chess.Move.from_uci("d4g7").uci()  # hangs queen next to king!
        cp_by_uci = {m.uci(): 100.0 for m in legal}
        cp_by_uci[sound_mv] = 450.0
        cp_by_uci[hang_mv] = 90.0

        weights = [0.0] * len(FEATURE_NAMES)
        sel = PersonalityMoveSelector(weights, {})
        cfg = SelectorConfig(
            mode="clone",
            clone_strength=100,
            deterministic=False,
            imitate_mistakes=True,
            tau_cp_override=70.0,
            max_cp_loss_guardrail=205.0,
        )
        res = sel.score_moves(b, ply=78, config=cfg, cp_by_uci=cp_by_uci)
        hang_prob = next(c.combined_prob for c in res.candidates if c.uci == hang_mv)
        self.assertLess(hang_prob, 1e-4)

    def test_feedback_loop_and_think_pacing(self) -> None:
        st = default_feedback_state()
        # Simulate 0-mistake too-perfect game -> should raise temp_offset_cp and inaccuracy_nudge
        st2, _ = apply_auto_calibration(
            st,
            target_acpl=88.0,
            eval_metrics={"bot_moves": 18, "bot_acpl": 14.0, "inaccuracies": 0, "mistakes": 0, "blunders": 0},
            bot_mode="clone",
        )
        self.assertGreater(st2["temp_offset_cp"], st["temp_offset_cp"])
        self.assertGreater(st2["inaccuracy_nudge"], st["inaccuracy_nudge"])

        st3, _ = record_user_feedback(st2, "unrealistic_blunder")
        self.assertLess(st3["guardrail_cp"], st2["guardrail_cp"])

        cal = get_calibrated_selector_params({"avg_rating": 820.0, "temperature": 55.0}, st3)
        self.assertEqual(cal["depth"], 6)
        self.assertEqual(cal["multipv"], 8)

        t_book = estimate_human_think_seconds(4, True, {"e2e4": 30.0, "d2d4": 25.0})
        t_complex = estimate_human_think_seconds(34, False, {"a1d1": 50.0, "c2c4": 40.0})
        self.assertGreater(t_book, 0.2)
        self.assertGreater(t_complex, 1.0)


if __name__ == "__main__":
    unittest.main()
