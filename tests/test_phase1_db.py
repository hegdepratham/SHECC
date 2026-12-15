import gzip
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

import chess
import chess.pgn

ROOT_DIR = Path(__file__).resolve().parent.parent
TOOLS_DIR = ROOT_DIR / "tools"
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

from chess_db import DB_SCHEMA_VERSION, PROFILE_SCHEMA_VERSION, ChessProfileDB, four_field_fen  # noqa: E402


SAMPLE_HIST_PGN = """
[Event "Live Chess"]
[Site "Chess.com"]
[Date "2026.12.01"]
[White "Hegdeptm"]
[Black "opponent_one"]
[Result "1-0"]
[WhiteElo "810"]
[BlackElo "795"]
[TimeControl "600"]
[Link "https://www.chess.com/game/live/100001"]

1. e4 e5 2. Nf3 Nc6 3. Bc4 Bc5 4. O-O Nf6 5. d3 d6 6. Nc3 Bg4 7. h3 Bxf3 8. Qxf3 O-O 1-0

[Event "Live Chess"]
[Site "Chess.com"]
[Date "2026.12.02"]
[White "opponent_two"]
[Black "wemetbychance_hi"]
[Result "0-1"]
[WhiteElo "720"]
[BlackElo "740"]
[TimeControl "180+2"]
[Link "https://www.chess.com/game/live/100002"]

1. d4 d5 2. c4 e6 3. Nc3 Nf6 4. Bg5 Be7 5. e3 O-O 0-1
"""

SAMPLE_LOCAL_PGN = """
[Event "SHECC Local Game"]
[Site "SHECC"]
[Date "2026.12.15"]
[UTCDate "2026.12.15"]
[UTCTime "12:00:00"]
[White "You"]
[Black "ptm"]
[Result "1-0"]

1. e4 c5 2. Nf3 d6 3. d4 cxd4 4. Nxd4 Nf6 1-0
"""


class TestPhase1DB(unittest.TestCase):
    def test_four_field_fen_strips_halfmove_and_fullmove(self) -> None:
        b = chess.Board()
        b.push_uci("e2e4")
        fen4 = four_field_fen(b)
        self.assertEqual(fen4, "rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq e3")

    def test_ingest_validation_dedup_and_provenance(self) -> None:
        db = ChessProfileDB("ptm")
        rep1 = db.ingest_pgn_with_report(SAMPLE_HIST_PGN, source="chesscom")
        self.assertEqual(rep1.games_read, 2)
        self.assertEqual(rep1.newly_added, 2)
        self.assertEqual(rep1.duplicates_skipped, 0)
        self.assertEqual(rep1.parse_errors, 0)

        # Re-ingesting same PGNs must skip all duplicates
        rep2 = db.ingest_pgn_with_report(SAMPLE_HIST_PGN, source="chesscom")
        self.assertEqual(rep2.newly_added, 0)
        self.assertEqual(rep2.duplicates_skipped, 2)

        # Check provenance records
        self.assertEqual(len(db.game_records), 2)
        rec = db.game_records["link:https://www.chess.com/game/live/100001"]
        self.assertEqual(rec["source"], "chesscom")
        self.assertEqual(rec["time_control"], "600")
        self.assertEqual(rec["user_colors"], ["white"])

    def test_historical_vs_local_separation(self) -> None:
        db = ChessProfileDB("ptm")
        db.ingest_pgn_text(SAMPLE_HIST_PGN, source="chesscom")

        g_local = chess.pgn.read_game(io.StringIO(SAMPLE_LOCAL_PGN))
        assert g_local is not None
        added = db.ingest_game(g_local, force_colors=[chess.WHITE], source="shecc_local")
        self.assertTrue(added)

        # Historical counts must NOT change when local game is ingested
        self.assertEqual(db.games_analyzed, 2)
        self.assertEqual(db.local_games_analyzed, 1)

        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            entries_hist, style_hist = db.export_files(t / "book_h.tsv", t / "style_h.json", include_local=False)
            entries_all, style_all = db.export_files(t / "book_a.tsv", t / "style_a.json", include_local=True)

            self.assertEqual(style_hist["schema_version"], PROFILE_SCHEMA_VERSION)
            self.assertEqual(style_hist["historical_games"], 2)
            self.assertEqual(style_hist["local_shecc_games"], 1)
            self.assertEqual(style_hist["games_analyzed"], 2)
            self.assertFalse(style_hist["include_local_games"])

            self.assertEqual(style_all["games_analyzed"], 3)
            self.assertTrue(style_all["include_local_games"])
            self.assertGreater(entries_all, entries_hist)

    def test_v1_to_v2_migration_and_confidence(self) -> None:
        v1_payload = {
            "player_name": "ptm",
            "targets": ["Hegdeptm"],
            "sync_accounts": ["Hegdeptm"],
            "player_weights": {"hegdeptm": 3},
            "book_max_ply": 24,
            "seen_keys": ["link:https://www.chess.com/game/live/1"],
            "completed_archives": [],
            "book_counts": {"rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq -": {"e2e4": 3}},
            "games_analyzed": 1,
            "weighted_sides": 3,
            "weighted_moves": 30,
            "rating_sum": 2400,
            "rating_weight_sum": 3,
            "castled_games": 3,
            "kingside_castles": 3,
            "queenside_castles": 0,
            "queen_trade_opportunities": 3,
            "queen_trades_taken": 0,
            "captures_count": 6,
            "checks_count": 3,
            "flank_pawn_pushes": 0,
            "pawn_pushes": 6,
            "knights_traded": 3,
            "bishops_traded": 0,
        }
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "v1.json.gz"
            p.write_bytes(gzip.compress(json.dumps(v1_payload).encode("utf-8")))
            db = ChessProfileDB.load(p)
            self.assertEqual(db.schema_version, DB_SCHEMA_VERSION)
            self.assertEqual(db.games_analyzed, 1)
            self.assertEqual(db.local_games_analyzed, 0)

            style = db.build_style_dict()
            self.assertIn("traits_confidence", style)
            self.assertIn("sample_count", style["traits_confidence"]["aggression"])
            self.assertIn("confidence_level", style["traits_confidence"]["aggression"])

    def test_deterministic_export_repeatability(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            db1 = ChessProfileDB("ptm")
            db1.ingest_pgn_text(SAMPLE_HIST_PGN, source="chesscom")
            db1.export_files(t / "b1.tsv", t / "s1.json")

            db2 = ChessProfileDB("ptm")
            db2.ingest_pgn_text(SAMPLE_HIST_PGN, source="chesscom")
            db2.export_files(t / "b2.tsv", t / "s2.json")

            self.assertEqual((t / "b1.tsv").read_text(encoding="utf-8"), (t / "b2.tsv").read_text(encoding="utf-8"))
            self.assertEqual((t / "s1.json").read_text(encoding="utf-8"), (t / "s2.json").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
