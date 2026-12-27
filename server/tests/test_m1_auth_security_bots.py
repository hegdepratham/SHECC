import hashlib
import io
import sys
from pathlib import Path

import chess
from fastapi.testclient import TestClient
from PIL import Image

ROOT_DIR = Path(__file__).resolve().parent.parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from server.app import create_app  # noqa: E402
from server.chess_services import BOT_CATALOG, acpl_to_perf_elo, compute_rated_1v1_update  # noqa: E402
from server.config import Settings  # noqa: E402


def _make_test_client(tmp_path: Path, with_admin: bool = True) -> TestClient:
    cfg = Settings(
        env="dev",
        secret_key="test-secret-key-at-least-32-chars-long-shecc",
        database_url=f"sqlite:///{(tmp_path / 'test.db').as_posix()}",
        upload_dir=tmp_path / "uploads",
        smtp_host="localhost",
        smtp_port=587,
        smtp_user="",
        smtp_password="",
        smtp_from="noreply@shecc.local",
        admin_email="ptm@shecc.local",
        admin_phone="+919999999999",
        admin_password="AdminStrongPassword123!" if with_admin else "",
        analysis_engine_bin=ROOT_DIR / "chess_clone.exe",
    )
    app = create_app(cfg)
    return TestClient(app)


def _file_sha256(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest() if p.exists() else ""


def test_signup_otp_recovery_token_version_and_admin_guard(tmp_path: Path) -> None:
    client = _make_test_client(tmp_path, with_admin=True)

    # Reserved 'ptm' rejected on signup; short <5 char username rejected; bad phone rejected
    assert client.post("/auth/signup", json={"username": "ptm", "email": "a@b.com", "phone": "+919876543210", "password": "Password123!"}).status_code == 400
    assert client.post("/auth/signup", json={"username": "alex", "email": "a@b.com", "phone": "+919876543210", "password": "Password123!"}).status_code == 400
    assert client.post("/auth/signup", json={"username": "alex99", "email": "a@b.com", "phone": "9876543210", "password": "Password123!"}).status_code == 400

    # Valid signup
    r_su = client.post("/auth/signup", json={
        "username": "alex_99",
        "email": "alex99@example.com",
        "phone": "+919876543211",
        "password": "Password123!",
    })
    assert r_su.status_code == 201
    otp = r_su.json()["dev_otp_preview"]
    assert len(otp) == 6

    # Duplicate email/phone/username rejected cleanly
    assert client.post("/auth/signup", json={"username": "other99", "email": "alex99@example.com", "phone": "+919876543299", "password": "Password123!"}).status_code == 409
    assert client.post("/auth/signup", json={"username": "other99", "email": "other99@example.com", "phone": "+919876543211", "password": "Password123!"}).status_code == 409

    # Login blocked before OTP verification
    assert client.post("/auth/login", json={"identifier": "alex_99", "password": "Password123!"}).status_code == 403

    # Verify wrong OTP fails, then correct OTP activates user with Elo 400 & created_at
    assert client.post("/auth/verify-email", json={"email": "alex99@example.com", "code": "000000"}).status_code == 400
    r_ver = client.post("/auth/verify-email", json={"email": "alex99@example.com", "code": otp})
    assert r_ver.status_code == 200
    tok1 = r_ver.json()["access_token"]
    u = r_ver.json()["user"]
    assert u["role"] == "user"
    assert u["elo_blitz"] == 400
    assert u["elo_rapid"] == 400
    assert "created_at" in u

    # Normal user blocked from admin ptm endpoints
    assert client.get("/admin/ptm-status", headers={"Authorization": f"Bearer {tok1}"}).status_code == 403
    assert client.get("/admin/users", headers={"Authorization": f"Bearer {tok1}"}).status_code == 403

    # Password recovery invalidates old JWT via token_version bump
    r_rec = client.post("/auth/recover/request", json={"email": "alex99@example.com"})
    assert r_rec.status_code == 200
    rec_otp = r_rec.json()["dev_otp_preview"]
    r_conf = client.post("/auth/recover/confirm", json={
        "email": "alex99@example.com",
        "code": rec_otp,
        "new_password": "NewPassword456!",
    })
    assert r_conf.status_code == 200

    # Old token MUST fail immediately with 401
    assert client.get("/me", headers={"Authorization": f"Bearer {tok1}"}).status_code == 401

    # New password works using email OR username
    r_log2 = client.post("/auth/login", json={"identifier": "alex99@example.com", "password": "NewPassword456!"})
    assert r_log2.status_code == 200
    tok2 = r_log2.json()["access_token"]
    assert client.get("/me", headers={"Authorization": f"Bearer {tok2}"}).status_code == 200

    # Rolling session refresh: old revoked token gets 401, valid token gets fresh JWT
    assert client.post("/auth/refresh", headers={"Authorization": f"Bearer {tok1}"}).status_code == 401
    r_ref = client.post("/auth/refresh", headers={"Authorization": f"Bearer {tok2}"})
    assert r_ref.status_code == 200
    tok3 = r_ref.json()["access_token"]
    assert client.get("/me", headers={"Authorization": f"Bearer {tok3}"}).status_code == 200

    # Public profile games history endpoint (never leaks email/phone/password_hash)
    r_ug = client.get("/users/alex_99/games", headers={"Authorization": f"Bearer {tok3}"})
    assert r_ug.status_code == 200
    assert r_ug.json()["username"] == "alex_99"
    assert isinstance(r_ug.json()["games"], list)

    # Admin 'ptm' bootstrap logs in and passes admin guard
    r_adm = client.post("/auth/login", json={"identifier": "ptm", "password": "AdminStrongPassword123!"})
    assert r_adm.status_code == 200
    adm_tok = r_adm.json()["access_token"]
    assert r_adm.json()["user"]["role"] == "admin"
    r_st = client.get("/admin/ptm-status", headers={"Authorization": f"Bearer {adm_tok}"})
    assert r_st.status_code == 200
    assert r_st.json()["isolation_enforced"] is True
    # Admin 'ptm' can access own DNA, mistakes & bot feedback
    adm_h = {"Authorization": f"Bearer {adm_tok}"}
    assert client.get("/ptm/dna", headers=adm_h).status_code == 200
    assert client.get("/ptm/mistakes", headers=adm_h).status_code == 200
    assert client.post("/bots/feedback", headers=adm_h, json={"bot_id": "ptm_clone", "vote": "like_me"}).status_code == 200

    # Admin 'ptm' can list registered users (never exposing password hashes)
    r_users = client.get("/admin/users", headers={"Authorization": f"Bearer {adm_tok}"})
    assert r_users.status_code == 200
    u_payload = r_users.json()
    assert u_payload["count"] >= 2
    usernames = {row["username"] for row in u_payload["users"]}
    assert "ptm" in usernames and "alex_99" in usernames
    for row in u_payload["users"]:
        assert "password_hash" not in row
        assert "token_version" not in row
    alex_row = next(row for row in u_payload["users"] if row["username"] == "alex_99")
    assert alex_row["email"] == "alex99@example.com"
    assert alex_row["phone"] == "+919876543211"

    # Non-admin blocked from CRUD routes
    assert client.post("/admin/users", headers={"Authorization": f"Bearer {tok2}"}, json={
        "username": "nope_u", "email": "nope@example.com", "phone": "+919876543288", "password": "Password123!"
    }).status_code == 403
    assert client.delete(f"/admin/users/{alex_row['id']}", headers={"Authorization": f"Bearer {tok2}"}).status_code == 403

    # Admin creates, edits, resets password (revoking old token) and deletes a user
    adm_hdr = {"Authorization": f"Bearer {adm_tok}"}
    r_add = client.post("/admin/users", headers=adm_hdr, json={
        "username": "friend_one",
        "email": "friend1@example.com",
        "phone": "+919876543222",
        "password": "TempPassword1!",
        "elo_blitz": 750,
    })
    assert r_add.status_code == 201
    fid = r_add.json()["id"]
    assert r_add.json()["elo_blitz"] == 750
    assert "password_hash" not in r_add.json()

    r_edit = client.patch(f"/admin/users/{fid}", headers=adm_hdr, json={
        "username": "friend_edited",
        "elo_blitz": 300,  # clamped to floor 400
        "elo_rapid": 900,
        "new_password": "ResetPassword9!",
    })
    assert r_edit.status_code == 200
    assert r_edit.json()["username"] == "friend_edited"
    assert r_edit.json()["elo_blitz"] == 400
    assert r_edit.json()["elo_rapid"] == 900
    assert client.post("/auth/login", json={"identifier": "friend_edited", "password": "ResetPassword9!"}).status_code == 200

    # Cannot delete admin ptm
    ptm_row = next(row for row in u_payload["users"] if row["username"] == "ptm")
    assert client.delete(f"/admin/users/{ptm_row['id']}", headers=adm_hdr).status_code == 400

    # Deleting friend succeeds and removes row
    r_del = client.delete(f"/admin/users/{fid}", headers=adm_hdr)
    assert r_del.status_code == 200 and r_del.json()["deleted_id"] == fid
    rem_names = {row["username"] for row in client.get("/admin/users", headers=adm_hdr).json()["users"]}
    assert "friend_edited" not in rem_names


def test_otp_lockout_and_pfp_sanitization(tmp_path: Path) -> None:
    client = _make_test_client(tmp_path)
    r_su = client.post("/auth/signup", json={
        "username": "maya_chess",
        "email": "maya@example.com",
        "phone": "+919876543222",
        "password": "Password123!",
    })
    otp = r_su.json()["dev_otp_preview"]

    # 5 wrong attempts lock challenge on 6th attempt
    for _ in range(5):
        assert client.post("/auth/verify-email", json={"email": "maya@example.com", "code": "123456" if otp != "123456" else "654321"}).status_code == 400
    assert client.post("/auth/verify-email", json={"email": "maya@example.com", "code": otp}).status_code == 429

    # Recover flow re-issues OTP & verifies
    rec_otp = client.post("/auth/recover/request", json={"email": "maya@example.com"}).json()["dev_otp_preview"]
    assert client.post("/auth/recover/confirm", json={"email": "maya@example.com", "code": rec_otp, "new_password": "Password999!"}).status_code == 200
    tok = client.post("/auth/login", json={"identifier": "maya_chess", "password": "Password999!"}).json()["access_token"]
    hdr = {"Authorization": f"Bearer {tok}"}

    # Reject fake PNG payload & oversized image
    assert client.post("/me/avatar", headers=hdr, files={"file": ("evil.png", b"<script>alert(1)</script>", "image/png")}).status_code == 400
    assert client.post("/me/avatar", headers=hdr, files={"file": ("big.png", b"A" * (600 * 1024), "image/png")}).status_code == 413

    # Valid JPEG re-encoded safely to 256x256 PNG
    buf = io.BytesIO()
    Image.new("RGB", (320, 200), color=(40, 120, 220)).save(buf, format="JPEG")
    r_up = client.post("/me/avatar", headers=hdr, files={"file": ("avatar.jpg", buf.getvalue(), "image/jpeg")})
    assert r_up.status_code == 200
    av_url = r_up.json()["avatar_url"]
    assert av_url.startswith("/uploads/pfp/")
    assert client.get(av_url).status_code == 200
    assert client.get("/uploads/pfp/..secret.png").status_code == 400


def test_bot_ladder_ptm_isolation_and_game_review(tmp_path: Path) -> None:
    client = _make_test_client(tmp_path)
    otp = client.post("/auth/signup", json={
        "username": "rohan_01",
        "email": "rohan@example.com",
        "phone": "+919876543233",
        "password": "Password123!",
    }).json()["dev_otp_preview"]
    tok = client.post("/auth/verify-email", json={"email": "rohan@example.com", "code": otp}).json()["access_token"]
    hdr = {"Authorization": f"Bearer {tok}"}

    # Verify 200..2700 (+300 step) ladder + ptm bots
    bots = client.get("/bots").json()["bots"]
    ladder_elos = [b["target_elo"] for b in bots if b["category"] == "ladder"]
    assert ladder_elos == [200, 500, 800, 1100, 1400, 1700, 2000, 2300, 2600, 2700]

    style_p = ROOT_DIR / "data" / "style_profile.json"
    book_p = ROOT_DIR / "data" / "opening_book.tsv"
    style_hash_before = _file_sha256(style_p)
    book_hash_before = _file_sha256(book_p)

    # Play move from ptm_clone and engine_200 -> record game -> ensure zero mutation to ptm clone brain or user Elo
    r_mv = client.post("/bots/play-move", headers=hdr, json={"fen": chess.STARTING_FEN, "bot_id": "ptm_clone", "ply": 0, "seed": 42})
    assert r_mv.status_code == 200
    mv_data = r_mv.json()
    assert chess.Move.from_uci(mv_data["uci"]) in chess.Board().legal_moves
    assert isinstance(mv_data.get("rationale"), str) and len(mv_data["rationale"]) > 0

    # Verify ptm DNA, ptm mistakes & bot feedback are strictly restricted to admin 'ptm'
    assert client.get("/ptm/dna", headers=hdr).status_code == 403
    assert client.get("/ptm/mistakes", headers=hdr).status_code == 403
    assert client.post("/bots/feedback", headers=hdr, json={"bot_id": "ptm_clone", "vote": "like_me"}).status_code == 403

    # Each user gets only their own mistakes via /me/mistakes (initially empty for new user)
    r_my_mis = client.get("/me/mistakes", headers=hdr)
    assert r_my_mis.status_code == 200
    assert r_my_mis.json()["count"] == 0

    r_an = client.post("/bots/analyze-position", headers=hdr, json={"fen": chess.STARTING_FEN, "depth": 4})
    assert r_an.status_code == 200
    assert "eval_cp" in r_an.json() and "best_uci" in r_an.json()

    r_fin = client.post("/bots/finish-game", headers=hdr, json={
        "bot_id": "ptm_clone",
        "human_color": "white",
        "moves_uci": ["e2e4", "e7e5", "f1c4", "b8c6", "d1h5", "g8f6", "h5f7"],
        "result": "1-0",
        "termination": "checkmate",
    })
    assert r_fin.status_code == 200
    assert r_fin.json()["is_rated"] is False
    assert r_fin.json()["elo_blitz"] == 400
    assert r_fin.json()["bot_milestone"]["wins"] == 1
    gid = r_fin.json()["game_id"]

    # Confirm ptm clone files are untouched byte-for-byte
    assert _file_sha256(style_p) == style_hash_before
    assert _file_sha256(book_p) == book_hash_before

    # Post-Game Engine Review produces per-move classifications, summary counts & accuracy
    r_rev = client.post(f"/games/{gid}/review", headers=hdr)
    assert r_rev.status_code == 200
    rev = r_rev.json()
    assert len(rev["plies"]) == 7
    assert 0.0 <= rev["white_accuracy"] <= 100.0
    assert 0.0 <= rev["black_accuracy"] <= 100.0
    assert "summary" in rev and "white" in rev["summary"] and "black" in rev["summary"]
    assert any(p["label"] in ("Best", "Great", "Brilliant", "Excellent", "Good", "Inaccuracy", "Mistake", "Miss", "Blunder") for p in rev["plies"])

    # v3.4.0: PGN export, personal openings & 1+0 / 3+2 time controls
    r_pgn = client.get(f"/games/{gid}/pgn", headers=hdr)
    assert r_pgn.status_code == 200 and "1. e4" in r_pgn.json()["pgn"]
    r_ops = client.get("/me/openings", headers=hdr)
    assert r_ops.status_code == 200 and r_ops.json()["count"] >= 1
    assert client.post("/challenges", headers=hdr, json={"time_control": "60+0"}).status_code == 201
    assert client.post("/challenges", headers=hdr, json={"time_control": "180+2"}).status_code == 201

    # Force-update gate: /app/version works, older X-Shecc-App-Version returns 426 Upgrade Required
    r_ver = client.get("/app/version")
    assert r_ver.status_code == 200
    assert r_ver.json()["min_version"] == "3.4.0"
    r_old = client.get("/bots", headers={"X-Shecc-App-Version": "3.3.0"})
    assert r_old.status_code == 426
    assert "update_url" in r_old.json()
    assert client.get("/bots", headers={"X-Shecc-App-Version": "3.4.0"}).status_code == 200


def test_anti_inflation_elo_floor_and_acpl_cap() -> None:
    # Cannot drop below 400
    res_floor = compute_rated_1v1_update(
        white_elo=400, black_elo=400,
        white_games_count=1, black_games_count=1,
        white_perf_elo=400, black_perf_elo=400,
        white_acpl=160.0, black_acpl=120.0,
        result="0-1",
    )
    assert res_floor.white_elo_after == 400

    # A ~900-strength player (ACPL ~95 -> perf_elo 900) repeatedly winning games
    # cannot be inflated past perf_elo + 150 (= 1050), never jumping to 1300!
    assert acpl_to_perf_elo(95.0) == 900
    w_elo = 1045
    w_perf = 900
    for i in range(10):
        upd = compute_rated_1v1_update(
            white_elo=w_elo, black_elo=1100,
            white_games_count=10 + i, black_games_count=10,
            white_perf_elo=w_perf, black_perf_elo=900,
            white_acpl=95.0, black_acpl=110.0,
            result="1-0",
            recent_same_pair_games=i,
        )
        w_elo = upd.white_elo_after
        w_perf = upd.white_perf_elo_after
    assert w_elo <= 1050
