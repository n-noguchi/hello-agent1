# OpenAI Agent(LLM エージェント)

[OpenAI Agents SDK](https://openai.github.io/openai-agents-python/) を使い、
**LLM に盤面を見せて手を決定させる** Connect Four エージェント。

ローカル LLM(LM Studio 等、OpenAI 互換エンドポイント)で動く。
LM Studio は Responses API 未対応のため Chat Completions モデル(`OpenAIChatCompletionsModel`)を使用。

- 言語/SDK: Python + `openai-agents`
- 戦略: LLM が盤面を解釈して最善手を選ぶ(推論失敗時はランダムにフォールバック)

## 前提

1. ゲームサーバーが起動していること(リポジトリルートで `docker compose up -d`)
2. **LLM エンドポイントが起動していること**(例: LM Studio でサーバーを起動、既定 `http://127.0.0.1:1234`)
3. **このエージェント用の venv** を作成済みであること(`openai-agents` は FastAPI と依存冲突するため、`backend/.venv` とは別環境が必要)

### セットアップ(初回のみ)

```bash
cd agents/openai_agent
python -m venv .venv
.\.venv\Scripts\Activate.ps1          # Windows(PowerShell)
pip install -r requirements.txt
```

> `openai-agents` は `starlette>=0.49` を要求し FastAPI と冲突するため、エージェント専用の venv に分離してある。

### 利用可能なモデルを確認(LM Studio の場合)

```bash
curl http://127.0.0.1:1234/v1/models
```

例(環境により異なる): `google/gemma-4-12b-qat` / `qwen/qwen3.6-35b-a3b` / `gemma-3-27b-it` 等。

> **⚠️ reasoning(thinking) モデルを使う場合の注意**
> qwen3 / gemma-4 等の reasoning モデルは、既定で `<think>` 推論を行い、回答が `content` ではなく `reasoning_content` に出力されます。本エージェント(OpenAI Agents SDK)は `content` のみ参照するため、**reasoning が有効なままだと列番号を取得できずランダム手にフォールバック** します。
> 対策:LM Studio のモデル設定で **thinking を OFF** にするか、non-reasoning モデルを使ってください。(`enable_thinking=False` を API から送っても LM Studio に無視されることがあります)

## 使い方

実行はリポジトリルートから。エージェント用 venv の Python を使う。

### 1) LLM エージェント vs 人間

```bash
# ターミナル1: エージェントを host で起動(後手)
.\agents\openai_agent\.venv\Scripts\python.exe agents\openai_agent\agent.py host `
    --llm-base-url http://127.0.0.1:1234/v1 --model google/gemma-4-12b-qat
```

表示された **【VS 人間】URL** をブラウザで開く → あなたが先手(赤)で列をクリック。
LLM エージェントが後手(黄)の番に推論して自動で手を打つ。

### 2) LLM エージェント vs ランダムエージェント

LLM エージェントを host で起動し、表示された情報を使ってランダムエージェントを join させる。

```bash
# ターミナル1: LLM エージェント(host/後手)
.\agents\openai_agent\.venv\Scripts\python.exe agents\openai_agent\agent.py host `
    --llm-base-url http://127.0.0.1:1234/v1 --model google/gemma-4-12b-qat

# ターミナル2: ランダムエージェント(join/先手)= 表示された game_id と player1 トークンを使用
python agents/random/agent.py join --url http://localhost:8000 `
    --game-id <ターミナル1のgame_id> --token <player1_token> --player 1
```

> 逆(LLM を先手にする)場合は `--player 1` で host し、ランダム側を player2 で join する。

## コマンドリファレンス

共通オプション(`host`/`join` 両方):

| オプション | 既定 | 説明 |
|---|---|---|
| `--url URL` | `http://localhost:8000` | ゲームAPIサーバーURL |
| `--llm-base-url URL` | `http://127.0.0.1:1234/v1` | LLM の OpenAI 互換ベースURL |
| `--model NAME` | `google/gemma-4-12b-qat` | LLM モデル名 |
| `--llm-api-key KEY` | `lm-studio` | LLM APIキー(ローカルなら任意) |

`host` 専用: `--name`(既定 `LLMBot`) `--opp-name`(既定 `Opponent`) `--player {1,2}`(既定 2) `--interval`
`join` 専用: `--game-id`(必須) `--token`(必須) `--player {1,2}`(必須) `--interval`

## 動作の仕組み

1. 自分の手番になったら盤面をテキスト化して Agent にプロンプト
2. Agent(OpenAI Agents SDK)が LLM に「最善の列を数字1つで出力」させる
3. 出力テキストから数字を抽出し、最初の合法手を採用
4. 推論エラーや不正出力の場合は **ランダム** にフォールバック(対局が止まらないように)

> ローカルLLMは構造化出力(JSON schema)のサポートが不安定なため、あえてテキスト出力をパースする方式を採っている。
> LLM を差し替えれば強さが変わる。Agent の `instructions`(`agent.py` の `SYSTEM_PROMPT`)を編集すると戦略を調整できる。

## 注意

- ローカルLLM の推論は **遅い**(1手あたり数秒〜数十秒、初回はモデルロードでさらに時間がかかる)。
- OpenAI Agents SDK は既定で OpenAI サーバーへトレーシングを送るが、APIキーがないので `set_tracing_disabled(True)` で無効化している。
- OpenAI の公式 API に切り替える場合は `--llm-base-url https://api.openai.com/v1 --llm-api-key sk-... --model gpt-4o-mini` 等を指定する。

## ファイル

- `agent.py` — エージェント本体(Agent + Runner + OpenAIChatCompletionsModel)
- `requirements.txt` — `openai-agents`
- `.venv/` — 専用仮想環境(git 管理外)
