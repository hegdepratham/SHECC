import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
TOOLS_DIR = ROOT_DIR / "tools"
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

from evaluate_clone import load_game_samples  # noqa: E402
from profile_lifecycle import (  # noqa: E402
    ConsentRequiredError,
    ProfileManager,
    ProfileNotFoundError,
    detect_profile_drift,
    promote_candidate_profile,
    rollback_profile,
    shadow_evaluate_candidate,
)


ALEX_PGN = """
[Event "Live Chess"]
[Date "2026.07.01"]
[UTCDate "2026.07.01"]
[UTCTime "12:00:00"]
[White "friend_alex"]
[Black "opp1"]
[Result "1-0"]
[TimeControl "300"]

1. d4 d5 2. c4 e6 3. Nc3 Nf6 4. Bg5 Be7 5. e3 O-O 1-0

[Event "Live Chess"]
[Date "2026.07.02"]
[UTCDate "2026.07.02"]
[UTCTime "12:00:00"]
[White "opp2"]
[Black "friend_alex"]
[Result "0-1"]
[TimeControl "300"]

1. e4 c5 2. Nf3 d6 3. d4 cxd4 4. Nxd4 Nf6 5. Nc3 a6 0-1
"""


class TestPhase6Lifecycle(unittest.TestCase):
    def test_consent_isolation_backup_export_and_delete(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = Path(tmp) / "data"
            pm = ProfileManager(data_dir)

            # Must refuse profile creation without explicit consent
            with self.assertRaises(ConsentRequiredError):
                pm.create_profile(
                    profile_id="alex",
                    display_name="Alex",
                    targets=["friend_alex"],
                    consent_granted=False,
                )

            manifest = pm.create_profile(
                profile_id="alex",
                display_name="Alex",
                targets=["friend_alex"],
                consent_granted=True,
                consent_note="Explicit written opt-in",
            )
            self.assertEqual(manifest["profile_id"], "alex")
            self.assertTrue(manifest["consent_granted"])

            # Verify full isolation from root 'ptm'
            ing = pm.ingest_pgn_for_profile("alex", ALEX_PGN, source="historical")
            self.assertEqual(ing["games_analyzed"], 2)
            alex_paths = pm.get_paths("alex")
            ptm_paths = pm.get_paths("ptm")
            self.assertNotEqual(alex_paths["db"], ptm_paths["db"])
            self.assertTrue(alex_paths["style"].exists())
            self.assertFalse(ptm_paths["style"].exists())

            # Backup + Export
            bkp = pm.backup_profile("alex")
            self.assertTrue(bkp.exists())
            exp_out = Path(tmp) / "alex_export.json"
            exp_info = pm.export_profile("alex", exp_out)
            self.assertTrue(exp_out.exists())
            self.assertEqual(exp_info["games_analyzed"], 2)

            # Deletion requires exact confirmation and cannot delete 'ptm'
            with self.assertRaises(PermissionError):
                pm.delete_profile("ptm", "ptm")
            with self.assertRaises(ValueError):
                pm.delete_profile("alex", "wrong_id")
            self.assertTrue(pm.delete_profile("alex", "alex"))
            with self.assertRaises(ProfileNotFoundError):
                pm.get_manifest("alex")

    def test_drift_detection_and_shadow_gate(self) -> None:
        base = {
            "schema_version": 2,
            "player_name": "ptm",
            "games_analyzed": 500,
            "aggression": 1.30,
            "trade_bias": 0.90,
            "castling_bonus": 0.85,
            "temperature": 55.0,
            "estimated_acpl": 95.0,
            "include_local_games": False,
        }
        small_update = dict(base, games_analyzed=520, aggression=1.34, temperature=54.0)
        d_ok = detect_profile_drift(base, small_update)
        self.assertFalse(d_ok["drift_detected"])
        self.assertEqual(d_ok["severity"], "none")

        bad_drift = dict(base, games_analyzed=520, aggression=1.95, temperature=25.0)
        d_high = detect_profile_drift(base, bad_drift)
        self.assertTrue(d_high["drift_detected"])
        self.assertEqual(d_high["severity"], "high")

        gate_blocked = shadow_evaluate_candidate(base, bad_drift, block_on_high_drift=True)
        self.assertFalse(gate_blocked["approved"])
        self.assertFalse(gate_blocked["checks"]["drift_acceptable"])

        gate_ok = shadow_evaluate_candidate(base, small_update, block_on_high_drift=True)
        self.assertTrue(gate_ok["approved"])

        # Held-out regression block check with real GameSamples
        with tempfile.TemporaryDirectory() as tmp:
            pgn = Path(tmp) / "alex.pgn"
            pgn.write_text(ALEX_PGN, encoding="utf-8")
            samples = load_game_samples(pgn, ["friend_alex"], {"friend_alex": 3})
            good_w = [2.2, 2.4, 2.2, 2.0, 1.2, 1.8, 0.7, 0.5, -0.1, 1.0, -0.6] + [0.0] * 6
            terrible_w = [-5.0] * 17
            gate_reg = shadow_evaluate_candidate(
                base,
                small_update,
                baseline_weights=good_w,
                candidate_weights=terrible_w,
                eval_games=samples,
                max_regression_logloss=0.05,
                max_regression_top1=0.01,
            )
            self.assertFalse(gate_reg["approved"])
            self.assertFalse(gate_reg["checks"]["held_out_non_regressing"])

    def test_safe_promote_and_rollback(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            style_p = t / "style_profile.json"
            book_p = t / "opening_book.tsv"
            hist_dir = t / "profile_history"

            v1 = {
                "schema_version": 2,
                "player_name": "ptm",
                "games_analyzed": 100,
                "aggression": 1.20,
                "temperature": 50.0,
            }
            v2_ok = dict(v1, games_analyzed=115, aggression=1.24, temperature=49.0)
            v3_bad = dict(v1, games_analyzed=120, aggression=2.20, temperature=15.0)
            book_txt = "# fen4\tuci_move\tcount\nrnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq -\te2e4\t50\n"

            style_p.write_text(json.dumps(v1), encoding="utf-8")
            book_p.write_text(book_txt, encoding="utf-8")

            # Blocked high-drift candidate must NOT overwrite v1
            res_block = promote_candidate_profile(v3_bad, book_txt, style_p, book_p, hist_dir)
            self.assertFalse(res_block["promoted"])
            self.assertEqual(json.loads(style_p.read_text(encoding="utf-8"))["games_analyzed"], 100)

            # Approved candidate promotes cleanly and records pre_promote_rollback snapshot
            res_ok = promote_candidate_profile(v2_ok, book_txt, style_p, book_p, hist_dir)
            self.assertTrue(res_ok["promoted"])
            self.assertEqual(json.loads(style_p.read_text(encoding="utf-8"))["games_analyzed"], 115)

            # Rollback restores exact v1 state
            rb = rollback_profile(style_p, hist_dir)
            self.assertEqual(rb["games_analyzed"], 100)
            self.assertEqual(json.loads(style_p.read_text(encoding="utf-8"))["aggression"], 1.20)


if __name__ == "__main__":
    unittest.main()
