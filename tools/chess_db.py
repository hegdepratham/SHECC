#!/usr/bin/env python3
"""
chess_db.py - Persistent incremental game database with provenance tracking,
schema versioning (v2), duplicate-free PGN ingestion, weighted player profiling,
confidence metrics, Chess.com live sync, and opening book / style export.
"""

import gzip
import hashlib
import io
import json
import sys
import time
import urllib.request
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

import chess
import chess.pgn

_TOOLS_DIR = str(Path(__file__).resolve().parent)
if _TOOLS_DIR not in sys.path:
    sys.path.insert(0, _TOOLS_DIR)

from context_model import classify_clock_bucket, parse_clk_seconds

USER_AGENT = "chess_clone/1.0 (personal chess style bot)"
DB_SCHEMA_VERSION = 2
PROFILE_SCHEMA_VERSION = 2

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


@dataclass
class IngestionReport:
    games_read: int = 0
    newly_added: int = 0
    duplicates_skipped: int = 0
    unmatched_skipped: int = 0
    parse_errors: int = 0


def four_field_fen(board: chess.Board) -> str:
    parts = board.fen(en_passant="fen").split(" ")
    return " ".join(parts[:4])


def clamp(val: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, val))


def _confidence_entry(value: float | None, sample_count: int, full_samples: int) -> dict:
    score = round(min(1.0, sample_count / max(1, full_samples)), 3)
    if sample_count == 0:
        level = "none"
    elif score >= 0.75:
        level = "high"
    elif score >= 0.30:
        level = "medium"
    else:
        level = "low"
    return {
        "value": value,
        "sample_count": sample_count,
        "confidence": score,
        "confidence_level": level,
    }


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


def _empty_bucket() -> dict:
    return {
        "games_analyzed": 0,
        "raw_moves": 0,
        "weighted_sides": 0,
        "weighted_moves": 0,
        "rating_sum": 0,
        "rating_weight_sum": 0,
        "rating_samples": 0,
        "castled_games": 0,
        "castle_samples": 0,
        "kingside_castles": 0,
        "queenside_castles": 0,
        "queen_trade_opportunities": 0,
        "queen_trade_samples": 0,
        "queen_trades_taken": 0,
        "captures_count": 0,
        "checks_count": 0,
        "flank_pawn_pushes": 0,
        "pawn_pushes": 0,
        "knights_traded": 0,
        "bishops_traded": 0,
        "minor_trade_samples": 0,
        "clock_normal_moves": 0,
        "clock_low_moves": 0,
        "clock_scramble_moves": 0,
        "low_time_captures": 0,
    }


class ChessProfileDB:
    def __init__(self, player_name: str = "ptm") -> None:
        self.schema_version = DB_SCHEMA_VERSION
        self.player_name = player_name
        self.targets: list[str] = list(DEFAULT_ACCOUNTS)
        self.sync_accounts: list[str] = list(DEFAULT_ACCOUNTS)
        self.player_weights: dict[str, int] = dict(DEFAULT_WEIGHTS)
        self.book_max_ply = 24

        self.seen_keys: set[str] = set()
        self.completed_archives: set[str] = set()
        self.game_records: dict[str, dict] = {}

        # Keep historical games strictly separate from local self-play against SHECC
        self.book_counts: dict[str, Counter[str]] = defaultdict(Counter)
        self.local_book_counts: dict[str, Counter[str]] = defaultdict(Counter)
        self.hist: dict[str, int] = _empty_bucket()
        self.local: dict[str, int] = _empty_bucket()

    # Backwards-compatible properties (read from historical stats)
    @property
    def games_analyzed(self) -> int:
        return self.hist["games_analyzed"]

    @property
    def local_games_analyzed(self) -> int:
        return self.local["games_analyzed"]

    @property
    def weighted_moves(self) -> int:
        return self.hist["weighted_moves"]

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "schema_version": DB_SCHEMA_VERSION,
            "player_name": self.player_name,
            "targets": self.targets,
            "sync_accounts": self.sync_accounts,
            "player_weights": self.player_weights,
            "book_max_ply": self.book_max_ply,
            "seen_keys": sorted(self.seen_keys),
            "completed_archives": sorted(self.completed_archives),
            "game_records": self.game_records,
            "book_counts": {fen: dict(cnt) for fen, cnt in self.book_counts.items()},
            "local_book_counts": {fen: dict(cnt) for fen, cnt in self.local_book_counts.items()},
            "historical": self.hist,
            "local": self.local,
        }
        raw = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
        path.write_bytes(gzip.compress(raw))

    @classmethod
    def load(cls, path: Path) -> "ChessProfileDB":
        raw = gzip.decompress(path.read_bytes()).decode("utf-8")
        d = json.loads(raw)
        version = int(d.get("schema_version", 1))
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

        if version >= 2 and "historical" in d:
            db.game_records = d.get("game_records", {})
            db.local_book_counts = defaultdict(Counter)
            for fen, mdict in d.get("local_book_counts", {}).items():
                db.local_book_counts[fen] = Counter(mdict)
            for k, v in d.get("historical", {}).items():
                if k in db.hist:
                    db.hist[k] = int(v)
            for k, v in d.get("local", {}).items():
                if k in db.local:
                    db.local[k] = int(v)
        else:
            # Migrate v1 flat schema into v2 historical bucket cleanly
            for k in (
                "games_analyzed", "weighted_sides", "weighted_moves",
                "rating_sum", "rating_weight_sum", "castled_games",
                "kingside_castles", "queenside_castles",
                "queen_trade_opportunities", "queen_trades_taken",
                "captures_count", "checks_count", "flank_pawn_pushes",
                "pawn_pushes", "knights_traded", "bishops_traded",
            ):
                db.hist[k] = int(d.get(k, 0))
            # Backfill approximate unweighted sample counts when migrating v1
            db.hist["raw_moves"] = db.hist["weighted_moves"]
            db.hist["castle_samples"] = db.hist["games_analyzed"]
            db.hist["rating_samples"] = db.hist["games_analyzed"]
            db.hist["queen_trade_samples"] = db.hist["queen_trade_opportunities"]
            db.hist["minor_trade_samples"] = db.hist["knights_traded"] + db.hist["bishops_traded"]
        return db

    def ingest_game(
        self,
        game: chess.pgn.Game,
        force_colors: list[chess.Color] | None = None,
        source: str = "historical",
    ) -> bool:
        """
        Ingest a single python-chess Game if not already seen.
        source="historical" (Chess.com / PGN) vs source="shecc_local" (played against SHECC).
        """
        key = _game_dedup_key(game)
        if key in self.seen_keys:
            return False

        is_local = (source == "shecc_local")
        bucket = self.local if is_local else self.hist
        book_map = self.local_book_counts if is_local else self.book_counts

        color_weights: dict[chess.Color, int] = {}
        rating_entries: list[tuple[int, int]] = []

        if force_colors is not None:
            for c in force_colors:
                color_weights[c] = 3
        else:
            targets_lower = {t.lower() for t in self.targets}
            w = game.headers.get("White", "").strip().lower()
            b = game.headers.get("Black", "").strip().lower()
            if w in targets_lower:
                wt = max(1, int(self.player_weights.get(w, 2)))
                color_weights[chess.WHITE] = wt
                r_str = game.headers.get("WhiteElo", "")
                if r_str.isdigit():
                    rating_entries.append((int(r_str), wt))
            if b in targets_lower:
                wt = max(1, int(self.player_weights.get(b, 2)))
                color_weights[chess.BLACK] = wt
                r_str = game.headers.get("BlackElo", "")
                if r_str.isdigit():
                    rating_entries.append((int(r_str), wt))

        if not color_weights:
            return False

        self.seen_keys.add(key)
        bucket["games_analyzed"] += 1
        bucket["castle_samples"] += len(color_weights)
        for wt in color_weights.values():
            bucket["weighted_sides"] += wt
        for r_val, wt in rating_entries:
            bucket["rating_sum"] += r_val * wt
            bucket["rating_weight_sum"] += wt
            bucket["rating_samples"] += 1

        board = game.board()
        ply = 0
        game_castled = {chess.WHITE: False, chess.BLACK: False}

        for node in game.mainline():
            move = node.move
            wt = color_weights.get(board.turn, 0)
            if wt > 0:
                bucket["raw_moves"] += 1
                bucket["weighted_moves"] += wt

                clk_sec = parse_clk_seconds(getattr(node, "comment", ""))
                clk_b = classify_clock_bucket(clk_sec)
                if clk_b == "normal":
                    bucket["clock_normal_moves"] += 1
                elif clk_b == "low_time":
                    bucket["clock_low_moves"] += 1
                    if board.is_capture(move):
                        bucket["low_time_captures"] += 1
                elif clk_b == "scramble":
                    bucket["clock_scramble_moves"] += 1
                    if board.is_capture(move):
                        bucket["low_time_captures"] += 1

                if ply < self.book_max_ply:
                    fen4 = four_field_fen(board)
                    book_map[fen4][move.uci()] += wt

                if board.is_castling(move) and not game_castled[board.turn]:
                    game_castled[board.turn] = True
                    bucket["castled_games"] += wt
                    if board.is_kingside_castling(move):
                        bucket["kingside_castles"] += wt
                    else:
                        bucket["queenside_castles"] += wt

                both_queens = bool(board.pieces(chess.QUEEN, chess.WHITE) and board.pieces(chess.QUEEN, chess.BLACK))
                if both_queens:
                    queen_caps = [
                        m for m in board.legal_moves
                        if board.is_capture(m) and board.piece_type_at(m.to_square) == chess.QUEEN
                    ]
                    if queen_caps:
                        bucket["queen_trade_opportunities"] += wt
                        bucket["queen_trade_samples"] += 1
                        if move in queen_caps:
                            bucket["queen_trades_taken"] += wt

                piece = board.piece_at(move.from_square)
                if board.is_capture(move):
                    bucket["captures_count"] += wt
                    cap_pt = board.piece_type_at(move.to_square)
                    if piece and ply <= 36:
                        if piece.piece_type == chess.KNIGHT and cap_pt in (chess.KNIGHT, chess.BISHOP):
                            bucket["knights_traded"] += wt
                            bucket["minor_trade_samples"] += 1
                        elif piece.piece_type == chess.BISHOP and cap_pt in (chess.KNIGHT, chess.BISHOP):
                            bucket["bishops_traded"] += wt
                            bucket["minor_trade_samples"] += 1

                if piece and piece.piece_type == chess.PAWN and not board.is_capture(move):
                    bucket["pawn_pushes"] += wt
                    if chess.square_file(move.to_square) in (0, 1, 6, 7) and ply >= 12:
                        bucket["flank_pawn_pushes"] += wt

                if board.gives_check(move):
                    bucket["checks_count"] += wt

            board.push(move)
            ply += 1

        self.game_records[key] = {
            "source": source,
            "date": game.headers.get("UTCDate", game.headers.get("Date", "")),
            "time_control": game.headers.get("TimeControl", ""),
            "white": game.headers.get("White", ""),
            "black": game.headers.get("Black", ""),
            "result": game.headers.get("Result", "*"),
            "plies": ply,
            "user_colors": ["white" if c == chess.WHITE else "black" for c in color_weights],
        }
        return True

    def ingest_pgn_text(self, pgn_text: str, source: str = "historical") -> int:
        return self.ingest_pgn_with_report(pgn_text, source=source).newly_added

    def ingest_pgn_with_report(self, pgn_text: str, source: str = "historical") -> IngestionReport:
        stream = io.StringIO(pgn_text)
        report = IngestionReport()
        while True:
            try:
                game = chess.pgn.read_game(stream)
            except Exception:
                report.parse_errors += 1
                continue
            if game is None:
                break
            report.games_read += 1
            if game.errors:
                report.parse_errors += len(game.errors)
            key = _game_dedup_key(game)
            if key in self.seen_keys:
                report.duplicates_skipped += 1
                continue
            if self.ingest_game(game, source=source):
                report.newly_added += 1
            else:
                report.unmatched_skipped += 1
        return report

    def _combined_bucket(self, include_local: bool) -> dict:
        if not include_local:
            return dict(self.hist)
        return {k: self.hist[k] + self.local[k] for k in self.hist}

    def build_style_dict(self, include_local: bool = False) -> dict:
        b = self._combined_bucket(include_local)
        moves = max(1, b["weighted_moves"])
        sides = max(1, b["weighted_sides"])

        capture_rate = b["captures_count"] / moves
        check_rate = b["checks_count"] / moves
        flank_rate = b["flank_pawn_pushes"] / moves
        castle_rate = b["castled_games"] / sides
        q_trade_rate = b["queen_trades_taken"] / max(1, b["queen_trade_opportunities"])

        aggression = clamp(1.0 + (check_rate - 0.07) * 5.0 + (flank_rate - 0.04) * 6.0, 0.70, 1.50)
        trade_bias = clamp((0.55 - q_trade_rate) * 40.0, -25.0, 25.0) if b["queen_trade_samples"] >= 5 else 0.0
        castling_bonus = clamp(0.85 + castle_rate * 0.45, 0.70, 1.35)
        pawn_advance = clamp(0.95 + (b["pawn_pushes"] / moves - 0.22) * 2.0, 0.80, 1.30)

        minor_diff = (b["knights_traded"] - b["bishops_traded"]) / max(10, b["knights_traded"] + b["bishops_traded"])
        bishop_bias = clamp(1.0 + minor_diff * 0.12, 0.92, 1.08)
        knight_bias = clamp(1.0 - minor_diff * 0.12, 0.92, 1.08)

        avg_rating = (b["rating_sum"] / b["rating_weight_sum"]) if b["rating_weight_sum"] else 1200.0
        estimated_acpl = clamp(140.0 - avg_rating * 0.055, 25.0, 110.0)
        temperature = clamp(estimated_acpl * 0.58, 12.0, 75.0)
        depth_cap = 4 if avg_rating < 1000 else (5 if avg_rating < 1500 else 6)

        raw_moves = b["raw_moves"]
        return {
            "schema_version": PROFILE_SCHEMA_VERSION,
            "player_name": self.player_name,
            "include_local_games": include_local,
            "games_analyzed": b["games_analyzed"],
            "historical_games": self.hist["games_analyzed"],
            "local_shecc_games": self.local["games_analyzed"],
            "raw_moves_analyzed": raw_moves,
            "weighted_moves_analyzed": b["weighted_moves"],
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
                "q_trade_rate": round(q_trade_rate, 3) if b["queen_trade_samples"] else None,
            },
            "traits_confidence": {
                "aggression": _confidence_entry(round(aggression, 3), raw_moves, 500),
                "trade_bias": _confidence_entry(round(trade_bias, 2), b["queen_trade_samples"], 50),
                "castling_bonus": _confidence_entry(round(castling_bonus, 3), b["castle_samples"], 50),
                "minor_piece_bias": _confidence_entry(round(knight_bias - bishop_bias, 3), b["minor_trade_samples"], 100),
                "rating_estimate": _confidence_entry(round(avg_rating, 1), b["rating_samples"], 50),
                "low_time_capture_rate": _confidence_entry(
                    round(b["low_time_captures"] / max(1, b["clock_low_moves"] + b["clock_scramble_moves"]), 3)
                    if (b["clock_low_moves"] + b["clock_scramble_moves"]) > 0 else None,
                    b["clock_low_moves"] + b["clock_scramble_moves"],
                    30,
                ),
            },
            "clock_summary": {
                "normal_moves": b["clock_normal_moves"],
                "low_time_moves": b["clock_low_moves"],
                "scramble_moves": b["clock_scramble_moves"],
            },
        }

    def export_files(
        self,
        book_out: Path,
        style_out: Path,
        min_book_count: int = 1,
        include_local: bool = False,
    ) -> tuple[int, dict]:
        merged_book: dict[str, Counter[str]] = defaultdict(Counter)
        for fen4, cnt in self.book_counts.items():
            merged_book[fen4].update(cnt)
        if include_local:
            for fen4, cnt in self.local_book_counts.items():
                merged_book[fen4].update(cnt)

        book_out.parent.mkdir(parents=True, exist_ok=True)
        lines = ["# fen4\tuci_move\tcount"]
        entries = 0
        for fen4 in sorted(merged_book.keys()):
            counter = merged_book[fen4]
            for uci, cnt in sorted(counter.items(), key=lambda kv: (-kv[1], kv[0])):
                if cnt >= min_book_count:
                    lines.append(f"{fen4}\t{uci}\t{cnt}")
                    entries += 1
        book_out.write_text("\n".join(lines) + "\n", encoding="utf-8")

        style = self.build_style_dict(include_local=include_local)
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
                    added = self.ingest_pgn_text(pgn_str, source="chesscom")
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
