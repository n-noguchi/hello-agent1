"""API リクエスト/レスポンスの Pydantic モデル。

OpenAPI 仕様書はこのモデル定義から自動生成されるため、
エージェント SDK のクライアントコード生成にも利用される。
"""
from __future__ import annotations

from typing import List, Optional

from pydantic import BaseModel, Field


class CreateGameRequest(BaseModel):
    player1_name: str = Field(default="Player 1", description="先手(赤/1)の表示名")
    player2_name: str = Field(default="Player 2", description="後手(黄/2)の表示名")


class MoveRequest(BaseModel):
    token: str = Field(
        ...,
        description=(
            "ゲーム作成時に発行された自分のプレイヤートークン。"
            "サーバーはこのトークンでプレイヤーを特定し、手番の正当性を検証する。"
            "他人のトークンや無効なトークンでは手を打てない(401)。"
        ),
    )
    column: int = Field(
        ...,
        ge=0,
        le=6,
        description="石を落とす列(0〜6)。左端が 0。",
    )


class MoveRecord(BaseModel):
    player: int = Field(..., description="打ったプレイヤー(1 or 2)")
    col: int = Field(..., description="列(0-6)")
    row: int = Field(..., description="石が落ちた行(0=最上、5=最下)")


class Cell(BaseModel):
    row: int
    col: int


class GameState(BaseModel):
    """ゲーム状態(トークンを含まない公開情報。観戦/ポーリング用)。"""

    game_id: str = Field(..., description="ゲームID(UUID)。以降の操作で参照する。")
    board: List[List[int]] = Field(
        ...,
        description="盤面。board[row][col]。0=空, 1=赤(先手), 2=黄(後手)。row=0 が最上段。",
    )
    current_player: int = Field(
        ..., description="次に手を打つプレイヤー(1 or 2)。終局後は最後のまま。"
    )
    status: str = Field(..., description="ゲーム状態: 'playing' | 'won' | 'draw'")
    winner: Optional[int] = Field(
        None, description="勝者プレイヤー(1 or 2)。playing/draw のときは null。"
    )
    legal_moves: List[int] = Field(
        ..., description="現在手を打てる列のリスト(満杯でない列)。終局時は空。"
    )
    moves: List[MoveRecord] = Field(..., description="手の履歴(古い順)。")
    winning_cells: List[Cell] = Field(
        ..., description="勝利を決めた4マスの座標リスト。won 以外は空。"
    )
    player1_name: str = Field(..., description="先手の表示名")
    player2_name: str = Field(..., description="後手の表示名")
    move_count: int = Field(..., description="総手数")


class CreateGameResponse(GameState):
    """ゲーム作成時のレスポンス。各プレイヤーの秘密トークンを含む(作成時のみ)。"""

    player1_token: str = Field(
        ...,
        description="先手(player=1)の秘密トークン。このトークンを持つ者のみが先手の手を打てる。",
    )
    player2_token: str = Field(
        ...,
        description="後手(player=2)の秘密トークン。このトークンを持つ者のみが後手の手を打てる。",
    )


class HealthResponse(BaseModel):
    status: str
    version: str
    games: int = Field(..., description="現在保持しているゲーム数")


class ErrorResponse(BaseModel):
    detail: str


class GameSummary(BaseModel):
    game_id: str
    status: str
    current_player: int
    winner: Optional[int]
    move_count: int
    player1_name: str
    player2_name: str
