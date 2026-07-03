"""Connect Four(四目並べ)のゲームロジック。

純粋なドメイン層であり、FastAPI や永続化には依存しない。
盤面は rows x cols の二次元リストで、board[row][col]。
row 0 が最上行、row=rows-1 が最下行(=石が落ちる先)。
セル値は EMPTY(0) / PLAYER1(1) / PLAYER2(2)。
"""
from __future__ import annotations

from typing import Dict, List, Optional, Tuple

ROWS = 6
COLS = 7
WIN_LENGTH = 4

EMPTY = 0
PLAYER1 = 1
PLAYER2 = 2

PLAYING = "playing"
WON = "won"
DRAW = "draw"


class IllegalMoveError(ValueError):
    """ルールに反する手(満杯の列 / 不正な列 / 終局後 / 手番違い)。"""


class ConnectFour:
    """6x7 の四目並べ状態。状態変更は drop_piece のみ。"""

    def __init__(self, rows: int = ROWS, cols: int = COLS, win_length: int = WIN_LENGTH):
        self.rows = rows
        self.cols = cols
        self.win_length = win_length
        self._board: List[List[int]] = [[EMPTY] * cols for _ in range(rows)]
        self._current_player: int = PLAYER1
        self._winner: Optional[int] = None
        self._status: str = PLAYING
        self._moves: List[Dict[str, int]] = []
        self._winning_cells: List[Tuple[int, int]] = []

    @property
    def board(self) -> List[List[int]]:
        # 外部からの誤変更を防ぐためコピーを返す
        return [row[:] for row in self._board]

    @property
    def current_player(self) -> int:
        return self._current_player

    @property
    def status(self) -> str:
        return self._status

    @property
    def winner(self) -> Optional[int]:
        return self._winner

    @property
    def is_over(self) -> bool:
        return self._status != PLAYING

    @property
    def move_count(self) -> int:
        return len(self._moves)

    @property
    def moves(self) -> List[Dict[str, int]]:
        return [dict(m) for m in self._moves]

    @property
    def legal_moves(self) -> List[int]:
        return [c for c in range(self.cols) if self._board[0][c] == EMPTY]

    @property
    def winning_cells(self) -> List[Tuple[int, int]]:
        return list(self._winning_cells)

    def can_drop(self, col: int) -> bool:
        return 0 <= col < self.cols and self._board[0][col] == EMPTY

    def drop_piece(self, player: int, col: int) -> int:
        """player が col 列に石を落とす。石が落ちた行インデックスを返す。

        手番違い / 満杯 / 終局後 / 不正値の場合は IllegalMoveError。
        """
        if self._status != PLAYING:
            raise IllegalMoveError("game is already over")
        if player not in (PLAYER1, PLAYER2):
            raise IllegalMoveError(f"invalid player {player}")
        if player != self._current_player:
            raise IllegalMoveError(
                f"not player {player}'s turn; current player is {self._current_player}"
            )
        if not self.can_drop(col):
            raise IllegalMoveError(f"cannot drop in column {col}")

        row = -1
        for r in range(self.rows - 1, -1, -1):
            if self._board[r][col] == EMPTY:
                row = r
                break
        self._board[row][col] = player
        self._moves.append({"player": player, "col": col, "row": row})

        cells = self._check_win(row, col)
        if cells:
            self._winner = player
            self._status = WON
            self._winning_cells = cells
        elif all(self._board[0][c] != EMPTY for c in range(self.cols)):
            self._status = DRAW
        else:
            self._current_player = PLAYER2 if player == PLAYER1 else PLAYER1
        return row

    def _check_win(self, row: int, col: int) -> List[Tuple[int, int]]:
        """(row, col) に置かれた石が含まれる連結で win_length 以上あれば座標リストを返す。"""
        player = self._board[row][col]
        for dr, dc in ((0, 1), (1, 0), (1, 1), (1, -1)):
            line: List[Tuple[int, int]] = [(row, col)]
            r, c = row + dr, col + dc
            while 0 <= r < self.rows and 0 <= c < self.cols and self._board[r][c] == player:
                line.append((r, c))
                r += dr
                c += dc
            r, c = row - dr, col - dc
            while 0 <= r < self.rows and 0 <= c < self.cols and self._board[r][c] == player:
                line.append((r, c))
                r -= dr
                c -= dc
            if len(line) >= self.win_length:
                return line
        return []
