"""スレッドセーフなインメモリゲームストア。

サーバープロセス内で完結するため、再起動で状態は失われる。
(学習/ローカル用途。永続化が必要なら Redis/SQLite 等へ差し替え。)
"""
from __future__ import annotations

import secrets
import threading
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Dict, List, Optional

from .game import ConnectFour


@dataclass
class GameSession:
    game_id: str
    game: ConnectFour
    player1_name: str
    player2_name: str
    player1_token: str
    player2_token: str
    created_at: datetime
    updated_at: datetime

    def player_for_token(self, token: str) -> Optional[int]:
        """トークンからプレイヤー番号(1 or 2)を解決。無効なら None。"""
        if token == self.player1_token:
            return 1
        if token == self.player2_token:
            return 2
        return None


class GameStore:
    """スレッドセーフなゲーム状態ストア。"""

    def __init__(self) -> None:
        self._games: Dict[str, GameSession] = {}
        self._lock = threading.RLock()

    def create(self, player1_name: str, player2_name: str) -> GameSession:
        with self._lock:
            game_id = str(uuid.uuid4())
            now = datetime.now(timezone.utc)
            session = GameSession(
                game_id=game_id,
                game=ConnectFour(),
                player1_name=player1_name,
                player2_name=player2_name,
                player1_token=secrets.token_urlsafe(16),
                player2_token=secrets.token_urlsafe(16),
                created_at=now,
                updated_at=now,
            )
            self._games[game_id] = session
            return session

    def get(self, game_id: str) -> Optional[GameSession]:
        with self._lock:
            return self._games.get(game_id)

    def all(self) -> List[GameSession]:
        with self._lock:
            return list(self._games.values())

    def count(self) -> int:
        with self._lock:
            return len(self._games)

    def touch(self, game_id: str) -> None:
        with self._lock:
            session = self._games.get(game_id)
            if session is not None:
                session.updated_at = datetime.now(timezone.utc)

    def delete(self, game_id: str) -> bool:
        with self._lock:
            return self._games.pop(game_id, None) is not None
