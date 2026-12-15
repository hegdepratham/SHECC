#!/usr/bin/env python3
"""
evaluate_clone.py - Phase 2 Evaluation Harness for SHECC Digital Chess Twin.

Evaluates player-move imitation and playing strength separately on whole-game
train/val/test splits (both seeded random and chronological) WITHOUT modifying
live engine move-selection behavior.
"""

import argparse
import json
import math
import random
import subprocess
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path

import chess
import chess.engine
import chess.pgn

_TOOLS_DIR = str(Path(__file__).resolve().parent)
if _TOOLS_DIR not in sys.path:
    sys.path.insert(0, _TOOLS_DIR)

from chess_db import DEFAULT_ACCOUNTS, DEFAULT_WEIGHTS, _game_dedup_key, four_field_fen  # noqa: E402
from context_model import (  # noqa: E402
    CONTEXT_FEATURE_NAMES,
    build_mistake_fingerprint,
    classify_clock_bucket,
    extract_context_move_features,
    parse_clk_seconds,
)

PIECE_VAL = {
    chess.PAWN: 1.0,
    chess.KNIGHT: 3.0,
    chess.BISHOP: 3.2,
    chess.ROOK: 5.0,
    chess.QUEEN: 9.0,
    chess.KING: 0.0,
}
CENTER_SQS = {chess.D4, chess.E4, chess.D5, chess.E5}
EXT_CENTER_SQS = {
    chess.C3, chess.D3, chess.E3, chess.F3,
    chess.C4, chess.F4, chess.C5, chess.F5,
    chess.C6, chess.D6, chess.E6, chess.F6,
}

FEATURE_NAMES = [
    "book_log_prior",
    "is_capture",
    "mvv_lva",
    "is_promo_q",
    "is_castle",
    "direct_check",
    "to_center",
    "to_ext_center",
    "is_pawn_push",
    "develop_minor",
    "dest_attacked",
]


@dataclass
class GameSample:
    key: str
    sort_ts: str
    time_class: str
    matched_colors: dict[chess.Color, int]
    moves_uci: list[str]
    game_index: int
    clks: list[float | None] = field(default_factory=list)


def classify_time_control(tc: str) -> str:
    s = (tc or "").strip()
    if not s or s == "-":
        return "other"
    if "/" in s:
        return "daily"
    try:
        parts = s.split("+")
        base = int(parts[0])
        inc = int(parts[1]) if len(parts) > 1 else 0
        total = base + 40 * inc
        if total < 180:
            return "bullet"
        if total < 600:
            return "blitz"
        return "rapid"
    except ValueError:
        return "other"


def classify_phase(ply: int) -> str:
    if ply < 20:
        return "opening"
    if ply < 60:
        return "middlegame"
    return "endgame"


def load_game_samples(
    pgn_path: Path,
    targets: list[str],
    weights: dict[str, int],
    max_games: int | None = None,
) -> list[GameSample]:
    targets_lower = {t.lower() for t in targets}
    seen: set[str] = set()
    samples: list[GameSample] = []

    with pgn_path.open("r", encoding="utf-8", errors="replace") as f:
        idx = 0
        while True:
            game = chess.pgn.read_game(f)
            if game is None:
                break
            key = _game_dedup_key(game)
            if key in seen:
                continue

            w = game.headers.get("White", "").strip().lower()
            b = game.headers.get("Black", "").strip().lower()
            matched: dict[chess.Color, int] = {}
            if w in targets_lower:
                matched[chess.WHITE] = max(1, int(weights.get(w, 2)))
            if b in targets_lower:
                matched[chess.BLACK] = max(1, int(weights.get(b, 2)))
            if not matched:
                continue

            moves_uci: list[str] = []
            clks: list[float | None] = []
            for node in game.mainline():
                if node.move is not None:
                    moves_uci.append(node.move.uci())
                    clks.append(parse_clk_seconds(getattr(node, "comment", "")))
            if not moves_uci:
                continue

            seen.add(key)
            d_str = game.headers.get("UTCDate", game.headers.get("Date", "0000.00.00")).replace("?", "0")
            t_str = game.headers.get("UTCTime", "00:00:00").replace("?", "0")
            tc_class = classify_time_control(game.headers.get("TimeControl", ""))
            samples.append(
                GameSample(
                    key=key,
                    sort_ts=f"{d_str} {t_str}",
                    time_class=tc_class,
                    matched_colors=matched,
                    moves_uci=moves_uci,
                    game_index=idx,
                    clks=clks,
                )
            )
            idx += 1
            if max_games is not None and len(samples) >= max_games:
                break

    return samples


def split_games(
    samples: list[GameSample],
    mode: str,
    seed: int = 42,
    train_frac: float = 0.70,
    val_frac: float = 0.15,
) -> tuple[list[GameSample], list[GameSample], list[GameSample]]:
    """Split strictly at the WHOLE-GAME level (random seeded or chronological)."""
    ordered = list(samples)
    if mode == "chrono":
        ordered.sort(key=lambda g: (g.sort_ts, g.game_index))
    elif mode == "random":
        rng = random.Random(seed)
        rng.shuffle(ordered)
    else:
        raise ValueError(f"Unknown split mode: {mode}")

    n = len(ordered)
    n_train = max(1, int(n * train_frac))
    n_val = max(0, int(n * val_frac))
    if n_train + n_val >= n and n >= 3:
        n_train = n - 2
        n_val = 1
    train = ordered[:n_train]
    val = ordered[n_train : n_train + n_val]
    test = ordered[n_train + n_val :]
    return train, val, test


def build_train_book(train_games: list[GameSample], book_max_ply: int = 24) -> dict[str, Counter[str]]:
    book: dict[str, Counter[str]] = defaultdict(Counter)
    for g in train_games:
        b = chess.Board()
        for ply, uci in enumerate(g.moves_uci):
            if ply >= book_max_ply:
                break
            if b.turn in g.matched_colors:
                book[four_field_fen(b)][uci] += g.matched_colors[b.turn]
            b.push_uci(uci)
    return book


def extract_move_features(
    board: chess.Board,
    legal_moves: list[chess.Move],
    book_counts: Counter[str] | None,
) -> list[list[float]]:
    us = board.turn
    them = not us
    enemy_king = board.king(them)
    back_rank = 0 if us == chess.WHITE else 7
    total_book = sum(book_counts.values()) if book_counts else 0

    feats: list[list[float]] = []
    for m in legal_moves:
        uci = m.uci()
        if book_counts and total_book > 0:
            cnt = book_counts.get(uci, 0)
            p_book = (cnt + 0.1) / (total_book + 0.1 * len(legal_moves))
            book_prior = math.log(p_book)
        else:
            book_prior = 0.0

        is_cap = 1.0 if board.is_capture(m) else 0.0
        mvv_lva = 0.0
        if is_cap:
            vic = chess.PAWN if board.is_en_passant(m) else (board.piece_type_at(m.to_square) or chess.PAWN)
            att = board.piece_type_at(m.from_square) or chess.PAWN
            mvv_lva = (PIECE_VAL[vic] - 0.1 * PIECE_VAL[att]) / 9.0

        is_promo_q = 1.0 if m.promotion == chess.QUEEN else 0.0
        is_castle = 1.0 if board.is_castling(m) else 0.0

        # Fast direct-check proxy using piece attack masks from destination
        direct_check = 0.0
        moved_pt = m.promotion or board.piece_type_at(m.from_square)
        if enemy_king is not None and moved_pt is not None:
            if moved_pt == chess.KNIGHT and (chess.BB_KNIGHT_ATTACKS[enemy_king] & chess.BB_SQUARES[m.to_square]):
                direct_check = 1.0
            elif moved_pt == chess.PAWN and (chess.BB_PAWN_ATTACKS[them][enemy_king] & chess.BB_SQUARES[m.to_square]):
                direct_check = 1.0
            elif moved_pt in (chess.BISHOP, chess.ROOK, chess.QUEEN):
                occ = board.occupied ^ chess.BB_SQUARES[m.from_square]
                if moved_pt in (chess.BISHOP, chess.QUEEN) and (chess.BB_DIAG_ATTACKS[m.to_square][occ & chess.BB_DIAG_MASKS[m.to_square]] & chess.BB_SQUARES[enemy_king]):
                    direct_check = 1.0
                elif moved_pt in (chess.ROOK, chess.QUEEN) and (
                    (chess.BB_RANK_ATTACKS[m.to_square][occ & chess.BB_RANK_MASKS[m.to_square]] |
                     chess.BB_FILE_ATTACKS[m.to_square][occ & chess.BB_FILE_MASKS[m.to_square]]) & chess.BB_SQUARES[enemy_king]
                ):
                    direct_check = 1.0

        to_c = 1.0 if m.to_square in CENTER_SQS else 0.0
        to_ec = 1.0 if m.to_square in EXT_CENTER_SQS else 0.0
        is_pawn = 1.0 if (moved_pt == chess.PAWN and not is_cap) else 0.0
        develop = 1.0 if (
            moved_pt in (chess.KNIGHT, chess.BISHOP)
            and chess.square_rank(m.from_square) == back_rank
            and chess.square_rank(m.to_square) != back_rank
        ) else 0.0
        dest_atk = 1.0 if board.is_attacked_by(them, m.to_square) else 0.0

        feats.append([
            book_prior, is_cap, mvv_lva, is_promo_q, is_castle,
            direct_check, to_c, to_ec, is_pawn, develop, dest_atk,
        ])
    return feats


def softmax_probs(logits: list[float]) -> list[float]:
    m = max(logits)
    exps = [math.exp(max(-50.0, min(50.0, x - m))) for x in logits]
    s = sum(exps)
    if s <= 0.0:
        n = len(logits)
        return [1.0 / n] * n
    return [e / s for e in exps]


def fit_lightweight_policy(
    train_games: list[GameSample],
    train_book: dict[str, Counter[str]],
    book_max_ply: int = 24,
    max_train_positions: int = 12000,
    seed: int = 42,
    include_context: bool = False,
) -> list[float]:
    """Fit a transparent linear-softmax ranking model on whole-game train positions."""
    positions: list[tuple[list[list[float]], int]] = []
    rng = random.Random(seed)
    sampled_games = list(train_games)
    rng.shuffle(sampled_games)

    for g in sampled_games:
        b = chess.Board()
        for ply, uci in enumerate(g.moves_uci):
            if b.turn in g.matched_colors:
                legal = list(b.legal_moves)
                if len(legal) > 1:
                    uci_to_idx = {m.uci(): i for i, m in enumerate(legal)}
                    if uci in uci_to_idx:
                        bc = train_book.get(four_field_fen(b)) if ply < book_max_ply else None
                        feats = extract_move_features(b, legal, bc)
                        if include_context:
                            clk_sec = g.clks[ply] if ply < len(g.clks) else None
                            ctx_feats = extract_context_move_features(b, legal, ply, clk_sec)
                            feats = [bf + cf for bf, cf in zip(feats, ctx_feats)]
                        positions.append((feats, uci_to_idx[uci]))
                        if len(positions) >= max_train_positions:
                            break
            b.push_uci(uci)
        if len(positions) >= max_train_positions:
            break

    n_feats = len(FEATURE_NAMES) + (len(CONTEXT_FEATURE_NAMES) if include_context else 0)
    w = [0.0] * n_feats
    lr = 0.08
    l2 = 1e-4
    for epoch in range(3):
        rng.shuffle(positions)
        step_lr = lr / (1.0 + 0.5 * epoch)
        for feats, target_idx in positions:
            logits = [sum(wi * fi for wi, fi in zip(w, f)) for f in feats]
            probs = softmax_probs(logits)
            # Gradient of cross-entropy wrt w
            grad = [0.0] * len(w)
            for idx, (p, f) in enumerate(zip(probs, feats)):
                diff = p - (1.0 if idx == target_idx else 0.0)
                for j in range(len(w)):
                    grad[j] += diff * f[j]
            for j in range(len(w)):
                w[j] -= step_lr * (grad[j] + l2 * w[j])
    return w


class MetricAccum:
    def __init__(self) -> None:
        self.count = 0
        self.top1 = 0
        self.top3 = 0
        self.top5 = 0
        self.log_loss_sum = 0.0
        self.brier_sum = 0.0
        self.legal_count = 0
        # 5 calibration bins: [0-0.2), [0.2-0.4), ..., [0.8-1.0]
        self.cal_pred_sum = [0.0] * 5
        self.cal_hits = [0] * 5
        self.cal_counts = [0] * 5

    def update(self, legal_moves: list[chess.Move], probs: list[float], actual_idx: int) -> None:
        self.count += 1
        # Verify predicted top move is legal
        order = sorted(range(len(legal_moves)), key=lambda i: (-probs[i], legal_moves[i].uci()))
        if order and legal_moves[order[0]] in legal_moves:
            self.legal_count += 1
        if actual_idx == order[0]:
            self.top1 += 1
        if actual_idx in order[:3]:
            self.top3 += 1
        if actual_idx in order[:5]:
            self.top5 += 1

        p_actual = max(1e-12, min(1.0, probs[actual_idx]))
        self.log_loss_sum += -math.log(p_actual)
        brier = sum((p - (1.0 if i == actual_idx else 0.0)) ** 2 for i, p in enumerate(probs))
        self.brier_sum += brier

        top_idx = order[0]
        p_top = max(0.0, min(1.0, probs[top_idx]))
        b_idx = min(4, int(p_top * 5))
        self.cal_pred_sum[b_idx] += p_top
        self.cal_counts[b_idx] += 1
        if top_idx == actual_idx:
            self.cal_hits[b_idx] += 1

    def to_dict(self) -> dict:
        n = max(1, self.count)
        cal_bins = []
        for i in range(5):
            c = self.cal_counts[i]
            if c > 0:
                cal_bins.append({
                    "bin": f"{i*0.2:.1f}-{(i+1)*0.2:.1f}",
                    "count": c,
                    "mean_pred": round(self.cal_pred_sum[i] / c, 4),
                    "empirical_acc": round(self.cal_hits[i] / c, 4),
                })
        return {
            "positions": self.count,
            "top1_accuracy": round(self.top1 / n, 4),
            "top3_accuracy": round(self.top3 / n, 4),
            "top5_accuracy": round(self.top5 / n, 4),
            "log_loss": round(self.log_loss_sum / n, 4),
            "brier_score": round(self.brier_sum / n, 4),
            "legal_move_rate": round(self.legal_count / n, 4),
            "calibration_bins": cal_bins,
        }


def evaluate_policy_on_games(
    games: list[GameSample],
    policy_name: str,
    predict_fn,
    pass_clk: bool = False,
) -> dict:
    overall = MetricAccum()
    by_phase = {p: MetricAccum() for p in ("opening", "middlegame", "endgame")}
    by_tc: dict[str, MetricAccum] = defaultdict(MetricAccum)
    by_clock: dict[str, MetricAccum] = defaultdict(MetricAccum)
    crash_free_games = 0

    for g in games:
        b = chess.Board()
        for ply, uci in enumerate(g.moves_uci):
            if b.turn in g.matched_colors:
                legal = list(b.legal_moves)
                if legal:
                    uci_to_idx = {m.uci(): i for i, m in enumerate(legal)}
                    if uci in uci_to_idx:
                        clk_sec = g.clks[ply] if ply < len(g.clks) else None
                        probs = predict_fn(b, legal, ply, clk_sec) if pass_clk else predict_fn(b, legal, ply)
                        idx = uci_to_idx[uci]
                        overall.update(legal, probs, idx)
                        by_phase[classify_phase(ply)].update(legal, probs, idx)
                        by_tc[g.time_class].update(legal, probs, idx)
                        by_clock[classify_clock_bucket(clk_sec)].update(legal, probs, idx)
            b.push_uci(uci)
        crash_free_games += 1

    return {
        "policy": policy_name,
        "games": len(games),
        "crash_free_games": crash_free_games,
        "overall": overall.to_dict(),
        "by_phase": {k: v.to_dict() for k, v in by_phase.items() if v.count > 0},
        "by_time_control": {k: v.to_dict() for k, v in sorted(by_tc.items()) if v.count > 0},
        "by_clock": {k: v.to_dict() for k, v in sorted(by_clock.items()) if v.count > 0},
    }


def evaluate_engine_baseline(
    test_games: list[GameSample],
    engine_path: Path,
    train_book: dict[str, Counter[str]],
    policy_weights: list[float],
    book_max_ply: int = 24,
    sample_positions: int = 80,
    eval_depth: int = 4,
    seed: int = 42,
) -> dict | None:
    """Measure imitation AND objective centipawn loss separately using a UCI engine."""
    if not engine_path.exists():
        return None

    candidates: list[tuple[chess.Board, chess.Move, int]] = []
    for g in test_games:
        b = chess.Board()
        for ply, uci in enumerate(g.moves_uci):
            if b.turn in g.matched_colors and len(list(b.legal_moves)) > 1:
                candidates.append((b.copy(stack=False), chess.Move.from_uci(uci), ply))
            b.push_uci(uci)

    if not candidates:
        return None
    rng = random.Random(seed)
    rng.shuffle(candidates)
    sampled = candidates[:sample_positions]

    popen_kwargs: dict = {"cwd": str(engine_path.parent)}
    if sys.platform == "win32":
        popen_kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW

    eng_acc = MetricAccum()
    cpl_actual: list[float] = []
    cpl_book_policy: list[float] = []
    cpl_engine: list[float] = []

    with chess.engine.SimpleEngine.popen_uci(str(engine_path), **popen_kwargs) as eng:
        eng.configure({"UseBook": False, "Temperature": 0})
        for b, actual_mv, ply in sampled:
            legal = list(b.legal_moves)
            uci_to_idx = {m.uci(): i for i, m in enumerate(legal)}
            if actual_mv.uci() not in uci_to_idx:
                continue

            best_info = eng.analyse(b, chess.engine.Limit(depth=eval_depth))
            best_pv = best_info.get("pv", [])
            best_score = best_info["score"].pov(b.turn).score(mate_score=10000)
            best_mv = best_pv[0] if best_pv else legal[0]

            # Engine deterministic prediction (1.0 on best move, ~0 elsewhere)
            eng_probs = [1e-6] * len(legal)
            if best_mv.uci() in uci_to_idx:
                eng_probs[uci_to_idx[best_mv.uci()]] = 1.0 - 1e-6 * (len(legal) - 1)
            eng_acc.update(legal, eng_probs, uci_to_idx[actual_mv.uci()])
            cpl_engine.append(0.0)

            # Policy top-1 move CPL vs player's actual move CPL
            bc = train_book.get(four_field_fen(b)) if ply < book_max_ply else None
            feats = extract_move_features(b, legal, bc)
            logits = [sum(wi * fi for wi, fi in zip(policy_weights, f)) for f in feats]
            probs = softmax_probs(logits)
            pol_mv = legal[max(range(len(legal)), key=lambda i: probs[i])]

            if best_score is not None:
                for mv, target_list in ((actual_mv, cpl_actual), (pol_mv, cpl_book_policy)):
                    if mv == best_mv:
                        target_list.append(0.0)
                    else:
                        b2 = b.copy(stack=False)
                        b2.push(mv)
                        info2 = eng.analyse(b2, chess.engine.Limit(depth=max(1, eval_depth - 1)))
                        sc2 = -info2["score"].pov(b2.turn).score(mate_score=10000)
                        if sc2 is not None:
                            target_list.append(max(0.0, min(1000.0, float(best_score - sc2))))

    return {
        "positions_sampled": len(sampled),
        "engine_depth": eval_depth,
        "engine_best_imitation": eng_acc.to_dict(),
        "strength_cpl": {
            "player_actual_mean_cpl": round(sum(cpl_actual) / max(1, len(cpl_actual)), 1),
            "feature_policy_mean_cpl": round(sum(cpl_book_policy) / max(1, len(cpl_book_policy)), 1),
            "engine_baseline_mean_cpl": 0.0,
        },
    }


def evaluate_phase3_modes(
    test_games: list[GameSample],
    engine_path: Path,
    train_book: dict[str, Counter[str]],
    policy_weights: list[float],
    ctx_weights: list[float] | None = None,
    book_max_ply: int = 24,
    sample_positions: int = 60,
    eval_depth: int = 4,
    seed: int = 42,
) -> dict | None:
    """Compare Clone, Context-Clone, Stronger-Self, and Engine on held-out positions (imitation + CPL)."""
    if not engine_path.exists():
        return None
    from move_selector import PersonalityMoveSelector, SelectorConfig, get_engine_candidate_scores

    candidates: list[tuple[chess.Board, chess.Move, int, float | None]] = []
    for g in test_games:
        b = chess.Board()
        for ply, uci in enumerate(g.moves_uci):
            if b.turn in g.matched_colors and len(list(b.legal_moves)) > 1:
                clk_sec = g.clks[ply] if ply < len(g.clks) else None
                candidates.append((b.copy(stack=False), chess.Move.from_uci(uci), ply, clk_sec))
            b.push_uci(uci)
    if not candidates:
        return None

    rng = random.Random(seed)
    rng.shuffle(candidates)
    sampled = candidates[:sample_positions]

    base_selector = PersonalityMoveSelector(policy_weights, train_book)
    ctx_selector = PersonalityMoveSelector(ctx_weights if ctx_weights is not None else policy_weights, train_book)
    mode_keys = ["clone_100", "clone_50", "clone_context", "clone_no_mistakes", "stronger_self", "engine"]
    accums = {k: MetricAccum() for k in mode_keys}
    cpls: dict[str, list[float]] = {k: [] for k in mode_keys}
    player_cpls: list[float] = []
    mistake_obs: list[dict] = []

    popen_kwargs: dict = {"cwd": str(engine_path.parent)}
    if sys.platform == "win32":
        popen_kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW

    with chess.engine.SimpleEngine.popen_uci(str(engine_path), **popen_kwargs) as eng:
        for b, actual_mv, ply, clk_sec in sampled:
            legal = list(b.legal_moves)
            uci_to_idx = {m.uci(): i for i, m in enumerate(legal)}
            if actual_mv.uci() not in uci_to_idx:
                continue

            cp_by_uci = get_engine_candidate_scores(b, eng, depth=eval_depth, multipv=6)
            if not cp_by_uci:
                continue
            best_cp = max(cp_by_uci.values())

            # Measure actual player CPL & collect mistake fingerprint observations
            p_cpl: float | None = None
            if actual_mv.uci() in cp_by_uci:
                p_cpl = max(0.0, min(1000.0, best_cp - cp_by_uci[actual_mv.uci()]))
            else:
                b2 = b.copy(stack=False)
                b2.push(actual_mv)
                info2 = eng.analyse(b2, chess.engine.Limit(depth=max(1, eval_depth - 1)))
                sc2 = -info2["score"].pov(b2.turn).score(mate_score=10000)
                if sc2 is not None:
                    p_cpl = max(0.0, min(1000.0, best_cp - float(sc2)))
            if p_cpl is not None:
                player_cpls.append(p_cpl)
                clk_b = classify_clock_bucket(clk_sec)
                ctx_f = extract_context_move_features(b, [actual_mv], ply, clk_sec)
                is_risk = bool(ctx_f[0][0] > 0.5) if ctx_f else False
                obs_bucket = "low_time" if clk_b in ("low_time", "scramble") else classify_phase(ply)
                mistake_obs.append({
                    "bucket": obs_bucket,
                    "cp_loss": p_cpl,
                    "is_sacrifice_risk": is_risk,
                })

            local_fp = build_mistake_fingerprint(mistake_obs, min_samples=20)
            cfgs = {
                "clone_100": (base_selector, SelectorConfig(mode="clone", clone_strength=100, deterministic=True, seed=seed, book_max_ply=book_max_ply)),
                "clone_50": (base_selector, SelectorConfig(mode="clone", clone_strength=50, deterministic=True, seed=seed, book_max_ply=book_max_ply)),
                "clone_context": (ctx_selector, SelectorConfig(mode="clone", clone_strength=100, deterministic=True, seed=seed, book_max_ply=book_max_ply, clk_seconds=clk_sec, imitate_mistakes=True, mistake_fingerprint=local_fp)),
                "clone_no_mistakes": (ctx_selector, SelectorConfig(mode="clone", clone_strength=100, deterministic=True, seed=seed, book_max_ply=book_max_ply, clk_seconds=clk_sec, imitate_mistakes=False, mistake_fingerprint=local_fp)),
                "stronger_self": (ctx_selector, SelectorConfig(mode="stronger_self", clone_strength=100, deterministic=True, seed=seed, book_max_ply=book_max_ply, clk_seconds=clk_sec, imitate_mistakes=False)),
                "engine": (base_selector, SelectorConfig(mode="engine", clone_strength=0, deterministic=True, seed=seed, book_max_ply=book_max_ply)),
            }

            actual_idx = uci_to_idx[actual_mv.uci()]
            for mkey in mode_keys:
                sel, cfg = cfgs[mkey]
                res = sel.score_moves(b, ply, cfg, cp_by_uci=cp_by_uci)
                accums[mkey].update(legal, res.probabilities, actual_idx)
                chosen_uci = res.selected_move.uci()
                if chosen_uci in cp_by_uci:
                    cpls[mkey].append(max(0.0, min(1000.0, best_cp - cp_by_uci[chosen_uci])))
                else:
                    b2 = b.copy(stack=False)
                    b2.push(res.selected_move)
                    info2 = eng.analyse(b2, chess.engine.Limit(depth=max(1, eval_depth - 1)))
                    sc2 = -info2["score"].pov(b2.turn).score(mate_score=10000)
                    if sc2 is not None:
                        cpls[mkey].append(max(0.0, min(1000.0, best_cp - float(sc2))))

    mistake_fp = build_mistake_fingerprint(mistake_obs, min_samples=20)
    return {
        "positions_sampled": len(sampled),
        "player_mean_cpl": round(sum(player_cpls) / max(1, len(player_cpls)), 1),
        "mistake_fingerprint": mistake_fp,
        "modes": {
            mkey: {
                "imitation": accums[mkey].to_dict(),
                "mean_cpl": round(sum(cpls[mkey]) / max(1, len(cpls[mkey])), 1),
            }
            for mkey in mode_keys
        },
    }


def run_benchmark(
    pgn_path: Path,
    targets: list[str],
    split_mode: str = "both",
    seed: int = 42,
    max_games: int | None = None,
    engine_path: Path | None = None,
    engine_eval_positions: int = 80,
    compare_phase3: bool = False,
) -> dict:
    samples = load_game_samples(pgn_path, targets, DEFAULT_WEIGHTS, max_games=max_games)
    modes = ["random", "chrono"] if split_mode == "both" else [split_mode]

    report: dict = {
        "dataset": {
            "pgn_path": str(pgn_path),
            "total_unique_games": len(samples),
            "seed": seed,
            "targets": targets,
        },
        "splits": {},
    }

    for m in modes:
        train_g, val_g, test_g = split_games(samples, mode=m, seed=seed)
        train_book = build_train_book(train_g, book_max_ply=24)
        weights = fit_lightweight_policy(train_g, train_book, book_max_ply=24, seed=seed)
        ctx_weights = fit_lightweight_policy(train_g, train_book, book_max_ply=24, seed=seed, include_context=True)

        def uniform_pred(_b: chess.Board, legal: list[chess.Move], _ply: int) -> list[float]:
            n = len(legal)
            return [1.0 / n] * n

        def book_freq_pred(b: chess.Board, legal: list[chess.Move], ply: int) -> list[float]:
            n = len(legal)
            if ply < 24:
                cnts = train_book.get(four_field_fen(b))
                if cnts:
                    tot = sum(cnts.values())
                    alpha = 0.25
                    denom = tot + alpha * n
                    return [(cnts.get(mv.uci(), 0) + alpha) / denom for mv in legal]
            return [1.0 / n] * n

        def feature_policy_pred(b: chess.Board, legal: list[chess.Move], ply: int) -> list[float]:
            bc = train_book.get(four_field_fen(b)) if ply < 24 else None
            feats = extract_move_features(b, legal, bc)
            logits = [sum(wi * fi for wi, fi in zip(weights, f)) for f in feats]
            return softmax_probs(logits)

        def context_policy_pred(b: chess.Board, legal: list[chess.Move], ply: int, clk_sec: float | None = None) -> list[float]:
            bc = train_book.get(four_field_fen(b)) if ply < 24 else None
            base_f = extract_move_features(b, legal, bc)
            ctx_f = extract_context_move_features(b, legal, ply, clk_sec)
            logits = [sum(wi * fi for wi, fi in zip(ctx_weights, bf + cf)) for bf, cf in zip(base_f, ctx_f)]
            return softmax_probs(logits)

        split_res: dict = {
            "counts": {"train_games": len(train_g), "val_games": len(val_g), "test_games": len(test_g)},
            "train_book_positions": len(train_book),
            "feature_weights": {name: round(val, 4) for name, val in zip(FEATURE_NAMES, weights)},
            "context_feature_weights": {
                name: round(val, 4) for name, val in zip(FEATURE_NAMES + CONTEXT_FEATURE_NAMES, ctx_weights)
            },
            "imitation_baselines": {
                "uniform_legal": evaluate_policy_on_games(test_g, "uniform_legal", uniform_pred),
                "opening_book_freq": evaluate_policy_on_games(test_g, "opening_book_freq", book_freq_pred),
                "feature_policy": evaluate_policy_on_games(test_g, "feature_policy", feature_policy_pred),
                "context_policy": evaluate_policy_on_games(test_g, "context_policy", context_policy_pred, pass_clk=True),
            },
        }

        if engine_path is not None and engine_path.exists():
            split_res["strength_comparison"] = evaluate_engine_baseline(
                test_g, engine_path, train_book, weights,
                sample_positions=engine_eval_positions, seed=seed,
            )
            if compare_phase3:
                split_res["phase3_modes"] = evaluate_phase3_modes(
                    test_g, engine_path, train_book, weights,
                    ctx_weights=ctx_weights,
                    sample_positions=engine_eval_positions, seed=seed,
                )

        report["splits"][m] = split_res

    return report


def main() -> int:
    parser = argparse.ArgumentParser(description="Phase 2 Baseline Imitation & Strength Benchmark")
    parser.add_argument("--pgn", default="data/my_games.pgn", help="Raw historical PGN file (never self-play).")
    parser.add_argument("--targets", nargs="+", default=DEFAULT_ACCOUNTS, help="Target player usernames.")
    parser.add_argument("--split-mode", choices=["random", "chrono", "both"], default="both")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--max-games", type=int, default=None)
    parser.add_argument("--engine", default=None, help="Optional path to chess_clone.exe for CPL baseline.")
    parser.add_argument("--engine-eval-positions", type=int, default=60)
    parser.add_argument("--compare-phase3", action="store_true", help="Benchmark Phase 3 Clone vs Stronger-Self modes.")
    parser.add_argument("--out", default="reports/phase2_baseline.json")
    args = parser.parse_args()

    pgn_path = Path(args.pgn)
    if not pgn_path.exists():
        print(f"ERROR: PGN file not found: {pgn_path}", file=sys.stderr)
        return 1

    eng_path = Path(args.engine) if args.engine else None
    report = run_benchmark(
        pgn_path=pgn_path,
        targets=args.targets,
        split_mode=args.split_mode,
        seed=args.seed,
        max_games=args.max_games,
        engine_path=eng_path,
        engine_eval_positions=args.engine_eval_positions,
        compare_phase3=args.compare_phase3,
    )

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")

    print(f"[DONE] Phase 2 Benchmark -> {out_path}")
    print(f"       Unique games: {report['dataset']['total_unique_games']} (seed={args.seed})")
    for mode, sdata in report["splits"].items():
        c = sdata["counts"]
        print(f"\n=== Split: {mode} (train={c['train_games']}, val={c['val_games']}, test={c['test_games']}) ===")
        for bname, bdata in sdata["imitation_baselines"].items():
            ov = bdata["overall"]
            print(
                f"  {bname:<20} | pos={ov['positions']:<6} | top1={ov['top1_accuracy']:.3f} "
                f"| top3={ov['top3_accuracy']:.3f} | logloss={ov['log_loss']:.3f} "
                f"| brier={ov['brier_score']:.3f} | legal={ov['legal_move_rate']:.3f}"
            )
        if "strength_comparison" in sdata and sdata["strength_comparison"]:
            sc = sdata["strength_comparison"]
            eng_ov = sc["engine_best_imitation"]
            cpls = sc["strength_cpl"]
            print(
                f"  engine_d{sc['engine_depth']}_best       | pos={eng_ov['positions']:<6} "
                f"| top1={eng_ov['top1_accuracy']:.3f} | player_cpl={cpls['player_actual_mean_cpl']} "
                f"| policy_cpl={cpls['feature_policy_mean_cpl']}"
            )
        if "phase3_modes" in sdata and sdata["phase3_modes"]:
            p3 = sdata["phase3_modes"]
            print(f"  -- Phase 3/4 Calibrated Selector (n={p3['positions_sampled']}, player_cpl={p3['player_mean_cpl']}) --")
            for mk, mdata in p3["modes"].items():
                im = mdata["imitation"]
                print(
                    f"    {mk:<18} | top1={im['top1_accuracy']:.3f} | top3={im['top3_accuracy']:.3f} "
                    f"| logloss={im['log_loss']:.3f} | cpl={mdata['mean_cpl']}"
                )
            mfp = p3.get("mistake_fingerprint")
            if mfp:
                print(
                    f"    mistake_fingerprint: samples={mfp['total_samples']} "
                    f"| intentional_risk={mfp['overall_intentional_risk_rate']} "
                    f"| blunder={mfp['overall_unforced_error_rate']}"
                )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
