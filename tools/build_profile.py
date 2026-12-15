#!/usr/bin/env python3
"""
build_profile.py - Build your personal opening book (TSV) and style profile (JSON) from PGNs.

Example:
    python tools/build_profile.py --pgn data/my_games.pgn --targets old_user1 old_user2
    python tools/build_profile.py --pgn data/my_games.pgn --targets old_user1 --stockfish C:/tools/stockfish.exe
"""

import argparse
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

_TOOLS_DIR = str(Path(__file__).resolve().parent)
if _TOOLS_DIR not in sys.path:
    sys.path.insert(0, _TOOLS_DIR)

from chess_db import PROFILE_SCHEMA_VERSION, _confidence_entry, clamp, four_field_fen
from profile_history import record_profile_snapshot

try:
    import chess
    import chess.engine
    import chess.pgn
except ImportError:
    print(
        "ERROR: python-chess is required. Install it with:\n"
        "  python -m pip install python-chess",
        file=sys.stderr,
    )
    sys.exit(1)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Analyze your PGN games to generate data/opening_book.tsv and data/style_profile.json."
    )
    parser.add_argument("--pgn", default="data/my_games.pgn", help="Input PGN file path.")
    parser.add_argument(
        "--targets",
        nargs="+",
        required=True,
        help="Your username(s) in the PGN White/Black headers.",
    )
    parser.add_argument("--player-name", default=None, help="Display name for your bot.")
    parser.add_argument("--book-out", default="data/opening_book.tsv", help="Output opening book TSV.")
    parser.add_argument("--style-out", default="data/style_profile.json", help="Output style profile JSON.")
    parser.add_argument("--book-max-ply", type=int, default=24, help="Max half-moves for opening book.")
    parser.add_argument("--min-book-count", type=int, default=1, help="Minimum move occurrences to include in book.")
    parser.add_argument("--stockfish", default=None, help="Optional path to Stockfish binary for ACPL calibration.")
    parser.add_argument("--sf-depth", type=int, default=10, help="Stockfish depth for ACPL analysis.")
    parser.add_argument("--eval-positions", type=int, default=200, help="Max middlegame positions to analyze with Stockfish.")
    args = parser.parse_args()

    pgn_path = Path(args.pgn)
    if not pgn_path.exists():
        print(f"ERROR: PGN file not found: {pgn_path}", file=sys.stderr)
        return 1

    targets_lower = {t.lower() for t in args.targets}
    player_name = args.player_name or args.targets[0]

    book_counts: dict[str, Counter[str]] = defaultdict(Counter)

    # Style counters
    games_analyzed = 0
    player_sides_count = 0
    total_my_moves = 0
    ratings: list[int] = []

    castled_games = 0
    kingside_castles = 0
    queenside_castles = 0
    castle_ply_sum = 0

    queen_trade_opportunities = 0
    queen_trades_taken = 0
    captures_count = 0
    checks_count = 0
    flank_pawn_pushes = 0
    pawn_pushes = 0

    knights_traded = 0
    bishops_traded = 0

    sf_sample_positions: list[tuple[chess.Board, chess.Move]] = []

    with pgn_path.open("r", encoding="utf-8", errors="replace") as f:
        while True:
            game = chess.pgn.read_game(f)
            if game is None:
                break

            w = game.headers.get("White", "").lower()
            b = game.headers.get("Black", "").lower()
            matched_colors: list[chess.Color] = []
            if w in targets_lower:
                matched_colors.append(chess.WHITE)
                r_str = game.headers.get("WhiteElo", "")
                if r_str.isdigit():
                    ratings.append(int(r_str))
            if b in targets_lower:
                matched_colors.append(chess.BLACK)
                r_str = game.headers.get("BlackElo", "")
                if r_str.isdigit():
                    ratings.append(int(r_str))
            if not matched_colors:
                continue

            games_analyzed += 1
            player_sides_count += len(matched_colors)
            board = game.board()
            ply = 0
            game_castled = {chess.WHITE: False, chess.BLACK: False}

            for move in game.mainline_moves():
                if board.turn in matched_colors:
                    total_my_moves += 1

                    # 1. Opening book
                    if ply < args.book_max_ply:
                        fen4 = four_field_fen(board)
                        book_counts[fen4][move.uci()] += 1

                    # 2. Castling habits
                    if board.is_castling(move) and not game_castled[board.turn]:
                        game_castled[board.turn] = True
                        castled_games += 1
                        castle_ply_sum += ply
                        if board.is_kingside_castling(move):
                            kingside_castles += 1
                        else:
                            queenside_castles += 1

                    # 3. Queen trade tendency
                    both_queens = bool(board.pieces(chess.QUEEN, chess.WHITE) and board.pieces(chess.QUEEN, chess.BLACK))
                    if both_queens:
                        queen_caps = [
                            m for m in board.legal_moves
                            if board.is_capture(m) and board.piece_type_at(m.to_square) == chess.QUEEN
                        ]
                        if queen_caps:
                            queen_trade_opportunities += 1
                            if move in queen_caps:
                                queen_trades_taken += 1

                    # 4. Captures, piece preference, pawn advances, checks
                    piece = board.piece_at(move.from_square)
                    if board.is_capture(move):
                        captures_count += 1
                        cap_pt = board.piece_type_at(move.to_square)
                        if piece and ply <= 36:
                            if piece.piece_type == chess.KNIGHT and cap_pt in (chess.KNIGHT, chess.BISHOP):
                                knights_traded += 1
                            elif piece.piece_type == chess.BISHOP and cap_pt in (chess.KNIGHT, chess.BISHOP):
                                bishops_traded += 1

                    if piece and piece.piece_type == chess.PAWN and not board.is_capture(move):
                        pawn_pushes += 1
                        file_idx = chess.square_file(move.to_square)
                        if file_idx in (0, 1, 6, 7) and ply >= 12:
                            flank_pawn_pushes += 1

                    if board.gives_check(move):
                        checks_count += 1

                    # Save middlegame sample for optional Stockfish ACPL analysis
                    if 14 <= ply <= 60 and len(sf_sample_positions) < args.eval_positions * 3:
                        sf_sample_positions.append((board.copy(stack=False), move))

                board.push(move)
                ply += 1

    if games_analyzed == 0:
        print("ERROR: No games matched your target username(s) in the PGN.", file=sys.stderr)
        return 1

    # Write opening_book.tsv
    book_out = Path(args.book_out)
    book_out.parent.mkdir(parents=True, exist_ok=True)
    book_lines = ["# fen4\tuci_move\tcount"]
    total_book_entries = 0
    for fen4, counter in book_counts.items():
        for uci, cnt in counter.most_common():
            if cnt >= args.min_book_count:
                book_lines.append(f"{fen4}\t{uci}\t{cnt}")
                total_book_entries += 1
    book_out.write_text("\n".join(book_lines) + "\n", encoding="utf-8")

    # Compute style metrics relative to baseline human averages
    capture_rate = captures_count / max(1, total_my_moves)       # baseline ~0.20
    check_rate = checks_count / max(1, total_my_moves)           # baseline ~0.07
    flank_rate = flank_pawn_pushes / max(1, total_my_moves)      # baseline ~0.04
    castle_rate = castled_games / max(1, player_sides_count)         # baseline ~0.70
    q_trade_rate = queen_trades_taken / max(1, queen_trade_opportunities)  # baseline ~0.55

    # Map stats to evaluation multipliers
    aggression = clamp(1.0 + (check_rate - 0.07) * 5.0 + (flank_rate - 0.04) * 6.0, 0.70, 1.50)
    trade_bias = clamp((0.55 - q_trade_rate) * 40.0, -25.0, 25.0) if queen_trade_opportunities >= 5 else 0.0
    castling_bonus = clamp(0.85 + castle_rate * 0.45, 0.70, 1.35)
    pawn_advance = clamp(0.95 + (pawn_pushes / max(1, total_my_moves) - 0.22) * 2.0, 0.80, 1.30)

    # If you trade bishops away less often than knights, prefer bishops slightly (and vice versa)
    minor_diff = (knights_traded - bishops_traded) / max(10, knights_traded + bishops_traded)
    bishop_bias = clamp(1.0 + minor_diff * 0.12, 0.92, 1.08)
    knight_bias = clamp(1.0 - minor_diff * 0.12, 0.92, 1.08)

    # Optional Stockfish ACPL calibration
    estimated_acpl = 0.0
    if args.stockfish and sf_sample_positions:
        sf_path = Path(args.stockfish)
        if sf_path.exists():
            print(f"[INFO] Running Stockfish ACPL calibration on up to {args.eval_positions} positions...")
            step = max(1, len(sf_sample_positions) // args.eval_positions)
            sampled = sf_sample_positions[::step][: args.eval_positions]
            losses: list[float] = []
            try:
                with chess.engine.SimpleEngine.popen_uci(str(sf_path)) as sf:
                    for b_pos, my_mv in sampled:
                        info_best = sf.analyse(b_pos, chess.engine.Limit(depth=args.sf_depth))
                        best_cp = info_best["score"].pov(b_pos.turn).score(mate_score=10000)
                        b_after = b_pos.copy(stack=False)
                        b_after.push(my_mv)
                        info_mine = sf.analyse(b_after, chess.engine.Limit(depth=max(1, args.sf_depth - 1)))
                        mine_cp = -info_mine["score"].pov(b_after.turn).score(mate_score=10000)
                        if best_cp is not None and mine_cp is not None:
                            losses.append(max(0.0, min(600.0, float(best_cp - mine_cp))))
                if losses:
                    estimated_acpl = sum(losses) / len(losses)
            except Exception as e:
                print(f"[WARN] Stockfish calibration failed: {e}", file=sys.stderr)

    avg_rating = sum(ratings) / len(ratings) if ratings else 1200.0
    if estimated_acpl > 0.0:
        temperature = clamp(estimated_acpl * 0.65, 10.0, 90.0)
        depth_cap = 4 if estimated_acpl > 85 else (5 if estimated_acpl > 50 else 6)
    else:
        # Fallback estimate from average Chess.com rating
        estimated_acpl = clamp(140.0 - avg_rating * 0.055, 25.0, 110.0)
        temperature = clamp(estimated_acpl * 0.60, 12.0, 80.0)
        depth_cap = 4 if avg_rating < 1000 else (5 if avg_rating < 1500 else 6)

    profile = {
        "schema_version": PROFILE_SCHEMA_VERSION,
        "player_name": player_name,
        "games_analyzed": games_analyzed,
        "total_moves_analyzed": total_my_moves,
        "avg_rating": round(avg_rating, 1),
        "estimated_acpl": round(estimated_acpl, 1),
        "aggression": round(aggression, 3),
        "trade_bias": round(trade_bias, 2),
        "knight_bias": round(knight_bias, 3),
        "bishop_bias": round(bishop_bias, 3),
        "castling_bonus": round(castling_bonus, 3),
        "pawn_advance": round(pawn_advance, 3),
        "temperature": round(temperature, 1),
        "search_depth_cap": depth_cap,
        "multipv_candidates": 4,
        "book_max_ply": args.book_max_ply,
        "stats": {
            "capture_rate": round(capture_rate, 3),
            "check_rate": round(check_rate, 3),
            "castle_rate": round(castle_rate, 3),
            "kingside_castles": kingside_castles,
            "queenside_castles": queenside_castles,
            "queen_trade_rate": round(q_trade_rate, 3) if queen_trade_opportunities else None,
        },
        "traits_confidence": {
            "aggression": _confidence_entry(round(aggression, 3), total_my_moves, 500),
            "trade_bias": _confidence_entry(round(trade_bias, 2), queen_trade_opportunities, 50),
            "castling_bonus": _confidence_entry(round(castling_bonus, 3), player_sides_count, 50),
            "minor_piece_bias": _confidence_entry(round(knight_bias - bishop_bias, 3), knights_traded + bishops_traded, 100),
            "rating_estimate": _confidence_entry(round(avg_rating, 1), len(ratings), 50),
        },
    }

    style_out = Path(args.style_out)
    style_out.parent.mkdir(parents=True, exist_ok=True)
    style_out.write_text(json.dumps(profile, indent=2) + "\n", encoding="utf-8")
    record_profile_snapshot(profile, style_out.parent / "profile_history", reason="build_profile_cli", book_entries=total_book_entries)

    print(f"[DONE] Analyzed {games_analyzed} games ({total_my_moves} moves) for '{player_name}'")
    print(f"       Opening book: {len(book_counts)} positions, {total_book_entries} move entries -> {book_out}")
    print(f"       Style profile -> {style_out}")
    print(json.dumps(profile, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
