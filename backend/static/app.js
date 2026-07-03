// Connect Four Web UI — 同じ REST API を叩くクライアント
const API = "/api";
const ROWS = 6, COLS = 7;
let currentGame = null;
let pollTimer = null;

const $ = (id) => document.getElementById(id);

async function api(path, opts = {}) {
  const res = await fetch(API + path, {
    headers: { "Content-Type": "application/json" },
    ...opts,
  });
  if (!res.ok) {
    let msg = `${res.status} ${res.statusText}`;
    try { const j = await res.json(); msg = j.detail || msg; } catch (e) {}
    throw new Error(msg);
  }
  return res.status === 204 ? null : res.json();
}

function buildBoard() {
  const board = $("board");
  board.innerHTML = "";
  for (let r = 0; r < ROWS; r++) {
    for (let c = 0; c < COLS; c++) {
      const cell = document.createElement("div");
      cell.className = "cell";
      cell.dataset.row = r;
      cell.dataset.col = c;
      cell.addEventListener("click", () => onColumnClick(c));
      board.appendChild(cell);
    }
  }
}

// state: サーバー状態。tokens: {1: token, 2: token} (省略時は観戦モードで維持)
function render(state, tokens) {
  const prevTokens = currentGame && currentGame.tokens;
  currentGame = state;
  currentGame.tokens = tokens || prevTokens; // 作成者なら両トークン保持、観戦なら undefined

  const cells = $("board").children;
  const winning = new Set((state.winning_cells || []).map((w) => `${w.row}:${w.col}`));
  for (let r = 0; r < ROWS; r++) {
    for (let c = 0; c < COLS; c++) {
      const cell = cells[r * COLS + c];
      const v = state.board[r][c];
      cell.className =
        "cell" +
        (v === 1 ? " p1" : v === 2 ? " p2" : "") +
        (winning.has(`${r}:${c}`) ? " win" : "");
    }
  }

  $("gid").textContent = state.game_id;

  const canPlay = !!(currentGame.tokens && currentGame.tokens[state.current_player]);

  if (state.status === "playing") {
    const name = state.current_player === 1 ? state.player1_name : state.player2_name;
    $("turn").className = "turn p" + state.current_player;
    const mode = canPlay ? "" : " (観戦中)";
    $("turn").textContent = `▲ ${name} の番 (Player ${state.current_player})${mode}`;
    $("result").textContent = "";
    $("result").className = "result";
  } else if (state.status === "won") {
    const name = state.winner === 1 ? state.player1_name : state.player2_name;
    $("turn").textContent = "対局終了";
    $("turn").className = "turn";
    $("result").className = "result p" + state.winner;
    $("result").textContent = `🏆 ${name} の勝ち! (Player ${state.winner})`;
  } else {
    $("turn").textContent = "対局終了";
    $("turn").className = "turn";
    $("result").className = "result draw";
    $("result").textContent = "🤝 引き分け";
  }
}

// tokens(省略可): {1: token, 2: token}。渡すとそのプレイヤーとして操作可能になる。
//   URLパラメータ経由の API vs Web 参加で使用。省略時は観戦モード。
async function loadGame(id, tokens) {
  if (!id) return;
  try {
    render(await api("/games/" + encodeURIComponent(id)), tokens);
  } catch (e) {
    alert("ゲーム取得失敗: " + e.message);
  }
}

async function onColumnClick(col) {
  if (!currentGame || currentGame.status !== "playing") return;
  const token = currentGame.tokens && currentGame.tokens[currentGame.current_player];
  if (!token) {
    alert("このゲームは観戦モードです(手を打てません)。自分が作成したゲームのみ操作できます。");
    return;
  }
  try {
    render(
      await api("/games/" + currentGame.game_id + "/moves", {
        method: "POST",
        body: JSON.stringify({ token, column: col }),
      })
    );
  } catch (e) {
    alert("手を打てません: " + e.message);
  }
}

async function createGame() {
  try {
    const res = await api("/games", {
      method: "POST",
      body: JSON.stringify({
        player1_name: $("p1name").value || "Player 1",
        player2_name: $("p2name").value || "Player 2",
      }),
    });
    // 作成者は両プレイヤーのトークンを保持(Web vs Web で両方操作可能)
    render(res, { 1: res.player1_token, 2: res.player2_token });
  } catch (e) {
    alert("ゲーム作成失敗: " + e.message);
  }
}

async function loadAll() {
  try {
    const games = await api("/games");
    const el = $("list");
    el.innerHTML = "";
    games.forEach((g) => {
      const div = document.createElement("div");
      div.className = "item";
      let label = `${g.status} · 手${g.move_count} · P${g.current_player}番`;
      if (g.status === "won") label = `P${g.winner} 勝利 · 手${g.move_count}`;
      if (g.status === "draw") label = `引き分け · 手${g.move_count}`;
      div.textContent = `${g.game_id.slice(0, 8)}… ${label}`;
      div.title = g.game_id;
      div.addEventListener("click", () => loadGame(g.game_id));
      el.appendChild(div);
    });
  } catch (e) {
    alert("一覧取得失敗: " + e.message);
  }
}

function startPolling() {
  stopPolling();
  pollTimer = setInterval(async () => {
    if (currentGame && $("autoPoll").checked) {
      try { render(await api("/games/" + currentGame.game_id)); } catch (e) {}
    }
  }, 1000);
}
function stopPolling() {
  if (pollTimer) { clearInterval(pollTimer); pollTimer = null; }
}

document.addEventListener("DOMContentLoaded", () => {
  buildBoard();

  // URLパラメータでゲームに参加/操作(?game=ID&token=TOKEN&player=N)
  // エージェントが発行したリンクで API vs Web を開始できる。
  const params = new URLSearchParams(location.search);
  const urlGame = params.get("game");
  const urlToken = params.get("token");
  const urlPlayer = params.get("player");
  if (urlGame) {
    const tokens = (urlToken && urlPlayer) ? { [urlPlayer]: urlToken } : null;
    loadGame(urlGame, tokens);
  }

  $("newGame").addEventListener("click", createGame);
  $("joinGame").addEventListener("click", () => loadGame($("joinId").value.trim()));
  $("joinId").addEventListener("keydown", (e) => { if (e.key === "Enter") loadGame($("joinId").value.trim()); });
  $("copyId").addEventListener("click", () => {
    if (currentGame) navigator.clipboard.writeText(currentGame.game_id);
  });
  $("autoPoll").addEventListener("change", startPolling);
  $("loadAll").addEventListener("click", loadAll);
  startPolling();
});
