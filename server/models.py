from datetime import datetime, timezone
import uuid

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def new_uuid() -> str:
    return str(uuid.uuid4())


class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    username: Mapped[str] = mapped_column(String(24), unique=True, index=True, nullable=False)
    role: Mapped[str] = mapped_column(String(12), default="user", nullable=False)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True, nullable=False)
    phone: Mapped[str] = mapped_column(String(24), unique=True, index=True, nullable=False)
    password_hash: Mapped[str] = mapped_column(Text, nullable=False)
    token_version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)

    email_verified: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    phone_verified: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    avatar_url: Mapped[str | None] = mapped_column(Text, nullable=True)

    elo_blitz: Mapped[int] = mapped_column(Integer, default=400, nullable=False)
    elo_rapid: Mapped[int] = mapped_column(Integer, default=400, nullable=False)
    perf_elo_blitz: Mapped[int] = mapped_column(Integer, default=400, nullable=False)
    perf_elo_rapid: Mapped[int] = mapped_column(Integer, default=400, nullable=False)
    blitz_games: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    rapid_games: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class OtpChallenge(Base):
    __tablename__ = "otp_challenges"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    target: Mapped[str] = mapped_column(String(255), index=True, nullable=False)
    channel: Mapped[str] = mapped_column(String(16), nullable=False)  # "email" | "phone"
    purpose: Mapped[str] = mapped_column(String(24), nullable=False)  # "signup_email" | "recover_account"
    code_hash: Mapped[str] = mapped_column(String(128), nullable=False)
    attempts: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class Friendship(Base):
    __tablename__ = "friendships"
    __table_args__ = (UniqueConstraint("pair_key", name="uq_friendship_pair"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    pair_key: Mapped[str] = mapped_column(String(80), index=True, nullable=False)
    requester_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    addressee_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    status: Mapped[str] = mapped_column(String(16), default="pending", nullable=False)  # pending|accepted|declined|blocked
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class Challenge(Base):
    __tablename__ = "challenges"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    from_user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    to_user_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=True)
    time_control: Mapped[str] = mapped_column(String(16), nullable=False)  # "180+0" | "600+0"
    rated: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    status: Mapped[str] = mapped_column(String(16), default="open", nullable=False)  # open|accepted|cancelled|expired
    match_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class Game(Base):
    __tablename__ = "games"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    mode: Mapped[str] = mapped_column(String(24), nullable=False)  # blitz_3m|rapid_10m|bot_ptm|bot_engine
    time_control: Mapped[str] = mapped_column(String(16), nullable=False)
    is_rated: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    white_user_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    black_user_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    bot_id: Mapped[str | None] = mapped_column(String(32), nullable=True)

    moves_uci: Mapped[str] = mapped_column(Text, default="", nullable=False)
    pgn_text: Mapped[str] = mapped_column(Text, default="", nullable=False)
    final_fen: Mapped[str] = mapped_column(Text, default="", nullable=False)
    result: Mapped[str] = mapped_column(String(10), default="*", nullable=False)
    termination: Mapped[str] = mapped_column(String(32), default="ongoing", nullable=False)

    white_elo_before: Mapped[int | None] = mapped_column(Integer, nullable=True)
    white_elo_after: Mapped[int | None] = mapped_column(Integer, nullable=True)
    black_elo_before: Mapped[int | None] = mapped_column(Integer, nullable=True)
    black_elo_after: Mapped[int | None] = mapped_column(Integer, nullable=True)
    white_acpl: Mapped[float | None] = mapped_column(Float, nullable=True)
    black_acpl: Mapped[float | None] = mapped_column(Float, nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class GameReview(Base):
    __tablename__ = "game_reviews"

    game_id: Mapped[str] = mapped_column(String(36), ForeignKey("games.id", ondelete="CASCADE"), primary_key=True)
    white_accuracy: Mapped[float] = mapped_column(Float, nullable=False)
    black_accuracy: Mapped[float] = mapped_column(Float, nullable=False)
    ply_analysis_json: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class BotMilestone(Base):
    __tablename__ = "bot_milestones"
    __table_args__ = (UniqueConstraint("user_id", "bot_id", name="uq_user_bot"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    bot_id: Mapped[str] = mapped_column(String(32), nullable=False)
    wins: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    draws: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    losses: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
