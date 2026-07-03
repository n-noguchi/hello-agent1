#!/usr/bin/env python3
"""OpenAI Agents SDK を使った Connect Four エージェント。

LLM に盤面を見せて手を決定させる。ローカルLLM(LM Studio 等、OpenAI 互換エンドポイント)
に対応。LM Studio は Responses API 未対応のため Chat Completions モデルを使う。

使い方:

  python agent.py host --url http://localhost:8000 \
      --llm-base-url http://127.0.0.1:1234/v1 --model google/gemma-4-12b-qat

  python agent.py join --url http://localhost:8000 \
      --game-id <UUID> --token <TOKEN> --player 1 \
      --llm-base-url http://127.0.0.1:1234/v1 --model google/gemma-4-12b-qat
"""
from __future__ import annotations

import argparse
import asyncio
import json
import random
import re
import sys
import time
import urllib.error
import urllib.request

from agents import (
    Agent,
    ModelSettings,
    OpenAIChatCompletionsModel,
    Runner,
    set_tracing_disabled,
)
from openai import AsyncOpenAI

# Windows コンソールでの日本語(UTF-8)出力対策
if sys.platform == "win32":
    for _stream in (sys.stdout, sys.stderr):
        try:
            _stream.reconfigure(encoding="utf-8")
        except Exception:
            pass


# ---------------------------------------------------------------------
# ゲーム API クライアント(標準ライブラリのみ・外部依存なし)
# ---------------------------------------------------------------------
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


# ---------------------------------------------------------------------
# 盤面のテキスト化(LLM への入力)
# ---------------------------------------------------------------------
def board_to_text(board, my_player: int, legal_moves=None) -> str:
    symbol = {0: ".", 1: "R", 2: "Y"}  # R=赤(先手), Y=黄(後手)
    me = "R" if my_player == 1 else "Y"
    lines = ["列番号: 0 1 2 3 4 5 6"]
    for row in board:
        lines.append("       " + " ".join(symbol[c] for c in row))
    lines.append(f"あなたの石 = {me} (Player {my_player})")
    if legal_moves is not None:
        cols = list(range(len(board[0])))
        full = [c for c in cols if c not in legal_moves]
        mark = " ".join("v" if c in legal_moves else "x" for c in cols)
        lines.append(f"打てる: {mark}   (v=置ける, x=満杯で不可)")
        if full:
            lines.append(f"※ 満杯で置けない列: {full}")
    return "\n".join(lines)


# ---------------------------------------------------------------------
# 盤面分析: 「勝ち手」「相手の脅威」を計算してプロンプトに注入する
# (LLM が石の並びを読み間違えて無意味な手を選ぶのを防ぐ)
# ---------------------------------------------------------------------
def _is_four(board, row, col, player, rows=6, cols=7, win=4):
    for dr, dc in ((0, 1), (1, 0), (1, 1), (1, -1)):
        count = 1
        for sign in (1, -1):
            r, c = row + sign * dr, col + sign * dc
            while 0 <= r < rows and 0 <= c < cols and board[r][c] == player:
                count += 1
                r += sign * dr
                c += sign * dc
        if count >= win:
            return True
    return False


def find_critical_moves(board, my_player, legal_moves, rows=6, cols=7):
    """(自分の勝ち手, 相手の脅威) の列リストを返す。"""
    opp = 2 if my_player == 1 else 1

    def winning_cols(player):
        result = []
        for col in legal_moves:
            r = -1
            for rr in range(rows - 1, -1, -1):
                if board[rr][col] == 0:
                    r = rr
                    break
            if r < 0:
                continue
            board[r][col] = player  # 仮置き
            ok = _is_four(board, r, col, player, rows, cols)
            board[r][col] = 0       # 戻す
            if ok:
                result.append(col)
        return result

    return winning_cols(my_player), winning_cols(opp)


def find_open_two(board, my_player, legal_moves, rows=6, cols=7):
    """相手の横2連で両端に石が置ける(3連→4連の脅威になる予兆)列を返す。

    相手が2連を作り、その両端が「同じ行に落ちる」状態なら、相手がいずれかの端に
    置いて3連にでき、さらに4連の脅威に拡大する。先行相手が使いやすいパターン。
    """
    opp = 2 if my_player == 1 else 1

    def drop_row(col):
        for r in range(rows - 1, -1, -1):
            if board[r][col] == 0:
                return r
        return -1

    danger = set()
    for r in range(rows):
        for c in range(cols - 1):
            if board[r][c] == opp and board[r][c + 1] == opp:
                left, right = c - 1, c + 2
                if 0 <= left and right < cols:
                    if board[r][left] == 0 and board[r][right] == 0:
                        if drop_row(left) == r and drop_row(right) == r:
                            danger.add(left)
                            danger.add(right)
    return sorted(c for c in danger if c in legal_moves)


def hints_text(board, my_player, legal_moves):
    """勝ち手・脅威・将来脅威をプロンプト用テキストとして返す(なければ空文字)。"""
    my_wins, opp_wins = find_critical_moves(board, my_player, legal_moves)
    open_two = find_open_two(board, my_player, legal_moves)
    lines = []
    if my_wins:
        lines.append(f"【あなたの勝ち手】列 {my_wins} に置けば4連完成で勝利! その列を選ぶこと。")
    if opp_wins:
        lines.append(f"【相手の脅威】相手が次に列 {opp_wins} に置けば4連であなたの負け。防ぐべき。")
    if open_two:
        lines.append(f"【将来脅威】相手が列 {open_two} に置くと3連になり、次で4連の脅威になる可能性。先に奪うか作らせないこと。")
    return "\n".join(lines)


SYSTEM_PROMPT = """あなたは四目並べ(Connect Four)の達人プレイヤーです。

ルール:
- 盤面は 6行 x 7列(列 0〜6)。石は選んだ列の「一番下の空きマス」に落ち、上に積もる。
- 縦・横・斜めのいずれかで、自分の石を4つ並べたら勝ち。

盤面の読み方:
- R = あなたの石、Y = 相手の石、. = 空きマス。
- 上の行ほど「高い段」。石は下から埋まる。
- 「打てる」の行で v と示された列のみ置ける。x(満杯)の列には絶対に置かないこと。

手は、必ず次の優先順位で選ぶこと:
1. 【勝ち】盤面に【あなたの勝ち手】が表示されていれば、その列に置いて勝つ。
2. 【防御】【相手の脅威】または【将来脅威】が表示されていれば、その列を必ず奪って防ぐ。
   - 【相手の脅威】= 相手が次にそこへ置けば4連が完成して即時負け。
   - 【将来脅威】= 相手がそこへ置けば3連になり、次の手で4連にされて負ける(遅延負け)。
   どちらも放置すれば負けるため、優先度は同じ(最優先で防ぐ)。
3. 【攻め】自分の石を3つ並べられ、次で勝てる形を作れる列を探す。
4. 【安全・中央】いずれにも当てはまらないなら、相手に勝ちを渡さない列のなかで中央(3)に近い列を選ぶ。

選んだ列番号(0〜6)を数字1つだけ出力すること。理由や説明は一切書かない。"""


# ---------------------------------------------------------------------
# OpenAI Agents SDK のセットアップ(ローカルLLM向け)
# ---------------------------------------------------------------------
def build_agent(llm_base_url: str, llm_api_key: str, model: str) -> Agent:
    # OpenAI API キーがないのでトレーシング(OpenAI サーバーへの送信)を無効化
    set_tracing_disabled(True)
    # ローカルLLM は推論(reasoning)が長くなることがあるため、タイムアウトを十分に取る
    client = AsyncOpenAI(base_url=llm_base_url, api_key=llm_api_key, timeout=600.0)
    llm = OpenAIChatCompletionsModel(model=model, openai_client=client)
    return Agent(
        name="Connect4Player",
        instructions=SYSTEM_PROMPT,
        model=llm,
        model_settings=ModelSettings(
            # max_tokens: 列番号1つ程度の出力。reasoning モデルを使う場合は大きめにする。
            # ※ reasoning(thinking) モデル(qwen3 / gemma-4 等)は、LM Studio 側で thinking を
            #    無効化しておかないと content が空になり列番号を取得できない。
            #    (LM Studio のモデル設定で thinking を OFF にするか、non-reasoning モデルを使う)
            max_tokens=256,
        ),
    )


async def decide_column(agent: Agent, board, legal_moves, my_player: int):
    """LLM に手を決定させる。推論失敗や不正出力時はランダムにフォールバック。

    重要: Runner.run は asyncio イベントループに紐付くため、毎手 asyncio.run() で
    新しいループを作らず、外側の単一ループ内で await する(クライアントの接続プール
    がループをまたいで壊れるのを防ぐ)。
    """
    hints = hints_text(board, my_player, legal_moves)
    if hints:
        print(f"[hint] {hints}", flush=True)
    prompt = (
        f"{board_to_text(board, my_player, legal_moves)}\n"
        + (hints + "\n" if hints else "")
        + f"\n打てる列(この中から選ぶ): {legal_moves}\n"
        f"最善の列番号を数字1つで出力してください。"
    )
    try:
        result = await Runner.run(agent, prompt)
        text = (result.final_output or "").strip()
    except Exception as exc:  # 推論エラー・タイムアウト等
        print(f"[llm] 推論エラー: {exc} -> ランダム", flush=True)
        return random.choice(legal_moves), "(random/fallback)"

    # 出力から数字を抽出し「最後の合法手」を採用。
    # reasoning モデルは <think>内に複数の数字を書くことがあるため、
    # 末尾近くの数字(=最終的な回答)を優先する。
    nums = re.findall(r"\d+", text)
    for token in reversed(nums):
        col = int(token)
        if col in legal_moves:
            return col, f"(llm: {text!r})"
    # どの数字も合法手でなかった(満杯の列や範囲外を選んだ)場合:
    # LLM の意図(末尾の数字)に一番近い合法手を選び、対局を止めない。
    if nums:
        wanted = int(nums[-1])
        if 0 <= wanted <= 6:
            reason = f"列{wanted}は満杯"
        else:
            reason = f"範囲外(0〜6でない: {wanted})"
        nearest = min(legal_moves, key=lambda c: (abs(c - wanted), c))
        print(f"[llm] 出力 {text!r} は合法手外({reason}; legal={legal_moves}) -> 最近傍 {nearest}", flush=True)
        return nearest, f"(llm {wanted}→最近傍{nearest}, {reason})"
    print(f"[llm] 出力に数字なし: {text!r} -> ランダム", flush=True)
    return random.choice(legal_moves), "(random/no-digit)"


# ---------------------------------------------------------------------
# 対戦ループ(単一 asyncio イベントループ内で実行)
# ---------------------------------------------------------------------
async def play(base, game_id, token, player, interval, agent):
    print(f"[agent] 参加しました game={game_id[:8]}... (あなた=Player {player}, LLM)")
    while True:
        code, state = request(f"{base}/api/games/{game_id}")
        if code != 200:
            print(f"[agent] 状態取得失敗 {code}: {state}", flush=True)
            await asyncio.sleep(interval)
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
            await asyncio.sleep(interval)
            continue

        # 自分の手番: LLM に決定させる
        legal = state["legal_moves"]
        col, source = await decide_column(agent, state["board"], legal, player)
        code, res = request(
            f"{base}/api/games/{game_id}/moves",
            method="POST",
            body={"token": token, "column": col},
        )
        if code == 200:
            print(f"[agent] 手を打ちました: 列 {col} {source}", flush=True)
        else:
            print(f"[agent] 手失敗 {code}: {res.get('detail')} -> 再試行", flush=True)
            await asyncio.sleep(interval)


async def host(base, name, opp_name, player, interval, agent):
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
    print(f" あなた(LLMエージェント) = Player {player} ({name})")
    print(f" 相手                       = Player {opp} ({opp_name})")
    print()
    print("【VS 人間】相手がブラウザで遊ぶ場合、この URL を共有:")
    print(f"  {base}/?game={game_id}&token={opp_token}&player={opp}")
    print()
    print("【VS エージェント】相手を API で参加させる場合、相手側で join を実行")
    print("=" * 64)
    print()
    sys.stdout.flush()

    await play(base, game_id, tokens[player], player, interval, agent)


async def join(base, game_id, token, player, interval, agent):
    await play(base, game_id, token, player, interval, agent)


def main() -> None:
    p = argparse.ArgumentParser(description="Connect Four LLMエージェント(OpenAI Agents SDK)")
    sub = p.add_subparsers(dest="cmd", required=True)

    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--url", default="http://localhost:8000", help="ゲームAPIサーバーURL")
    common.add_argument("--llm-base-url", default="http://127.0.0.1:1234/v1",
                        help="LLMのOpenAI互換ベースURL(LM Studio等)")
    common.add_argument("--model", default="google/gemma-4-12b-qat", help="LLMモデル名")
    common.add_argument("--llm-api-key", default="lm-studio",
                        help="LLM APIキー(ローカルLLMなら任意の文字列)")

    h = sub.add_parser("host", parents=[common], help="ゲームを作成して参加(VS人間URLとVSエージェントjoin情報を表示)")
    h.add_argument("--name", default="LLMBot", help="エージェントの表示名")
    h.add_argument("--opp-name", default="Opponent", help="相手の表示名")
    h.add_argument("--player", type=int, choices=[1, 2], default=2, help="エージェントの手番(既定:2=後手)")
    h.add_argument("--interval", type=float, default=0.5, help="ポーリング間隔(秒)")

    j = sub.add_parser("join", parents=[common], help="既存ゲームに参加")
    j.add_argument("--game-id", required=True)
    j.add_argument("--token", required=True)
    j.add_argument("--player", type=int, choices=[1, 2], required=True)
    j.add_argument("--interval", type=float, default=0.5, help="ポーリング間隔(秒)")

    args = p.parse_args()
    agent = build_agent(args.llm_base_url, args.llm_api_key, args.model)
    print(f"[agent] LLM: {args.model} @ {args.llm_base_url}\n", flush=True)

    # 対戦ループ全体を単一のイベントループで回す
    # (AsyncOpenAI クライアントの接続プールがループをまたいで壊れるのを防ぐ)
    if args.cmd == "host":
        asyncio.run(host(args.url, args.name, args.opp_name, args.player, args.interval, agent))
    else:
        asyncio.run(join(args.url, args.game_id, args.token, args.player, args.interval, agent))


if __name__ == "__main__":
    main()
