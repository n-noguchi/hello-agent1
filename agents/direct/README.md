# Direct エージェント(SDK 不使用・直接 API)

OpenAI Agents SDK も `openai` パッケージも使わず、**標準ライブラリ(`urllib`)だけで**
OpenAI 互換 API(LM Studio 等)を直接叩く Connect Four LLM エージェント。

[`openai_agent/`](../openai_agent/)(SDK 版)との **コード比較** が目的。

- 言語/依存: Python **標準ライブラリのみ**(venv 不要・依存ゼロ)
- 戦略: LLM に盤面を見せて手を決定させる(失敗時はランダム)

## SDK 版との比較

| 観点 | `openai_agent/`(SDK 版) | `direct/`(本ファイル) |
|---|---|---|
| LLM 呼び出し | `Agent` + `Runner.run()` + `OpenAIChatCompletionsModel` | `urllib` で `POST /chat/completions` を直接 |
| 外部依存 | `openai-agents`(starlette 等を引き込み FastAPI と冲突) | **なし**(標準ライブラリのみ) |
| venv | 必須(専用環境) | **不要** |
| `content` 以外の参照 | 不可(SDK は `final_output`=`content` のみ) | **可能**(`reasoning_content` からも列番号を抽出) |
| reasoning モデル対応 | LM Studio 側で thinking OFF が必須 | content 空でも reasoning_content を見るので **thinking ON でも動く**(※) |
| 非同期 | `asyncio`(イベントループ管理が必要) | 同期のみ(シンプル) |
| コード量 | LLM 呼び出し周りがやや長い(モデル/クライアント構築) | LLM 呼び出しは1関数(`llm_decide`)で完結 |
| 拡張性 | ツール/function calling・ハンドオフ・ストリーミング等を SDK が提供 | 自作が必要 |

※ reasoning が `max_tokens` を超えて打ち切られると列番号が出ない場合がある。そのときは `--max-tokens` を大きくする。

### SDK を使うと嬉しいこと(比較から見えるもの)
- **ツール呼び出し(function calling)・ハンドオフ・並列実行・ストリーミング** などを自作せず使える。
- **リトライ・トレーシング・セッション管理** などの実行インフラが付属。
- 複数エージェントを協調させるオーケストレーションが組み込み。

### SDK を使わない(本ファイル)方が良いこと
- 依存ゼロ・venv 不要・デプロイが楽。
- LM Studio の `reasoning_content` など **プロバイダ固有のフィールドに直接アクセス** できる。
- 何が送受信されているか透明(ボディをそのまま見られる)。

## 前提

1. ゲームサーバーが起動していること(リポジトリルートで `docker compose up -d`)
2. LLM エンドポイントが起動していること(例: LM Studio `http://127.0.0.1:1234`)
3. **venv 不要**(標準ライブラリのみ。ホストの Python 3.11 でそのまま動く)

## 使い方

実行はリポジトリルートから。

### 1) Direct エージェント vs 人間

```powershell
python agents\direct\agent.py host --llm-base-url http://127.0.0.1:1234/v1 --model google/gemma-4-12b-qat
```

表示された **【VS 人間】URL** をブラウザで開く → あなたが先手(赤)で列をクリック。
LLM が後手(黄)の番に直接推論して自動で手を打つ。

### 2) Direct エージェント vs ランダムエージェント

```powershell
# ターミナル1: Direct エージェント(host/後手)
python agents\direct\agent.py host --llm-base-url http://127.0.0.1:1234/v1 --model google/gemma-4-12b-qat

# ターミナル2: ランダムエージェント(join/先手)= 表示された game_id と player1 トークンを使用
python agents\random\agent.py join --url http://localhost:8000 `
    --game-id <ターミナル1のgame_id> --token <player1_token> --player 1
```

### 3) Direct エージェント vs SDK エージェント(比較実演)

2つの LLM エージェントを対戦させることで、両エージェントが同じ API で動くことを確認できる。

```powershell
# ターミナル1: Direct エージェント(host/後手)
python agents\direct\agent.py host --model google/gemma-4-12b-qat

# ターミナル2: SDK エージェント(join/先手)
.\agents\openai_agent\.venv\Scripts\python.exe agents\openai_agent\agent.py join `
    --url http://localhost:8000 --game-id <ID> --token <token> --player 1 --model google/gemma-4-12b-qat
```

## コマンドリファレンス

共通オプション(`host`/`join` 両方):

| オプション | 既定 | 説明 |
|---|---|---|
| `--url URL` | `http://localhost:8000` | ゲームAPIサーバーURL |
| `--llm-base-url URL` | `http://127.0.0.1:1234/v1` | LLM の OpenAI 互換ベースURL |
| `--model NAME` | `google/gemma-4-12b-qat` | LLM モデル名 |
| `--llm-api-key KEY` | `lm-studio` | LLM APIキー(ローカルなら任意) |
| `--max-tokens N` | `512` | LLM の出力上限トークン(reasoning モデルは大きめに) |

`host` 専用: `--name`(既定 `DirectLLMBot`) `--opp-name`(既定 `Opponent`) `--player {1,2}`(既定 2) `--interval`
`join` 専用: `--game-id`(必須) `--token`(必須) `--player {1,2}`(必須) `--interval`

## 実装のポイント

`llm_decide()` が SDK 版との本質的な違い。SDK 版は `Runner.run(agent, prompt)` に任せるところを、
本ファイルは `urllib` でリクエストボディを構築して POST し、レスポンスの
`choices[0].message.content`(と、空なら `reasoning_content`)から列番号を抽出する。

ゲーム API 側の処理(`play`/`host`/`join`)は `agents/random/agent.py` と同じ構造で、
LLM かランダムかの違いだけ。
