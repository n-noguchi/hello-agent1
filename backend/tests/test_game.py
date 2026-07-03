"""ゲームロジックのユニットテスト。"""
from __future__ import annotations

import pytest

from app.game import (
    COLS,
    DRAW,
    EMPTY,
    IllegalMoveError,
    PLAYER1,
    PLAYER2,
    PLAYING,
    ROWS,
    WON,
    ConnectFour,
)


def test_initial_state():
    game = ConnectFour()
    assert game.status == PLAYING
    assert game.current_player == PLAYER1
    assert game.winner is None
    assert game.move_count == 0
    assert game.legal_moves == list(range(COLS))
    assert len(game.board) == ROWS
    assert all(cell == EMPTY for row in game.board for cell in row)
    assert game.winning_cells == []


def test_gravity_drops_to_bottom():
    game = ConnectFour()
    row = game.drop_piece(PLAYER1, 3)
    assert row == ROWS - 1
    assert game.board[ROWS - 1][3] == PLAYER1
    assert game.current_player == PLAYER2  # 手番交代


def test_stacking_in_column():
    game = ConnectFour()
    game.drop_piece(PLAYER1, 2)
    game.drop_piece(PLAYER2, 2)
    row = game.drop_piece(PLAYER1, 2)
    assert row == ROWS - 3
    assert game.board[ROWS - 1][2] == PLAYER1
    assert game.board[ROWS - 2][2] == PLAYER2
    assert game.board[ROWS - 3][2] == PLAYER1


def test_turn_order_enforced():
    game = ConnectFour()
    game.drop_piece(PLAYER1, 0)
    with pytest.raises(IllegalMoveError):
        game.drop_piece(PLAYER1, 0)  # P2 の番なのに P1 が打った


def test_invalid_player_raises():
    game = ConnectFour()
    with pytest.raises(IllegalMoveError):
        game.drop_piece(3, 0)


def test_column_out_of_range_illegal():
    game = ConnectFour()
    with pytest.raises(IllegalMoveError):
        game.drop_piece(PLAYER1, -1)
    with pytest.raises(IllegalMoveError):
        game.drop_piece(PLAYER1, COLS)


def test_full_column_raises():
    game = ConnectFour()
    for _ in range(ROWS):
        try:
            game.drop_piece(game.current_player, 0)
        except IllegalMoveError:
            break
    # これ以上 col0 には打てない
    with pytest.raises(IllegalMoveError):
        game.drop_piece(game.current_player, 0)


def test_cannot_move_after_game_over():
    game = ConnectFour()
    # 縦勝ちを即座に作る
    seq = [0, 1, 0, 1, 0, 1, 0]
    player = PLAYER1
    for col in seq:
        if game.is_over:
            break
        game.drop_piece(player, col)
        player = PLAYER2 if player == PLAYER1 else PLAYER1
    assert game.is_over
    with pytest.raises(IllegalMoveError):
        game.drop_piece(game.current_player, 2)


def test_vertical_win():
    game = ConnectFour()
    for col in [0, 1, 0, 1, 0, 1]:
        game.drop_piece(game.current_player, col)
    game.drop_piece(PLAYER1, 0)  # (5,0)(4,0)(3,0)(2,0) の縦4連
    assert game.status == WON
    assert game.winner == PLAYER1
    assert (2, 0) in game.winning_cells
    assert (3, 0) in game.winning_cells
    assert (4, 0) in game.winning_cells
    assert (5, 0) in game.winning_cells


def test_horizontal_win():
    game = ConnectFour()
    # P1: 0,1,2,3 を最下行に。P2 は邪魔しないよう c6 に逃がす。
    for col in [0, 6, 1, 6, 2, 6]:
        game.drop_piece(game.current_player, col)
    game.drop_piece(PLAYER1, 3)
    assert game.status == WON
    assert game.winner == PLAYER1
    assert (5, 0) in game.winning_cells
    assert (5, 3) in game.winning_cells


def test_diagonal_win():
    """右上がり斜めで P1 が勝つ手順(検証済み)。
    P1 の斜め石: (5,0),(4,1),(3,2),(2,3)
    """
    game = ConnectFour()
    seq = [0, 1, 1, 2, 4, 2, 2, 3, 5, 3, 6, 3, 3]
    for i, col in enumerate(seq):
        game.drop_piece(game.current_player, col)
    assert game.status == WON
    assert game.winner == PLAYER1
    assert (5, 0) in game.winning_cells
    assert (4, 1) in game.winning_cells
    assert (3, 2) in game.winning_cells
    assert (2, 3) in game.winning_cells


def test_legal_moves_shrink():
    game = ConnectFour()
    for _ in range(ROWS):
        game.drop_piece(game.current_player, 0)
    assert 0 not in game.legal_moves
    assert len(game.legal_moves) == COLS - 1


def test_moves_history():
    game = ConnectFour()
    game.drop_piece(PLAYER1, 3)
    game.drop_piece(PLAYER2, 4)
    moves = game.moves
    assert len(moves) == 2
    assert moves[0] == {"player": PLAYER1, "col": 3, "row": ROWS - 1}
    assert moves[1] == {"player": PLAYER2, "col": 4, "row": ROWS - 1}


def test_board_is_a_copy():
    game = ConnectFour()
    game.drop_piece(PLAYER1, 0)
    snapshot = game.board
    snapshot[0][0] = 9
    assert game.board[0][0] == EMPTY  # 内部状態は不変
