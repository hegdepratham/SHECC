#!/usr/bin/env python3
"""
chess_db.py - Persistent incremental game database, duplicate-free PGN ingestion,
weighted player profiling, Chess.com live sync, opening book & style exporter.
"""

import gzip
import hashlib
import io
import json
import time
import urllib.request
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

import chess
import chess.pgn

USER_AGENT = "chess_clone/1.0 (personal chess style bot)"

DEFAULT_ACCOUNTS = [
    "Hegdeptm",
    "hptm9",
    "yourancestor9th",
    "payptm",
    "wemetbychance_hi",
]

# Your accounts get 3x weight; wemetbychance_hi gets 1x weight (less influence than you)
DEFAULT_WEIGHTS = {
    "hegdeptm": 3,
    "hptm9": 3,
    "yourancestor9th": 3,
    "payptm": 3,
    "wemetbychance_hi": 1,
}


def four_field_fen(board: chess.Board) -> str:
    parts = board.fen(en_passant="fen").split(" ")
    return " ".join(parts[:4])


def clamp(val: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, val))


def _game_dedup_key(game: chess.pgn.Game) -> str:
    link = game.headers.get("Link", "").strip()
    if link:
        return f"link:{link}"
    site = game.headers.get("Site", "").strip()
    if site.startswith("https://www.chess.com/"):
        return f"link:{site}"
    w = game.headers.get("White", "?").strip().lower()
    b = game.headers.get("Black", "?").strip().lower()
    d = game.headers.get("UTCDate", game.headers.get("Date", "?")).strip()
    t = game.headers.get("UTCTime", "").strip()
    moves_str = " ".join(m.uci() for m in game.mainline_moves())
    sig = f"{d}|{t}|{w}|{b}|{moves_str}"
    return "local:" + hashlib.sha1(sig.encode("utf-8")).hexdigest()


class ChessProfileDB:
    def __init__(self, player_name: str = "ptm") -> None:
        self.player_name = player_name
        self.targets: list[str] = list(DEFAULT_ACCOUNTS)
        self.sync_accounts: list[str] = list(DEFAULT_ACCOUNTS)
        self.player_weights: dict[str, int] = dict(DEFAULT_WEIGHTS)
        self.book_max_ply = 24

        self.seen_keys: set[str] = set()
        self.completed_archives: set[str] = set()
        self.book_counts: dict[str, Counter[str]] = defaultdict(Counter)

        self.games_analyzed = 0
        self.weighted_sides = 0
        self.weighted_moves = 0
        self.rating_sum = 0
        self.rating_weight_sum = 0

        self.castled_games = 0
        self.kingside_castles = 0
        self.queenside_castles = 0
        self.queen_trade_opportunities = 0
        self.queen_trades_taken = 0
        self.captures_count = 0
        self.checks_count = 0
        self.flank_pawn_pushes = 0
        self.pawn_pushes = 0
        self.knights_traded = 0
        self.bishops_traded = 0

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "player_name": self.player_name,
            "targets": self.targets,
            "sync_accounts": self.sync_accounts,
            "player_weights": self.player_weights,
            "book_max_ply": self.book_max_ply,
            "seen_keys": sorted(self.seen_keys),
            "completed_archives": sorted(self.completed_archives),
            "book_counts": {fen: dict(cnt) for fen, cnt in self.book_counts.items()},
            "games_analyzed": self.games_analyzed,
            "weighted_sides": self.weighted_sides,
            "weighted_moves": self.weighted_moves,
            "rating_sum": self.rating_sum,
            "rating_weight_sum": self.rating_weight_sum,
            "castled_games": self.castled_games,
            "kingside_castles": self.kingside_castles,
            "queenside_castles": self.queenside_castles,
            "queen_trade_opportunities": self.queen_trade_opportunities,
            "queen_trades_taken": self.queen_trades_taken,
            "captures_count": self.captures_count,
            "checks_count": self.checks_count,
            "flank_pawn_pushes": self.flank_pawn_pushes,
            "pawn_pushes": self.pawn_pushes,
            "knights_traded": self.knights_traded,
            "bishops_traded": self.bishops_traded,
        }
        raw = json.dumps(payload, separators=(",", ":")).encode("utf-8")
        path.write_bytes(gzip.compress(raw))

    @classmethod
    def load(cls, path: Path) -> "ChessProfileDB":
        raw = gzip.decompress(path.read_bytes()).decode("utf-8")
        d = json.loads(raw)
        db = cls(player_name=d.get("player_name", "ptm"))
        db.targets = d.get("targets", list(DEFAULT_ACCOUNTS))
        db.sync_accounts = d.get("sync_accounts", list(DEFAULT_ACCOUNTS))
        db.player_weights = d.get("player_weights", dict(DEFAULT_WEIGHTS))
        db.book_max_ply = int(d.get("book_max_ply", 24))
        db.seen_keys = set(d.get("seen_keys", []))
        db.completed_archives = set(d.get("completed_archives", []))
        db.book_counts = defaultdict(Counter)
        for fen, mdict in d.get("book_counts", {}).items():
            db.book_counts[fen] = Counter(mdict)

        for field in (
            "games_analyzed", "weighted_sides", "weighted_moves",
            "rating_sum", "rating_weight_sum", "castled_games",
            "kingside_castles", "queenside_castles",
            "queen_trade_opportunities", "queen_trades_taken",
            "captures_count", "checks_count", "flank_pawn_pushes",
            "pawn_pushes", "knights_traded", "bishops_traded",
        ):
            setattr(db, field, int(d.get(field, 0)))
        return db

    def ingest_game(self, game: chess.pgn.Game, force_colors: list[chess.Color] | None = None) -> bool:
        """Ingest a single python-chess Game if not already seen. Returns True if newly added."""
        key = _game_dedup_key(game)
        if key in self.seen_keys:
            return False

        color_weights: dict[chess.Color, int] = {}
        if force_colors is not None:
            for c in force_colors:
                color_weights[c] = 3  # Local human games count at full primary weight
        else:
            targets_lower = {t.lower() for t in self.targets}
            w = game.headers.get("White", "").strip().lower()
            b = game.headers.get("Black", "").strip().lower()
            if w in targets_lower:
                wt = max(1, int(self.player_weights.get(w, 2)))
                color_weights[chess.WHITE] = wt
                r_str = game.headers.get("WhiteElo", "")
                if r_str.isdigit():
                    self.rating_sum += int(r_str) * wt
                    self.rating_weight_sum += wt
            if b in targets_lower:
                wt = max(1, int(self.player_weights.get(b, 2)))
                color_weights[chess.BLACK] = wt
                r_str = game.headers.get("BlackElo", "")
                if r_str.isdigit():
                    self.rating_sum += int(r_str) * wt
                    self.rating_weight_sum += wt

        if not color_weights:
            return False

        self.seen_keys.add(key)
        self.games_analyzed += 1
        for wt in color_weights.values():
            self.weighted_sides += wt

        board = game.board()
        ply = 0
        game_castled = {chess.WHITE: False, chess.BLACK: False}

        for move in game.mainline_moves():
            wt = color_weights.get(board.turn, 0)
            if wt > 0:
                self.weighted_moves += wt

                if ply < self.book_max_ply:
                    fen4 = four_field_fen(board)
                    self.book_counts[fen4][move.uci()] += wt

                if board.is_castling(move) and not game_castled[board.turn]:
                    game_castled[board.turn] = True
                    self.castled_games += wt
                    if board.is_kingside_castling(move):
                        self.kingside_castles += wt
                    else:
                        self.queenside_castles += wt

                both_queens = bool(board.pieces(chess.QUEEN, chess.WHITE) and board.pieces(chess.QUEEN, chess.BLACK))
                if both_queens:
                    queen_caps = [
                        m for m in board.legal_moves
                        if board.is_capture(m) and board.piece_type_at(m.to_square) == chess.QUEEN
                    ]
                    if queen_caps:
                        self.queen_trade_opportunities += wt
                        if move in queen_caps:
                            self.queen_trades_taken += wt

                piece = board.piece_at(move.from_square)
                if board.is_capture(move):
                    self.captures_count += wt
                    cap_pt = board.piece_type_at(move.to_square)
                    if piece and ply <= 36:
                        if piece.piece_type == chess.KNIGHT and cap_pt in (chess.KNIGHT, chess.BISHOP):
                            self.knights_traded += wt
                        elif piece.piece_type == chess.BISHOP and cap_pt in (chess.KNIGHT, chess.BISHOP):
                            self.bishops_traded += wt

                if piece and piece.piece_type == chess.PAWN and not board.is_capture(move):
                    self.pawn_pushes += wt
                    if chess.square_file(move.to_square) in (0, 1, 6, 7) and ply >= 12:
                        self.flank_pawn_pushes += wt

                if board.gives_check(move):
                    self.checks_count += wt

            board.push(move)
            ply += 1

        return True

    def ingest_pgn_text(self, pgn_text: str) -> int:
        stream = io.StringIO(pgn_text)
        added = 0
        while True:
            game = chess.pgn.read_game(stream)
            if game is None:
                break
            if self.ingest_game(game):
                added += 1
        return added

    def build_style_dict(self) -> dict:
        moves = max(1, self.weighted_moves)
        sides = max(1, self.weighted_sides)

        capture_rate = self.captures_count / moves
        check_rate = self.checks_count / moves
        flank_rate = self.flank_pawn_pushes / moves
        castle_rate = self.castled_games / sides
        q_trade_rate = self.queen_trades_taken / max(1, self.queen_trade_opportunities)

        aggression = clamp(1.0 + (check_rate - 0.07) * 5.0 + (flank_rate - 0.04) * 6.0, 0.70, 1.50)
        trade_bias = clamp((0.55 - q_trade_rate) * 40.0, -25.0, 25.0) if self.queen_trade_opportunities >= 5 else 0.0
        castling_bonus = clamp(0.85 + castle_rate * 0.45, 0.70, 1.35)
        pawn_advance = clamp(0.95 + (self.pawn_pushes / moves - 0.22) * 2.0, 0.80, 1.30)

        minor_diff = (self.knights_traded - self.bishops_traded) / max(10, self.knights_traded + self.bishops_traded)
        bishop_bias = clamp(1.0 + minor_diff * 0.12, 0.92, 1.08)
        knight_bias = clamp(1.0 - minor_diff * 0.12, 0.92, 1.08)

        avg_rating = (self.rating_sum / self.rating_weight_sum) if self.rating_weight_sum else 1200.0
        estimated_acpl = clamp(140.0 - avg_rating * 0.055, 25.0, 110.0)
        temperature = clamp(estimated_acpl * 0.58, 12.0, 75.0)
        depth_cap = 4 if avg_rating < 1000 else (5 if avg_rating < 1500 else 6)

        return {
            "player_name": self.player_name,
            "games_analyzed": self.games_analyzed,
            "weighted_moves_analyzed": self.weighted_moves,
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
            "book_max_ply": self.book_max_ply,
            "weights": self.player_weights,
            "stats": {
                "capture_rate": round(capture_rate, 3),
                "check_rate": round(check_rate, 3),
                "castle_rate": round(castle_rate, 3),
                "q_trade_rate": round(q_trade_rate, 3) if self.queen_trade_opportunities else None,
            },
        }

    def export_files(self, book_out: Path, style_out: Path, min_book_count: int = 1) -> tuple[int, dict]:
        book_out.parent.mkdir(parents=True, exist_ok=True)
        lines = ["# fen4\tuci_move\tcount"]
        entries = 0
        for fen4, counter in self.book_counts.items():
            for uci, cnt in counter.most_common():
                if cnt >= min_book_count:
                    lines.append(f"{fen4}\t{uci}\t{cnt}")
                    entries += 1
        book_out.write_text("\n".join(lines) + "\n", encoding="utf-8")

        style = self.build_style_dict()
        style_out.parent.mkdir(parents=True, exist_ok=True)
        style_out.write_text(json.dumps(style, indent=2) + "\n", encoding="utf-8")
        return entries, style

    def sync_chesscom(self, append_pgn_path: Path | None = None, delay: float = 0.1) -> tuple[int, int]:
        now_ym = datetime.now(timezone.utc).strftime("%Y/%m")
        new_pgns: list[str] = []
        new_added = 0

        for username in self.sync_accounts:
            u_clean = username.strip()
            if not u_clean:
                continue
            if u_clean.lower() not in {t.lower() for t in self.targets}:
                self.targets.append(u_clean)
                self.player_weights.setdefault(u_clean.lower(), 2)

            archives_url = f"https://api.chess.com/pub/player/{u_clean.lower()}/games/archives"
            try:
                req = urllib.request.Request(archives_url, headers={"User-Agent": USER_AGENT})
                with urllib.request.urlopen(req, timeout=15) as resp:
                    archives = json.loads(resp.read().decode("utf-8")).get("archives", [])
            except Exception:
                continue

            for month_url in archives:
                if month_url in self.completed_archives:
                    continue

                try:
                    req = urllib.request.Request(month_url, headers={"User-Agent": USER_AGENT})
                    with urllib.request.urlopen(req, timeout=20) as resp:
                        games = json.loads(resp.read().decode("utf-8")).get("games", [])
                except Exception:
                    continue

                for g in games:
                    if g.get("rules") != "chess":
                        continue
                    url = g.get("url", "").strip()
                    if url and f"link:{url}" in self.seen_keys:
                        continue
                    pgn_str = g.get("pgn", "").strip()
                    if not pgn_str:
                        continue
                    added = self.ingest_pgn_text(pgn_str)
                    if added > 0:
                        new_added += added
                        new_pgns.append(pgn_str)

                parts = month_url.rstrip("/").split("/")
                if len(parts) >= 2:
                    ym = f"{parts[-2]}/{parts[-1]}"
                    if ym < now_ym:
                        self.completed_archives.add(month_url)

                time.sleep(delay)

        if new_pgns and append_pgn_path is not None:
            append_pgn_path.parent.mkdir(parents=True, exist_ok=True)
            with append_pgn_path.open("a", encoding="utf-8") as f:
                f.write("\n\n".join(new_pgns) + "\n\n")

        return new_added, self.games_analyzed
