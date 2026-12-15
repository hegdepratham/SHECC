import json
import sys
import tempfile
import unittest
from pathlib import Path

import chess

ROOT_DIR = Path(__file__).resolve().parent.parent
TOOLS_DIR = ROOT_DIR / "tools"
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

from memory_explain import HistoricalMemoryIndex, explain_move_decision, format_explanation_text  # noqa: E402
from move_selector import PersonalityMoveSelector, SelectorConfig  # noqa: E402
from profile_history import (  # noqa: E402
    apply_imported_bundle,
    compare_profiles,
    export_profile_bundle,
    format_profile_diff,
    list_profile_history,
    parse_and_validate_bundle,
    record_profile_snapshot,
)


MEM_PGN = """
[Event "Live Chess"]
[Site "https://www.chess.com/game/live/1001"]
[Date "2026.05.01"]
[UTCDate "2026.05.01"]
[White "Hegdeptm"]
[Black "oppA"]
[Result "1-0"]
[TimeControl "180"]
[Link "https://www.chess.com/game/live/1001"]

1. e4 e5 2. Nf3 Nc6 3. Bc4 Bc5 4. c3 Nf6 5. d4 exd4 6. cxd4 Bb4+ 1-0

[Event "Live Chess"]
[Site "https://www.chess.com/game/live/1002"]
[Date "2026.05.02"]
[UTCDate "2026.05.02"]
[White "Hegdeptm"]
[Black "oppB"]
[Result "0-1"]
[TimeControl "600"]
[Link "https://www.chess.com/game/live/1002"]

1. e4 e5 2. Nf3 Nc6 3. Bc4 Bc5 4. O-O Nf6 5. d3 d6 6. c3 O-O 0-1
"""


class TestPhase5MemoryExplain(unittest.TestCase):
    def test_historical_memory_exact_similar_and_unseen(self) -> None:
        idx = HistoricalMemoryIndex()
        added = idx.add_pgn_text(MEM_PGN, targets=["Hegdeptm"])
        self.assertEqual(added, 2)

        # After 1.e4 e5 2.Nf3 Nc6 3.Bc4 Bc5, Hegdeptm played 4.c3 and 4.O-O
        b = chess.Board()
        for uci in ("e2e4", "e7e5", "g1f3", "b8c6", "f1c4", "f8c5"):
            b.push_uci(uci)
        res = idx.query_position(b, top_k=5)
        self.assertEqual(res["exact_matches_count"], 2)
        ucis = {d["uci"]: d["count"] for d in res["move_distribution"]}
        self.assertEqual(ucis, {"c2c3": 1, "e1g1": 1})
        refs = {ex["source_ref"] for ex in res["examples"]}
        self.assertIn("https://www.chess.com/game/live/1001", refs)
        self.assertIn("https://www.chess.com/game/live/1002", refs)

        # Completely foreign position with zero historical matches -> must NOT invent examples
        b_unseen = chess.Board("4k3/8/8/8/8/8/R7/4K3 w - - 0 1")
        res_unseen = idx.query_position(b_unseen, top_k=5)
        self.assertEqual(res_unseen["exact_matches_count"], 0)
        self.assertEqual(res_unseen["move_distribution"], [])
        self.assertEqual(res_unseen["examples"], [])

        # Similar middlegame pawn structure (different minor placement, White to move, ply >= 10)
        b_sim = chess.Board()
        for uci in ("e2e4", "e7e5", "g1f3", "b8c6", "f1c4", "f8c5", "e1g1", "g8f6", "d2d3", "d7d6", "b1c3", "c8d7"):
            b_sim.push_uci(uci)
        res_sim = idx.query_position(b_sim, top_k=3)
        self.assertEqual(res_sim["exact_matches_count"], 0)
        self.assertGreaterEqual(len(res_sim["examples"]), 1)
        self.assertEqual(res_sim["examples"][0]["match_type"], "similar")
        self.assertGreaterEqual(res_sim["examples"][0]["similarity"], 0.72)

    def test_explain_move_traces_real_evidence(self) -> None:
        idx = HistoricalMemoryIndex()
        idx.add_pgn_text(MEM_PGN, targets=["Hegdeptm"])

        b = chess.Board()
        for uci in ("e2e4", "e7e5", "g1f3", "b8c6", "f1c4", "f8c5"):
            b.push_uci(uci)

        weights = [0.0] * 17
        weights[0] = 2.0  # book_log_prior
        sel = PersonalityMoveSelector(weights, {})
        cp_by_uci = {"c2c3": 25.0, "e1g1": 22.0, "d2d3": 10.0, "b1c3": 5.0}
        res = sel.score_moves(
            b,
            ply=6,
            config=SelectorConfig(mode="clone", clone_strength=100, deterministic=True),
            cp_by_uci=cp_by_uci,
        )
        style_profile = {
            "schema_version": 2,
            "player_name": "ptm",
            "games_analyzed": 2434,
            "traits_confidence": {
                "aggression": {"value": 1.333, "sample_count": 50000, "confidence": 1.0, "confidence_level": "high"},
                "trade_bias": {"value": 0.91, "sample_count": 1200, "confidence": 1.0, "confidence_level": "high"},
            },
        }
        exp = explain_move_decision(b, ply=6, selection=res, style_profile=style_profile, memory_index=idx)
        txt = format_explanation_text(exp)
        self.assertEqual(exp["historical_memory"]["exact_matches_count"], 2)
        self.assertGreaterEqual(len(exp["candidates"]), 2)
        self.assertIn("https://www.chess.com/game/live/1001", txt)
        self.assertIn("aggression: 1.333", txt)
        self.assertIn("n=2,434 games", txt)

    def test_profile_history_compare_and_bundle_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            hist_dir = t / "history"
            s1_path = t / "style.json"
            b1_path = t / "book.tsv"
            bundle_path = t / "ptm_bundle.json"

            p1 = {
                "schema_version": 2,
                "player_name": "ptm",
                "games_analyzed": 100,
                "aggression": 1.25,
                "temperature": 48.0,
                "traits_confidence": {
                    "aggression": {"value": 1.25, "sample_count": 1200, "confidence": 1.0, "confidence_level": "high"},
                },
            }
            p2 = {
                "schema_version": 2,
                "player_name": "ptm",
                "games_analyzed": 150,
                "aggression": 1.35,
                "temperature": 45.0,
                "traits_confidence": {
                    "aggression": {"value": 1.35, "sample_count": 1800, "confidence": 1.0, "confidence_level": "high"},
                },
            }

            s1_path.write_text(json.dumps(p1), encoding="utf-8")
            b1_path.write_text("# fen4\tuci_move\tcount\nrnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq -\te2e4\t40\n", encoding="utf-8")

            record_profile_snapshot(p1, hist_dir, reason="initial", book_entries=1)
            export_info = export_profile_bundle(s1_path, b1_path, bundle_path, history_dir=hist_dir)
            self.assertEqual(export_info["book_entries"], 1)

            diff = compare_profiles(p1, p2)
            self.assertEqual(diff["metrics"]["games_analyzed"]["delta"], 50.0)
            self.assertAlmostEqual(diff["metrics"]["aggression"]["delta"], 0.1, places=3)
            self.assertIn("games_analyzed", format_profile_diff(diff))

            # Modify live profile to p2, then import bundle p1 and confirm pre-import backup + restoration
            s1_path.write_text(json.dumps(p2), encoding="utf-8")
            parsed = parse_and_validate_bundle(bundle_path)
            applied = apply_imported_bundle(parsed, s1_path, b1_path, history_dir=hist_dir)
            self.assertEqual(applied["games_analyzed"], 100)
            restored = json.loads(s1_path.read_text(encoding="utf-8"))
            self.assertEqual(restored["aggression"], 1.25)

            hist = list_profile_history(hist_dir)
            reasons = {h["reason"] for h in hist}
            self.assertIn("initial", reasons)
            self.assertIn("pre_import_backup", reasons)
            self.assertIn("import_bundle", reasons)


if __name__ == "__main__":
    unittest.main()
