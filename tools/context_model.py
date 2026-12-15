#!/usr/bin/env python3
"""
context_model.py - Phase 4 Context Features, Clock Modeling & Mistake Fingerprints.

Extracts:
  - Game phase, material balance, king shield, tactical complexity
  - Trustworthy [%clk H:MM:SS(.d)] parsing when available
  - Context-interaction move features (intentional risk/sacrifice vs passive moves,
    ahead-trading, behind-forcing, endgame pawn pushes, low-time behavior)
  - Confidence-gated mistake fingerprints (minimum sample threshold = 20)
"""

import re
from dataclasses import dataclass

import chess

CLK_RE = re.compile(r"\[%clk\s+(\d+):(\d+):(\d+(?:\.\d+)?)\]")

PIECE_VAL = {
    chess.PAWN: 1.0,
    chess.KNIGHT: 3.0,
    chess.BISHOP: 3.2,
    chess.ROOK: 5.0,
    chess.QUEEN: 9.0,
    chess.KING: 0.0,
}

CONTEXT_FEATURE_NAMES = [
    "is_sacrifice_risk",
    "endgame_pawn_push",
    "when_behind_forcing",
    "when_ahead_trade",
    "exposed_king_castle",
    "low_time_forcing",
]


@dataclass
class PositionContext:
    phase: str               # "opening", "middlegame", "endgame"
    material_diff: float     # own - enemy (in pawns)
    material_state: str      # "ahead", "even", "behind"
    king_shield: int         # 0..3 own pawns shielding king
    tactical_complexity: str # "normal", "high"
    clock_seconds: float | None
    clock_bucket: str        # "unknown", "normal", "low_time", "scramble"


def parse_clk_seconds(comment: str | None) -> float | None:
    if not comment:
        return None
    m = CLK_RE.search(comment)
    if not m:
        return None
    try:
        hrs = int(m.group(1))
        mins = int(m.group(2))
        secs = float(m.group(3))
        if hrs < 0 or mins < 0 or mins >= 60 or secs < 0 or secs >= 60:
            return None
        return hrs * 3600.0 + mins * 60.0 + secs
    except ValueError:
        return None


def classify_clock_bucket(clk_seconds: float | None) -> str:
    if clk_seconds is None:
        return "unknown"
    if clk_seconds < 10.0:
        return "scramble"
    if clk_seconds < 30.0:
        return "low_time"
    return "normal"


def _material_score(board: chess.Board, color: chess.Color) -> float:
    total = 0.0
    for pt in (chess.PAWN, chess.KNIGHT, chess.BISHOP, chess.ROOK, chess.QUEEN):
        total += len(board.pieces(pt, color)) * PIECE_VAL[pt]
    return total


def _king_shield_count(board: chess.Board, color: chess.Color) -> int:
    ksq = board.king(color)
    if ksq is None:
        return 0
    kf = chess.square_file(ksq)
    kr = chess.square_rank(ksq)
    fwd_r = kr + (1 if color == chess.WHITE else -1)
    if not (0 <= fwd_r <= 7):
        return 0
    own_pawns = board.pieces(chess.PAWN, color)
    cnt = 0
    for df in (-1, 0, 1):
        nf = kf + df
        if 0 <= nf <= 7:
            if own_pawns & chess.BB_SQUARES[chess.square(nf, fwd_r)]:
                cnt += 1
    return cnt


def extract_position_context(
    board: chess.Board,
    ply: int,
    clk_seconds: float | None = None,
) -> PositionContext:
    us = board.turn
    them = not us
    phase = "opening" if ply < 20 else ("middlegame" if ply < 60 else "endgame")

    mat_diff = _material_score(board, us) - _material_score(board, them)
    mat_state = "ahead" if mat_diff >= 1.5 else ("behind" if mat_diff <= -1.5 else "even")
    shield = _king_shield_count(board, us)

    # Fast tactical complexity proxy: attacked non-pawn pieces + high branching
    attacked_pieces = 0
    for pt in (chess.KNIGHT, chess.BISHOP, chess.ROOK, chess.QUEEN):
        for sq in board.pieces(pt, us):
            if board.is_attacked_by(them, sq):
                attacked_pieces += 1
    num_legal = board.legal_moves.count()
    tactical = "high" if (attacked_pieces >= 2 or board.is_check() or num_legal >= 40) else "normal"

    return PositionContext(
        phase=phase,
        material_diff=round(mat_diff, 2),
        material_state=mat_state,
        king_shield=shield,
        tactical_complexity=tactical,
        clock_seconds=clk_seconds,
        clock_bucket=classify_clock_bucket(clk_seconds),
    )


def extract_context_move_features(
    board: chess.Board,
    legal_moves: list[chess.Move],
    ply: int,
    clk_seconds: float | None = None,
) -> list[list[float]]:
    """Return 6 context-interaction features per legal move."""
    ctx = extract_position_context(board, ply, clk_seconds)
    us = board.turn
    them = not us
    enemy_king = board.king(them)
    enemy_king_zone = chess.BB_KING_ATTACKS[enemy_king] if enemy_king is not None else 0

    is_endgame = 1.0 if ctx.phase == "endgame" else 0.0
    is_behind = 1.0 if ctx.material_state == "behind" else 0.0
    is_ahead = 1.0 if ctx.material_state == "ahead" else 0.0
    is_low_time = 1.0 if ctx.clock_bucket in ("low_time", "scramble") else 0.0
    needs_castle = 1.0 if (ctx.phase in ("opening", "middlegame") and ctx.king_shield <= 1) else 0.0

    out: list[list[float]] = []
    for m in legal_moves:
        moved_pt = board.piece_type_at(m.from_square) or chess.PAWN
        is_cap = board.is_capture(m)
        is_castle = board.is_castling(m)
        dest_atk = board.is_attacked_by(them, m.to_square)

        # 1. Intentional sacrifice/risk: moving higher-value piece onto attacked square near enemy king or capturing lower value
        cap_pt = (chess.PAWN if board.is_en_passant(m) else board.piece_type_at(m.to_square)) if is_cap else None
        sac_risk = 0.0
        if dest_atk and moved_pt in (chess.KNIGHT, chess.BISHOP, chess.ROOK, chess.QUEEN):
            if (cap_pt is None and (chess.BB_SQUARES[m.to_square] & enemy_king_zone)) or (
                cap_pt is not None and PIECE_VAL[moved_pt] > PIECE_VAL[cap_pt] + 0.8
            ):
                sac_risk = 1.0

        # 2. Endgame pawn push
        eg_pawn = 1.0 if (is_endgame and moved_pt == chess.PAWN) else 0.0

        # 3. Forcing move when materially behind
        forcing = 1.0 if (is_cap or (chess.BB_SQUARES[m.to_square] & enemy_king_zone)) else 0.0
        behind_forcing = is_behind * forcing

        # 4. Piece trade when ahead
        equal_or_winning_trade = 1.0 if (
            is_cap and cap_pt is not None and PIECE_VAL[cap_pt] >= 3.0
            and PIECE_VAL[cap_pt] >= PIECE_VAL[moved_pt] - 0.3
        ) else 0.0
        ahead_trade = is_ahead * equal_or_winning_trade

        # 5. Castling urgency when king shield is low
        exp_castle = needs_castle * (1.0 if is_castle else 0.0)

        # 6. Low-time forcing tendency (only fires when clock data is trustworthy & < 30s)
        lt_forcing = is_low_time * forcing

        out.append([sac_risk, eg_pawn, behind_forcing, ahead_trade, exp_castle, lt_forcing])
    return out


def build_mistake_fingerprint(
    observations: list[dict],
    min_samples: int = 20,
) -> dict:
    """
    Build confidence-gated mistake fingerprint from evaluated player moves.
    Each observation dict expects:
      - bucket: str (e.g. "opening", "middlegame", "endgame", "low_time", "tactical_high")
      - cp_loss: float
      - is_sacrifice_risk: bool
    Separates intentional sound risk (sacrifice with cp_loss < 80) from unforced errors (cp_loss >= 150).
    """
    buckets: dict[str, dict] = {}
    overall_n = 0
    overall_unforced = 0
    overall_sound_risk = 0

    for obs in observations:
        bname = obs.get("bucket", "general")
        cp_loss = float(obs.get("cp_loss", 0.0))
        is_risk = bool(obs.get("is_sacrifice_risk", False))

        entry = buckets.setdefault(bname, {"samples": 0, "unforced_errors": 0, "sound_risks": 0, "cpl_sum": 0.0})
        entry["samples"] += 1
        entry["cpl_sum"] += cp_loss
        overall_n += 1

        if is_risk and cp_loss < 80.0:
            entry["sound_risks"] += 1
            overall_sound_risk += 1
        elif cp_loss >= 150.0:
            entry["unforced_errors"] += 1
            overall_unforced += 1

    summarized: dict[str, dict] = {}
    for bname, st in sorted(buckets.items()):
        n = st["samples"]
        sufficient = n >= min_samples
        confidence = round(min(1.0, n / max(1, min_samples * 2)), 3)
        summarized[bname] = {
            "sample_count": n,
            "sufficient_data": sufficient,
            "confidence": confidence,
            "confidence_level": "insufficient" if not sufficient else ("high" if confidence >= 0.75 else "medium"),
            "mean_cpl": round(st["cpl_sum"] / max(1, n), 1),
            "unforced_error_rate": round(st["unforced_errors"] / max(1, n), 3) if sufficient else None,
            "intentional_risk_rate": round(st["sound_risks"] / max(1, n), 3) if sufficient else None,
        }

    return {
        "min_samples_threshold": min_samples,
        "total_samples": overall_n,
        "overall_unforced_error_rate": round(overall_unforced / max(1, overall_n), 3) if overall_n >= min_samples else None,
        "overall_intentional_risk_rate": round(overall_sound_risk / max(1, overall_n), 3) if overall_n >= min_samples else None,
        "buckets": summarized,
    }
