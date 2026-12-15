import json
import math
import random
import subprocess
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path

import chess
import chess.engine

ROOT_DIR = Path(__file__).resolve().parent.parent
TOOLS_DIR = ROOT_DIR / "tools"
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

from chess_db import four_field_fen  # noqa: E402
from move_selector import PersonalityMoveSelector, SelectorConfig, normalize_centipawns_to_probs  # noqa: E402

ELO_FLOOR = 400
DEFAULT_WEIGHTS_17 = [
    2.24, 2.46, 2.20, 2.11, 1.24, 1.82, 0.74, 0.51, -0.12, 1.00, -0.63,
    -1.98, 0.59, 0.76, 0.72, 0.58, -0.30,
]

BOT_CATALOG: list[dict] = [
    {
        "bot_id": "ptm_clone",
        "name": "ptm (Clone Twin)",
        "target_elo": 800,
        "category": "clone",
        "description": "Imitates ptm's openings, aggressive style & human risks. Strictly read-only.",
        "play_mode": "clone",
        "depth": 4,
        "tau_cp": 57.0,
    },
    {
        "bot_id": "ptm_stronger",
        "name": "ptm (Stronger Self)",
        "target_elo": 1200,
        "category": "clone",
        "description": "Keeps ptm's repertoire and style while cutting avoidable blunders.",
        "play_mode": "stronger_self",
        "depth": 5,
        "tau_cp": 22.0,
    },
    {"bot_id": "engine_200", "name": "Sparky 200", "target_elo": 200, "category": "ladder", "description": "Total beginner bot", "depth": 1, "tau_cp": 260.0, "multipv": 10},
    {"bot_id": "engine_500", "name": "Breeze 500", "target_elo": 500, "category": "ladder", "description": "Novice tactical learner", "depth": 2, "tau_cp": 185.0, "multipv": 8},
    {"bot_id": "engine_800", "name": "Club 800", "target_elo": 800, "category": "ladder", "description": "Casual club beginner", "depth": 2, "tau_cp": 130.0, "multipv": 7},
    {"bot_id": "engine_1100", "name": "Tactician 1100", "target_elo": 1100, "category": "ladder", "description": "Spots basic forks & pins", "depth": 3, "tau_cp": 85.0, "multipv": 6},
    {"bot_id": "engine_1400", "name": "Varsity 1400", "target_elo": 1400, "category": "ladder", "description": "Solid intermediate play", "depth": 4, "tau_cp": 55.0, "multipv": 5},
    {"bot_id": "engine_1700", "name": "Expert 1700", "target_elo": 1700, "category": "ladder", "description": "Strong positional & tactical", "depth": 5, "tau_cp": 35.0, "multipv": 4},
    {"bot_id": "engine_2000", "name": "Candidate 2000", "target_elo": 2000, "category": "ladder", "description": "Sharp candidate master", "depth": 6, "tau_cp": 20.0, "multipv": 4},
    {"bot_id": "engine_2300", "name": "FM 2300", "target_elo": 2300, "category": "ladder", "description": "FIDE Master strength", "depth": 7, "tau_cp": 10.0, "multipv": 3},
    {"bot_id": "engine_2600", "name": "GM 2600", "target_elo": 2600, "category": "ladder", "description": "Grandmaster precision", "depth": 8, "tau_cp": 5.0, "multipv": 2},
    {"bot_id": "engine_2700", "name": "Apex 2700", "target_elo": 2700, "category": "ladder", "description": "Super-GM maximum strength", "depth": 9, "tau_cp": 1.0, "multipv": 1},
]

BOT_BY_ID = {b["bot_id"]: b for b in BOT_CATALOG}


def _load_readonly_ptm_book() -> dict[str, Counter[str]]:
    book_p = ROOT_DIR / "data" / "opening_book.tsv"
    out: dict[str, Counter[str]] = defaultdict(Counter)
    if not book_p.exists():
        return out
    for line in book_p.read_text(encoding="utf-8", errors="ignore").splitlines():
        s = line.strip()
        if not s or s.startswith("#"):
            continue
        parts = s.split("\t")
        if len(parts) == 3 and parts[2].isdigit():
            out[parts[0]][parts[1]] += int(parts[2])
    return out


_READONLY_PTM_BOOK: dict[str, Counter[str]] | None = None


def get_readonly_ptm_book() -> dict[str, Counter[str]]:
    global _READONLY_PTM_BOOK
    if _READONLY_PTM_BOOK is None:
        _READONLY_PTM_BOOK = _load_readonly_ptm_book()
    return _READONLY_PTM_BOOK


def _open_uci_engine(engine_bin: Path) -> chess.engine.SimpleEngine:
    kwargs: dict = {"cwd": str(engine_bin.parent)}
    if sys.platform == "win32":
        kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW
    return chess.engine.SimpleEngine.popen_uci(str(engine_bin), **kwargs)


def _configure_clean_engine(eng: chess.engine.SimpleEngine) -> None:
    try:
        opts = getattr(eng, "options", {})
        cfg = {}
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
    except Exception:
        pass


def select_bot_move(
    board: chess.Board,
    bot_id: str,
    engine_bin: Path,
    ply: int = 0,
    seed: int | None = None,
) -> dict:
    """
    Generate a stateless move for any bot in BOT_CATALOG without mutating ptm's DB/profile.
    """
    spec = BOT_BY_ID.get(bot_id)
    if spec is None:
        raise ValueError(f"Unknown bot_id: {bot_id}")
    legal = list(board.legal_moves)
    if not legal:
        raise ValueError("Position has no legal moves.")

    rng = random.Random(seed)
    cp_by_uci: dict[str, float] = {}

    if engine_bin.exists():
        k = min(len(legal), int(spec.get("multipv", 5)))
        with _open_uci_engine(engine_bin) as eng:
            _configure_clean_engine(eng)
            infos = eng.analyse(board, chess.engine.Limit(depth=int(spec["depth"])), multipv=k)
            if isinstance(infos, dict):
                infos = [infos]
            for info in infos:
                pv = info.get("pv", [])
                sc = info.get("score")
                if pv and sc is not None:
                    cp = sc.pov(board.turn).score(mate_score=10000)
                    if cp is not None:
                        cp_by_uci[pv[0].uci()] = float(cp)

    if spec["category"] == "clone":
        sel = PersonalityMoveSelector(DEFAULT_WEIGHTS_17, get_readonly_ptm_book())
        pm = spec["play_mode"]
        cfg = SelectorConfig(
            mode=pm,
            clone_strength=100,
            deterministic=(seed is not None),
            seed=seed or 42,
            imitate_mistakes=(pm == "clone"),
        )
        res = sel.score_moves(board, ply, cfg, cp_by_uci=cp_by_uci, rng=rng)
        mv = res.selected_move
    else:
        if not cp_by_uci:
            mv = rng.choice(legal)
        elif spec["target_elo"] >= 2600:
            best_uci = max(cp_by_uci.items(), key=lambda kv: kv[1])[0]
            mv = chess.Move.from_uci(best_uci)
        else:
            probs, _ = normalize_centipawns_to_probs(legal, cp_by_uci, tau_cp=float(spec["tau_cp"]))
            r = rng.random()
            acc = 0.0
            mv = legal[-1]
            for cand, p in zip(legal, probs):
                acc += p
                if r <= acc:
                    mv = cand
                    break

    return {
        "bot_id": bot_id,
        "uci": mv.uci(),
        "san": board.san(mv),
        "target_elo": spec["target_elo"],
    }


def cp_to_win_percent(cp: float) -> float:
    """Standard Lichess/Chess.com Win% mapping from side-to-move centipawns (0..100)."""
    clamped = max(-2000.0, min(2000.0, float(cp)))
    return 50.0 + 50.0 * (2.0 / (1.0 + math.exp(-0.00368208 * clamped)) - 1.0)


def _is_material_sacrifice(board: chess.Board, move: chess.Move) -> bool:
    pt_vals = {chess.PAWN: 1.0, chess.KNIGHT: 3.0, chess.BISHOP: 3.2, chess.ROOK: 5.0, chess.QUEEN: 9.0, chess.KING: 0.0}
    moved_pt = board.piece_type_at(move.from_square)
    if moved_pt is None or moved_pt in (chess.PAWN, chess.KING):
        return False
    them = not board.turn
    if not board.is_attacked_by(them, move.to_square):
        return False
    cap_pt = (chess.PAWN if board.is_en_passant(move) else board.piece_type_at(move.to_square)) if board.is_capture(move) else None
    cap_val = pt_vals.get(cap_pt, 0.0) if cap_pt else 0.0
    return pt_vals[moved_pt] > cap_val + 0.8


def analyze_game_moves(
    moves_uci: list[str],
    engine_bin: Path,
    depth: int = 5,
    start_fen: str = chess.STARTING_FEN,
) -> dict:
    """
    Evaluate a finished game ply-by-ply using Multi-PV engine analysis.
    Reports ACPL, Game Accuracy %, and per-move classifications:
      Brilliant, Great, Best, Excellent, Good, Inaccuracy, Mistake, Miss, Blunder.
    """
    board = chess.Board(start_fen)
    plies_out: list[dict] = []
    cpls = {chess.WHITE: [], chess.BLACK: []}
    win_losses = {chess.WHITE: [], chess.BLACK: []}

    prev_opponent_blunder = False

    def _run_analysis(eng: chess.engine.SimpleEngine | None) -> None:
        nonlocal prev_opponent_blunder
        for ply_idx, uci in enumerate(moves_uci):
            mv = chess.Move.from_uci(uci)
            if mv not in board.legal_moves:
                break
            mover = board.turn
            san = board.san(mv)
            legal = list(board.legal_moves)

            ranked: list[tuple[str, float]] = []
            if eng is not None and len(legal) > 1:
                k = min(len(legal), 3)
                infos = eng.analyse(board, chess.engine.Limit(depth=depth), multipv=k)
                if isinstance(infos, dict):
                    infos = [infos]
                for info in infos:
                    pv = info.get("pv", [])
                    sc = info.get("score")
                    if pv and sc is not None:
                        cp = sc.pov(mover).score(mate_score=10000)
                        if cp is not None:
                            ranked.append((pv[0].uci(), float(cp)))

            if not ranked:
                # Fallback single-move neutral record if engine unavailable or forced move
                label = "Best"
                plies_out.append({
                    "ply": ply_idx,
                    "color": "white" if mover == chess.WHITE else "black",
                    "uci": uci,
                    "san": san,
                    "best_uci": uci,
                    "cp_before": 0.0,
                    "cp_after": 0.0,
                    "cp_loss": 0.0,
                    "win_loss": 0.0,
                    "label": label,
                })
                cpls[mover].append(0.0)
                win_losses[mover].append(0.0)
                prev_opponent_blunder = False
                board.push(mv)
                continue

            ranked.sort(key=lambda kv: kv[1], reverse=True)
            best_uci, best_cp = ranked[0]
            second_cp = ranked[1][1] if len(ranked) > 1 else best_cp - 200.0

            played_cp = next((cp for u, cp in ranked if u == uci), None)
            if played_cp is None and eng is not None:
                b_tmp = board.copy(stack=False)
                b_tmp.push(mv)
                info2 = eng.analyse(b_tmp, chess.engine.Limit(depth=max(1, depth - 1)))
                sc2 = info2.get("score")
                if sc2 is not None:
                    val2 = sc2.pov(mover).score(mate_score=10000)
                    if val2 is not None:
                        played_cp = float(val2)
            if played_cp is None:
                played_cp = best_cp - 180.0

            cp_loss = max(0.0, min(1000.0, best_cp - played_cp))
            win_before = cp_to_win_percent(best_cp)
            win_after = cp_to_win_percent(played_cp)
            win_second = cp_to_win_percent(second_cp)
            win_loss = max(0.0, win_before - win_after)
            second_gap = max(0.0, win_before - win_second)

            if _is_material_sacrifice(board, mv) and win_loss <= 3.0 and win_before < 88.0:
                label = "Brilliant"
            elif uci == best_uci and second_gap >= 10.0 and len(ranked) > 1:
                label = "Great"
            elif uci == best_uci or win_loss <= 0.5:
                label = "Best"
            elif win_loss <= 5.0:
                label = "Excellent"
            elif win_loss <= 10.0:
                label = "Good"
            elif prev_opponent_blunder and win_loss > 15.0:
                label = "Miss"
            elif win_loss <= 15.0:
                label = "Inaccuracy"
            elif win_loss <= 25.0:
                label = "Mistake"
            else:
                label = "Blunder"

            plies_out.append({
                "ply": ply_idx,
                "color": "white" if mover == chess.WHITE else "black",
                "uci": uci,
                "san": san,
                "best_uci": best_uci,
                "cp_before": round(best_cp, 1),
                "cp_after": round(played_cp, 1),
                "cp_loss": round(cp_loss, 1),
                "win_loss": round(win_loss, 2),
                "label": label,
            })
            cpls[mover].append(cp_loss)
            win_losses[mover].append(win_loss)
            prev_opponent_blunder = (win_loss >= 20.0)
            board.push(mv)

    if engine_bin.exists():
        with _open_uci_engine(engine_bin) as eng:
            _configure_clean_engine(eng)
            _run_analysis(eng)
    else:
        _run_analysis(None)

    def _side_stats(col: chess.Color) -> tuple[float, float]:
        if not cpls[col]:
            return 0.0, 100.0
        mean_cpl = sum(cpls[col]) / len(cpls[col])
        mean_wl = sum(win_losses[col]) / len(win_losses[col])
        acc = max(0.0, min(100.0, 103.1668 * math.exp(-0.04354 * mean_wl) - 3.1669))
        return round(mean_cpl, 1), round(acc, 1)

    w_acpl, w_acc = _side_stats(chess.WHITE)
    b_acpl, b_acc = _side_stats(chess.BLACK)
    return {
        "white_acpl": w_acpl,
        "black_acpl": b_acpl,
        "white_accuracy": w_acc,
        "black_accuracy": b_acc,
        "plies": plies_out,
    }


def acpl_to_perf_elo(acpl: float) -> int:
    """
    Empirical ACPL -> Skill Elo mapping so rating tracks true playing quality
    rather than friend-farming streaks.
    """
    pts = [
        (5.0, 2700),
        (15.0, 2300),
        (35.0, 1800),
        (65.0, 1300),
        (95.0, 900),
        (125.0, 650),
        (165.0, 400),
    ]
    c = float(acpl)
    if c <= pts[0][0]:
        return pts[0][1]
    if c >= pts[-1][0]:
        return pts[-1][1]
    for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
        if x0 <= c <= x1:
            frac = (c - x0) / (x1 - x0)
            return max(ELO_FLOOR, int(round(y0 + frac * (y1 - y0))))
    return ELO_FLOOR


@dataclass
class EloUpdateResult:
    white_elo_after: int
    black_elo_after: int
    white_perf_elo_after: int
    black_perf_elo_after: int
    white_capped_by_acpl: bool
    black_capped_by_acpl: bool


def compute_rated_1v1_update(
    white_elo: int,
    black_elo: int,
    white_games_count: int,
    black_games_count: int,
    white_perf_elo: int,
    black_perf_elo: int,
    white_acpl: float,
    black_acpl: float,
    result: str,
    recent_same_pair_games: int = 0,
) -> EloUpdateResult:
    """
    Anti-inflation Elo update:
      1. Enforces hard ELO_FLOOR = 400.
      2. Decays K-factor for repeat matches between the same friends.
      3. Updates rolling gameplay Performance Elo from game ACPL.
      4. Soft-caps rating gains above rolling_perf_elo + 150 so a 900-strength
         player cannot inflate to 1300 by beating weaker opponents.
    """
    score_map = {"1-0": (1.0, 0.0), "0-1": (0.0, 1.0), "1/2-1/2": (0.5, 0.5)}
    if result not in score_map:
        return EloUpdateResult(
            max(ELO_FLOOR, white_elo),
            max(ELO_FLOOR, black_elo),
            max(ELO_FLOOR, white_perf_elo),
            max(ELO_FLOOR, black_perf_elo),
            False,
            False,
        )
    s_w, s_b = score_map[result]

    w_game_perf = acpl_to_perf_elo(white_acpl)
    b_game_perf = acpl_to_perf_elo(black_acpl)
    new_w_perf = w_game_perf if white_games_count == 0 else int(round(0.65 * white_perf_elo + 0.35 * w_game_perf))
    new_b_perf = b_game_perf if black_games_count == 0 else int(round(0.65 * black_perf_elo + 0.35 * b_game_perf))
    new_w_perf = max(ELO_FLOOR, new_w_perf)
    new_b_perf = max(ELO_FLOOR, new_b_perf)

    # Same-opponent repeat decay prevents friend farming
    decay = 1.0 if recent_same_pair_games < 2 else (0.65 if recent_same_pair_games < 4 else 0.35)
    k_w = (32.0 if white_games_count < 20 else 20.0) * decay
    k_b = (32.0 if black_games_count < 20 else 20.0) * decay

    e_w = 1.0 / (1.0 + 10.0 ** ((black_elo - white_elo) / 400.0))
    e_b = 1.0 - e_w

    raw_w = int(round(white_elo + k_w * (s_w - e_w)))
    raw_b = int(round(black_elo + k_b * (s_b - e_b)))

    w_cap_ceil = max(ELO_FLOOR, new_w_perf + 150)
    b_cap_ceil = max(ELO_FLOOR, new_b_perf + 150)

    w_capped = raw_w > white_elo and raw_w > w_cap_ceil
    b_capped = raw_b > black_elo and raw_b > b_cap_ceil

    final_w = max(ELO_FLOOR, min(raw_w, w_cap_ceil) if w_capped else raw_w)
    final_b = max(ELO_FLOOR, min(raw_b, b_cap_ceil) if b_capped else raw_b)

    return EloUpdateResult(
        white_elo_after=final_w,
        black_elo_after=final_b,
        white_perf_elo_after=new_w_perf,
        black_perf_elo_after=new_b_perf,
        white_capped_by_acpl=w_capped,
        black_capped_by_acpl=b_capped,
    )
