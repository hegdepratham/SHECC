import sys
from pathlib import Path

from fastapi.testclient import TestClient

ROOT_DIR = Path(__file__).resolve().parent.parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from server.app import create_app  # noqa: E402
from server.config import Settings  # noqa: E402


def _make_client(tmp_path: Path) -> TestClient:
    cfg = Settings(
        env="dev",
        secret_key="test-secret-key-at-least-32-chars-long-shecc",
        database_url=f"sqlite:///{(tmp_path / 'm2.db').as_posix()}",
        upload_dir=tmp_path / "uploads",
        smtp_host="localhost",
        smtp_port=587,
        smtp_user="",
        smtp_password="",
        smtp_from="noreply@shecc.local",
        admin_email="ptm@shecc.local",
        admin_phone="+919999999999",
        admin_password="AdminStrongPassword123!",
        analysis_engine_bin=ROOT_DIR / "chess_clone.exe",
    )
    return TestClient(create_app(cfg))


def _register_and_login(client: TestClient, username: str, email: str, phone: str) -> tuple[str, str]:
    r1 = client.post("/auth/signup", json={"username": username, "email": email, "phone": phone, "password": "Password123!"})
    assert r1.status_code == 201
    otp = r1.json()["dev_otp_preview"]
    r2 = client.post("/auth/verify-email", json={"email": email, "code": otp})
    assert r2.status_code == 200
    return r2.json()["access_token"], r2.json()["user"]["id"]


def test_friends_online_indicator_1v1_spectator_and_rated_elo(tmp_path: Path) -> None:
    with _make_client(tmp_path) as client:
        tok_a, id_a = _register_and_login(client, "player_alpha", "alpha@example.com", "+919800000001")
        tok_b, id_b = _register_and_login(client, "player_bravo", "bravo@example.com", "+919800000002")
        tok_c, _ = _register_and_login(client, "watcher_charlie", "charlie@example.com", "+919800000003")

        hdr_a = {"Authorization": f"Bearer {tok_a}"}
        hdr_b = {"Authorization": f"Bearer {tok_b}"}
        hdr_c = {"Authorization": f"Bearer {tok_c}"}

        # Friend request -> accept -> visible with online indicator
        r_fr = client.post("/friends/request", headers=hdr_a, json={"target_username": "player_bravo"})
        assert r_fr.status_code == 201
        fid = r_fr.json()["friendship_id"]

        in_b = client.get("/friends", headers=hdr_b).json()["pending_incoming"]
        assert len(in_b) == 1 and in_b[0]["username"] == "player_alpha"
        assert client.post(f"/friends/{fid}/accept", headers=hdr_b).status_code == 200

        friends_a = client.get("/friends", headers=hdr_a).json()["friends"]
        assert len(friends_a) == 1
        assert friends_a[0]["username"] == "player_bravo"
        assert friends_a[0]["is_online"] is True

        # 3-minute challenge (180+0) -> accept -> match room opens
        r_ch = client.post("/challenges", headers=hdr_a, json={"to_username": "player_bravo", "time_control": "180+0", "rated": True})
        assert r_ch.status_code == 201
        cid = r_ch.json()["challenge_id"]
        assert len(client.get("/challenges", headers=hdr_b).json()["incoming"]) == 1

        r_acc = client.post(f"/challenges/{cid}/accept", headers=hdr_b)
        assert r_acc.status_code == 200
        mid = r_acc.json()["match_id"]
        snap = r_acc.json()["room"]
        white_tok = tok_a if snap["white"]["id"] == id_a else tok_b
        black_tok = tok_b if snap["white"]["id"] == id_a else tok_a

        # Live Watch feed lists the active 1v1 match
        live = client.get("/matches/live", headers=hdr_c).json()["matches"]
        assert len(live) == 1 and live[0]["match_id"] == mid

        with client.websocket_connect(f"/ws/match/{mid}?token={white_tok}") as ws_w, \
             client.websocket_connect(f"/ws/match/{mid}?token={black_tok}") as ws_b, \
             client.websocket_connect(f"/ws/match/{mid}?token={tok_c}") as ws_spec:

            j_w = ws_w.receive_json()
            j_b = ws_b.receive_json()
            j_s = ws_spec.receive_json()
            assert j_w["role"] == "white"
            assert j_b["role"] == "black"
            assert j_s["role"] == "spectator"

            # Spectator attempting to move must be rejected
            ws_spec.send_json({"type": "move", "uci": "e2e4"})
            err_spec = None
            for _ in range(5):
                msg = ws_spec.receive_json()
                if msg["type"] == "error":
                    err_spec = msg
                    break
            assert err_spec is not None

            # Black attempting to move out of turn must be rejected
            ws_b.send_json({"type": "move", "uci": "e7e5"})
            err_turn = None
            for _ in range(5):
                msg = ws_b.receive_json()
                if msg["type"] == "error":
                    err_turn = msg
                    break
            assert err_turn is not None

            # Play Scholar's Mate: 1.e4 e5 2.Bc4 Nc6 3.Qh5 Nf6 4.Qxf7#
            seq = [
                (ws_w, "e2e4"), (ws_b, "e7e5"),
                (ws_w, "f1c4"), (ws_b, "b8c6"),
                (ws_w, "d1h5"), (ws_b, "g8f6"),
                (ws_w, "h5f7"),
            ]
            last_w = last_s = None
            for ws_mover, uci in seq:
                ws_mover.send_json({"type": "move", "uci": uci})
                while True:
                    m_w = ws_w.receive_json()
                    if m_w["type"] == "state" and m_w["last_move"] == uci:
                        last_w = m_w
                        break
                while True:
                    m_b = ws_b.receive_json()
                    if m_b["type"] == "state" and m_b["last_move"] == uci:
                        break
                while True:
                    m_s = ws_spec.receive_json()
                    if m_s["type"] == "state" and m_s["last_move"] == uci:
                        last_s = m_s
                        break

            assert last_w["status"] == "finished"
            assert last_w["result"] == "1-0"
            assert last_w["termination"] == "checkmate"
            assert last_s["status"] == "finished"
            assert last_w["white"]["elo_after"] >= 400
            assert last_w["black"]["elo_after"] == 400  # Floor enforced at 400
            assert last_w["white"]["accuracy"] is not None

        # Spectator can inspect the completed public 1v1 game review
        r_rev = client.post(f"/games/{mid}/review", headers=hdr_c)
        assert r_rev.status_code == 200
        assert len(r_rev.json()["plies"]) == 7


def test_10min_draw_agreement_and_clock_timeout(tmp_path: Path) -> None:
    import time as pytime
    with _make_client(tmp_path) as client:
        tok_a, id_a = _register_and_login(client, "user_delta", "delta@example.com", "+919800000011")
        tok_b, _ = _register_and_login(client, "user_echo1", "echo@example.com", "+919800000012")
        hdr_a = {"Authorization": f"Bearer {tok_a}"}
        hdr_b = {"Authorization": f"Bearer {tok_b}"}

        # 10-minute Rapid challenge -> draw agreement
        cid = client.post("/challenges", headers=hdr_a, json={"to_username": "user_echo1", "time_control": "600+0", "rated": True}).json()["challenge_id"]
        acc = client.post(f"/challenges/{cid}/accept", headers=hdr_b).json()
        mid = acc["match_id"]
        assert acc["room"]["white"]["clock_ms"] == 600_000
        white_tok = tok_a if acc["room"]["white"]["id"] == id_a else tok_b
        black_tok = tok_b if acc["room"]["white"]["id"] == id_a else tok_a

        with client.websocket_connect(f"/ws/match/{mid}?token={white_tok}") as ws_w, \
             client.websocket_connect(f"/ws/match/{mid}?token={black_tok}") as ws_b:
            ws_w.receive_json()
            ws_b.receive_json()
            ws_w.send_json({"type": "move", "uci": "d2d4"})
            ws_w.receive_json()
            ws_b.receive_json()
            ws_b.send_json({"type": "move", "uci": "d7d5"})
            ws_w.receive_json()
            ws_b.receive_json()

            ws_w.send_json({"type": "draw_offer"})
            ws_w.receive_json()
            ws_b.receive_json()
            ws_b.send_json({"type": "draw_accept"})
            fin_w = ws_w.receive_json()
            fin_b = ws_b.receive_json()
            assert fin_w["status"] == "finished"
            assert fin_w["result"] == "1/2-1/2"
            assert fin_b["termination"] == "agreement"

        # Authoritative server clock timeout test
        cid2 = client.post("/challenges", headers=hdr_a, json={"to_username": "user_echo1", "time_control": "180+0", "rated": True}).json()["challenge_id"]
        acc2 = client.post(f"/challenges/{cid2}/accept", headers=hdr_b).json()
        mid2 = acc2["match_id"]
        w2_tok = tok_a if acc2["room"]["white"]["id"] == id_a else tok_b
        room2 = client.app.state.hub.rooms[mid2]
        room2.white_ms = 5
        pytime.sleep(0.03)
        with client.websocket_connect(f"/ws/match/{mid2}?token={w2_tok}") as ws_t:
            ws_t.receive_json()
            ws_t.send_json({"type": "ping_clock"})
            tout = ws_t.receive_json()
            assert tout["status"] == "finished"
            assert tout["termination"] == "timeout"
            assert tout["result"] == "0-1"
