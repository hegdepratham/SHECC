#!/usr/bin/env python3
"""
feedback_calibrator.py - Closed-loop feedback, auto-calibration, and human
think-time pacing for Shecc Digital Chess Twin.
"""

import json
import random
from datetime import datetime, timezone
from pathlib import Path

import chess
import chess.engine
import chess.pgn

CALIBRATION_SCHEMA_VERSION = 1


def _clamp(val: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, float(val)))


def default_feedback_state() -> dict:
    return {
        "schema_version": CALIBRATION_SCHEMA_VERSION,
        "temp_offset_cp": 0.0,
        "guardrail_cp": 155.0,
        "inaccuracy_nudge": 0.10,
        "total_games_evaluated": 0,
        "feedback_counts": {
            "played_like_me": 0,
            "too_strong": 0,
            "too_weak": 0,
            "unrealistic_blunder": 0,
        },
        "match_history": [],
    }


def load_feedback_state(path: Path) -> dict:
    base = default_feedback_state()
    if not path.exists():
        return base
    try:
        loaded = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(loaded, dict):
            return base
        for k in ("temp_offset_cp", "guardrail_cp", "inaccuracy_nudge"):
            if k in loaded:
                base[k] = float(loaded[k])
        base["total_games_evaluated"] = int(loaded.get("total_games_evaluated", 0))
        if base["total_games_evaluated"] == 0 and base["guardrail_cp"] >= 200.0:
            base["guardrail_cp"] = 155.0
        if isinstance(loaded.get("feedback_counts"), dict):
            for fk in base["feedback_counts"]:
                base["feedback_counts"][fk] = int(loaded["feedback_counts"].get(fk, 0))
        if isinstance(loaded.get("match_history"), list):
            base["match_history"] = list(loaded["match_history"])[-30:]
        return base
    except Exception:
        return base


def save_feedback_state(path: Path, state: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")


def get_calibrated_selector_params(style_dict: dict, feedback_state: dict) -> dict:
    """Compute calibrated temperature, blunder guardrail, depth, and inaccuracy shaping."""
    target_rating = float(style_dict.get("avg_rating", 800.0))
    target_acpl = float(style_dict.get("estimated_acpl", _clamp(140.0 - target_rating * 0.055, 25.0, 110.0)))
    base_tau = float(style_dict.get("temperature", _clamp(target_acpl * 0.58, 16.0, 75.0)))

    temp_off = float(feedback_state.get("temp_offset_cp", 0.0))
    tau_cp = _clamp(base_tau + temp_off, 16.0, 82.0)
    guardrail_cp = _clamp(feedback_state.get("guardrail_cp", 155.0), 105.0, 220.0)
    inaccuracy_nudge = _clamp(feedback_state.get("inaccuracy_nudge", 0.10), 0.0, 0.25)

    return {
        "tau_cp": round(tau_cp, 1),
        "guardrail_cp": round(guardrail_cp, 1),
        "inaccuracy_nudge": round(inaccuracy_nudge, 3),
        "target_rating": round(target_rating, 1),
        "target_acpl": round(target_acpl, 1),
        "depth": 6,
        "multipv": 10,
    }


def estimate_human_think_seconds(
    ply: int,
    is_book_hit: bool,
    cp_by_uci: dict[str, float],
    rng: random.Random | None = None,
) -> float:
    """Estimate natural human think time so Shecc doesn't move instantaneously."""
    r = rng if rng is not None else random.Random()
    if is_book_hit and ply <= 16:
        return r.uniform(0.35, 0.85)
    if len(cp_by_uci) >= 2:
        ranked = sorted(cp_by_uci.values(), reverse=True)
        gap = ranked[0] - ranked[1]
        if gap >= 180.0:
            return r.uniform(0.45, 0.95)
        if gap <= 35.0:
            return r.uniform(1.25, 2.65)
    return r.uniform(0.85, 1.75)


def evaluate_completed_match(
    game: chess.pgn.Game,
    bot_color: chess.Color,
    engine: chess.engine.SimpleEngine,
    max_plies: int = 80,
) -> dict:
    """
    Analyze bot moves in a completed game with clean objective depth-4 eval
    to measure actual played ACPL, inaccuracies, mistakes, and blunders.
    """
    board = game.board()
    cp_losses: list[float] = []
    inaccuracies = 0
    mistakes = 0
    blunders = 0

    try:
        engine.configure({"UseBook": False, "Temperature": 0, "Deterministic": True, "PlayMode": "engine"})
    except Exception:
        pass

    for ply, node in enumerate(game.mainline()):
        if ply >= max_plies:
            break
        mv = node.move
        if board.turn == bot_color:
            try:
                info_best = engine.analyse(board, chess.engine.Limit(depth=4))
                best_sc = info_best.get("score")
                pv = info_best.get("pv", [])
                best_cp = best_sc.pov(bot_color).score(mate_score=10000) if best_sc else None
                if best_cp is not None:
                    if pv and pv[0] == mv:
                        loss = 0.0
                    else:
                        board.push(mv)
                        info_played = engine.analyse(board, chess.engine.Limit(depth=4))
                        board.pop()
                        pl_sc = info_played.get("score")
                        played_cp = pl_sc.pov(bot_color).score(mate_score=10000) if pl_sc else best_cp
                        loss = max(0.0, min(600.0, float(best_cp - played_cp)))
                    cp_losses.append(loss)
                    if 35.0 <= loss < 100.0:
                        inaccuracies += 1
                    elif 100.0 <= loss < 200.0:
                        mistakes += 1
                    elif loss >= 200.0:
                        blunders += 1
            except Exception:
                pass
        board.push(mv)

    bot_acpl = (sum(cp_losses) / len(cp_losses)) if cp_losses else 0.0
    return {
        "bot_moves": len(cp_losses),
        "bot_acpl": round(bot_acpl, 1),
        "inaccuracies": inaccuracies,
        "mistakes": mistakes,
        "blunders": blunders,
    }


def apply_auto_calibration(
    state: dict,
    target_acpl: float,
    eval_metrics: dict,
    bot_mode: str = "clone",
    result: str = "*",
) -> tuple[dict, str]:
    """Update calibration offsets automatically from a completed game's bot ACPL/errors."""
    out = json.loads(json.dumps(state))
    bot_moves = int(eval_metrics.get("bot_moves", 0))
    bot_acpl = float(eval_metrics.get("bot_acpl", target_acpl))
    inacc = int(eval_metrics.get("inaccuracies", 0))
    mistakes = int(eval_metrics.get("mistakes", 0))
    blunders = int(eval_metrics.get("blunders", 0))

    entry = {
        "timestamp_utc": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M"),
        "mode": bot_mode,
        "result": result,
        "bot_moves": bot_moves,
        "bot_acpl": bot_acpl,
        "target_acpl": round(target_acpl, 1),
        "inaccuracies": inacc,
        "mistakes": mistakes,
        "blunders": blunders,
        "feedback": "auto",
    }
    hist = list(out.get("match_history", []))
    hist.append(entry)
    out["match_history"] = hist[-30:]
    out["total_games_evaluated"] = int(out.get("total_games_evaluated", 0)) + 1

    if bot_mode != "clone" or bot_moves < 6:
        return out, f"Recorded match ({bot_moves} bot moves, ACPL={bot_acpl:.1f})."

    temp_off = float(out.get("temp_offset_cp", 0.0))
    guardrail = float(out.get("guardrail_cp", 205.0))
    inacc_nudge = float(out.get("inaccuracy_nudge", 0.14))

    if blunders >= 2 or bot_acpl > target_acpl + 35.0:
        guardrail = _clamp(guardrail - 12.0, 140.0, 260.0)
        temp_off = _clamp(temp_off - 4.0, -25.0, 35.0)
        msg = f"Auto-calibrated: tightened blunder guardrail ({guardrail:.0f} cp) & reduced scatter."
    elif (inacc == 0 and mistakes == 0 and blunders == 0) or bot_acpl < max(18.0, target_acpl - 30.0):
        temp_off = _clamp(temp_off + 5.0, -25.0, 35.0)
        inacc_nudge = _clamp(inacc_nudge + 0.04, 0.0, 0.35)
        msg = f"Auto-calibrated: softened precision (ACPL {bot_acpl:.0f} < target {target_acpl:.0f})."
    else:
        delta = _clamp((target_acpl - bot_acpl) * 0.18, -6.0, 6.0)
        temp_off = _clamp(temp_off + delta, -25.0, 35.0)
        msg = f"Auto-calibrated cleanly (Bot ACPL={bot_acpl:.1f} vs Target {target_acpl:.1f})."

    out["temp_offset_cp"] = round(temp_off, 2)
    out["guardrail_cp"] = round(guardrail, 1)
    out["inaccuracy_nudge"] = round(inacc_nudge, 3)
    return out, msg


def record_user_feedback(state: dict, tag: str) -> tuple[dict, str]:
    """Apply explicit user feedback button action to persistent calibration state."""
    out = json.loads(json.dumps(state))
    counts = out.setdefault("feedback_counts", {})
    counts[tag] = int(counts.get(tag, 0)) + 1

    temp_off = float(out.get("temp_offset_cp", 0.0))
    guardrail = float(out.get("guardrail_cp", 205.0))
    inacc_nudge = float(out.get("inaccuracy_nudge", 0.14))

    if tag == "played_like_me":
        msg = "Feedback logged: Twin accuracy reinforced."
    elif tag == "too_strong":
        temp_off = _clamp(temp_off + 7.5, -25.0, 35.0)
        inacc_nudge = _clamp(inacc_nudge + 0.05, 0.0, 0.35)
        msg = f"Feedback applied: softened bot strength (temp offset {temp_off:+.1f} cp)."
    elif tag == "too_weak":
        temp_off = _clamp(temp_off - 7.5, -25.0, 35.0)
        inacc_nudge = _clamp(inacc_nudge - 0.04, 0.0, 0.35)
        msg = f"Feedback applied: sharpened bot play (temp offset {temp_off:+.1f} cp)."
    elif tag == "unrealistic_blunder":
        guardrail = _clamp(guardrail - 25.0, 135.0, 260.0)
        temp_off = _clamp(temp_off - 3.0, -25.0, 35.0)
        msg = f"Feedback applied: blunder guardrail tightened to {guardrail:.0f} cp."
    else:
        msg = f"Feedback '{tag}' recorded."

    out["temp_offset_cp"] = round(temp_off, 2)
    out["guardrail_cp"] = round(guardrail, 1)
    out["inaccuracy_nudge"] = round(inacc_nudge, 3)

    hist = list(out.get("match_history", []))
    hist.append({
        "timestamp_utc": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M"),
        "mode": "clone",
        "result": "*",
        "bot_moves": 0,
        "bot_acpl": None,
        "target_acpl": None,
        "inaccuracies": 0,
        "mistakes": 0,
        "blunders": 0,
        "feedback": tag,
    })
    out["match_history"] = hist[-30:]
    return out, msg
