#!/usr/bin/env python3
"""
mistake_trainer.py - Build and grade personalized tactical/positional puzzles
directly from your own historical blunders in Chess.com & Lichess games.
"""

import json
import subprocess
import sys
from pathlib import Path

import chess
import chess.engine
import chess.pgn

_TOOLS_DIR = str(Path(__file__).resolve().parent)
if _TOOLS_DIR not in sys.path:
    sys.path.insert(0, _TOOLS_DIR)

from chess_db import four_field_fen  # noqa: E402

SELF_DEFAULT_TARGETS = ["Hegdeptm", "hptm9", "yourancestor9th", "payptm"]


def load_puzzles(path: Path) -> list[dict]:
    if not path.exists():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            puzzles = data.get("puzzles", [])
        elif isinstance(data, list):
            puzzles = data
        else:
            return []
        return [p for p in puzzles if isinstance(p, dict) and p.get("fen") and p.get("best_uci")]
    except Exception:
        return []


def save_puzzles(path: Path, puzzles: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {"schema_version": 1, "count": len(puzzles), "puzzles": puzzles}
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")


def extract_mistake_puzzles(
    pgn_path: Path,
    engine_bin: Path,
    self_targets: list[str] | None = None,
    max_puzzles: int = 30,
    scan_recent_games: int = 100,
    min_cp_loss: float = 150.0,
    depth: int = 4,
) -> list[dict]:
    """
    Scan recent historical PGNs for non-hopeless positions where you made
    a >= min_cp_loss blunder, returning deduplicated puzzles newest-first.
    """
    if not pgn_path.exists() or not engine_bin.exists():
        return []

    targets = {t.lower() for t in (self_targets or SELF_DEFAULT_TARGETS)}
    candidates_games: list[tuple[str, chess.pgn.Game, list[chess.Color]]] = []

    with pgn_path.open("r", encoding="utf-8", errors="replace") as f:
        while True:
            try:
                game = chess.pgn.read_game(f)
            except Exception:
                continue
            if game is None:
                break
            w = game.headers.get("White", "").strip().lower()
            b = game.headers.get("Black", "").strip().lower()
            cols = []
            if w in targets:
                cols.append(chess.WHITE)
            if b in targets:
                cols.append(chess.BLACK)
            if not cols:
                continue
            d_str = game.headers.get("UTCDate", game.headers.get("Date", "0000.00.00")).replace("?", "0")
            candidates_games.append((d_str, game, cols))

    candidates_games.sort(key=lambda item: item[0], reverse=True)
    selected_games = candidates_games[:max(1, int(scan_recent_games))]

    popen_kwargs: dict = {"cwd": str(engine_bin.parent)}
    if sys.platform == "win32":
        popen_kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW

    puzzles: list[dict] = []
    seen_fen4: set[str] = set()

    with chess.engine.SimpleEngine.popen_uci(str(engine_bin), **popen_kwargs) as eng:
        try:
            eng.configure({"UseBook": False, "Temperature": 0, "Deterministic": True, "PlayMode": "engine"})
        except Exception:
            pass

        for d_str, game, cols in selected_games:
            if len(puzzles) >= max_puzzles:
                break
            board = game.board()
            ply = 0
            best_in_game: dict | None = None

            for node in game.mainline():
                mv = node.move
                if mv is None:
                    break
                if 10 <= ply <= 78 and board.turn in cols:
                    fen4 = four_field_fen(board)
                    if fen4 not in seen_fen4:
                        try:
                            info_best = eng.analyse(board, chess.engine.Limit(depth=depth))
                            pv = info_best.get("pv", [])
                            sc_best = info_best.get("score")
                            best_cp = sc_best.pov(board.turn).score(mate_score=10000) if sc_best else None
                            if pv and best_cp is not None and -220 <= best_cp <= 650:
                                best_mv = pv[0]
                                if best_mv != mv:
                                    board.push(mv)
                                    info_pl = eng.analyse(board, chess.engine.Limit(depth=depth))
                                    board.pop()
                                    sc_pl = info_pl.get("score")
                                    pl_cp = sc_pl.pov(board.turn).score(mate_score=10000) if sc_pl else None
                                    if pl_cp is not None:
                                        loss = float(best_cp - pl_cp)
                                        if loss >= min_cp_loss and (best_in_game is None or loss > best_in_game["cp_loss"]):
                                            opp = game.headers.get("Black" if board.turn == chess.WHITE else "White", "Opponent")
                                            phase = "opening" if ply < 20 else ("middlegame" if ply < 60 else "endgame")
                                            best_in_game = {
                                                "id": f"m_{len(puzzles) + 1:03d}_{d_str.replace('.', '')}",
                                                "fen": board.fen(),
                                                "fen4": fen4,
                                                "turn": "white" if board.turn == chess.WHITE else "black",
                                                "ply": ply,
                                                "phase": phase,
                                                "played_uci": mv.uci(),
                                                "played_san": board.san(mv),
                                                "best_uci": best_mv.uci(),
                                                "best_san": board.san(best_mv),
                                                "cp_loss": round(loss, 1),
                                                "best_cp": round(float(best_cp), 1),
                                                "played_cp": round(float(pl_cp), 1),
                                                "opponent": opp,
                                                "date": d_str,
                                                "solved": False,
                                            }
                        except Exception:
                            pass
                board.push(mv)
                ply += 1

            if best_in_game is not None:
                seen_fen4.add(best_in_game["fen4"])
                puzzles.append(best_in_game)

    return puzzles


def evaluate_puzzle_attempt(
    puzzle: dict,
    attempt_uci: str,
    engine: chess.engine.SimpleEngine | None = None,
    depth: int = 5,
) -> dict:
    """Check a user move against a historical-mistake puzzle."""
    board = chess.Board(puzzle["fen"])
    mv = chess.Move.from_uci(attempt_uci)
    san = board.san(mv) if mv in board.legal_moves else attempt_uci
    best_san = puzzle.get("best_san", puzzle["best_uci"])

    if attempt_uci == puzzle["best_uci"]:
        return {
            "correct": True,
            "cp_loss": 0.0,
            "msg": f"Spot on! {san} was the best move (avoids -{puzzle['cp_loss']:.0f} cp {puzzle['played_san']}).",
        }
    if attempt_uci == puzzle.get("played_uci"):
        return {
            "correct": False,
            "cp_loss": float(puzzle["cp_loss"]),
            "msg": f"That's your original blunder ({san}, -{puzzle['cp_loss']:.0f} cp). Look deeper—hint: {best_san[:2]}...",
        }

    if engine is not None:
        try:
            engine.configure({"UseBook": False, "Temperature": 0, "Deterministic": True, "PlayMode": "engine"})
            best_cp = float(puzzle.get("best_cp", 0.0))
            board.push(mv)
            info = engine.analyse(board, chess.engine.Limit(depth=depth))
            board.pop()
            sc = info.get("score")
            pl_cp = sc.pov(board.turn).score(mate_score=10000) if sc else None
            if pl_cp is not None:
                loss = max(0.0, best_cp - float(pl_cp))
                if loss <= 45.0:
                    return {
                        "correct": True,
                        "cp_loss": round(loss, 1),
                        "msg": f"Strong alternative! {san} holds the position ({loss:.0f} cp vs {best_san}).",
                    }
                return {
                    "correct": False,
                    "cp_loss": round(loss, 1),
                    "msg": f"{san} still gives up {loss:.0f} cp compared to {best_san}. Try again!",
                }
        except Exception:
            pass

    return {
        "correct": False,
        "cp_loss": float(puzzle.get("cp_loss", 150.0)),
        "msg": f"{san} isn't the cleanest defense — best was {best_san}. Try another move!",
    }
