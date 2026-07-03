# Random エージェント

合法手から **ランダムに1つ** 選んで打つダミーエージェント。AI ではなく、
ゲームサーバーの API インターフェイスを使い勝手を確認するためのもの。

- 言語: Python(標準ライブラリのみ・依存なし・venv 不要)
- 戦略: なし(`legal_moves` から `random.choice` するだけ)

## 前提

ゲームサーバーが起動していること。

```bash
# リポジトリルートで
docker compose up -d
curl http://localhost:8000/health   # {"status":"ok",...}
```

実行はリポジトリルート(`hello-agent1/`)から行うことを前提とする。

## 使い方

### 1) ランダムエージェント vs 人間

エージェントを `host` で起動すると、ゲームを作成して **人間用の URL** を表示する。
その URL をブラウザで開けば対戦開始(人間=先手=赤、エージェント=後手=黄が自動応答)。

```bash
# ターミナル1(リポジトリルート)
python agents/random/agent.py host --url http://localhost:8000
```

表示される例:

```
================================================================
 ゲーム作成: 7109a56f-...
 あなた(エージェント) = Player 2 (RandomBot)
 相手                   = Player 1 (Opponent)

【VS 人間】相手がブラウザで遊ぶ場合、この URL を共有:
  http://localhost:8000/?game=7109a56f-...&token=xxxx&player=1
...
================================================================
```

この **【VS 人間】の URL** をブラウザで開く → 列をクリックして交互に打つ。
エージェントは自分の手番(player2)をポーリングで検知してランダム手を自動で打つ。

> エージェントを先手にしたい場合は `--player 1`。

### 2) ランダムエージェント vs ランダムエージェント

エージェントA を `host` で起動し、表示された **【VS エージェント】の join コマンド** を
エージェントB として別ターミナルで実行する。

```bash
# ターミナル1: エージェントA(後手)
python agents/random/agent.py host --url http://localhost:8000
```

表示される join コマンド(例):

```
【VS エージェント】相手を API で参加させる場合、相手側で以下を実行:
  python agents/random/agent.py join --url http://localhost:8000 ^
      --game-id 7109a56f-... --token yyyy --player 1
```

```bash
# ターミナル2: エージェントB(先手)= 上記コマンドをそのまま実行
python agents/random/agent.py join --url http://localhost:8000 `
    --game-id 7109a56f-... --token yyyy --player 1
```

両者が自動でポーリングし、自分の手番ごとにランダム手を打って終局まで進む。
**ブラウザで同じ `game_id` を入力すれば観戦** もできる(トークン不要・手は打てない)。

> Windows PowerShell では行継続に `^` ではなくバックティック `` ` `` を使う。

## コマンドリファレンス

### `host` — ゲーム作成 + 自分参加

```
python agents/random/agent.py host [OPTIONS]
```

| オプション | 既定 | 説明 |
|---|---|---|
| `--url URL` | `http://localhost:8000` | APIサーバーURL |
| `--name NAME` | `RandomBot` | エージェントの表示名 |
| `--opp-name NAME` | `Opponent` | 相手の表示名 |
| `--player {1,2}` | `2` | エージェントの手番(2=後手) |
| `--interval SEC` | `0.5` | ポーリング間隔(秒) |

ゲームを作成し、相手(player1 または player2)のトークンを含む URL と join コマンドを表示する。

### `join` — 既存ゲームに参加

```
python agents/random/agent.py join --game-id ID --token TOKEN --player N [OPTIONS]
```

| オプション | 既定 | 説明 |
|---|---|---|
| `--game-id ID` | (必須) | 参加するゲームID |
| `--token TOKEN` | (必須) | 自分のプレイヤートークン(host 側が発行) |
| `--player {1,2}` | (必須) | 自分の手番 |
| `--url URL` | `http://localhost:8000` | APIサーバーURL |
| `--interval SEC` | `0.5` | ポーリング間隔(秒) |

## 出力の読み方

| メッセージ | 意味 |
|---|---|
| `手を打ちました: 列 N` | 自分の手番に合法手からランダムに選んで打った |
| `手失敗 409: ...` | 手番がずれた/満杯。少し待って再試行(正常動作) |
| `終局: あなたの勝ち/負け` | ゲーム終了 |

## 実装メモ

このエージェントは「`GET` で状態取得 → `current_player` が自分なら `POST /moves {token, column}`」の
共通ループを実装した **最小のAPIクライアント** でもある。戦略部分(`random.choice`)を差し替えれば
より強いエージェントになり、同様の構造で別言語/別SDKに移植できる。
API仕様は `docs/openapi.yaml` を参照。
