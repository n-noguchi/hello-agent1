#!/usr/bin/env python3
"""Connect Four ランダムエージェント — APIインターフェイス検証用のダミープレイヤー。

AI ではなく、合法手からランダムに1つ選んで打つだけ。
API の使い勝手(ポーリング/手番検知/対人・対エージェントのインターリーブ)を確認するためのもの。
外部依存なし(標準ライブラリのみ)。

使い方:

  # ホストモード: ゲームを作成し、自分(既定で後手)として参加。
  # 「VS 人間用 URL」と「VS エージェント用 join コマンド」を両方表示する。
  python agent.py host --url http://localhost:8000

  # 参加モード: 既存ゲームに参加(host 側が表示した game_id と相手トークンを使用)。
  python agent.py join --url http://localhost:8000 \\
      --game-id <UUID> --token <TOKEN> --player 1
"""
from __future__ import annotations

import argparse
import json
import random
import sys
import time
import urllib.error
import urllib.request

# Windows コンソールでの日本語(UTF-8)出力対策
if sys.platform == "win32":
    for _stream in (sys.stdout, sys.stderr):
        try:
            _stream.reconfigure(encoding="utf-8")
        except Exception:
            pass


def request(url: str, method: str = "GET", body: dict | None = None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    if data is not None:
        req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return resp.status, json.loads(resp.read().decode())
    except urllib.error.HTTPError as exc:
        try:
            err = json.loads(exc.read().decode())
        except Exception:
            err = {"detail": str(exc)}
        return exc.code, err


def play(base: str, game_id: str, token: str, player: int, interval: float) -> None:
    print(f"[agent] 参加しました game={game_id[:8]}... (あなた=Player {player})")
    while True:
        code, state = request(f"{base}/api/games/{game_id}")
        if code != 200:
            print(f"[agent] 状態取得失敗 {code}: {state}", flush=True)
            time.sleep(interval)
            continue

        if state["status"] != "playing":
            if state["status"] == "won":
                w = state["winner"]
                outcome = "あなたの勝ち" if w == player else "あなたの負け"
                print(f"[agent] 終局: {outcome} (winner=Player {w}, 手数={state['move_count']})")
            else:
                print(f"[agent] 終局: 引き分け (手数={state['move_count']})")
            return

        if state["current_player"] != player:
            time.sleep(interval)
            continue

        # 自分の手番: 合法手からランダムに選ぶ
        legal = state["legal_moves"]
        col = random.choice(legal)
        code, res = request(
            f"{base}/api/games/{game_id}/moves",
            method="POST",
            body={"token": token, "column": col},
        )
        if code == 200:
            print(f"[agent] 手を打ちました: 列 {col} (残合法手 {len(legal)-1})", flush=True)
        else:
            # 手番違い(競合)や満杯なら少し待って再試行
            print(f"[agent] 手失敗 {code}: {res.get('detail')} -> 再試行", flush=True)
            time.sleep(interval)


def host(base: str, name: str, opp_name: str, player: int, interval: float) -> None:
    code, res = request(
        f"{base}/api/games",
        method="POST",
        body={"player1_name": opp_name, "player2_name": name},
    )
    if code != 201:
        print(f"[agent] ゲーム作成失敗 {code}: {res}", file=sys.stderr)
        sys.exit(1)

    game_id = res["game_id"]
    tokens = {1: res["player1_token"], 2: res["player2_token"]}
    opp = 2 if player == 1 else 1
    opp_token = tokens[opp]

    print("=" * 64)
    print(f" ゲーム作成: {game_id}")
    print(f" あなた(エージェント) = Player {player} ({name})")
    print(f" 相手                   = Player {opp} ({opp_name})")
    print()
    print("【VS 人間】相手がブラウザで遊ぶ場合、この URL を共有:")
    print(f"  {base}/?game={game_id}&token={opp_token}&player={opp}")
    print()
    print("【VS エージェント】相手を API で参加させる場合、相手側で以下を実行:")
    print(f"  python agents/random/agent.py join --url {base} ^")
    print(f"      --game-id {game_id} --token {opp_token} --player {opp}")
    print("=" * 64)
    print()
    sys.stdout.flush()

    play(base, game_id, tokens[player], player, interval)


def join(base: str, game_id: str, token: str, player: int, interval: float) -> None:
    play(base, game_id, token, player, interval)


def main() -> None:
    p = argparse.ArgumentParser(description="Connect Four ランダムエージェント")
    sub = p.add_subparsers(dest="cmd", required=True)

    # 共通オプション(--url はサブコマンドの後に指定可)
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--url", default="http://localhost:8000", help="APIサーバーURL")

    h = sub.add_parser("host", parents=[common], help="ゲームを作成して参加(VS人間URLとVSエージェントjoinコマンドを表示)")
    h.add_argument("--name", default="RandomBot", help="エージェントの表示名")
    h.add_argument("--opp-name", default="Opponent", help="相手の表示名")
    h.add_argument("--player", type=int, choices=[1, 2], default=2, help="エージェントの手番(既定:2=後手)")
    h.add_argument("--interval", type=float, default=0.5, help="ポーリング間隔(秒)")

    j = sub.add_parser("join", parents=[common], help="既存ゲームに参加")
    j.add_argument("--game-id", required=True)
    j.add_argument("--token", required=True)
    j.add_argument("--player", type=int, choices=[1, 2], required=True)
    j.add_argument("--interval", type=float, default=0.5, help="ポーリング間隔(秒)")

    args = p.parse_args()
    if args.cmd == "host":
        host(args.url, args.name, args.opp_name, args.player, args.interval)
    else:
        join(args.url, args.game_id, args.token, args.player, args.interval)


if __name__ == "__main__":
    main()
