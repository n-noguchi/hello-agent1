# Connect Four — 四目並べ

ブラウザと API の両方から遊べる **6x7 の四目並べ**。**サーバー権威モデル**でルールを判定し、チートを防ぐ。

人間(Web UI)もエージェント(APIクライアント)も **同じ REST API** を使う。3つの対戦モードに対応:

- **Web vs Web** — 1つのブラウザで両プレイヤーを交互に操作
- **API vs Web** — エージェントと人間が同じゲームIDを共有して対戦
- **API vs API** — 2つのエージェントが同じゲームIDを共有して対戦(ブラウザで観戦可能)

```
┌────────────────┐   REST(トークン認証)    ┌──────────────────────┐
│  ブラウザ        │ ─────────────────────▶ │  Connect Four API    │
│  (Web UI)      │                         │  FastAPI :8000       │
└────────────────┘                         │  ・サーバー権威      │
                                           │  ・盤面/勝敗は       │
┌────────────────┐   REST(トークン認証)    │    サーバーが判定   │
│  エージェント A  │ ─────────────────────▶ │  ・チート不可        │
└────────────────┘                         └──────────────────────┘
                                                    ▲
┌────────────────┐   REST(トークン認証)             │ 同じ game_id
│  エージェント B  │ ────────────────────────────────┘  + 各自の token
└────────────────┘
```

## 特長

- **サーバー権威モデル**: 盤面・勝敗・合法手はすべてサーバーが計算。クライアントは盤面を直接変更できない。
- **チート耐性**: 各プレイヤーにはゲーム作成時に **秘密トークン** が発行される。手を打つ際に本人確認を行い、正しいトークンを持ちかつ自分の手番のプレイヤーだけが手を打てる。相手の手番を勝手に打つことは不可能。
- **統一インターフェイス**: 人間もエージェントも「状態を取得 → 手を打つ」の同じループ。エージェントは HTTP クライアントとして動作し、SDK の言語を問わない。
- **OpenAPI 仕様書**: FastAPI から自動生成。`docs/openapi.yaml` から各言語のクライアントコードを生成可能。

## ルール

- 盤面: 6 行 × 7 列 = 42 マス
- 手番: 交互(先手=赤=1、後手=黄=2)
- 行動: 0〜6 のいずれかの列に石を落とす(下に向かって積もる)
- 勝利: 縦・横・斜めのいずれかで **4つ** 並べる。盤面が埋まっても決まらなければ引き分け。

## 前提条件

| 必要なもの | 確認コマンド | 備考 |
|---|---|---|
| Docker | `docker --version` | Rancher Desktop / Docker Desktop 等 |
| Docker Compose | `docker compose version` | v2 |

> サーバーはコンテナで動くためホスト側の Python は不要。テスト実行時のみ Python 3.11 が必要。

## クイックスタート

```bash
docker compose up -d --build
```

起動確認:

```bash
curl http://localhost:8000/health
# {"status":"ok","version":"1.0.0","games":0}
```

- **遊ぶ**: ブラウザで <http://localhost:8000> を開く → 「ゲーム開始」で盤面が出現。列をクリックして交互に打つ。
- **APIを試す**: <http://localhost:8000/docs> (Swagger UI) で各エンドポイントを直接実行できる。

## 対戦モード

### Web vs Web(1画面)
ブラウザで「ゲーム開始」を押すだけ。作成者は両プレイヤーのトークンを保持し、現在の手番の色で交互に打てる。

### API vs Web / API vs API
1. 誰か(オーガナイザー)が `POST /api/games` でゲームを作成し、`game_id` と2つの `player*_token` を受け取る。
2. 各エージェント/人間へ **`game_id` と自分専用のトークン** を1つずつ配る。
3. 各自が `GET /api/games/{game_id}` をポーリング → 自分の手番(`current_player`)なら `POST /api/games/{game_id}/moves` で `{token, column}` を送る。
4. ブラウザで `game_id` を入力すれば観戦(トークン不要、手は打てない)。

## API 概要

| メソッド | パス | 説明 | 認証 |
|---|---|---|---|
| `GET` | `/health` | ヘルスチェック | 不要 |
| `POST` | `/api/games` | ゲーム作成(トークン2つを返す) | 不要 |
| `GET` | `/api/games` | ゲーム一覧 | 不要 |
| `GET` | `/api/games/{id}` | ゲーム状態取得(盤面・合法手・勝敗) | 不要(観戦可) |
| `GET` | `/api/games/{id}/moves` | 手の履歴 | 不要 |
| `POST` | `/api/games/{id}/moves` | 手を打つ `{token, column}` | **トークン必須** |
| `DELETE` | `/api/games/{id}` | ゲーム削除 | 不要 |

エラー:

| ステータス | 意味 |
|---|---|
| `401` | 無効または他人のプレイヤートークン |
| `409` | 手番違い / 満員の列 / 終局後 |
| `404` | ゲームが存在しない |
| `422` | リクエスト本体のバリデーションエラー(column/player 範囲外など) |

## エージェント開発ガイド

エージェントは HTTP クライアントとして動く。最小ループ:

```
loop:
    state = GET /api/games/{game_id}        # 盤面・current_player・legal_moves を取得
    if state.status != "playing": 終了
    if state.current_player != 自分の番: 少し待って再取得
    column = decide(state)                   # legal_moves から列を選ぶ
    POST /api/games/{game_id}/moves {token: 自分のトークン, column}
```

- `token` はオーガナイザーから配布された自分専用のものだけを使う。
- `board[row][col]`。`row=0` が最上段、石は下に落ちる。`1`=赤(先手)、`2`=黄(後手)、`0`=空。
- クライアントコードは `docs/openapi.yaml` から各言語向けに生成可能(OpenAPI Generator 等)。

## テスト

```bash
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1   # Windows(PowerShell)
pip install -r requirements.txt
python -m pytest tests/ -v
```

- `tests/test_game.py`: ゲームロジック(重力 / 手番 / 縦横斜めの勝敗 / 引き分け / 盤面の不変性)
- `tests/test_api.py`: API(トークン認証 / チート不可 / 勝敗 / 終局 / OpenAPI)

計 **28件**。

## OpenAPI 仕様書の再生成

モデル/エンドポイントを変更した後:

```bash
cd backend
.\.venv\Scripts\python.exe -c "import yaml; from app.main import app; open('../docs/openapi.yaml','w',encoding='utf-8').write(yaml.dump(app.openapi(), sort_keys=False, allow_unicode=True))"
```

## ディレクトリ構成

```
hello-agent1/
├── docker-compose.yml          # コンテナ一括起動
├── docs/
│   └── openapi.yaml            # OpenAPI 3.1 仕様書(自動生成)
├── backend/
│   ├── Dockerfile
│   ├── requirements.txt
│   ├── app/
│   │   ├── main.py             # FastAPI 本体(ルータ・トークン認証・チート判定)
│   │   ├── game.py             # 純粋なゲームロジック(テスト容易)
│   │   ├── models.py           # Pydantic モデル(OpenAPI のソース)
│   │   └── store.py            # スレッドセーフなメモリストア
│   ├── tests/                  # pytest(game + api 計28件)
│   └── static/                 # Web UI(HTML/CSS/バニラJS)
├── agents/                     # 対戦エージェント(エージェント毎にディレクトリ分割)
│   ├── README.md               # 共通APIフロー・エージェント一覧
│   ├── random/                 # ランダムエージェント(Python標準ライブラリ・依存なし)
│   │   ├── agent.py
│   │   └── README.md
│   ├── openai_agent/           # LLMエージェント(OpenAI Agents SDK・ローカルLLM対応)
│   │   ├── agent.py
│   │   ├── requirements.txt
│   │   └── README.md
│   └── direct/                 # LLMエージェント(SDK不使用・直接API・依存ゼロ・比較用)
│       ├── agent.py
│       └── README.md
└── README.md
```

## 終了方法

```bash
docker compose down
```

## 設計メモ・拡張ポイント

- ゲーム状態は **インメモリ** のためサーバー再起動で消える。永続化が必要なら `store.py` を Redis/SQLite 等へ差し替え(インターフェイスは `GameStore` に集約済み)。
- 盤面は完全情報ゲームのため観戦 GET はトークン不要。隠し情報ゲームにする場合は GET にもトークン/視点を導入すること。
- CORS は環境変数 `CORS_ORIGINS`(既定 `*`)で制御。本番では具体的なオリジンを指定すること。
