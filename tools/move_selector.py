#!/usr/bin/env python3
"""
move_selector.py - Phase 3 Calibrated Personality-Aware Move Selector.

Combines calibrated dimensionless log-probabilities from:
  1. Human-likelihood policy (11-feature baseline model)
  2. Repertoire fit (opening book counts)
  3. Objective chess quality (engine centipawn deltas normalized via temperature tau_cp)

Supports distinct `clone`, `stronger_self`, and `engine` modes, a `clone_strength`
trade-off (0..100), plus both `deterministic` and seeded stochastic selection.
"""

import math
import random
import sys
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

import chess
import chess.engine

_TOOLS_DIR = str(Path(__file__).resolve().parent)
if _TOOLS_DIR not in sys.path:
    sys.path.insert(0, _TOOLS_DIR)

from chess_db import four_field_fen  # noqa: E402
from context_model import (  # noqa: E402
    extract_context_move_features,
    extract_position_context,
)
from evaluate_clone import extract_move_features, softmax_probs  # noqa: E402


@dataclass
class SelectorConfig:
    mode: str = "clone"          # "clone", "stronger_self", "engine"
    clone_strength: int = 100    # 0..100
    deterministic: bool = False
    seed: int = 42
    book_max_ply: int = 24
    engine_depth: int = 4
    clk_seconds: float | None = None
    imitate_mistakes: bool = True
    mistake_fingerprint: dict | None = None
    tau_cp_override: float | None = None
    max_cp_loss_guardrail: float | None = None
    inaccuracy_nudge: float = 0.0


@dataclass
class CandidateScore:
    move: chess.Move
    uci: str
    combined_prob: float
    human_prob: float
    quality_prob: float
    book_prob: float
    engine_cp: float | None
    cp_loss: float | None


@dataclass
class SelectionResult:
    selected_move: chess.Move
    probabilities: list[float]
    candidates: list[CandidateScore]
    mode: str
    clone_strength: int
    deterministic: bool


def normalize_centipawns_to_probs(
    legal_moves: list[chess.Move],
    cp_by_uci: dict[str, float],
    tau_cp: float,
) -> tuple[list[float], dict[str, float]]:
    """
    Convert raw engine centipawn evaluations into a calibrated probability
    distribution using exponential decay over centipawn loss (no raw cp mixing).
    """
    if not cp_by_uci:
        n = len(legal_moves)
        return [1.0 / n] * n, {}

    best_cp = max(cp_by_uci.values())
    # Assign conservative fallback penalty to any legal move outside engine MultiPV
    worst_seen = min(cp_by_uci.values())
    unseen_cp = min(best_cp - 220.0, worst_seen - 60.0)

    deltas: dict[str, float] = {}
    logits: list[float] = []
    tau = max(5.0, float(tau_cp))

    for mv in legal_moves:
        uci = mv.uci()
        sc = cp_by_uci.get(uci, unseen_cp)
        delta = max(0.0, min(1000.0, best_cp - sc))
        deltas[uci] = delta
        logits.append(-delta / tau)

    return softmax_probs(logits), deltas


def get_engine_candidate_scores(
    board: chess.Board,
    engine: chess.engine.SimpleEngine,
    depth: int = 4,
    multipv: int = 6,
    time_limit: float | None = 0.75,
) -> dict[str, float]:
    """Query UCI engine for top-K objective move scores (centipawns from side-to-move POV)."""
    legal = list(board.legal_moves)
    k = min(len(legal), max(1, multipv))
    if k == 0:
        return {}

    engine.configure({"UseBook": False, "Temperature": 0, "Deterministic": True, "PlayMode": "engine"})
    limit = chess.engine.Limit(depth=depth, time=time_limit) if time_limit else chess.engine.Limit(depth=depth)
    infos = engine.analyse(board, limit, multipv=k)
    if isinstance(infos, dict):
        infos = [infos]

    scores: dict[str, float] = {}
    for info in infos:
        pv = info.get("pv", [])
        sc = info.get("score")
        if not pv or sc is None:
            continue
        mv = pv[0]
        cp = sc.pov(board.turn).score(mate_score=10000)
        if cp is not None:
            scores[mv.uci()] = float(cp)
    return scores


class PersonalityMoveSelector:
    def __init__(
        self,
        policy_weights: list[float],
        opening_book: dict[str, Counter[str]] | None = None,
    ) -> None:
        self.policy_weights = list(policy_weights)
        self.opening_book = opening_book or {}

    def score_moves(
        self,
        board: chess.Board,
        ply: int,
        config: SelectorConfig,
        cp_by_uci: dict[str, float] | None = None,
        rng: random.Random | None = None,
    ) -> SelectionResult:
        legal = list(board.legal_moves)
        if not legal:
            raise ValueError("No legal moves available")

        n = len(legal)
        strength = max(0, min(100, int(config.clone_strength)))
        alpha = strength / 100.0
        mode = config.mode if config.mode in ("clone", "stronger_self", "engine") else "clone"

        # Signal 1: Human-likelihood distribution (11 base features, or 17 base+context)
        book_cnts = self.opening_book.get(four_field_fen(board)) if ply < config.book_max_ply else None
        feats = extract_move_features(board, legal, book_cnts)
        if len(self.policy_weights) == len(feats[0]) + 6:
            ctx_feats = extract_context_move_features(board, legal, ply, config.clk_seconds)
            feats = [bf + cf for bf, cf in zip(feats, ctx_feats)]
        h_logits = [sum(wi * fi for wi, fi in zip(self.policy_weights, f)) for f in feats]
        p_human = softmax_probs(h_logits)

        # Signal 2: Repertoire fit distribution
        if book_cnts:
            tot = sum(book_cnts.values())
            p_book = [(book_cnts.get(m.uci(), 0) + 0.25) / (tot + 0.25 * n) for m in legal]
        else:
            p_book = [1.0 / n] * n

        # Signal 3: Calibrated objective quality distribution + mistake-imitation gating
        pos_ctx = extract_position_context(board, ply, config.clk_seconds)
        imitate_err = bool(config.imitate_mistakes) and (mode == "clone")

        if mode == "engine":
            tau_cp, w_human, w_quality, w_book = 8.0, 0.0, 1.0, 0.0
        elif mode == "stronger_self" or not imitate_err:
            # Preserve positive style/repertoire while disabling mistake imitation
            tau_cp = 22.0
            w_human = 0.65 * alpha
            w_quality = 1.60
            w_book = 0.45 * alpha
        else:  # "clone" with mistake imitation enabled
            if config.tau_cp_override is not None:
                tau_cp = max(10.0, float(config.tau_cp_override))
            else:
                tau_cp = 75.0
                if config.mistake_fingerprint:
                    buckets = config.mistake_fingerprint.get("buckets", {})
                    ctx_key = "low_time" if pos_ctx.clock_bucket in ("low_time", "scramble") else pos_ctx.phase
                    binfo = buckets.get(ctx_key, {})
                    if binfo.get("sufficient_data") and (binfo.get("unforced_error_rate") or 0.0) > 0.15:
                        tau_cp = 92.0
            w_human = 1.25 * alpha
            w_quality = 1.0 - 0.30 * alpha
            w_book = (0.75 * alpha) if book_cnts else 0.0

        p_quality, deltas = normalize_centipawns_to_probs(legal, cp_by_uci or {}, tau_cp=tau_cp)

        # In Stronger-Self / mistake-disabled mode, suppress clear >150cp blunders if sound moves exist
        suppress_blunders = (mode == "stronger_self") or (mode == "clone" and not imitate_err)
        has_sound_move = bool(deltas) and any(d < 150.0 for d in deltas.values())

        # Advantage/endgame Queen-hang guardrail for calibrated Clone mode
        eff_guardrail: float | None = None
        if mode == "clone" and imitate_err and config.max_cp_loss_guardrail is not None and cp_by_uci:
            best_cp = max(cp_by_uci.values())
            eff_guardrail = float(config.max_cp_loss_guardrail)
            if best_cp >= 150.0 or pos_ctx.material_state == "ahead" or pos_ctx.phase == "endgame":
                eff_guardrail = min(eff_guardrail, 175.0)
            if pos_ctx.clock_bucket == "scramble":
                eff_guardrail += 65.0
            if not any(d < eff_guardrail for d in deltas.values()):
                eff_guardrail = None

        ranked_deltas = sorted(deltas.values()) if deltas else []
        forced_best = len(ranked_deltas) >= 2 and ranked_deltas[1] >= 180.0

        # Combine strictly in dimensionless log-probability space
        combined_logits: list[float] = []
        for i in range(n):
            lh = math.log(max(1e-12, p_human[i]))
            lq = math.log(max(1e-12, p_quality[i]))
            lb = math.log(max(1e-12, p_book[i]))
            logit = w_human * lh + w_quality * lq + w_book * lb
            d_val = deltas.get(legal[i].uci(), 0.0) if deltas else 0.0
            if suppress_blunders and has_sound_move and d_val >= 150.0:
                logit -= 8.0
            elif eff_guardrail is not None and d_val >= eff_guardrail:
                logit -= 12.0
            elif (
                mode == "clone"
                and imitate_err
                and config.inaccuracy_nudge > 0.0
                and not forced_best
                and 25.0 <= d_val <= 95.0
            ):
                logit += min(0.85, config.inaccuracy_nudge * 2.4)
            combined_logits.append(logit)

        probs = softmax_probs(combined_logits)

        # Deterministic vs Seeded Sampling
        if config.deterministic or mode == "engine":
            chosen_idx = max(range(n), key=lambda i: (probs[i], -i))
        else:
            r = rng if rng is not None else random.Random(config.seed)
            chosen_idx = r.choices(range(n), weights=probs, k=1)[0]

        cands: list[CandidateScore] = []
        for i, mv in enumerate(legal):
            uci = mv.uci()
            cands.append(
                CandidateScore(
                    move=mv,
                    uci=uci,
                    combined_prob=probs[i],
                    human_prob=p_human[i],
                    quality_prob=p_quality[i],
                    book_prob=p_book[i],
                    engine_cp=(cp_by_uci.get(uci) if cp_by_uci else None),
                    cp_loss=(deltas.get(uci) if deltas else None),
                )
            )
        cands.sort(key=lambda c: (-c.combined_prob, c.uci))

        return SelectionResult(
            selected_move=legal[chosen_idx],
            probabilities=probs,
            candidates=cands,
            mode=mode,
            clone_strength=strength,
            deterministic=(config.deterministic or mode == "engine"),
        )
