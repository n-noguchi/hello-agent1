#!/usr/bin/env python3
"""SDK を使わない Connect Four LLM エージェント(直接 API 呼び出し・比較用)。

OpenAI Agents SDK / openai パッケージを使わず、標準ライブラリ(urllib)だけで
OpenAI 互換 API(LM Studio 等)を直接叩く。依存ゼロ・venv 不要。

agents/openai_agent(SDK 版)とのコード比較が目的。
  SDK 版   : Agent + Runner + OpenAIChatCompletionsModel で LLM を抽象化
  本ファイル: urllib で POST /chat/completions を直接呼ぶ

本版の利点:
  - content が空でも reasoning_content から列番号を抽出できる(reasoning モデル対応)
  - 外部依存ゼロ・venv 不要
  - リクエスト/レスポンスが透明

使い方:
  python agent.py host --llm-base-url http://127.0.0.1:1234/v1 --model google/gemma-4-12b-qat
  python agent.py join --game-id <UUID> --token <TOKEN> --player 1 \
      --llm-base-url http://127.0.0.1:1234/v1 --model google/gemma-4-12b-qat
"""
from __future__ import annotations

import argparse
import json
import random
import re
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


# ---------------------------------------------------------------------
# HTTP クライアント(標準ライブラリのみ。ゲーム API・LLM API の両方に使用)
# ---------------------------------------------------------------------
def http_request(url, method="GET", body=None, headers=None, timeout=600):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    if data is not None:
        req.add_header("Content-Type", "application/json")
    for k, v in (headers or {}).items():
        req.add_header(k, v)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, json.loads(resp.read().decode())
    except urllib.error.HTTPError as exc:
        try:
            err = json.loads(exc.read().decode())
        except Exception:
            err = {"detail": str(exc)}
        return exc.code, err
    except Exception as exc:
        return 0, {"detail": str(exc)}


# ---------------------------------------------------------------------
# 盤面テキスト化・システムプロンプト(SDK 版と同一・比較のため)
# ---------------------------------------------------------------------
def board_to_text(board, my_player, legal_moves=None):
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


# 盤面分析: 「勝ち手」「相手の脅威」を計算してプロンプトに注入する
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
# LLM 直接呼び出し(SDK 不使用)。
# content が空なら reasoning_content からも列番号を抽出する(SDK 版にない強み)。
# ---------------------------------------------------------------------
def llm_decide(llm_base_url, llm_api_key, model, board, legal_moves, my_player, max_tokens):
    hints = hints_text(board, my_player, legal_moves)
    if hints:
        print(f"[hint] {hints}", flush=True)
    prompt = (
        f"{board_to_text(board, my_player, legal_moves)}\n"
        + (hints + "\n" if hints else "")
        + f"\n打てる列(この中から選ぶ): {legal_moves}\n"
        f"最善の列番号を数字1つで出力してください。"
    )
    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": prompt},
        ],
        "max_tokens": max_tokens,
        "temperature": 0.7,
    }
    code, data = http_request(
        f"{llm_base_url}/chat/completions",
        method="POST",
        body=payload,
        headers={"Authorization": f"Bearer {llm_api_key}"},
        timeout=600,
    )
    if code != 200:
        return random.choice(legal_moves), f"(llm error {code}: {str(data)[:60]})"

    msg = (data.get("choices") or [{}])[0].get("message", {})
    content = msg.get("content") or ""
    reasoning = msg.get("reasoning_content") or ""

    # content を優先。空なら reasoning_content からも探す(reasoning モデル対策)。
    candidates = [("content", content)] + ([("reasoning_content", reasoning)] if not content.strip() else [])
    for where, text in candidates:
        nums = re.findall(r"\d+", text)
        for tok in reversed(nums):
            col = int(tok)
            if col in legal_moves:
                return col, f"(llm/{where}: {text.strip()[:40]!r})"
        # このソースに数字はあったが合法手外だった → 理由を表示して最近傍へ
        if nums:
            wanted = int(nums[-1])
            if 0 <= wanted <= 6:
                reason = f"列{wanted}は満杯"
            else:
                reason = f"範囲外(0〜6でない: {wanted})"
            nearest = min(legal_moves, key=lambda c: (abs(c - wanted), c))
            print(f"[llm] {where}={text.strip()[:30]!r} は合法手外({reason}; legal={legal_moves}) -> 最近傍 {nearest}", flush=True)
            return nearest, f"(llm/{where} {wanted}→最近傍{nearest}, {reason})"
    # いずれのソースにも数字がない場合のみランダム
    print(f"[llm] 出力に数字なし: content={content.strip()[:30]!r} -> ランダム", flush=True)
    return random.choice(legal_moves), "(random/no-digit)"


# ---------------------------------------------------------------------
# 対戦ループ(ランダム/SDK 版と同じ構造)
# ---------------------------------------------------------------------
def play(base, game_id, token, player, interval, llm_conf):
    print(f"[agent] 参加しました game={game_id[:8]}... (あなた=Player {player}, LLM直接)")
    while True:
        code, state = http_request(f"{base}/api/games/{game_id}", timeout=10)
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

        # 自分の手番: LLM に直接問い合わせ(SDK 不使用)
        legal = state["legal_moves"]
        col, source = llm_decide(
            llm_conf["base_url"], llm_conf["api_key"], llm_conf["model"],
            state["board"], legal, player, llm_conf["max_tokens"],
        )
        code, res = http_request(
            f"{base}/api/games/{game_id}/moves",
            method="POST",
            body={"token": token, "column": col},
            timeout=10,
        )
        if code == 200:
            print(f"[agent] 手を打ちました: 列 {col} {source}", flush=True)
        else:
            print(f"[agent] 手失敗 {code}: {res.get('detail')} -> 再試行", flush=True)
            time.sleep(interval)


def host(base, name, opp_name, player, interval, llm_conf):
    code, res = http_request(
        f"{base}/api/games",
        method="POST",
        body={"player1_name": opp_name, "player2_name": name},
        timeout=10,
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
    print(f" あなた(LLM直接エージェント) = Player {player} ({name})")
    print(f" 相手                         = Player {opp} ({opp_name})")
    print()
    print("【VS 人間】相手がブラウザで遊ぶ場合、この URL を共有:")
    print(f"  {base}/?game={game_id}&token={opp_token}&player={opp}")
    print()
    print("【VS エージェント】相手側で join を実行")
    print("=" * 64)
    print()
    sys.stdout.flush()

    play(base, game_id, tokens[player], player, interval, llm_conf)


def join(base, game_id, token, player, interval, llm_conf):
    play(base, game_id, token, player, interval, llm_conf)


def main() -> None:
    p = argparse.ArgumentParser(description="Connect Four LLMエージェント(SDK不使用・直接API)")
    sub = p.add_subparsers(dest="cmd", required=True)

    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--url", default="http://localhost:8000", help="ゲームAPIサーバーURL")
    common.add_argument("--llm-base-url", default="http://127.0.0.1:1234/v1",
                        help="LLMのOpenAI互換ベースURL(LM Studio等)")
    common.add_argument("--model", default="google/gemma-4-12b-qat", help="LLMモデル名")
    common.add_argument("--llm-api-key", default="lm-studio", help="LLM APIキー(ローカルなら任意)")
    common.add_argument("--max-tokens", type=int, default=512,
                        help="LLM の出力上限トークン(reasoning モデルは大きめに)")

    h = sub.add_parser("host", parents=[common], help="ゲームを作成して参加(VS人間URLとVSエージェントjoin情報を表示)")
    h.add_argument("--name", default="DirectLLMBot", help="エージェントの表示名")
    h.add_argument("--opp-name", default="Opponent", help="相手の表示名")
    h.add_argument("--player", type=int, choices=[1, 2], default=2, help="エージェントの手番(既定:2=後手)")
    h.add_argument("--interval", type=float, default=0.5, help="ポーリング間隔(秒)")

    j = sub.add_parser("join", parents=[common], help="既存ゲームに参加")
    j.add_argument("--game-id", required=True)
    j.add_argument("--token", required=True)
    j.add_argument("--player", type=int, choices=[1, 2], required=True)
    j.add_argument("--interval", type=float, default=0.5, help="ポーリング間隔(秒)")

    args = p.parse_args()
    llm_conf = {
        "base_url": args.llm_base_url,
        "api_key": args.llm_api_key,
        "model": args.model,
        "max_tokens": args.max_tokens,
    }
    print(f"[agent] LLM(直接): {args.model} @ {args.llm_base_url}\n", flush=True)

    if args.cmd == "host":
        host(args.url, args.name, args.opp_name, args.player, args.interval, llm_conf)
    else:
        join(args.url, args.game_id, args.token, args.player, args.interval, llm_conf)


if __name__ == "__main__":
    main()
