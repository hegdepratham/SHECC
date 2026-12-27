import asyncio
import json
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import chess
import chess.pgn
from fastapi import WebSocket
from sqlalchemy import and_, or_, select
from sqlalchemy.orm import sessionmaker

from .chess_services import analyze_game_moves, compute_rated_1v1_update
from .models import Game, GameReview, User, utcnow


SUPPORTED_TIME_CONTROLS: dict[str, tuple[int, int]] = {
    "60+0": (60_000, 0),
    "180+0": (180_000, 0),
    "180+2": (180_000, 2_000),
    "600+0": (600_000, 0),
}


def _parse_time_control(tc: str) -> tuple[int, int]:
    if tc not in SUPPORTED_TIME_CONTROLS:
        raise ValueError(f"Unsupported time control: {tc}")
    return SUPPORTED_TIME_CONTROLS[tc]


def _time_control_ms(tc: str) -> int:
    return _parse_time_control(tc)[0]


class LiveMatchRoom:
    def __init__(
        self,
        match_id: str,
        mode: str,
        time_control: str,
        is_rated: bool,
        white_id: str,
        black_id: str,
        white_username: str,
        black_username: str,
        white_elo: int,
        black_elo: int,
        white_avatar: str | None,
        black_avatar: str | None,
    ) -> None:
        self.match_id = match_id
        self.mode = mode
        self.time_control = time_control
        self.is_rated = is_rated
        self.white_id = white_id
        self.black_id = black_id
        self.white_username = white_username
        self.black_username = black_username
        self.white_elo = white_elo
        self.black_elo = black_elo
        self.white_avatar = white_avatar
        self.black_avatar = black_avatar

        base_ms, inc_ms = _parse_time_control(time_control)
        self.white_ms = base_ms
        self.black_ms = base_ms
        self.increment_ms = inc_ms
        self.last_tick = time.monotonic()

        self.board = chess.Board()
        self.moves_uci: list[str] = []
        self.last_move: str | None = None
        self.status = "ongoing"
        self.result = "*"
        self.termination = "ongoing"
        self.draw_offer_by: str | None = None  # "white" | "black" | None

        self.white_elo_after: int | None = None
        self.black_elo_after: int | None = None
        self.white_accuracy: float | None = None
        self.black_accuracy: float | None = None

        self.lock = asyncio.Lock()
        self.finalized = False
        self.sockets: dict[WebSocket, str] = {}  # ws -> "white" | "black" | "spectator"

    def role_for_user(self, user_id: str) -> str:
        if user_id == self.white_id:
            return "white"
        if user_id == self.black_id:
            return "black"
        return "spectator"

    def spectator_count(self) -> int:
        return sum(1 for r in self.sockets.values() if r == "spectator")

    def live_clocks_ms(self) -> tuple[int, int]:
        if self.status != "ongoing":
            return max(0, self.white_ms), max(0, self.black_ms)
        elapsed_ms = int((time.monotonic() - self.last_tick) * 1000.0)
        if self.board.turn == chess.WHITE:
            return max(0, self.white_ms - elapsed_ms), max(0, self.black_ms)
        return max(0, self.white_ms), max(0, self.black_ms - elapsed_ms)

    def apply_elapsed_clock(self) -> bool:
        """Deduct elapsed clock from active side; return True if timeout occurred."""
        if self.status != "ongoing":
            return False
        now = time.monotonic()
        elapsed_ms = max(0, int((now - self.last_tick) * 1000.0))
        self.last_tick = now
        if self.board.turn == chess.WHITE:
            self.white_ms = max(0, self.white_ms - elapsed_ms)
            if self.white_ms == 0:
                self.status = "finished"
                self.result = "0-1"
                self.termination = "timeout"
                return True
        else:
            self.black_ms = max(0, self.black_ms - elapsed_ms)
            if self.black_ms == 0:
                self.status = "finished"
                self.result = "1-0"
                self.termination = "timeout"
                return True
        return False

    def snapshot(self) -> dict:
        w_ms, b_ms = self.live_clocks_ms()
        return {
            "type": "state",
            "match_id": self.match_id,
            "mode": self.mode,
            "time_control": self.time_control,
            "is_rated": self.is_rated,
            "status": self.status,
            "result": self.result,
            "termination": self.termination,
            "fen": self.board.fen(),
            "turn": "white" if self.board.turn == chess.WHITE else "black",
            "ply": len(self.moves_uci),
            "moves_uci": list(self.moves_uci),
            "last_move": self.last_move,
            "white": {
                "id": self.white_id,
                "username": self.white_username,
                "elo": self.white_elo,
                "elo_after": self.white_elo_after,
                "accuracy": self.white_accuracy,
                "avatar_url": self.white_avatar,
                "clock_ms": w_ms,
            },
            "black": {
                "id": self.black_id,
                "username": self.black_username,
                "elo": self.black_elo,
                "elo_after": self.black_elo_after,
                "accuracy": self.black_accuracy,
                "avatar_url": self.black_avatar,
                "clock_ms": b_ms,
            },
            "draw_offer_by": self.draw_offer_by,
            "spectator_count": self.spectator_count(),
        }


class RealtimeHub:
    """Manages active 1v1 rooms, user online presence sockets, and event notifications."""

    def __init__(self, session_factory: sessionmaker, engine_bin: Path) -> None:
        self.SessionLocal = session_factory
        self.engine_bin = engine_bin
        self.rooms: dict[str, LiveMatchRoom] = {}
        self.presence_sockets: dict[str, set[WebSocket]] = {}  # user_id -> active presence websockets

    def is_user_online(self, user_id: str, last_seen_at: datetime | None = None) -> bool:
        if self.presence_sockets.get(user_id):
            return True
        for room in self.rooms.values():
            if room.status == "ongoing" and user_id in (room.white_id, room.black_id):
                for ws, role in room.sockets.items():
                    if (role == "white" and user_id == room.white_id) or (role == "black" and user_id == room.black_id):
                        return True
        if last_seen_at is not None:
            ls = last_seen_at if last_seen_at.tzinfo else last_seen_at.replace(tzinfo=timezone.utc)
            if (utcnow() - ls).total_seconds() <= 60:
                return True
        return False

    def create_room(
        self,
        match_id: str,
        mode: str,
        time_control: str,
        is_rated: bool,
        white: User,
        black: User,
    ) -> LiveMatchRoom:
        w_elo = white.elo_blitz if mode == "blitz_3m" else white.elo_rapid
        b_elo = black.elo_blitz if mode == "blitz_3m" else black.elo_rapid
        room = LiveMatchRoom(
            match_id=match_id,
            mode=mode,
            time_control=time_control,
            is_rated=is_rated,
            white_id=white.id,
            black_id=black.id,
            white_username=white.username,
            black_username=black.username,
            white_elo=w_elo,
            black_elo=b_elo,
            white_avatar=white.avatar_url,
            black_avatar=black.avatar_url,
        )
        self.rooms[match_id] = room
        return room

    def list_live_matches(self) -> list[dict]:
        out: list[dict] = []
        for r in list(self.rooms.values()):
            if r.status == "ongoing":
                snap = r.snapshot()
                out.append({
                    "match_id": snap["match_id"],
                    "mode": snap["mode"],
                    "time_control": snap["time_control"],
                    "fen": snap["fen"],
                    "ply": snap["ply"],
                    "white": snap["white"],
                    "black": snap["black"],
                    "spectator_count": snap["spectator_count"],
                })
        return out

    async def notify_user(self, user_id: str, payload: dict) -> None:
        sockets = list(self.presence_sockets.get(user_id, ()))
        if not sockets:
            return
        txt = json.dumps(payload)
        dead: list[WebSocket] = []
        for ws in sockets:
            try:
                await ws.send_text(txt)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self.presence_sockets.get(user_id, set()).discard(ws)

    async def broadcast_room(self, room: LiveMatchRoom, payload: dict) -> None:
        txt = json.dumps(payload)
        dead: list[WebSocket] = []
        for ws in list(room.sockets.keys()):
            try:
                await ws.send_text(txt)
            except Exception:
                dead.append(ws)
        for ws in dead:
            room.sockets.pop(ws, None)

    def _build_pgn(self, room: LiveMatchRoom) -> str:
        b = chess.Board()
        pgn = chess.pgn.Game()
        pgn.headers["Event"] = f"SHECC Online {room.time_control}"
        pgn.headers["White"] = room.white_username
        pgn.headers["Black"] = room.black_username
        pgn.headers["WhiteElo"] = str(room.white_elo)
        pgn.headers["BlackElo"] = str(room.black_elo)
        pgn.headers["TimeControl"] = room.time_control
        pgn.headers["Result"] = room.result
        node = pgn
        for uci in room.moves_uci:
            mv = chess.Move.from_uci(uci)
            node = node.add_variation(mv)
            b.push(mv)
        return str(pgn)

    async def finalize_room_if_needed(self, room: LiveMatchRoom) -> None:
        if room.status != "finished" or room.finalized:
            return
        room.finalized = True

        # Run engine review outside event loop thread
        rev = await asyncio.to_thread(
            analyze_game_moves, list(room.moves_uci), self.engine_bin, 4
        )
        pgn_text = self._build_pgn(room)
        room.white_accuracy = rev["white_accuracy"]
        room.black_accuracy = rev["black_accuracy"]

        def _commit_sync() -> None:
            with self.SessionLocal() as db:
                g = db.get(Game, room.match_id)
                w = db.get(User, room.white_id)
                b = db.get(User, room.black_id)
                if g is None or w is None or b is None:
                    return

                is_blitz = (room.mode == "blitz_3m")
                w_elo_cur = w.elo_blitz if is_blitz else w.elo_rapid
                b_elo_cur = b.elo_blitz if is_blitz else b.elo_rapid
                w_perf_cur = w.perf_elo_blitz if is_blitz else w.perf_elo_rapid
                b_perf_cur = b.perf_elo_blitz if is_blitz else b.perf_elo_rapid
                w_cnt = w.blitz_games if is_blitz else w.rapid_games
                b_cnt = b.blitz_games if is_blitz else b.rapid_games

                # Count recent 24h rated games between the exact same two players for decay
                cutoff = utcnow() - timedelta(hours=24)
                recent_pair = db.query(Game).filter(
                    Game.id != g.id,
                    Game.is_rated.is_(True),
                    Game.created_at >= cutoff,
                    or_(
                        and_(Game.white_user_id == w.id, Game.black_user_id == b.id),
                        and_(Game.white_user_id == b.id, Game.black_user_id == w.id),
                    ),
                ).count()

                if room.is_rated and len(room.moves_uci) >= 2:
                    upd = compute_rated_1v1_update(
                        white_elo=w_elo_cur,
                        black_elo=b_elo_cur,
                        white_games_count=w_cnt,
                        black_games_count=b_cnt,
                        white_perf_elo=w_perf_cur,
                        black_perf_elo=b_perf_cur,
                        white_acpl=rev["white_acpl"],
                        black_acpl=rev["black_acpl"],
                        result=room.result,
                        recent_same_pair_games=recent_pair,
                    )
                    if is_blitz:
                        w.elo_blitz = upd.white_elo_after
                        b.elo_blitz = upd.black_elo_after
                        w.perf_elo_blitz = upd.white_perf_elo_after
                        b.perf_elo_blitz = upd.black_perf_elo_after
                        w.blitz_games += 1
                        b.blitz_games += 1
                    else:
                        w.elo_rapid = upd.white_elo_after
                        b.elo_rapid = upd.black_elo_after
                        w.perf_elo_rapid = upd.white_perf_elo_after
                        b.perf_elo_rapid = upd.black_perf_elo_after
                        w.rapid_games += 1
                        b.rapid_games += 1
                    w_after = upd.white_elo_after
                    b_after = upd.black_elo_after
                else:
                    w_after = w_elo_cur
                    b_after = b_elo_cur

                room.white_elo_after = w_after
                room.black_elo_after = b_after

                g.moves_uci = " ".join(room.moves_uci)
                g.pgn_text = pgn_text
                g.final_fen = room.board.fen()
                g.result = room.result
                g.termination = room.termination
                g.white_elo_before = w_elo_cur
                g.black_elo_before = b_elo_cur
                g.white_elo_after = w_after
                g.black_elo_after = b_after
                g.white_acpl = rev["white_acpl"]
                g.black_acpl = rev["black_acpl"]
                g.ended_at = utcnow()

                if db.get(GameReview, g.id) is None:
                    db.add(GameReview(
                        game_id=g.id,
                        white_accuracy=rev["white_accuracy"],
                        black_accuracy=rev["black_accuracy"],
                        ply_analysis_json=json.dumps(rev["plies"]),
                    ))
                db.commit()

        await asyncio.to_thread(_commit_sync)

    async def handle_player_action(self, room: LiveMatchRoom, role: str, msg: dict, ws: WebSocket) -> None:
        async with room.lock:
            if role not in ("white", "black"):
                await ws.send_text(json.dumps({"type": "error", "detail": "Spectators cannot send match actions."}))
                return
            if room.status != "ongoing":
                await ws.send_text(json.dumps({"type": "error", "detail": "Match has already ended."}))
                return

            if room.apply_elapsed_clock():
                await self.finalize_room_if_needed(room)
                await self.broadcast_room(room, room.snapshot())
                return

            act = msg.get("type")
            if act == "ping_clock":
                await ws.send_text(json.dumps(room.snapshot()))
                return

            if act == "resign":
                room.status = "finished"
                room.result = "0-1" if role == "white" else "1-0"
                room.termination = "resign"
                await self.finalize_room_if_needed(room)
                await self.broadcast_room(room, room.snapshot())
                return

            if act == "draw_offer":
                room.draw_offer_by = role
                await self.broadcast_room(room, room.snapshot())
                return

            if act == "draw_accept":
                if room.draw_offer_by and room.draw_offer_by != role:
                    room.status = "finished"
                    room.result = "1/2-1/2"
                    room.termination = "agreement"
                    room.draw_offer_by = None
                    await self.finalize_room_if_needed(room)
                    await self.broadcast_room(room, room.snapshot())
                else:
                    await ws.send_text(json.dumps({"type": "error", "detail": "No opponent draw offer to accept."}))
                return

            if act == "move":
                expected_role = "white" if room.board.turn == chess.WHITE else "black"
                if role != expected_role:
                    await ws.send_text(json.dumps({"type": "error", "detail": "Not your turn."}))
                    return
                uci = str(msg.get("uci", "")).strip().lower()
                try:
                    mv = chess.Move.from_uci(uci)
                except Exception:
                    await ws.send_text(json.dumps({"type": "error", "detail": f"Invalid UCI move: {uci}"}))
                    return
                if mv not in room.board.legal_moves:
                    await ws.send_text(json.dumps({"type": "error", "detail": f"Illegal move: {uci}"}))
                    return

                room.board.push(mv)
                if room.increment_ms > 0:
                    if role == "white":
                        room.white_ms += room.increment_ms
                    else:
                        room.black_ms += room.increment_ms
                room.moves_uci.append(uci)
                room.last_move = uci
                room.draw_offer_by = None

                # Chess.com rule terminations
                if room.board.is_checkmate():
                    room.status = "finished"
                    room.result = "0-1" if room.board.turn == chess.WHITE else "1-0"
                    room.termination = "checkmate"
                elif room.board.is_stalemate():
                    room.status = "finished"
                    room.result = "1/2-1/2"
                    room.termination = "stalemate"
                elif room.board.is_insufficient_material():
                    room.status = "finished"
                    room.result = "1/2-1/2"
                    room.termination = "insufficient"
                elif room.board.is_repetition(3):
                    room.status = "finished"
                    room.result = "1/2-1/2"
                    room.termination = "repetition"
                elif room.board.is_fifty_moves():
                    room.status = "finished"
                    room.result = "1/2-1/2"
                    room.termination = "50move"

                if room.status == "finished":
                    await self.finalize_room_if_needed(room)
                await self.broadcast_room(room, room.snapshot())
                return

            await ws.send_text(json.dumps({"type": "error", "detail": f"Unknown action: {act}"}))
