import json
import random
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

import chess
import chess.pgn
from fastapi import Depends, FastAPI, File, Header, HTTPException, Request, UploadFile, WebSocket, WebSocketDisconnect, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel
from sqlalchemy import create_engine, delete, or_, select, update
from sqlalchemy.orm import Session, sessionmaker

from .chess_services import (
    BOT_BY_ID,
    BOT_CATALOG,
    analyze_game_moves,
    analyze_single_position,
    get_mistake_puzzles,
    get_ptm_dna,
    select_bot_move,
    summarize_review_plies,
)
from .config import ROOT_DIR, Settings, load_settings
from .models import Base, BotMilestone, Challenge, Friendship, Game, GameReview, OtpChallenge, User, new_uuid, utcnow
from .realtime import RealtimeHub
from .security import (
    EmailOtpDispatcher,
    SlidingWindowLimiter,
    create_access_token,
    decode_access_token,
    generate_otp_code,
    hash_otp,
    hash_password,
    normalize_email,
    normalize_phone,
    normalize_username,
    sanitize_and_save_pfp,
    verify_otp_hash,
    verify_password,
)

SAFE_AVATAR_RE = re.compile(r"^[a-f0-9]{32}\.png$")


class SignupIn(BaseModel):
    username: str
    email: str
    phone: str
    password: str


class VerifyEmailIn(BaseModel):
    email: str
    code: str


class LoginIn(BaseModel):
    identifier: str
    password: str


class RecoverRequestIn(BaseModel):
    email: str


class RecoverConfirmIn(BaseModel):
    email: str
    code: str
    new_password: str


class BotMoveIn(BaseModel):
    fen: str = chess.STARTING_FEN
    bot_id: str = "ptm_clone"
    ply: int = 0
    seed: int | None = None


class BotFinishGameIn(BaseModel):
    bot_id: str
    human_color: str  # "white" | "black"
    moves_uci: list[str]
    result: str
    termination: str = "completed"


class AnalyzePositionIn(BaseModel):
    fen: str = chess.STARTING_FEN
    depth: int = 8


class BotFeedbackIn(BaseModel):
    bot_id: str
    vote: str  # "like_me" | "too_strong" | "too_weak" | "blunder"
    fen: str | None = None
    move_uci: str | None = None


class AdminCreateUserIn(BaseModel):
    username: str
    email: str
    phone: str
    password: str
    email_verified: bool = True
    phone_verified: bool = False
    elo_blitz: int = 400
    elo_rapid: int = 400


class AdminUpdateUserIn(BaseModel):
    username: str | None = None
    email: str | None = None
    phone: str | None = None
    new_password: str | None = None
    email_verified: bool | None = None
    phone_verified: bool | None = None
    elo_blitz: int | None = None
    elo_rapid: int | None = None


class FriendRequestIn(BaseModel):
    target_username: str


class ChallengeCreateIn(BaseModel):
    to_username: str | None = None
    time_control: str = "180+0"  # "180+0" (3m) or "600+0" (10m)
    rated: bool = True


def _client_ip(req: Request) -> str:
    return req.client.host if req.client else "unknown"


def _user_profile_dict(u: User) -> dict:
    now = utcnow()
    last_seen = u.last_seen_at
    if last_seen.tzinfo is None:
        last_seen = last_seen.replace(tzinfo=timezone.utc)
    is_online = (now - last_seen).total_seconds() <= 90
    return {
        "id": u.id,
        "username": u.username,
        "role": u.role,
        "email": u.email,
        "phone": u.phone,
        "email_verified": u.email_verified,
        "phone_verified": u.phone_verified,
        "avatar_url": u.avatar_url,
        "elo_blitz": u.elo_blitz,
        "elo_rapid": u.elo_rapid,
        "perf_elo_blitz": u.perf_elo_blitz,
        "perf_elo_rapid": u.perf_elo_rapid,
        "blitz_games": u.blitz_games,
        "rapid_games": u.rapid_games,
        "is_online": is_online,
        "last_seen_at": last_seen.isoformat(),
        "created_at": u.created_at.isoformat(),
    }


def bootstrap_admin_ptm(session: Session, settings: Settings) -> None:
    if not settings.admin_password:
        return
    existing = session.scalar(select(User).where(User.username == "ptm"))
    if existing is not None:
        return
    admin = User(
        username="ptm",
        role="admin",
        email=normalize_email(settings.admin_email),
        phone=normalize_phone(settings.admin_phone),
        password_hash=hash_password(settings.admin_password),
        email_verified=True,
        phone_verified=True,
        elo_blitz=400,
        elo_rapid=400,
        perf_elo_blitz=400,
        perf_elo_rapid=400,
    )
    session.add(admin)
    session.commit()


def create_app(settings: Settings | None = None) -> FastAPI:
    cfg = settings or load_settings()
    connect_args = {"check_same_thread": False} if cfg.database_url.startswith("sqlite") else {}
    engine = create_engine(cfg.database_url, connect_args=connect_args, future=True)
    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)
    Base.metadata.create_all(bind=engine)

    with SessionLocal() as init_db:
        bootstrap_admin_ptm(init_db, cfg)

    app = FastAPI(title="SHECC Backend API", version="3.3.0")
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    def _parse_semver(raw: str) -> tuple[int, int, int] | None:
        parts = raw.strip().lstrip("vV").split(".")
        if len(parts) < 2:
            return None
        nums = []
        for p in parts[:3]:
            try:
                nums.append(int(p))
            except ValueError:
                return None
        while len(nums) < 3:
            nums.append(0)
        return (nums[0], nums[1], nums[2])

    min_ver_tuple = _parse_semver(cfg.min_app_version) or (3, 3, 0)

    @app.middleware("http")
    async def enforce_min_app_version(request: Request, call_next):
        path = request.url.path
        if path not in ("/health", "/app/version") and not path.startswith("/uploads/"):
            hdr_ver = request.headers.get("X-Shecc-App-Version", "").strip()
            if hdr_ver:
                parsed = _parse_semver(hdr_ver)
                if parsed is not None and parsed < min_ver_tuple:
                    return JSONResponse(
                        status_code=426,
                        content={
                            "detail": (
                                f"Shecc {hdr_ver} is discontinued. Please update to "
                                f"v{cfg.latest_app_version} or newer to continue using online services."
                            ),
                            "min_version": cfg.min_app_version,
                            "latest_version": cfg.latest_app_version,
                            "update_url": cfg.update_url,
                        },
                    )
        return await call_next(request)
    limiter = SlidingWindowLimiter()
    otp_mailer = EmailOtpDispatcher(cfg)
    hub = RealtimeHub(SessionLocal, cfg.analysis_engine_bin)
    app.state.hub = hub

    def _authenticate_token(token: str, db: Session) -> User | None:
        try:
            payload = decode_access_token(token, cfg)
        except Exception:
            return None
        user = db.get(User, payload.get("sub"))
        if user is None or not user.email_verified:
            return None
        if int(payload.get("ver", -1)) != user.token_version:
            return None
        return user

    def get_db():
        db = SessionLocal()
        try:
            yield db
        finally:
            db.close()

    def get_current_user(
        authorization: str | None = Header(default=None),
        db: Session = Depends(get_db),
    ) -> User:
        if not authorization or not authorization.lower().startswith("bearer "):
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Missing bearer token.")
        token = authorization.split(" ", 1)[1].strip()
        try:
            payload = decode_access_token(token, cfg)
        except Exception as e:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or expired token.") from e

        user = db.get(User, payload.get("sub"))
        if user is None or not user.email_verified:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Account unavailable.")
        if int(payload.get("ver", -1)) != user.token_version:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Session invalidated; please sign in again.")
        user.last_seen_at = utcnow()
        db.commit()
        return user

    def _issue_otp(db: Session, email: str, purpose: str) -> str | None:
        # Invalidate previous unused challenges for same target + purpose
        prior = db.scalars(
            select(OtpChallenge).where(
                OtpChallenge.target == email,
                OtpChallenge.purpose == purpose,
                OtpChallenge.used_at.is_(None),
            )
        ).all()
        now = utcnow()
        for p in prior:
            p.used_at = now

        cid = new_uuid()
        code = generate_otp_code()
        chal = OtpChallenge(
            id=cid,
            target=email,
            channel="email",
            purpose=purpose,
            code_hash=hash_otp(cid, code, cfg.secret_key),
            attempts=0,
            expires_at=now + timedelta(seconds=cfg.otp_ttl_seconds),
        )
        db.add(chal)
        db.commit()
        return otp_mailer.send_otp(email, purpose, code)

    def _verify_otp(db: Session, email: str, purpose: str, code: str) -> None:
        chal = db.scalar(
            select(OtpChallenge)
            .where(
                OtpChallenge.target == email,
                OtpChallenge.purpose == purpose,
                OtpChallenge.used_at.is_(None),
            )
            .order_by(OtpChallenge.created_at.desc())
        )
        if chal is None:
            raise HTTPException(status_code=400, detail="Invalid or expired verification code.")
        exp = chal.expires_at
        if exp.tzinfo is None:
            exp = exp.replace(tzinfo=timezone.utc)
        if utcnow() > exp:
            chal.used_at = utcnow()
            db.commit()
            raise HTTPException(status_code=400, detail="Verification code expired.")
        if chal.attempts >= 5:
            raise HTTPException(status_code=429, detail="Too many failed code attempts. Request a new code.")
        chal.attempts += 1
        if not verify_otp_hash(chal.id, code, chal.code_hash, cfg.secret_key):
            db.commit()
            raise HTTPException(status_code=400, detail="Invalid verification code.")
        chal.used_at = utcnow()
        db.commit()

    @app.get("/health")
    def health() -> dict:
        return {"status": "ok", "env": cfg.env, "elo_floor": 400}

    @app.get("/app/version")
    def app_version() -> dict:
        return {
            "min_version": cfg.min_app_version,
            "latest_version": cfg.latest_app_version,
            "update_url": cfg.update_url,
            "message": f"Update to Shecc v{cfg.latest_app_version} to keep online features working.",
        }

    @app.post("/auth/signup", status_code=201)
    def signup(body: SignupIn, req: Request, db: Session = Depends(get_db)) -> dict:
        ip = _client_ip(req)
        if not limiter.check(f"signup:{ip}", max_requests=10, window_seconds=300):
            raise HTTPException(status_code=429, detail="Too many signup requests; slow down.")

        try:
            username = normalize_username(body.username, allow_admin_ptm=False)
            email = normalize_email(body.email)
            phone = normalize_phone(body.phone)
            pw_hash = hash_password(body.password)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e)) from e

        dup = db.scalar(
            select(User).where(
                or_(User.username == username, User.email == email, User.phone == phone)
            )
        )
        if dup is not None:
            raise HTTPException(status_code=409, detail="Username, email, or phone is already registered.")

        user = User(
            username=username,
            role="user",  # Never trust client-supplied roles
            email=email,
            phone=phone,
            password_hash=pw_hash,
            email_verified=False,
            phone_verified=False,
            elo_blitz=400,
            elo_rapid=400,
            perf_elo_blitz=400,
            perf_elo_rapid=400,
        )
        db.add(user)
        db.commit()
        db.refresh(user)

        if cfg.auto_verify_signup:
            user.email_verified = True
            user.last_seen_at = utcnow()
            db.commit()
            token = create_access_token(user.id, user.username, user.role, user.token_version, cfg)
            return {
                "message": "Account created and activated.",
                "username": username,
                "email": email,
                "auto_verified": True,
                "access_token": token,
                "user": _user_profile_dict(user),
            }

        try:
            preview = _issue_otp(db, email, "signup_email")
        except Exception as e:
            # Remove ghost unverified user and unused OTP row so retry doesn't hit 409 duplicate.
            db.execute(delete(OtpChallenge).where(OtpChallenge.target == email))
            db.delete(user)
            db.commit()
            raise HTTPException(
                status_code=503,
                detail=f"Email OTP delivery failed: {e}",
            ) from e

        resp = {
            "message": "Account created. Verify your email OTP to activate.",
            "username": username,
            "email": email,
        }
        if cfg.env != "prod" and preview is not None:
            resp["dev_otp_preview"] = preview
        return resp

    @app.post("/auth/verify-email")
    def verify_email(body: VerifyEmailIn, req: Request, db: Session = Depends(get_db)) -> dict:
        ip = _client_ip(req)
        if not limiter.check(f"verify:{ip}", max_requests=15, window_seconds=300):
            raise HTTPException(status_code=429, detail="Too many verification attempts.")
        try:
            email = normalize_email(body.email)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e)) from e

        _verify_otp(db, email, "signup_email", body.code)
        user = db.scalar(select(User).where(User.email == email))
        if user is None:
            raise HTTPException(status_code=404, detail="Account not found.")
        user.email_verified = True
        user.last_seen_at = utcnow()
        db.commit()

        token = create_access_token(user.id, user.username, user.role, user.token_version, cfg)
        return {"access_token": token, "token_type": "bearer", "user": _user_profile_dict(user)}

    @app.post("/auth/login")
    def login(body: LoginIn, req: Request, db: Session = Depends(get_db)) -> dict:
        ip = _client_ip(req)
        if not limiter.check(f"login:{ip}", max_requests=12, window_seconds=300):
            raise HTTPException(status_code=429, detail="Too many login attempts; wait a few minutes.")

        ident = body.identifier.strip().lower()
        user = db.scalar(select(User).where(or_(User.username == ident, User.email == ident)))
        if user is None or not verify_password(body.password, user.password_hash):
            raise HTTPException(status_code=401, detail="Invalid credentials.")
        if not user.email_verified:
            raise HTTPException(status_code=403, detail="Email verification required before login.")

        user.last_seen_at = utcnow()
        db.commit()
        token = create_access_token(user.id, user.username, user.role, user.token_version, cfg)
        return {"access_token": token, "token_type": "bearer", "user": _user_profile_dict(user)}

    @app.post("/auth/recover/request")
    def recover_request(body: RecoverRequestIn, req: Request, db: Session = Depends(get_db)) -> dict:
        ip = _client_ip(req)
        if not limiter.check(f"rec_req:{ip}", max_requests=6, window_seconds=300):
            raise HTTPException(status_code=429, detail="Too many recovery requests.")
        try:
            email = normalize_email(body.email)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e)) from e

        user = db.scalar(select(User).where(User.email == email))
        preview = None
        if user is not None:
            try:
                preview = _issue_otp(db, email, "recover_account")
            except Exception as e:
                raise HTTPException(status_code=503, detail=f"Email OTP delivery failed: {e}") from e
        resp = {"message": "If an account exists for that email, a recovery code has been sent."}
        if cfg.env != "prod" and preview is not None:
            resp["dev_otp_preview"] = preview
        return resp

    @app.post("/auth/recover/confirm")
    def recover_confirm(body: RecoverConfirmIn, req: Request, db: Session = Depends(get_db)) -> dict:
        ip = _client_ip(req)
        if not limiter.check(f"rec_conf:{ip}", max_requests=10, window_seconds=300):
            raise HTTPException(status_code=429, detail="Too many recovery attempts.")
        try:
            email = normalize_email(body.email)
            new_hash = hash_password(body.new_password)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e)) from e

        _verify_otp(db, email, "recover_account", body.code)
        user = db.scalar(select(User).where(User.email == email))
        if user is None:
            raise HTTPException(status_code=404, detail="Account not found.")
        user.password_hash = new_hash
        user.token_version += 1  # Immediately invalidates any hijacked JWTs
        user.email_verified = True
        db.commit()
        return {"message": "Password reset successful. Please sign in with your new password."}

    @app.get("/me")
    def get_me(user: User = Depends(get_current_user)) -> dict:
        return _user_profile_dict(user)

    @app.post("/auth/refresh")
    def refresh_session(user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> dict:
        user.last_seen_at = utcnow()
        db.commit()
        token = create_access_token(user.id, user.username, user.role, user.token_version, cfg)
        return {"access_token": token, "token_type": "bearer", "user": _user_profile_dict(user)}

    @app.get("/users/{username}")
    def get_public_profile(
        username: str,
        user: User = Depends(get_current_user),
        db: Session = Depends(get_db),
    ) -> dict:
        target = db.scalar(select(User).where(User.username == username.strip().lower()))
        if target is None or not target.email_verified:
            raise HTTPException(status_code=404, detail="Player not found.")
        return {
            "id": target.id,
            "username": target.username,
            "role": target.role,
            "avatar_url": target.avatar_url,
            "elo_blitz": target.elo_blitz,
            "elo_rapid": target.elo_rapid,
            "perf_elo_blitz": target.perf_elo_blitz,
            "perf_elo_rapid": target.perf_elo_rapid,
            "blitz_games": target.blitz_games,
            "rapid_games": target.rapid_games,
            "is_online": hub.is_user_online(target.id, target.last_seen_at),
            "created_at": target.created_at.isoformat(),
        }

    @app.get("/users/{username}/games")
    def get_user_games(
        username: str,
        user: User = Depends(get_current_user),
        db: Session = Depends(get_db),
    ) -> dict:
        target = db.scalar(select(User).where(User.username == username.strip().lower()))
        if target is None or not target.email_verified:
            raise HTTPException(status_code=404, detail="Player not found.")
        is_self_or_admin = (user.id == target.id) or (user.role == "admin" and user.username == "ptm")
        is_friend = False
        if not is_self_or_admin:
            pk = _pair_key(user.id, target.id)
            fr = db.scalar(select(Friendship).where(Friendship.pair_key == pk, Friendship.status == "accepted"))
            is_friend = fr is not None
        stmt = (
            select(Game)
            .where(or_(Game.white_user_id == target.id, Game.black_user_id == target.id))
            .order_by(Game.created_at.desc())
            .limit(40)
        )
        games = db.scalars(stmt).all()
        out = []
        for g in games:
            if not is_self_or_admin and not is_friend and g.mode not in ("blitz_3m", "rapid_10m"):
                continue
            w_user = db.get(User, g.white_user_id) if g.white_user_id else None
            b_user = db.get(User, g.black_user_id) if g.black_user_id else None
            out.append({
                "id": g.id,
                "mode": g.mode,
                "time_control": g.time_control,
                "bot_id": g.bot_id,
                "is_rated": g.is_rated,
                "result": g.result,
                "termination": g.termination,
                "white_username": w_user.username if w_user else (g.bot_id or "Unknown"),
                "black_username": b_user.username if b_user else (g.bot_id or "Unknown"),
                "white_elo_after": g.white_elo_after,
                "black_elo_after": g.black_elo_after,
                "created_at": g.created_at.isoformat(),
            })
        return {"username": target.username, "games": out}

    @app.get("/users/{username}/h2h")
    def get_head_to_head(
        username: str,
        user: User = Depends(get_current_user),
        db: Session = Depends(get_db),
    ) -> dict:
        target = db.scalar(select(User).where(User.username == username.strip().lower()))
        if target is None or not target.email_verified:
            raise HTTPException(status_code=404, detail="Player not found.")
        games = db.scalars(
            select(Game).where(
                or_(
                    (Game.white_user_id == user.id) & (Game.black_user_id == target.id),
                    (Game.white_user_id == target.id) & (Game.black_user_id == user.id),
                )
            )
        ).all()
        wins = draws = losses = 0
        for g in games:
            if g.result == "1/2-1/2":
                draws += 1
            elif (g.result == "1-0" and g.white_user_id == user.id) or (g.result == "0-1" and g.black_user_id == user.id):
                wins += 1
            elif g.result in ("1-0", "0-1"):
                losses += 1
        return {
            "opponent": target.username,
            "wins": wins,
            "draws": draws,
            "losses": losses,
            "total": wins + draws + losses,
        }

    @app.post("/me/avatar")
    async def upload_avatar(
        file: UploadFile = File(...),
        user: User = Depends(get_current_user),
        db: Session = Depends(get_db),
    ) -> dict:
        raw = await file.read(cfg.max_pfp_bytes + 1)
        if len(raw) > cfg.max_pfp_bytes:
            raise HTTPException(status_code=413, detail="Avatar image exceeds 512 KB limit.")
        try:
            fname = sanitize_and_save_pfp(raw, cfg.upload_dir, max_bytes=cfg.max_pfp_bytes)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e)) from e
        user.avatar_url = f"/uploads/pfp/{fname}"
        db.commit()
        return {"avatar_url": user.avatar_url}

    @app.get("/uploads/pfp/{filename}")
    def serve_avatar(filename: str):
        if not SAFE_AVATAR_RE.match(filename):
            raise HTTPException(status_code=400, detail="Invalid avatar filename.")
        p = cfg.upload_dir / "pfp" / filename
        if not p.exists():
            raise HTTPException(status_code=404, detail="Avatar not found.")
        return FileResponse(p, media_type="image/png")

    @app.get("/admin/ptm-status")
    def admin_ptm_status(user: User = Depends(get_current_user)) -> dict:
        if user.role != "admin" or user.username != "ptm":
            raise HTTPException(status_code=403, detail="Admin access restricted to ptm.")
        style_p = ROOT_DIR / "data" / "style_profile.json"
        style_meta = json.loads(style_p.read_text(encoding="utf-8")) if style_p.exists() else {}
        return {
            "admin": "ptm",
            "readonly_bot_brain_games": style_meta.get("historical_games", style_meta.get("games_analyzed", 0)),
            "isolation_enforced": True,
        }

    @app.get("/admin/users")
    def admin_list_users(
        user: User = Depends(get_current_user),
        db: Session = Depends(get_db),
    ) -> dict:
        if user.role != "admin" or user.username != "ptm":
            raise HTTPException(status_code=403, detail="Admin access restricted to ptm.")
        rows = db.scalars(select(User).order_by(User.created_at.desc())).all()
        users_out = []
        for u in rows:
            prof = _user_profile_dict(u)
            prof["is_online"] = hub.is_user_online(u.id, u.last_seen_at)
            prof["last_seen_at"] = u.last_seen_at.isoformat() if u.last_seen_at else None
            users_out.append(prof)
        return {"count": len(users_out), "users": users_out}

    @app.post("/admin/users", status_code=201)
    def admin_create_user(
        body: AdminCreateUserIn,
        user: User = Depends(get_current_user),
        db: Session = Depends(get_db),
    ) -> dict:
        if user.role != "admin" or user.username != "ptm":
            raise HTTPException(status_code=403, detail="Admin access restricted to ptm.")
        try:
            username = normalize_username(body.username, allow_admin_ptm=False)
            email = normalize_email(body.email)
            phone = normalize_phone(body.phone)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e)) from e
        if len(body.password) < 8:
            raise HTTPException(status_code=400, detail="Password must be at least 8 characters.")
        exists = db.scalar(
            select(User).where(or_(User.username == username, User.email == email, User.phone == phone))
        )
        if exists is not None:
            raise HTTPException(status_code=409, detail="Username, email, or phone already registered.")
        e_b = max(400, int(body.elo_blitz))
        e_r = max(400, int(body.elo_rapid))
        new_u = User(
            username=username,
            role="user",
            email=email,
            phone=phone,
            password_hash=hash_password(body.password),
            token_version=1,
            email_verified=bool(body.email_verified),
            phone_verified=bool(body.phone_verified),
            elo_blitz=e_b,
            elo_rapid=e_r,
            perf_elo_blitz=e_b,
            perf_elo_rapid=e_r,
        )
        db.add(new_u)
        db.commit()
        db.refresh(new_u)
        return _user_profile_dict(new_u)

    @app.patch("/admin/users/{target_id}")
    def admin_update_user(
        target_id: str,
        body: AdminUpdateUserIn,
        user: User = Depends(get_current_user),
        db: Session = Depends(get_db),
    ) -> dict:
        if user.role != "admin" or user.username != "ptm":
            raise HTTPException(status_code=403, detail="Admin access restricted to ptm.")
        target = db.get(User, target_id)
        if target is None:
            raise HTTPException(status_code=404, detail="User not found.")

        if body.username is not None:
            if target.username == "ptm" and body.username.strip().lower() != "ptm":
                raise HTTPException(status_code=400, detail="Cannot rename the admin 'ptm' account.")
            try:
                new_un = normalize_username(body.username, allow_admin_ptm=(target.username == "ptm"))
            except ValueError as e:
                raise HTTPException(status_code=400, detail=str(e)) from e
            clash = db.scalar(select(User).where(User.username == new_un, User.id != target.id))
            if clash is not None:
                raise HTTPException(status_code=409, detail="Username is already taken.")
            target.username = new_un

        if body.email is not None:
            try:
                new_em = normalize_email(body.email)
            except ValueError as e:
                raise HTTPException(status_code=400, detail=str(e)) from e
            clash = db.scalar(select(User).where(User.email == new_em, User.id != target.id))
            if clash is not None:
                raise HTTPException(status_code=409, detail="Email is already registered.")
            target.email = new_em

        if body.phone is not None:
            try:
                new_ph = normalize_phone(body.phone)
            except ValueError as e:
                raise HTTPException(status_code=400, detail=str(e)) from e
            clash = db.scalar(select(User).where(User.phone == new_ph, User.id != target.id))
            if clash is not None:
                raise HTTPException(status_code=409, detail="Phone number is already registered.")
            target.phone = new_ph

        if body.new_password is not None and body.new_password != "":
            if len(body.new_password) < 8:
                raise HTTPException(status_code=400, detail="New password must be at least 8 characters.")
            target.password_hash = hash_password(body.new_password)
            target.token_version += 1

        if body.email_verified is not None:
            target.email_verified = bool(body.email_verified)
        if body.phone_verified is not None:
            target.phone_verified = bool(body.phone_verified)
        if body.elo_blitz is not None:
            target.elo_blitz = max(400, int(body.elo_blitz))
        if body.elo_rapid is not None:
            target.elo_rapid = max(400, int(body.elo_rapid))

        db.commit()
        db.refresh(target)
        return _user_profile_dict(target)

    @app.delete("/admin/users/{target_id}")
    def admin_delete_user(
        target_id: str,
        user: User = Depends(get_current_user),
        db: Session = Depends(get_db),
    ) -> dict:
        if user.role != "admin" or user.username != "ptm":
            raise HTTPException(status_code=403, detail="Admin access restricted to ptm.")
        target = db.get(User, target_id)
        if target is None:
            raise HTTPException(status_code=404, detail="User not found.")
        if target.username == "ptm" or target.role == "admin":
            raise HTTPException(status_code=400, detail="Cannot delete the admin 'ptm' account.")

        db.execute(delete(OtpChallenge).where(OtpChallenge.target == target.email))
        db.execute(
            delete(Friendship).where(or_(Friendship.requester_id == target.id, Friendship.addressee_id == target.id))
        )
        db.execute(
            delete(Challenge).where(or_(Challenge.from_user_id == target.id, Challenge.to_user_id == target.id))
        )
        db.execute(delete(BotMilestone).where(BotMilestone.user_id == target.id))
        db.execute(update(Game).where(Game.white_user_id == target.id).values(white_user_id=None))
        db.execute(update(Game).where(Game.black_user_id == target.id).values(black_user_id=None))
        db.delete(target)
        db.commit()
        return {"ok": True, "deleted_id": target_id}

    @app.get("/bots")
    def list_bots() -> dict:
        return {"bots": BOT_CATALOG}

    @app.get("/ptm/dna")
    def read_ptm_dna(user: User = Depends(get_current_user)) -> dict:
        if user.role != "admin" or user.username != "ptm":
            raise HTTPException(status_code=403, detail="Admin access restricted to ptm.")
        return get_ptm_dna()

    @app.get("/ptm/mistakes")
    def read_ptm_mistakes(limit: int = 30, user: User = Depends(get_current_user)) -> dict:
        if user.role != "admin" or user.username != "ptm":
            raise HTTPException(status_code=403, detail="Admin access restricted to ptm.")
        puzzles = get_mistake_puzzles()[: max(1, min(50, limit))]
        return {"count": len(puzzles), "puzzles": puzzles}

    @app.get("/me/mistakes")
    def read_my_mistakes(
        limit: int = 30,
        user: User = Depends(get_current_user),
        db: Session = Depends(get_db),
    ) -> dict:
        cap = max(1, min(50, limit))
        puzzles: list[dict] = []
        # Mine mistakes strictly from this user's own reviewed games.
        rows = db.scalars(
            select(Game)
            .where(or_(Game.white_user_id == user.id, Game.black_user_id == user.id))
            .order_by(Game.created_at.desc())
            .limit(40)
        ).all()
        for g in rows:
            if len(puzzles) >= cap:
                break
            rev = db.get(GameReview, g.id)
            if rev is None:
                continue
            my_color = "white" if g.white_user_id == user.id else "black"
            opp_id = g.black_user_id if my_color == "white" else g.white_user_id
            opp_user = db.get(User, opp_id) if opp_id else None
            opp_name = opp_user.username if opp_user else (g.bot_id or "opponent")
            moves_uci = [u for u in g.moves_uci.split() if u]
            plies = json.loads(rev.ply_analysis_json)
            b = chess.Board()
            for idx, p in enumerate(plies):
                if idx >= len(moves_uci):
                    break
                fen_before = b.fen()
                lbl = str(p.get("label", ""))
                col = str(p.get("color", "")).lower()
                if col == my_color and lbl in ("Blunder", "Mistake", "Miss") and p.get("best_uci"):
                    phase = "opening" if idx < 16 else ("endgame" if idx >= 56 else "middlegame")
                    best_mv = None
                    try:
                        bm = chess.Move.from_uci(p["best_uci"])
                        if bm in b.legal_moves:
                            best_mv = b.san(bm)
                    except Exception:
                        pass
                    puzzles.append({
                        "id": f"{g.id}_{idx}",
                        "fen": fen_before,
                        "turn": my_color,
                        "ply": idx,
                        "phase": phase,
                        "played_san": p.get("san", moves_uci[idx]),
                        "best_uci": p["best_uci"],
                        "best_san": best_mv or p["best_uci"],
                        "cp_loss": round(float(p.get("cp_loss", 0.0)), 1),
                        "opponent": opp_name,
                        "date": g.created_at.strftime("%Y.%m.%d"),
                    })
                    if len(puzzles) >= cap:
                        break
                try:
                    b.push(chess.Move.from_uci(moves_uci[idx]))
                except Exception:
                    break

        # Admin 'ptm' also includes personal Chess.com / Lichess mined puzzles.
        if user.role == "admin" and user.username == "ptm" and len(puzzles) < cap:
            puzzles.extend(get_mistake_puzzles()[: cap - len(puzzles)])
        return {"count": len(puzzles), "puzzles": puzzles}

    @app.post("/bots/analyze-position")
    def analyze_position(body: AnalyzePositionIn, user: User = Depends(get_current_user)) -> dict:
        try:
            board = chess.Board(body.fen)
        except Exception as e:
            raise HTTPException(status_code=400, detail="Invalid FEN.") from e
        depth = max(1, min(16, int(body.depth)))
        return analyze_single_position(board, cfg.analysis_engine_bin, depth=depth)

    @app.post("/bots/feedback")
    def submit_bot_feedback(body: BotFeedbackIn, user: User = Depends(get_current_user)) -> dict:
        if user.role != "admin" or user.username != "ptm":
            raise HTTPException(status_code=403, detail="Bot feedback is restricted to admin ptm.")
        if body.bot_id not in BOT_BY_ID:
            raise HTTPException(status_code=400, detail="Unknown bot_id.")
        valid_votes = {"like_me", "too_strong", "too_weak", "blunder"}
        if body.vote not in valid_votes:
            raise HTTPException(status_code=400, detail="Invalid feedback vote.")
        try:
            log_p = cfg.upload_dir / "bot_feedback.jsonl"
            log_p.parent.mkdir(parents=True, exist_ok=True)
            entry = {
                "ts": utcnow().isoformat(),
                "user_id": user.id,
                "username": user.username,
                "bot_id": body.bot_id,
                "vote": body.vote,
                "fen": body.fen,
                "move_uci": body.move_uci,
            }
            with log_p.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(entry) + "\n")
        except Exception:
            pass
        return {"ok": True, "vote": body.vote, "isolation_enforced": True}

    @app.post("/bots/play-move")
    def play_bot_move(body: BotMoveIn, user: User = Depends(get_current_user)) -> dict:
        if body.bot_id not in BOT_BY_ID:
            raise HTTPException(status_code=400, detail="Unknown bot_id.")
        try:
            board = chess.Board(body.fen)
        except Exception as e:
            raise HTTPException(status_code=400, detail="Invalid FEN.") from e
        if board.is_game_over():
            raise HTTPException(status_code=400, detail="Game is already over.")
        return select_bot_move(board, body.bot_id, cfg.analysis_engine_bin, ply=body.ply, seed=body.seed)

    @app.post("/bots/finish-game")
    def finish_bot_game(
        body: BotFinishGameIn,
        user: User = Depends(get_current_user),
        db: Session = Depends(get_db),
    ) -> dict:
        spec = BOT_BY_ID.get(body.bot_id)
        if spec is None:
            raise HTTPException(status_code=400, detail="Unknown bot_id.")
        hcol = body.human_color.strip().lower()
        if hcol not in ("white", "black"):
            raise HTTPException(status_code=400, detail="human_color must be white or black.")
        if body.result not in ("1-0", "0-1", "1/2-1/2"):
            raise HTTPException(status_code=400, detail="Invalid game result.")

        b = chess.Board()
        pgn = chess.pgn.Game()
        pgn.headers["Event"] = f"SHECC vs {spec['name']}"
        pgn.headers["White"] = user.username if hcol == "white" else spec["name"]
        pgn.headers["Black"] = spec["name"] if hcol == "white" else user.username
        pgn.headers["Result"] = body.result
        node = pgn
        for uci in body.moves_uci:
            try:
                mv = chess.Move.from_uci(uci)
            except Exception as e:
                raise HTTPException(status_code=400, detail=f"Invalid UCI move: {uci}") from e
            if mv not in b.legal_moves:
                raise HTTPException(status_code=400, detail=f"Illegal move sequence at {uci}.")
            node = node.add_variation(mv)
            b.push(mv)

        # Save ONLY to user's game history; NEVER touch ptm's clone training data or user Elo!
        g = Game(
            mode="bot_ptm" if spec["category"] == "clone" else "bot_engine",
            time_control="untimed",
            is_rated=False,
            white_user_id=user.id if hcol == "white" else None,
            black_user_id=user.id if hcol == "black" else None,
            bot_id=body.bot_id,
            moves_uci=" ".join(body.moves_uci),
            pgn_text=str(pgn),
            final_fen=b.fen(),
            result=body.result,
            termination=body.termination,
            ended_at=utcnow(),
        )
        db.add(g)

        ms = db.scalar(
            select(BotMilestone).where(BotMilestone.user_id == user.id, BotMilestone.bot_id == body.bot_id)
        )
        if ms is None:
            ms = BotMilestone(user_id=user.id, bot_id=body.bot_id, wins=0, draws=0, losses=0)
            db.add(ms)
        human_won = (body.result == "1-0" and hcol == "white") or (body.result == "0-1" and hcol == "black")
        if human_won:
            ms.wins += 1
        elif body.result == "1/2-1/2":
            ms.draws += 1
        else:
            ms.losses += 1
        ms.updated_at = utcnow()
        db.commit()

        return {
            "game_id": g.id,
            "is_rated": False,
            "result": g.result,
            "elo_blitz": user.elo_blitz,
            "elo_rapid": user.elo_rapid,
            "bot_milestone": {"bot_id": ms.bot_id, "wins": ms.wins, "draws": ms.draws, "losses": ms.losses},
        }

    @app.post("/games/{game_id}/review")
    def review_game(
        game_id: str,
        user: User = Depends(get_current_user),
        db: Session = Depends(get_db),
    ) -> dict:
        g = db.get(Game, game_id)
        if g is None:
            raise HTTPException(status_code=404, detail="Game not found.")
        is_public_1v1 = (g.mode in ("blitz_3m", "rapid_10m") and g.ended_at is not None)
        is_friend_game = False
        if not is_public_1v1 and user.id not in (g.white_user_id, g.black_user_id):
            other_id = g.white_user_id or g.black_user_id
            if other_id is not None:
                pk = _pair_key(user.id, other_id)
                fr = db.scalar(select(Friendship).where(Friendship.pair_key == pk, Friendship.status == "accepted"))
                is_friend_game = fr is not None
        if user.role != "admin" and not is_public_1v1 and not is_friend_game and user.id not in (g.white_user_id, g.black_user_id):
            raise HTTPException(status_code=403, detail="Not authorized to review this game.")

        existing = db.get(GameReview, game_id)
        if existing is not None:
            plies_cached = json.loads(existing.ply_analysis_json)
            return {
                "game_id": game_id,
                "white_accuracy": existing.white_accuracy,
                "black_accuracy": existing.black_accuracy,
                "white_acpl": g.white_acpl,
                "black_acpl": g.black_acpl,
                "summary": summarize_review_plies(plies_cached),
                "plies": plies_cached,
            }

        moves_list = [u for u in g.moves_uci.split() if u]
        try:
            report = analyze_game_moves(moves_list, cfg.analysis_engine_bin, depth=cfg.review_depth)
        except Exception as e:
            raise HTTPException(
                status_code=503,
                detail=f"Analysis engine failed (try again): {e}",
            ) from e
        g.white_acpl = report["white_acpl"]
        g.black_acpl = report["black_acpl"]
        rev = GameReview(
            game_id=g.id,
            white_accuracy=report["white_accuracy"],
            black_accuracy=report["black_accuracy"],
            ply_analysis_json=json.dumps(report["plies"]),
        )
        db.add(rev)
        db.commit()
        return {"game_id": g.id, **report}

    @app.get("/me/games")
    def my_games(user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> dict:
        games = db.scalars(
            select(Game)
            .where(or_(Game.white_user_id == user.id, Game.black_user_id == user.id))
            .order_by(Game.created_at.desc())
            .limit(50)
        ).all()
        return {
            "games": [
                {
                    "id": g.id,
                    "mode": g.mode,
                    "bot_id": g.bot_id,
                    "is_rated": g.is_rated,
                    "result": g.result,
                    "termination": g.termination,
                    "white_elo_after": g.white_elo_after,
                    "black_elo_after": g.black_elo_after,
                    "white_acpl": g.white_acpl,
                    "black_acpl": g.black_acpl,
                    "created_at": g.created_at.isoformat(),
                }
                for g in games
            ]
        }

    @app.get("/games/{game_id}/pgn")
    def get_game_pgn(
        game_id: str,
        user: User = Depends(get_current_user),
        db: Session = Depends(get_db),
    ) -> dict:
        g = db.get(Game, game_id)
        if g is None:
            raise HTTPException(status_code=404, detail="Game not found.")
        return {"game_id": g.id, "pgn": g.pgn_text or ""}

    @app.get("/me/openings")
    def get_my_openings(
        user: User = Depends(get_current_user),
        db: Session = Depends(get_db),
    ) -> dict:
        games = db.scalars(
            select(Game)
            .where(or_(Game.white_user_id == user.id, Game.black_user_id == user.id))
            .order_by(Game.created_at.desc())
            .limit(150)
        ).all()
        buckets: dict[str, dict] = {}
        for g in games:
            moves = [u for u in g.moves_uci.split() if u]
            if len(moves) < 2:
                continue
            b = chess.Board()
            sans: list[str] = []
            for idx, u in enumerate(moves[:4]):
                try:
                    mv = chess.Move.from_uci(u)
                    if mv not in b.legal_moves:
                        break
                    sans.append(b.san(mv))
                    b.push(mv)
                except Exception:
                    break
            if not sans:
                continue
            parts = []
            for i in range(0, len(sans), 2):
                no = (i // 2) + 1
                if i + 1 < len(sans):
                    parts.append(f"{no}. {sans[i]} {sans[i + 1]}")
                else:
                    parts.append(f"{no}. {sans[i]}")
            line = " ".join(parts)
            color = "white" if g.white_user_id == user.id else "black"
            key = f"{color}:{line}"
            rec = buckets.setdefault(key, {"color": color, "line": line, "games": 0, "wins": 0, "draws": 0, "losses": 0})
            rec["games"] += 1
            if g.result == "1/2-1/2":
                rec["draws"] += 1
            elif (g.result == "1-0" and color == "white") or (g.result == "0-1" and color == "black"):
                rec["wins"] += 1
            elif g.result in ("1-0", "0-1"):
                rec["losses"] += 1

        openings = sorted(buckets.values(), key=lambda r: r["games"], reverse=True)[:25]
        for o in openings:
            o["win_pct"] = round(100.0 * o["wins"] / max(1, o["games"]), 1)
        return {"count": len(openings), "openings": openings}

    # ---------------- Friends & Live Presence ----------------
    def _pair_key(u1_id: str, u2_id: str) -> str:
        a, b = sorted((u1_id, u2_id))
        return f"{a}:{b}"

    @app.post("/me/heartbeat")
    def heartbeat(user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> dict:
        user.last_seen_at = utcnow()
        db.commit()
        return {"online": True, "last_seen_at": user.last_seen_at.isoformat()}

    @app.get("/friends")
    def list_friends(user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> dict:
        rows = db.scalars(
            select(Friendship).where(
                or_(Friendship.requester_id == user.id, Friendship.addressee_id == user.id)
            )
        ).all()
        accepted: list[dict] = []
        pending_in: list[dict] = []
        pending_out: list[dict] = []

        for fr in rows:
            other_id = fr.addressee_id if fr.requester_id == user.id else fr.requester_id
            other = db.get(User, other_id)
            if other is None:
                continue
            item = {
                "friendship_id": fr.id,
                "user_id": other.id,
                "username": other.username,
                "role": other.role,
                "avatar_url": other.avatar_url,
                "elo_blitz": other.elo_blitz,
                "elo_rapid": other.elo_rapid,
                "is_online": hub.is_user_online(other.id, other.last_seen_at),
                "created_at": other.created_at.isoformat(),
            }
            if fr.status == "accepted":
                accepted.append(item)
            elif fr.status == "pending":
                if fr.addressee_id == user.id:
                    pending_in.append(item)
                else:
                    pending_out.append(item)

        accepted.sort(key=lambda x: (not x["is_online"], x["username"]))
        return {"friends": accepted, "pending_incoming": pending_in, "pending_outgoing": pending_out}

    @app.post("/friends/request", status_code=201)
    async def request_friend(
        body: FriendRequestIn,
        user: User = Depends(get_current_user),
        db: Session = Depends(get_db),
    ) -> dict:
        target_uname = body.target_username.strip().lower()
        target = db.scalar(select(User).where(User.username == target_uname))
        if target is None or not target.email_verified:
            raise HTTPException(status_code=404, detail="Player not found.")
        if target.id == user.id:
            raise HTTPException(status_code=400, detail="Cannot add yourself as a friend.")

        pk = _pair_key(user.id, target.id)
        existing = db.scalar(select(Friendship).where(Friendship.pair_key == pk))
        if existing is not None:
            if existing.status == "accepted":
                raise HTTPException(status_code=409, detail="Already friends.")
            if existing.status == "pending":
                raise HTTPException(status_code=409, detail="Friend request already pending.")
            existing.requester_id = user.id
            existing.addressee_id = target.id
            existing.status = "pending"
            db.commit()
            fr = existing
        else:
            fr = Friendship(pair_key=pk, requester_id=user.id, addressee_id=target.id, status="pending")
            db.add(fr)
            db.commit()

        await hub.notify_user(target.id, {
            "type": "friend_request",
            "friendship_id": fr.id,
            "from_username": user.username,
        })
        return {"friendship_id": fr.id, "status": fr.status, "to_username": target.username}

    @app.post("/friends/{friendship_id}/accept")
    async def accept_friend(
        friendship_id: str,
        user: User = Depends(get_current_user),
        db: Session = Depends(get_db),
    ) -> dict:
        fr = db.get(Friendship, friendship_id)
        if fr is None or fr.addressee_id != user.id:
            raise HTTPException(status_code=404, detail="Friend request not found.")
        fr.status = "accepted"
        db.commit()
        await hub.notify_user(fr.requester_id, {
            "type": "friend_accepted",
            "friendship_id": fr.id,
            "username": user.username,
        })
        return {"friendship_id": fr.id, "status": "accepted"}

    @app.post("/friends/{friendship_id}/decline")
    def decline_friend(
        friendship_id: str,
        user: User = Depends(get_current_user),
        db: Session = Depends(get_db),
    ) -> dict:
        fr = db.get(Friendship, friendship_id)
        if fr is None or (user.id not in (fr.requester_id, fr.addressee_id)):
            raise HTTPException(status_code=404, detail="Friend request not found.")
        fr.status = "declined"
        db.commit()
        return {"friendship_id": fr.id, "status": "declined"}

    # ---------------- Online 1v1 Challenges (3m / 10m) & Live Watch ----------------
    @app.post("/challenges", status_code=201)
    async def create_challenge(
        body: ChallengeCreateIn,
        user: User = Depends(get_current_user),
        db: Session = Depends(get_db),
    ) -> dict:
        if body.time_control not in ("60+0", "180+0", "180+2", "600+0"):
            raise HTTPException(status_code=400, detail="Supported time controls: 60+0, 180+0, 180+2, 600+0.")

        target_id: str | None = None
        target_uname: str | None = None
        if body.to_username:
            target = db.scalar(select(User).where(User.username == body.to_username.strip().lower()))
            if target is None or not target.email_verified:
                raise HTTPException(status_code=404, detail="Target player not found.")
            if target.id == user.id:
                raise HTTPException(status_code=400, detail="Cannot challenge yourself.")
            target_id = target.id
            target_uname = target.username

        ch = Challenge(
            from_user_id=user.id,
            to_user_id=target_id,
            time_control=body.time_control,
            rated=bool(body.rated),
            status="open",
            expires_at=utcnow() + timedelta(minutes=5),
        )
        db.add(ch)
        db.commit()

        if target_id is not None:
            await hub.notify_user(target_id, {
                "type": "challenge_received",
                "challenge_id": ch.id,
                "from_username": user.username,
                "time_control": ch.time_control,
                "rated": ch.rated,
            })

        return {
            "challenge_id": ch.id,
            "to_username": target_uname,
            "time_control": ch.time_control,
            "rated": ch.rated,
            "status": ch.status,
        }

    @app.get("/challenges")
    def list_challenges(user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> dict:
        now = utcnow()
        rows = db.scalars(
            select(Challenge).where(Challenge.status == "open")
        ).all()
        incoming: list[dict] = []
        open_lobby: list[dict] = []
        outgoing: list[dict] = []

        for ch in rows:
            exp = ch.expires_at if ch.expires_at.tzinfo else ch.expires_at.replace(tzinfo=timezone.utc)
            if now > exp:
                ch.status = "expired"
                continue
            sender = db.get(User, ch.from_user_id)
            if sender is None:
                continue
            item = {
                "challenge_id": ch.id,
                "from_username": sender.username,
                "from_avatar": sender.avatar_url,
                "from_elo": sender.elo_blitz if ch.time_control in ("60+0", "180+0", "180+2") else sender.elo_rapid,
                "time_control": ch.time_control,
                "rated": ch.rated,
                "expires_at": exp.isoformat(),
            }
            if ch.from_user_id == user.id:
                outgoing.append(item)
            elif ch.to_user_id == user.id:
                incoming.append(item)
            elif ch.to_user_id is None:
                open_lobby.append(item)
        db.commit()
        return {"incoming": incoming, "open_lobby": open_lobby, "outgoing": outgoing}

    @app.post("/challenges/{challenge_id}/accept")
    async def accept_challenge(
        challenge_id: str,
        user: User = Depends(get_current_user),
        db: Session = Depends(get_db),
    ) -> dict:
        ch = db.get(Challenge, challenge_id)
        if ch is None or ch.status != "open":
            raise HTTPException(status_code=404, detail="Open challenge not found.")
        exp = ch.expires_at if ch.expires_at.tzinfo else ch.expires_at.replace(tzinfo=timezone.utc)
        if utcnow() > exp:
            ch.status = "expired"
            db.commit()
            raise HTTPException(status_code=410, detail="Challenge has expired.")
        if ch.from_user_id == user.id:
            raise HTTPException(status_code=400, detail="Cannot accept your own challenge.")
        if ch.to_user_id is not None and ch.to_user_id != user.id:
            raise HTTPException(status_code=403, detail="This challenge is directed to another player.")

        sender = db.get(User, ch.from_user_id)
        if sender is None:
            raise HTTPException(status_code=404, detail="Challenger no longer exists.")

        pair = [sender, user]
        random.shuffle(pair)
        white_u, black_u = pair[0], pair[1]
        mode = "blitz_3m" if ch.time_control in ("60+0", "180+0", "180+2") else "rapid_10m"
        match_id = new_uuid()

        g = Game(
            id=match_id,
            mode=mode,
            time_control=ch.time_control,
            is_rated=ch.rated,
            white_user_id=white_u.id,
            black_user_id=black_u.id,
            result="*",
            termination="ongoing",
        )
        db.add(g)
        ch.status = "accepted"
        ch.match_id = match_id
        db.commit()

        room = hub.create_room(match_id, mode, ch.time_control, ch.rated, white_u, black_u)
        await hub.notify_user(sender.id, {
            "type": "challenge_accepted",
            "challenge_id": ch.id,
            "match_id": match_id,
            "opponent": user.username,
            "time_control": ch.time_control,
        })
        return {"match_id": match_id, "room": room.snapshot()}

    @app.post("/challenges/{challenge_id}/cancel")
    def cancel_challenge(
        challenge_id: str,
        user: User = Depends(get_current_user),
        db: Session = Depends(get_db),
    ) -> dict:
        ch = db.get(Challenge, challenge_id)
        if ch is None or ch.status != "open":
            raise HTTPException(status_code=404, detail="Open challenge not found.")
        if user.id not in (ch.from_user_id, ch.to_user_id):
            raise HTTPException(status_code=403, detail="Not authorized to cancel this challenge.")
        ch.status = "cancelled"
        db.commit()
        return {"challenge_id": ch.id, "status": "cancelled"}

    @app.get("/matches/live")
    def list_live_matches(user: User = Depends(get_current_user)) -> dict:
        return {"matches": hub.list_live_matches()}

    @app.get("/matches/{match_id}")
    def get_match_state(
        match_id: str,
        user: User = Depends(get_current_user),
        db: Session = Depends(get_db),
    ) -> dict:
        room = hub.rooms.get(match_id)
        if room is not None:
            return room.snapshot()
        g = db.get(Game, match_id)
        if g is None:
            raise HTTPException(status_code=404, detail="Match not found.")
        return {
            "match_id": g.id,
            "mode": g.mode,
            "time_control": g.time_control,
            "status": "finished" if g.ended_at else "ongoing",
            "result": g.result,
            "termination": g.termination,
            "fen": g.final_fen,
            "moves_uci": [u for u in g.moves_uci.split() if u],
            "white_elo_after": g.white_elo_after,
            "black_elo_after": g.black_elo_after,
            "white_acpl": g.white_acpl,
            "black_acpl": g.black_acpl,
        }

    @app.websocket("/ws/presence")
    async def ws_presence(websocket: WebSocket, token: str = "") -> None:
        with SessionLocal() as db:
            user = _authenticate_token(token, db)
            if user is None:
                await websocket.close(code=4401)
                return
            user_id = user.id
            user.last_seen_at = utcnow()
            db.commit()

        await websocket.accept()
        hub.presence_sockets.setdefault(user_id, set()).add(websocket)
        await websocket.send_text(json.dumps({"type": "presence_ready", "user_id": user_id}))
        try:
            while True:
                _ = await websocket.receive_text()
                with SessionLocal() as db:
                    u = db.get(User, user_id)
                    if u is not None:
                        u.last_seen_at = utcnow()
                        db.commit()
        except WebSocketDisconnect:
            pass
        finally:
            hub.presence_sockets.get(user_id, set()).discard(websocket)

    @app.websocket("/ws/match/{match_id}")
    async def ws_match(websocket: WebSocket, match_id: str, token: str = "") -> None:
        with SessionLocal() as db:
            user = _authenticate_token(token, db)
            if user is None:
                await websocket.close(code=4401)
                return
            user_id = user.id

        room = hub.rooms.get(match_id)
        if room is None:
            await websocket.close(code=4404)
            return

        role = room.role_for_user(user_id)
        await websocket.accept()
        room.sockets[websocket] = role
        await websocket.send_text(json.dumps({"type": "joined", "role": role, **room.snapshot()}))
        if role == "spectator":
            await hub.broadcast_room(room, room.snapshot())

        try:
            while True:
                raw = await websocket.receive_text()
                try:
                    msg = json.loads(raw)
                except Exception:
                    await websocket.send_text(json.dumps({"type": "error", "detail": "Malformed JSON frame."}))
                    continue
                if not isinstance(msg, dict):
                    continue
                await hub.handle_player_action(room, role, msg, websocket)
        except WebSocketDisconnect:
            pass
        finally:
            room.sockets.pop(websocket, None)
            if room.status == "ongoing":
                await hub.broadcast_room(room, room.snapshot())

    return app
