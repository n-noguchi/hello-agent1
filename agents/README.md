# Connect Four エージェント群

ゲームサーバー(`docker compose up`)と同じ REST API を叩く対戦エージェントを置く場所。
エージェントごとに **ディレクトリを分ける**(実装言語/SDK が異なってもよい)。

## 共通の API フロー(すべてのエージェントで同じ)

エージェントは HTTP クライアントとして動き、次のループを回す。

```
loop:
    state = GET  /api/games/{game_id}                  # 盤面・current_player・legal_moves を取得
    if state.status != "playing": 終了
    if state.current_player != 自分の番: 少し待って再取得
    column = 自分の判断(state.board, state.legal_moves)
    POST /api/games/{game_id}/moves { token, column }  # token は自分専用の秘密トークン
```

- `token` はゲーム作成(`POST /api/games`)のレスポンスで発行される `player1_token` / `player2_token` のいずれか。オーガナイザーが各エージェントへ1つずつ配布する。
- ルール(手番/満杯/勝敗)はサーバーが判定する。エージェントは盤面を直接変更できない。
- 盤面は `board[row][col]`。`row=0` が最上段、石は下に落ちる。`1`=赤(先手)、`2`=黄(後手)。

## 対戦のしかた

| モード | 仕組み |
|---|---|
| **エージェント vs 人間** | エージェントを `host` で起動 → 表示された URL を人間がブラウザで開く |
| **エージェント vs エージェント** | エージェントA を `host` で起動 → 表示された `join` コマンドをエージェントB で実行 |
| **人間 vs 人間** | ブラウザで「ゲーム開始」→ 1画面で交互に操作(サーバーのWeb UI) |

> エージェントが `host` を使うと「ゲーム作成 + 自分参加」を同時に行い、相手の参加方法(URL または join コマンド)を表示する。相手側はトークンを受け取って参加する。

## エージェント一覧

| ディレクトリ | 説明 | 言語/SDK |
|---|---|---|
| [`random/`](random/) | 合法手からランダムに1つ選ぶダミーエージェント(API検証用。AIではない) | Python(標準ライブラリ) |
| [`openai_agent/`](openai_agent/) | LLM に盤面を見せて手を決定させる(OpenAI Agents SDK・ローカルLLM対応) | Python(`openai-agents`) |
| [`direct/`](direct/) | LLM に手を決定させるが SDK は使わず直接 API を叩く(依存ゼロ・`reasoning_content` 対応。SDK 版との比較用) | Python(標準ライブラリ) |

### 新しいエージェントを追加する

1. `agents/<名前>/` ディレクトリを作る。
2. その中にエージェント本体と `README.md` を置く。
3. この一覧表に1行追加する。

実装言語は問わない(OpenAPI 仕様書 `docs/openapi.yaml` から各言語のクライアントを生成してもよい)。共通の API フローを踏めば、どのエージェント同士でも対戦できる。

## 前提

ゲームサーバーが起動していること:

```bash
docker compose up -d        # リポジトリルートで
curl http://localhost:8000/health   # {"status":"ok",...}
```
