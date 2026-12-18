import sys
import tempfile
import unittest
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
TOOLS_DIR = ROOT_DIR / "tools"
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

import evaluate_clone as ec  # noqa: E402


SYNTH_PGN = """
[Event "Live Chess"]
[Date "2026.01.01"]
[UTCDate "2026.01.01"]
[UTCTime "10:00:00"]
[White "Hegdeptm"]
[Black "opp1"]
[Result "1-0"]
[TimeControl "180"]

1. e4 e5 2. Nf3 Nc6 3. Bc4 Bc5 4. O-O Nf6 5. d3 d6 1-0

[Event "Live Chess"]
[Date "2026.02.01"]
[UTCDate "2026.02.01"]
[UTCTime "10:00:00"]
[White "Hegdeptm"]
[Black "opp2"]
[Result "1-0"]
[TimeControl "600"]

1. e4 e5 2. Nf3 Nc6 3. Bb5 a6 4. Ba4 Nf6 5. O-O Be7 1-0

[Event "Live Chess"]
[Date "2026.03.01"]
[UTCDate "2026.03.01"]
[UTCTime "10:00:00"]
[White "opp3"]
[Black "Hegdeptm"]
[Result "0-1"]
[TimeControl "60+0"]

1. d4 d5 2. c4 e6 3. Nc3 Nf6 4. Bg5 Be7 5. e3 O-O 0-1

[Event "Live Chess"]
[Date "2026.04.01"]
[UTCDate "2026.04.01"]
[UTCTime "10:00:00"]
[White "Hegdeptm"]
[Black "opp4"]
[Result "1-0"]
[TimeControl "300+3"]

1. e4 c5 2. Nf3 d6 3. d4 cxd4 4. Nxd4 Nf6 5. Nc3 a6 1-0

[Event "Live Chess"]
[Date "2026.05.01"]
[UTCDate "2026.05.01"]
[UTCTime "10:00:00"]
[White "opp5"]
[Black "Hegdeptm"]
[Result "0-1"]
[TimeControl "1/86400"]

1. e4 e5 2. Nf3 Nc6 3. Bc4 Nf6 4. d3 Bc5 5. O-O d6 0-1

[Event "Live Chess"]
[Date "2026.06.01"]
[UTCDate "2026.06.01"]
[UTCTime "10:00:00"]
[White "Hegdeptm"]
[Black "opp6"]
[Result "1-0"]
[TimeControl "600"]

1. e4 e5 2. Nf3 Nc6 3. Bc4 Bc5 4. c3 Nf6 5. d4 exd4 1-0
"""


class TestPhase2Eval(unittest.TestCase):
    def test_time_control_and_phase_classification(self) -> None:
        self.assertEqual(ec.classify_time_control("60"), "bullet")
        self.assertEqual(ec.classify_time_control("180+2"), "blitz")
        self.assertEqual(ec.classify_time_control("600"), "rapid")
        self.assertEqual(ec.classify_time_control("1/86400"), "daily")
        self.assertEqual(ec.classify_phase(0), "opening")
        self.assertEqual(ec.classify_phase(25), "middlegame")
        self.assertEqual(ec.classify_phase(65), "endgame")

    def test_zero_leakage_random_and_chrono_splits(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "games.pgn"
            p.write_text(SYNTH_PGN, encoding="utf-8")
            samples = ec.load_game_samples(p, ["Hegdeptm"], {"hegdeptm": 3})
            self.assertEqual(len(samples), 6)

            for mode in ("random", "chrono"):
                tr, va, te = ec.split_games(samples, mode=mode, seed=42)
                tr_k = {g.key for g in tr}
                va_k = {g.key for g in va}
                te_k = {g.key for g in te}
                self.assertTrue(tr_k.isdisjoint(va_k))
                self.assertTrue(tr_k.isdisjoint(te_k))
                self.assertTrue(va_k.isdisjoint(te_k))
                self.assertEqual(len(tr) + len(va) + len(te), 6)

            tr_c, _, te_c = ec.split_games(samples, mode="chrono", seed=42)
            self.assertLessEqual(max(g.sort_ts for g in tr_c), min(g.sort_ts for g in te_c))

    def test_benchmark_reproducible_and_beats_uniform(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "games.pgn"
            p.write_text(SYNTH_PGN, encoding="utf-8")
            r1 = ec.run_benchmark(p, ["Hegdeptm"], split_mode="both", seed=42)
            r2 = ec.run_benchmark(p, ["Hegdeptm"], split_mode="both", seed=42)
            self.assertEqual(r1, r2)

            for mode in ("random", "chrono"):
                uni = r1["splits"][mode]["imitation_baselines"]["uniform_legal"]["overall"]
                feat = r1["splits"][mode]["imitation_baselines"]["feature_policy"]["overall"]
                self.assertEqual(feat["legal_move_rate"], 1.0)
                self.assertLess(feat["log_loss"], uni["log_loss"])

    def test_cli_main_with_engine(self) -> None:
        engine_exe = ROOT_DIR / "chess_clone.exe"
        if not engine_exe.exists():
            engine_exe = ROOT_DIR / "chess_clone"
        if not engine_exe.exists():
            self.skipTest("chess_clone binary not built")
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            pgn = t / "games.pgn"
            out = t / "report.json"
            pgn.write_text(SYNTH_PGN, encoding="utf-8")
            old_argv = sys.argv
            try:
                sys.argv = [
                    "evaluate_clone.py",
                    "--pgn", str(pgn),
                    "--targets", "Hegdeptm",
                    "--split-mode", "random",
                    "--engine", str(engine_exe),
                    "--engine-eval-positions", "4",
                    "--out", str(out),
                ]
                rc = ec.main()
            finally:
                sys.argv = old_argv
            self.assertEqual(rc, 0)
            self.assertTrue(out.exists())


if __name__ == "__main__":
    unittest.main()
