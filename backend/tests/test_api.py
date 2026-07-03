"""API エンドポイントのテスト。"""
from __future__ import annotations

from fastapi.testclient import TestClient

from app.main import create_app

client = TestClient(create_app())


def make_game(**kw):
    res = client.post("/api/games", json=kw)
    assert res.status_code == 201, res.text
    return res.json()


def move(game_id, token, col):
    return client.post(
        f"/api/games/{game_id}/moves", json={"token": token, "column": col}
    )


def test_health():
    res = client.get("/health")
    assert res.status_code == 200
    body = res.json()
    assert body["status"] == "ok"
    assert "version" in body


def test_create_returns_tokens():
    res = client.post("/api/games", json={"player1_name": "Alice", "player2_name": "Bob"})
    assert res.status_code == 201
    state = res.json()
    assert state["status"] == "playing"
    assert state["current_player"] == 1
    assert state["winner"] is None
    assert state["legal_moves"] == [0, 1, 2, 3, 4, 5, 6]
    assert state["player1_name"] == "Alice"
    assert state["player2_name"] == "Bob"
    assert len(state["board"]) == 6
    # 作成時のみトークンが返る
    assert state["player1_token"]
    assert state["player2_token"]
    assert state["player1_token"] != state["player2_token"]


def test_get_does_not_expose_tokens():
    state = make_game()
    got = client.get(f"/api/games/{state['game_id']}")
    assert got.status_code == 200
    body = got.json()
    assert "player1_token" not in body
    assert "player2_token" not in body


def test_move_and_turn_switch():
    state = make_game()
    res = move(state["game_id"], state["player1_token"], 3)
    assert res.status_code == 200
    after = res.json()
    assert after["current_player"] == 2
    assert after["board"][5][3] == 1
    assert after["move_count"] == 1


def test_invalid_token_returns_401():
    state = make_game()
    res = move(state["game_id"], "not-a-real-token", 0)
    assert res.status_code == 401


def test_opponent_cannot_play_on_your_turn():
    """相手のトークンで自分の手番に打とうとしても 409(チート不可)。"""
    state = make_game()
    # 先手の番に、後手のトークンで打つ → 401(そのトークンは有効だが手番でない)
    res = move(state["game_id"], state["player2_token"], 0)
    assert res.status_code == 409


def test_token_cannot_spoil_opponent_game():
    """player1_token を使って player2 の番を乗っ取れないことを確認。"""
    state = make_game()
    # P1 が打つ
    assert move(state["game_id"], state["player1_token"], 0).status_code == 200
    # P2 の番。P1 のトークンで打とうとする → 409
    res = move(state["game_id"], state["player1_token"], 1)
    assert res.status_code == 409


def test_full_column_returns_409():
    state = make_game()
    game_id = state["game_id"]
    # 交互に打ち、c0 を6個満杯に(P1 3個, P2 3個)
    seq = [(state["player1_token"], 0), (state["player2_token"], 0)] * 3
    for token, col in seq:
        r = move(game_id, token, col)
        assert r.status_code == 200
    # 7個目は P1 の番だが満杯 → 409
    r = move(game_id, state["player1_token"], 0)
    assert r.status_code == 409


def test_missing_game_returns_404():
    res = client.get("/api/games/does-not-exist")
    assert res.status_code == 404


def test_invalid_body_validation():
    state = make_game()
    game_id = state["game_id"]
    # column 範囲外は 422
    r = move(game_id, state["player1_token"], 9)
    assert r.status_code == 422


def test_win_flow_returns_winning_cells():
    state = make_game()
    game_id = state["game_id"]
    t1, t2 = state["player1_token"], state["player2_token"]
    # 縦勝ち: P1 を c0 に4つ(間に P2 を c1)
    moves = [(t1, 0), (t2, 1), (t1, 0), (t2, 1), (t1, 0), (t2, 1), (t1, 0)]
    last = None
    for token, col in moves:
        last = move(game_id, token, col)
    assert last.status_code == 200
    body = last.json()
    assert body["status"] == "won"
    assert body["winner"] == 1
    assert len(body["winning_cells"]) >= 4


def test_cannot_move_after_game_over():
    state = make_game()
    game_id = state["game_id"]
    t1, t2 = state["player1_token"], state["player2_token"]
    for token, col in [(t1, 0), (t2, 1), (t1, 0), (t2, 1), (t1, 0), (t2, 1), (t1, 0)]:
        move(game_id, token, col)
    # 勝負あり。さらに打とうとすると 409
    r = move(game_id, t2, 2)
    assert r.status_code == 409


def test_list_and_delete():
    s = make_game()
    listing = client.get("/api/games")
    assert listing.status_code == 200
    assert any(g["game_id"] == s["game_id"] for g in listing.json())

    d = client.delete(f"/api/games/{s['game_id']}")
    assert d.status_code == 200
    assert client.get(f"/api/games/{s['game_id']}").status_code == 404


def test_openapi_spec_available():
    res = client.get("/openapi.json")
    assert res.status_code == 200
    spec = res.json()
    assert spec["info"]["title"] == "Connect Four API"
    assert "/api/games" in spec["paths"]
