#!/usr/bin/env python3
"""
memory_explain.py - Phase 5 Historical Position Memory & Evidence-Based Explainability.

All outputs trace strictly to real parsed PGN games, real feature vectors,
real profile sample counts/confidence, and real engine evaluations.
Never fabricates historical games, counts, or reasons.
"""

import io
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path

import chess
import chess.pgn

_TOOLS_DIR = str(Path(__file__).resolve().parent)
if _TOOLS_DIR not in sys.path:
    sys.path.insert(0, _TOOLS_DIR)

from chess_db import DEFAULT_ACCOUNTS, _game_dedup_key, four_field_fen  # noqa: E402
from context_model import CONTEXT_FEATURE_NAMES, extract_context_move_features, extract_position_context  # noqa: E402
from evaluate_clone import FEATURE_NAMES, extract_move_features  # noqa: E402
from move_selector import SelectionResult  # noqa: E402


@dataclass
class HistoricalOccurrence:
    game_key: str
    date: str
    white: str
    black: str
    result: str
    time_control: str
    source_ref: str
    ply: int
    player_color: str
    move_uci: str
    move_san: str
    pawn_sig: tuple[int, int]
    piece_sig: tuple[int, ...]


def _structural_signature(board: chess.Board) -> tuple[tuple[int, int], tuple[int, ...], tuple]:
    """Compute pawn skeleton + material balance signature for fast similar-position lookup."""
    wp = int(board.pieces(chess.PAWN, chess.WHITE))
    bp = int(board.pieces(chess.PAWN, chess.BLACK))
    counts = tuple(
        len(board.pieces(pt, col))
        for col in (chess.WHITE, chess.BLACK)
        for pt in (chess.KNIGHT, chess.BISHOP, chess.ROOK, chess.QUEEN)
    )
    # Coarse bucket key groups positions with same side-to-move, queen counts, and +/-1 pawn count
    bucket_key = (
        board.turn,
        counts[3],  # W queens
        counts[7],  # B queens
        round(wp.bit_count() / 2),
        round(bp.bit_count() / 2),
    )
    return (wp, bp), counts, bucket_key


def _position_similarity(
    pawn_a: tuple[int, int],
    counts_a: tuple[int, ...],
    pawn_b: tuple[int, int],
    counts_b: tuple[int, ...],
) -> float:
    """Jaccard similarity over pawn squares combined with non-pawn material closeness (0..1)."""
    union_w = (pawn_a[0] | pawn_b[0]).bit_count()
    inter_w = (pawn_a[0] & pawn_b[0]).bit_count()
    union_b = (pawn_a[1] | pawn_b[1]).bit_count()
    inter_b = (pawn_a[1] & pawn_b[1]).bit_count()
    pawn_union = union_w + union_b
    pawn_sim = 1.0 if pawn_union == 0 else (inter_w + inter_b) / pawn_union

    diff_sum = sum(abs(a - b) for a, b in zip(counts_a, counts_b))
    mat_sim = max(0.0, 1.0 - diff_sum / 12.0)
    return round(0.65 * pawn_sim + 0.35 * mat_sim, 3)


class HistoricalMemoryIndex:
    """In-memory index of real player positions and source-game references."""

    def __init__(self) -> None:
        self.exact_map: dict[str, list[HistoricalOccurrence]] = defaultdict(list)
        self.struct_map: dict[tuple, list[HistoricalOccurrence]] = defaultdict(list)
        self.games_indexed: int = 0
        self.positions_indexed: int = 0

    def add_pgn_text(
        self,
        pgn_text: str,
        targets: list[str] | None = None,
        max_games: int | None = None,
        max_per_bucket: int = 60,
    ) -> int:
        target_set = {t.strip().lower() for t in (targets or DEFAULT_ACCOUNTS)}
        stream = io.StringIO(pgn_text)
        seen_keys: set[str] = set()
        added_games = 0

        while True:
            if max_games is not None and added_games >= max_games:
                break
            try:
                game = chess.pgn.read_game(stream)
            except Exception:
                continue
            if game is None:
                break

            key = _game_dedup_key(game)
            if key in seen_keys:
                continue
            seen_keys.add(key)

            w_name = game.headers.get("White", "?").strip()
            b_name = game.headers.get("Black", "?").strip()
            w_match = w_name.lower() in target_set
            b_match = b_name.lower() in target_set
            if not (w_match or b_match):
                continue

            date_s = game.headers.get("UTCDate", game.headers.get("Date", "?")).strip()
            res_s = game.headers.get("Result", "*").strip()
            tc_s = game.headers.get("TimeControl", "").strip()
            link_s = game.headers.get("Link", "").strip() or game.headers.get("Site", "").strip() or key

            board = game.board()
            ply = 0
            for mv in game.mainline_moves():
                is_target_turn = (board.turn == chess.WHITE and w_match) or (board.turn == chess.BLACK and b_match)
                if is_target_turn and mv in board.legal_moves:
                    fen4 = four_field_fen(board)
                    pawn_sig, counts_sig, b_key = _structural_signature(board)
                    san = board.san(mv)
                    occ = HistoricalOccurrence(
                        game_key=key,
                        date=date_s,
                        white=w_name,
                        black=b_name,
                        result=res_s,
                        time_control=tc_s,
                        source_ref=link_s,
                        ply=ply,
                        player_color="white" if board.turn == chess.WHITE else "black",
                        move_uci=mv.uci(),
                        move_san=san,
                        pawn_sig=pawn_sig,
                        piece_sig=counts_sig,
                    )
                    self.exact_map[fen4].append(occ)
                    if ply >= 10 and len(self.struct_map[b_key]) < max_per_bucket * 4:
                        self.struct_map[b_key].append(occ)
                    self.positions_indexed += 1
                board.push(mv)
                ply += 1

            added_games += 1
            self.games_indexed += 1

        return added_games

    @classmethod
    def from_pgn_path(
        cls,
        pgn_path: Path,
        targets: list[str] | None = None,
        max_games: int | None = None,
    ) -> "HistoricalMemoryIndex":
        idx = cls()
        if not pgn_path.exists():
            return idx
        text = pgn_path.read_text(encoding="utf-8", errors="ignore")
        idx.add_pgn_text(text, targets=targets, max_games=max_games)
        return idx

    def query_position(self, board: chess.Board, top_k: int = 5) -> dict:
        """Retrieve exact matching historical moves + similar positions with real source references."""
        fen4 = four_field_fen(board)
        exact_occs = self.exact_map.get(fen4, [])
        exact_count = len(exact_occs)

        move_counts = Counter(occ.move_uci for occ in exact_occs)
        san_lookup = {occ.move_uci: occ.move_san for occ in exact_occs}
        move_dist = [
            {
                "uci": uci,
                "san": san_lookup.get(uci, uci),
                "count": cnt,
                "share": round(cnt / exact_count, 3),
            }
            for uci, cnt in sorted(move_counts.items(), key=lambda kv: (-kv[1], kv[0]))
        ]

        examples: list[dict] = []
        seen_games: set[str] = set()
        for occ in sorted(exact_occs, key=lambda o: (o.date, o.game_key), reverse=True):
            if occ.game_key in seen_games:
                continue
            seen_games.add(occ.game_key)
            examples.append({
                "match_type": "exact",
                "similarity": 1.0,
                "move_uci": occ.move_uci,
                "move_san": occ.move_san,
                "white": occ.white,
                "black": occ.black,
                "player_color": occ.player_color,
                "date": occ.date,
                "result": occ.result,
                "time_control": occ.time_control,
                "ply": occ.ply,
                "source_ref": occ.source_ref,
            })
            if len(examples) >= top_k:
                break

        # Supplement with structurally similar positions if fewer than top_k exact examples
        if len(examples) < top_k:
            pawn_q, counts_q, b_key = _structural_signature(board)
            candidates = self.struct_map.get(b_key, [])
            scored: list[tuple[float, HistoricalOccurrence]] = []
            for occ in candidates:
                if occ.game_key in seen_games:
                    continue
                sim = _position_similarity(pawn_q, counts_q, occ.pawn_sig, occ.piece_sig)
                if sim >= 0.72:
                    scored.append((sim, occ))
            scored.sort(key=lambda item: (-item[0], item[1].date), reverse=False)
            for sim, occ in scored:
                if occ.game_key in seen_games:
                    continue
                seen_games.add(occ.game_key)
                examples.append({
                    "match_type": "similar",
                    "similarity": sim,
                    "move_uci": occ.move_uci,
                    "move_san": occ.move_san,
                    "white": occ.white,
                    "black": occ.black,
                    "player_color": occ.player_color,
                    "date": occ.date,
                    "result": occ.result,
                    "time_control": occ.time_control,
                    "ply": occ.ply,
                    "source_ref": occ.source_ref,
                })
                if len(examples) >= top_k:
                    break

        return {
            "fen4": fen4,
            "indexed_games": self.games_indexed,
            "exact_matches_count": exact_count,
            "move_distribution": move_dist,
            "examples": examples,
        }


def _extract_active_move_signals(
    board: chess.Board,
    move: chess.Move,
    ply: int,
    clk_seconds: float | None,
    has_book_entry: bool,
) -> list[str]:
    """Identify real boolean/numeric move & context features active on a move."""
    base_f = extract_move_features(board, [move], None)[0]
    ctx_f = extract_context_move_features(board, [move], ply, clk_seconds)[0]
    signals: list[str] = []

    if has_book_entry:
        signals.append("in_opening_repertoire")
    named_vals = list(zip(FEATURE_NAMES[1:], base_f[1:])) + list(zip(CONTEXT_FEATURE_NAMES, ctx_f))
    for fname, fval in named_vals:
        if fval >= 0.5:
            signals.append(fname)
    return signals


def explain_move_decision(
    board: chess.Board,
    ply: int,
    selection: SelectionResult,
    style_profile: dict | None = None,
    memory_index: HistoricalMemoryIndex | None = None,
    clk_seconds: float | None = None,
    top_alternatives: int = 3,
    imitate_mistakes: bool = True,
) -> dict:
    """
    Build an evidence-grounded explanation dictionary for a move decision.
    Traces purely to engine assessments, selector probabilities, style traits
    with sample counts/confidence, and real historical game records.
    """
    profile = style_profile or {}
    ctx = extract_position_context(board, ply, clk_seconds)
    mem = memory_index.query_position(board, top_k=4) if memory_index is not None else {
        "fen4": four_field_fen(board),
        "indexed_games": 0,
        "exact_matches_count": 0,
        "move_distribution": [],
        "examples": [],
    }

    chosen_mv = selection.selected_move
    chosen_uci = chosen_mv.uci()
    chosen_san = board.san(chosen_mv) if chosen_mv in board.legal_moves else chosen_uci

    cand_rows: list[dict] = []
    for c in selection.candidates[: max(1, top_alternatives + 1)]:
        san = board.san(c.move) if c.move in board.legal_moves else c.uci
        cand_rows.append({
            "uci": c.uci,
            "san": san,
            "is_chosen": (c.uci == chosen_uci),
            "combined_prob": round(c.combined_prob, 3),
            "human_prob": round(c.human_prob, 3),
            "quality_prob": round(c.quality_prob, 3),
            "book_prob": round(c.book_prob, 3),
            "engine_cp": round(c.engine_cp, 1) if c.engine_cp is not None else None,
            "cp_loss": round(c.cp_loss, 1) if c.cp_loss is not None else None,
        })

    book_share = 0.0
    for md in mem.get("move_distribution", []):
        if md["uci"] == chosen_uci:
            book_share = md["share"]
            break

    active_signals = _extract_active_move_signals(
        board, chosen_mv, ply, clk_seconds, has_book_entry=(mem["exact_matches_count"] > 0)
    )

    traits_conf = profile.get("traits_confidence", {})
    trait_evidence: list[dict] = []
    for tname in ("aggression", "trade_bias", "castling_bonus", "minor_piece_bias", "low_time_capture_rate"):
        tinfo = traits_conf.get(tname)
        if isinstance(tinfo, dict):
            trait_evidence.append({
                "trait": tname,
                "value": tinfo.get("value"),
                "sample_count": int(tinfo.get("sample_count", 0)),
                "confidence": float(tinfo.get("confidence", 0.0)),
                "confidence_level": tinfo.get("confidence_level", "none"),
            })

    exact_cnt = int(mem.get("exact_matches_count", 0))
    games_analyzed = int(profile.get("games_analyzed", 0))
    uncertainty_notes: list[str] = []
    if exact_cnt == 0:
        uncertainty_notes.append("No exact historical match in database; decision relies on style model + engine eval.")
    elif exact_cnt < 5:
        uncertainty_notes.append(f"Limited exact position sample (n={exact_cnt}); blended with engine quality.")
    if games_analyzed == 0:
        uncertainty_notes.append("No active profile sample count loaded.")
    low_conf_traits = [t["trait"] for t in trait_evidence if t["confidence_level"] in ("none", "low")]
    if low_conf_traits:
        uncertainty_notes.append("Low-sample traits: " + ", ".join(low_conf_traits))

    return {
        "chosen_move": {"uci": chosen_uci, "san": chosen_san, "book_share": book_share},
        "mode": selection.mode,
        "clone_strength": selection.clone_strength,
        "imitate_mistakes": bool(imitate_mistakes),
        "position_context": {
            "phase": ctx.phase,
            "material_diff": ctx.material_diff,
            "material_state": ctx.material_state,
            "king_shield": ctx.king_shield,
            "tactical_complexity": ctx.tactical_complexity,
            "clock_bucket": ctx.clock_bucket,
        },
        "candidates": cand_rows,
        "active_move_signals": active_signals,
        "profile_evidence": {
            "player_name": profile.get("player_name", "unknown"),
            "games_analyzed": games_analyzed,
            "schema_version": profile.get("schema_version", profile.get("style_version", 1)),
            "traits": trait_evidence,
        },
        "historical_memory": mem,
        "uncertainty": {
            "exact_position_samples": exact_cnt,
            "notes": uncertainty_notes,
        },
    }


def format_explanation_text(exp: dict) -> str:
    """Format an evidence-grounded MoveExplanation into readable UI/CLI text."""
    cm = exp["chosen_move"]
    ctx = exp["position_context"]
    pe = exp["profile_evidence"]
    mem = exp["historical_memory"]

    lines: list[str] = [
        f"Chosen Move: {cm['san']} ({cm['uci']})  |  Mode: {exp['mode']} ({exp['clone_strength']}%)  |  Imitate Mistakes: {exp['imitate_mistakes']}",
        f"Position Context: {ctx['phase']}, material {ctx['material_state']} ({ctx['material_diff']:+.1f}), king shield {ctx['king_shield']}/3, tactics={ctx['tactical_complexity']}, clock={ctx['clock_bucket']}",
        "",
        "Top Candidates (Chosen vs Alternatives):",
    ]
    for c in exp["candidates"]:
        tag = "*" if c["is_chosen"] else " "
        cp_s = f"{c['engine_cp']:+.0f}cp" if c["engine_cp"] is not None else "n/a"
        cpl_s = f"{c['cp_loss']:.0f}cp loss" if c["cp_loss"] is not None else "n/a"
        lines.append(
            f" {tag} {c['san']:<7} | match={c['combined_prob']*100:4.1f}% (style={c['human_prob']*100:4.1f}%, book={c['book_prob']*100:4.1f}%) | engine={cp_s} ({cpl_s})"
        )

    lines.append("")
    sig_txt = ", ".join(exp["active_move_signals"]) if exp["active_move_signals"] else "none"
    lines.append(f"Active Move Signals: {sig_txt}")
    lines.append(f"Profile Evidence: {pe['player_name']} (v{pe['schema_version']}, n={pe['games_analyzed']:,} games)")
    for t in pe["traits"]:
        lines.append(f"  - {t['trait']}: {t['value']} (n={t['sample_count']:,}, conf={t['confidence_level']})")

    lines.append("")
    lines.append(f"Historical Memory ({mem['indexed_games']:,} games indexed, {mem['exact_matches_count']} exact FEN matches):")
    if mem["move_distribution"]:
        dist_s = ", ".join(f"{m['san']} x{m['count']} ({m['share']*100:.0f}%)" for m in mem["move_distribution"][:4])
        lines.append(f"  Historical choices here: {dist_s}")
    if mem["examples"]:
        for ex in mem["examples"]:
            sim_tag = "exact" if ex["match_type"] == "exact" else f"sim {ex['similarity']:.2f}"
            lines.append(
                f"  - [{sim_tag}] {ex['move_san']} | {ex['white']} vs {ex['black']} ({ex['date']}, {ex['result']}) | {ex['source_ref']}"
            )
    else:
        lines.append("  No matching historical positions found in indexed games.")

    if exp["uncertainty"]["notes"]:
        lines.append("")
        lines.append("Uncertainty & Sample Notes:")
        for note in exp["uncertainty"]["notes"]:
            lines.append(f"  - {note}")

    return "\n".join(lines)
