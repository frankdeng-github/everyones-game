import { state, hooks, el, showToast, sendPromptToAI } from "./state.js";

function getCurrentStruct() {
  return state.catalog.structures.find((s) => s.key === state.currentStructKey) || state.catalog.structures[0] || null;
}

export function renderStructureEditor() {
  const sel = el("select-structure");
  if (!sel) return;
  sel.textContent = "";
  state.catalog.structures.forEach((s) => {
    const opt = document.createElement("option");
    opt.value = s.key;
    opt.textContent = `${s.name} (${s.key})`;
    sel.appendChild(opt);
  });
  const st = getCurrentStruct();
  if (!st) return;
  sel.value = st.key;
  const maxY = Math.max(0, (st.layers ? st.layers.length : 1) - 1);
  el("struct-y-slider").max = String(maxY);
  if (state.structY > maxY) state.structY = maxY;
  el("struct-y-slider").value = String(state.structY);
  el("struct-y-label").textContent = String(state.structY);

  const pal = el("struct-palette");
  pal.textContent = "";
  const entries = [[".", "空气 (擦除)"], ...Object.entries(st.palette || {})];
  entries.forEach(([sym, blk]) => {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = `palette-btn ${state.structBrush === sym ? "active" : ""}`;
    btn.textContent = `${sym}: ${blk}`;
    btn.addEventListener("click", () => {
      state.structBrush = sym;
      renderStructureEditor();
    });
    pal.appendChild(btn);
  });
  drawStructureCanvas();
}

function drawStructureCanvas() {
  const st = getCurrentStruct();
  const canvas = el("structure-canvas");
  if (!st || !canvas) return;
  const layer = (st.layers && st.layers[state.structY]) || [];
  const rows = layer.length || 5;
  const cols = (layer[0] && layer[0].length) || 5;
  const cell = Math.floor(320 / Math.max(rows, cols));
  const ctx = canvas.getContext("2d");
  ctx.clearRect(0, 0, canvas.width, canvas.height);
  for (let z = 0; z < rows; z++) {
    for (let x = 0; x < cols; x++) {
      const ch = (layer[z] && layer[z][x]) || ".";
      ctx.fillStyle = ch === "." ? "#FAF7F2" : "#C85A32";
      ctx.fillRect(x * cell, z * cell, cell - 1, cell - 1);
      ctx.strokeStyle = "#D8CEC0";
      ctx.strokeRect(x * cell, z * cell, cell, cell);
      if (ch !== ".") {
        ctx.fillStyle = "#F7F3EB";
        ctx.font = "12px sans-serif";
        ctx.fillText(ch, x * cell + 6, z * cell + 16);
      }
    }
  }
}

export async function refreshLobby() {
  const [nodesRes, roomsRes] = await Promise.all([fetch("/api/v1/nodes"), fetch("/api/v1/rooms")]);
  const nodes = nodesRes.ok ? (await nodesRes.json()).nodes || [] : [];
  const rooms = roomsRes.ok ? (await roomsRes.json()).rooms || [] : [];
  el("lobby-summary").textContent = `节点：${nodes.length} | 房间：${rooms.length}`;

  const tbody = el("rooms-tbody");
  tbody.textContent = "";
  rooms.forEach((rm) => {
    const tr = document.createElement("tr");
    const tdN = document.createElement("td");
    tdN.textContent = rm.name || rm.id;
    const tdM = document.createElement("td");
    tdM.textContent = rm.map_key || state.catalog.active_map || "sunlit_grove";
    const tdP = document.createElement("td");
    tdP.textContent = `${rm.player_count || 0}/${rm.max_players || 8}`;
    const tdS = document.createElement("td");
    tdS.textContent = rm.status || "open";
    const tdA = document.createElement("td");
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "btn btn-primary btn-sm";
    btn.textContent = "加入";
    btn.addEventListener("click", () => joinRoom(rm.id));
    tdA.appendChild(btn);
    tr.append(tdN, tdM, tdP, tdS, tdA);
    tbody.appendChild(tr);
  });
}

async function joinRoom(id) {
  if (!state.sessionToken) return showToast("请先登录游客身份");
  const res = await fetch(`/api/v1/rooms/${encodeURIComponent(id)}/join`, {
    method: "POST",
    headers: { Authorization: `Bearer ${state.sessionToken}` },
  });
  showToast(res.ok ? "已获取加入凭证" : "加入房间失败");
}

export function initStructure() {
  hooks.renderStructureEditor = renderStructureEditor;

  el("select-structure").addEventListener("change", (e) => {
    state.currentStructKey = e.target.value;
    state.structY = 0;
    renderStructureEditor();
  });

  el("struct-y-slider").addEventListener("input", (e) => {
    state.structY = parseInt(e.target.value, 10) || 0;
    el("struct-y-label").textContent = String(state.structY);
    drawStructureCanvas();
  });

  el("structure-canvas").addEventListener("click", (e) => {
    const st = getCurrentStruct();
    if (!st || !st.layers || !st.layers[state.structY]) return;
    const layer = st.layers[state.structY];
    const rows = layer.length;
    const cols = layer[0].length;
    const cell = Math.floor(320 / Math.max(rows, cols));
    const rect = e.target.getBoundingClientRect();
    const x = Math.floor((e.clientX - rect.left) / cell);
    const z = Math.floor((e.clientY - rect.top) / cell);
    if (x >= 0 && x < cols && z >= 0 && z < rows) {
      const row = layer[z].split("");
      row[x] = state.structBrush;
      layer[z] = row.join("");
      drawStructureCanvas();
    }
  });

  el("btn-struct-copy-prev").addEventListener("click", () => {
    const st = getCurrentStruct();
    if (!st || state.structY <= 0) return;
    st.layers[state.structY] = [...st.layers[state.structY - 1]];
    drawStructureCanvas();
  });

  el("btn-struct-clear-layer").addEventListener("click", () => {
    const st = getCurrentStruct();
    if (!st || !st.layers[state.structY]) return;
    st.layers[state.structY] = st.layers[state.structY].map((r) => ".".repeat(r.length));
    drawStructureCanvas();
  });

  el("btn-struct-save").addEventListener("click", async () => {
    const st = getCurrentStruct();
    if (!st) return;
    const res = await fetch(`/api/v1/workbench/structures/${encodeURIComponent(st.key)}`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(st),
    });
    showToast(res.ok ? `结构蓝图 ${st.name} 已保存` : "保存结构蓝图失败");
  });

  el("btn-struct-ai").addEventListener("click", () => {
    sendPromptToAI("请设计一个新的 5x5x5 体素建筑结构蓝图（如瞭望塔或林地小屋）并保存到 data/structures/", "structures");
  });

  el("auth-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const name = el("auth-name").value.trim();
    if (!name) return;
    const res = await fetch("/api/v1/auth/guest", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ display_name: name }),
    });
    if (res.ok) {
      const data = await res.json();
      state.sessionToken = data.session_token;
      state.playerName = data.display_name;
      el("auth-status").textContent = `已登录：${data.display_name}`;
      showToast("游客登录成功");
    }
  });

  el("btn-reg-node").addEventListener("click", async () => {
    const res = await fetch("/api/v1/nodes/register", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name: "local-node", endpoint: "127.0.0.1:7777", capacity: 8, region: "local" }),
    });
    showToast(res.ok ? "本地节点已注册" : "注册节点失败");
    await refreshLobby();
  });

  el("btn-create-room").addEventListener("click", async () => {
    if (!state.sessionToken) return showToast("请先登录游客身份");
    const mapKey = el("select-room-map") ? el("select-room-map").value : state.catalog.active_map;
    const res = await fetch("/api/v1/rooms", {
      method: "POST",
      headers: { "Content-Type": "application/json", Authorization: `Bearer ${state.sessionToken}` },
      body: JSON.stringify({ name: `${state.playerName || "玩家"}的房间`, max_players: 8, map_key: mapKey }),
    });
    showToast(res.ok ? "房间已创建" : "创建房间失败（请先注册节点）");
    await refreshLobby();
  });

  el("btn-refresh-lobby").addEventListener("click", refreshLobby);
}
