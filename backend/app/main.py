"""Connect Four API サーバー(FastAPI)。

ゲーム状態をサーバー側で一元管理し、人間(Web UI)もエージェント(APIクライアント)も
同じ REST エンドポイントを使って「状態を取得 → 手を打つ」を繰り返す。

## サーバー権威モデル(チート耐性)

- 盤面・勝敗・合法手はすべてサーバーが計算する。クライアントは盤面を直接変更できない。
- 手は必ずサーバー側の `drop_piece` を経由し、ルール(手番/満杯/終局/合法列)を検証する。
- 各プレイヤーにはゲーム作成時に **秘密トークン** が発行され、
  手を打つ際に本人確認を行う。正しいトークンを持ち、かつ自分の手番のプレイヤーだけが手を打てる。
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import List

from fastapi import FastAPI, HTTPException, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from . import __version__
from .game import IllegalMoveError
from .models import (
    Cell,
    CreateGameRequest,
    CreateGameResponse,
    GameSummary,
    GameState,
    HealthResponse,
    MoveRecord,
    MoveRequest,
)
from .store import GameSession, GameStore

DESCRIPTION = """# Connect Four(四目並べ)API

6x7 の四目並べゲームサーバー。**サーバー権威モデル**でルールを判定し、チートを防ぐ。

## 対戦モード

人間(Web UI)もエージェント(APIクライアント)も **同じ REST API** を使う。

- **Web vs Web**: 1つのブラウザで両プレイヤーを交互に操作
- **API vs Web**: エージェントと人間が同じ `game_id` を共有して対戦
- **API vs API**: 2つのエージェントが同じ `game_id` を共有して対戦(ブラウザで観戦可能)

## セキュリティ: プレイヤートークン

ゲーム作成(`POST /api/games`)のレスポンスにのみ、各プレイヤーの **秘密トークン**
(`player1_token` / `player2_token`)が含まれる。手を打つには `POST /moves` の `token` に
自分のトークンを送る。サーバーがトークンからプレイヤーを特定し、手番を検証する。

- 無効/他人のトークン → **401**
- 有効だが自分の手番でない → **409**
- 盤面は公開情報のため、`GET` 系(観戦)はトークン不要

API vs API を行う場合、ゲームを作成したオーガナイザーが各エージェントへ
「`game_id` と そのエージェント用トークン」だけを渡すことで、互いに相手の手を
勝手に打つことはできなくなる。

## 典型的なエージェントのループ

1. `GET /api/games/{game_id}` で状態を取得(トークン不要)
2. `current_player` が自分の番なら `legal_moves` から列を選ぶ
3. `POST /api/games/{game_id}/moves` で `{token, column}` を送る
4. `status` が `playing` でなければ終了

## プレイヤーと盤面

- 1 = 先手(赤)
- 2 = 後手(黄)

盤面は `board[row][col]`。`row=0` が最上段、石は下に向かって落ちる。
"""


def create_app() -> FastAPI:
    app = FastAPI(
        title="Connect Four API",
        version=__version__,
        description=DESCRIPTION,
    )

    origins = os.environ.get("CORS_ORIGINS", "*")
    allowed = ["*"] if origins == "*" else [o.strip() for o in origins.split(",")]
    app.add_middleware(
        CORSMiddleware,
        allow_origins=allowed,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    store = GameStore()
    static_dir = Path(__file__).resolve().parent.parent / "static"

    def _to_state(session: GameSession) -> GameState:
        g = session.game
        return GameState(
            game_id=session.game_id,
            board=g.board,
            current_player=g.current_player,
            status=g.status,
            winner=g.winner,
            legal_moves=g.legal_moves,
            moves=[MoveRecord(**m) for m in g.moves],
            winning_cells=[Cell(row=r, col=c) for (r, c) in g.winning_cells],
            player1_name=session.player1_name,
            player2_name=session.player2_name,
            move_count=g.move_count,
        )

    def _to_create_response(session: GameSession) -> CreateGameResponse:
        base = _to_state(session)
        return CreateGameResponse(
            **base.model_dump(),
            player1_token=session.player1_token,
            player2_token=session.player2_token,
        )

    def _require(game_id: str) -> GameSession:
        session = store.get(game_id)
        if session is None:
            raise HTTPException(status_code=404, detail=f"game not found: {game_id}")
        return session

    @app.get(
        "/health",
        response_model=HealthResponse,
        tags=["system"],
        summary="ヘルスチェック",
    )
    def health() -> HealthResponse:
        return HealthResponse(status="ok", version=__version__, games=store.count())

    @app.post(
        "/api/games",
        response_model=CreateGameResponse,
        status_code=status.HTTP_201_CREATED,
        tags=["games"],
        summary="新しいゲームを作成",
        description=(
            "空の盤面で新しいゲームを開始(先手=1 の手番)。"
            "レスポンスには各プレイヤーの **秘密トークン** が含まれる。"
            "トークンは作成時の一度きりのみ返却されるので、安全に保管・配布すること。"
        ),
    )
    def create_game(req: CreateGameRequest) -> CreateGameResponse:
        session = store.create(req.player1_name, req.player2_name)
        return _to_create_response(session)

    @app.get(
        "/api/games",
        response_model=List[GameSummary],
        tags=["games"],
        summary="ゲーム一覧",
        description="サーバーが保持する全ゲームのサマリー一覧(トークンは含まない)。",
    )
    def list_games() -> List[GameSummary]:
        return [
            GameSummary(
                game_id=s.game_id,
                status=s.game.status,
                current_player=s.game.current_player,
                winner=s.game.winner,
                move_count=s.game.move_count,
                player1_name=s.player1_name,
                player2_name=s.player2_name,
            )
            for s in store.all()
        ]

    @app.get(
        "/api/games/{game_id}",
        response_model=GameState,
        tags=["games"],
        summary="ゲーム状態を取得",
        description=(
            "盤面・手番・合法手・勝敗を含む完全な状態を返す(トークンは含まない)。"
            "エージェントはこれをポーリングして自分の手番を判定する。観戦にも使える。"
        ),
    )
    def get_game(game_id: str) -> GameState:
        return _to_state(_require(game_id))

    @app.get(
        "/api/games/{game_id}/moves",
        response_model=List[MoveRecord],
        tags=["games"],
        summary="手の履歴を取得",
    )
    def get_moves(game_id: str) -> List[MoveRecord]:
        session = _require(game_id)
        return [MoveRecord(**m) for m in session.game.moves]

    @app.post(
        "/api/games/{game_id}/moves",
        response_model=GameState,
        tags=["moves"],
        summary="手を打つ",
        description=(
            "`token` で本人確認を行い、手番プレイヤーかを検証してから石を落とす。"
            "盤面・勝敗はサーバーが計算する。"
            "\n\n"
            "- 無効/他人のトークン → **401**\n"
            "- 有効だが自分の手番でない → **409**\n"
            "- 列が満杯 / 終局後 → **409**\n"
            "- 成功時は更新後の完全なゲーム状態を返す"
        ),
        responses={
            401: {"description": "無効または他人のプレイヤートークン"},
            409: {"description": "手番違い / 不正な手 / 終局後"},
        },
    )
    def make_move(game_id: str, req: MoveRequest) -> GameState:
        session = _require(game_id)
        player = session.player_for_token(req.token)
        if player is None:
            raise HTTPException(status_code=401, detail="invalid player token")
        g = session.game
        if g.is_over:
            raise HTTPException(status_code=409, detail="game is already over")
        if player != g.current_player:
            raise HTTPException(
                status_code=409,
                detail=f"not your turn; current player is {g.current_player}",
            )
        try:
            g.drop_piece(player, req.column)
        except IllegalMoveError as exc:
            raise HTTPException(status_code=409, detail=str(exc))
        store.touch(session.game_id)
        return _to_state(session)

    @app.delete(
        "/api/games/{game_id}",
        tags=["games"],
        summary="ゲームを削除",
        description="ゲームをストアから削除する。",
    )
    def delete_game(game_id: str):
        _require(game_id)
        store.delete(game_id)
        return {"deleted": game_id}

    @app.exception_handler(IllegalMoveError)
    async def _illegal_move_handler(request: Request, exc: IllegalMoveError):
        return JSONResponse(status_code=409, content={"detail": str(exc)})

    @app.get("/", include_in_schema=False)
    def index():
        return FileResponse(static_dir / "index.html")

    if static_dir.exists():
        app.mount("/static", StaticFiles(directory=static_dir), name="static")

    return app


app = create_app()
