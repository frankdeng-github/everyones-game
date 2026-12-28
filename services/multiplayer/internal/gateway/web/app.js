(() => {
  const state = {
    catalog: { blocks: [], recipes: [], gdext_ready: false, godot_ready: false },
    runtimes: [],
    sessionId: "",
    sessionToken: "",
    playerName: "",
    editingBlockIndex: -1,
    abortController: null,
  };

  const el = (id) => document.getElementById(id);

  function showToast(msg) {
    const toast = el("toast");
    toast.textContent = msg;
    toast.hidden = false;
    setTimeout(() => {
      if (toast.textContent === msg) toast.hidden = true;
    }, 3000);
  }

  // Tabs
  const tabs = Array.from(document.querySelectorAll('[role="tab"]'));
  const panels = Array.from(document.querySelectorAll('[role="tabpanel"]'));
  tabs.forEach((tab) => {
    tab.addEventListener("click", () => {
      tabs.forEach((t) => t.setAttribute("aria-selected", String(t === tab)));
      panels.forEach((p) => {
        p.hidden = p.getAttribute("aria-labelledby") !== tab.id;
      });
    });
  });

  // Launch & Verify
  async function launchTarget(target) {
    try {
      const res = await fetch("/api/v1/workbench/launch", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ target }),
      });
      const data = await res.json();
      showToast(data.message || (res.ok ? "正在启动..." : "启动失败"));
    } catch (err) {
      showToast("启动请求失败：" + err.message);
    }
  }

  el("btn-launch-editor").addEventListener("click", () => launchTarget("editor"));
  el("btn-launch-play").addEventListener("click", () => launchTarget("play"));

  el("btn-run-verify").addEventListener("click", async () => {
    el("tab-engine").click();
    const out = el("verify-output");
    out.textContent = "正在运行一键体检...";
    try {
      const res = await fetch("/api/v1/workbench/verify", { method: "POST" });
      const data = await res.json();
      out.textContent = data.output || (data.ok ? "体检通过" : "体检失败");
      showToast(data.ok ? "一键体检通过" : "体检发现问题，请查看输出");
    } catch (err) {
      out.textContent = "体检请求失败：" + err.message;
    }
  });

  // Catalog (Blocks & Recipes)
  async function loadCatalog() {
    try {
      const res = await fetch("/api/v1/workbench/catalog");
      if (!res.ok) return;
      state.catalog = await res.json();
      renderBlocks();
      renderRecipes();
      renderEngineCards();
      el("status-pill").textContent = `后端运行中 · ${state.catalog.blocks.length} 个方块 · ${state.catalog.recipes.length} 个配方`;
    } catch {
      el("status-pill").textContent = "无法连接后端";
    }
  }

  function renderBlocks() {
    const tbody = el("blocks-tbody");
    tbody.textContent = "";
    state.catalog.blocks.forEach((b, idx) => {
      const tr = document.createElement("tr");

      const tdTex = document.createElement("td");
      const texName = b.textures && (b.textures.side || b.textures.top);
      if (texName && texName !== "air") {
        const img = document.createElement("img");
        img.src = `/assets/blocks/${texName}.png`;
        img.alt = b.name;
        img.className = "block-tex";
        tdTex.appendChild(img);
      } else {
        tdTex.textContent = "—";
      }
      tr.appendChild(tdTex);

      const tdName = document.createElement("td");
      tdName.textContent = b.name;
      tr.appendChild(tdName);

      const tdHard = document.createElement("td");
      tdHard.textContent = String(b.hardness);
      tr.appendChild(tdHard);

      const tdLight = document.createElement("td");
      tdLight.textContent = String(b.light_emission);
      tr.appendChild(tdLight);

      const tdProps = document.createElement("td");
      tdProps.textContent = [b.solid ? "实体" : "非实体", b.transparent ? "透明" : "不透明"].join(" · ");
      tr.appendChild(tdProps);

      const tdAct = document.createElement("td");
      const btnEdit = document.createElement("button");
      btnEdit.type = "button";
      btnEdit.className = "btn btn-ghost btn-sm";
      btnEdit.textContent = "编辑";
      btnEdit.addEventListener("click", () => openBlockDialog(idx));
      tdAct.appendChild(btnEdit);

      const btnAi = document.createElement("button");
      btnAi.type = "button";
      btnAi.className = "btn btn-ghost btn-sm";
      btnAi.textContent = "问 AI";
      btnAi.style.marginLeft = "4px";
      btnAi.addEventListener("click", () => {
        el("chat-input").value = `请帮我调整方块「${b.name}」(${b.key}) 的属性或外观。`;
        el("chat-input").focus();
      });
      tdAct.appendChild(btnAi);

      tr.appendChild(tdAct);
      tbody.appendChild(tr);
    });
  }

  function renderRecipes() {
    const tbody = el("recipes-tbody");
    tbody.textContent = "";
    state.catalog.recipes.forEach((r) => {
      const tr = document.createElement("tr");
      const tdName = document.createElement("td");
      tdName.textContent = r.name;
      tr.appendChild(tdName);

      const tdIn = document.createElement("td");
      tdIn.textContent = (r.inputs || []).map((i) => `${i.item} × ${i.count}`).join(" + ");
      tr.appendChild(tdIn);

      const tdOut = document.createElement("td");
      tdOut.textContent = `${r.output.item} × ${r.output.count}`;
      tr.appendChild(tdOut);

      const tdAct = document.createElement("td");
      const btnAi = document.createElement("button");
      btnAi.type = "button";
      btnAi.className = "btn btn-ghost btn-sm";
      btnAi.textContent = "让 AI 调整";
      btnAi.addEventListener("click", () => {
        el("chat-input").value = `请帮我修改配方「${r.name}」(${r.key}) 的材料或产出数量。`;
        el("chat-input").focus();
      });
      tdAct.appendChild(btnAi);
      tr.appendChild(tdAct);
      tbody.appendChild(tr);
    });
  }

  // Block Modal Dialog
  const dialog = el("block-dialog");
  if (!("closedBy" in HTMLDialogElement.prototype)) {
    let outside = false;
    const isOut = (e) => {
      const r = dialog.getBoundingClientRect();
      return e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom;
    };
    dialog.addEventListener("pointerdown", (e) => { outside = isOut(e); });
    dialog.addEventListener("pointerup", (e) => { if (outside && isOut(e)) dialog.close(); });
  }

  function openBlockDialog(idx) {
    state.editingBlockIndex = idx;
    const b = state.catalog.blocks[idx];
    el("edit-block-name").value = b.name;
    el("edit-block-hardness").value = String(b.hardness);
    el("edit-block-light").value = String(b.light_emission);
    el("edit-block-solid").checked = Boolean(b.solid);
    el("edit-block-transparent").checked = Boolean(b.transparent);
    dialog.showModal();
  }

  el("btn-block-cancel").addEventListener("click", () => dialog.close());
  el("block-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const idx = state.editingBlockIndex;
    if (idx < 0) return;
    const updated = state.catalog.blocks.map((b, i) =>
      i === idx
        ? {
            ...b,
            name: el("edit-block-name").value.trim(),
            hardness: Number(el("edit-block-hardness").value),
            light_emission: Number(el("edit-block-light").value),
            solid: el("edit-block-solid").checked,
            transparent: el("edit-block-transparent").checked,
          }
        : b
    );
    const res = await fetch("/api/v1/workbench/blocks", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(updated),
    });
    if (res.ok) {
      dialog.close();
      showToast("方块属性已保存");
      await loadCatalog();
    } else {
      const err = await res.json().catch(() => ({}));
      showToast("保存失败：" + (err.message || res.status));
    }
  });

  el("btn-refresh-catalog").addEventListener("click", loadCatalog);
  el("btn-ask-ai-recipe").addEventListener("click", () => {
    el("chat-input").value = "请帮我在 data/recipes.json 中新增一个实用合成配方。";
    el("chat-input").focus();
  });

  // Multiplayer Lobby
  async function loadLobby() {
    try {
      const [nRes, rRes] = await Promise.all([fetch("/api/v1/nodes"), fetch("/api/v1/rooms")]);
      const nData = await nRes.json();
      const rData = await rRes.json();
      const nodes = nData.nodes || [];
      const rooms = rData.rooms || [];
      el("lobby-summary").textContent = `在线节点：${nodes.length} | 房间：${rooms.length}`;
      const tbody = el("rooms-tbody");
      tbody.textContent = "";
      rooms.forEach((rm) => {
        const tr = document.createElement("tr");
        const tdN = document.createElement("td");
        tdN.textContent = rm.name;
        tr.appendChild(tdN);
        const tdP = document.createElement("td");
        tdP.textContent = `${rm.player_count}/${rm.max_players}`;
        tr.appendChild(tdP);
        const tdS = document.createElement("td");
        tdS.textContent = rm.status || "open";
        tr.appendChild(tdS);
        const tdA = document.createElement("td");
        const btnDel = document.createElement("button");
        btnDel.type = "button";
        btnDel.className = "btn btn-ghost btn-sm";
        btnDel.textContent = "关闭";
        btnDel.addEventListener("click", async () => {
          if (!state.sessionToken) return showToast("请先登录游客身份");
          await fetch(`/api/v1/rooms/${rm.id}`, {
            method: "DELETE",
            headers: { Authorization: `Bearer ${state.sessionToken}` },
          });
          loadLobby();
        });
        tdA.appendChild(btnDel);
        tr.appendChild(tdA);
        tbody.appendChild(tr);
      });
    } catch {}
  }

  el("auth-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const name = el("auth-name").value.trim() || "Guest";
    const res = await fetch("/api/v1/auth/guest", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ display_name: name }),
    });
    const data = await res.json();
    if (res.ok) {
      state.sessionToken = data.session_token;
      state.playerName = data.display_name;
      el("auth-status").textContent = `已登录：${data.display_name}`;
      showToast("游客身份已登录");
    }
  });

  el("btn-reg-node").addEventListener("click", async () => {
    const res = await fetch("/api/v1/nodes/register", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        id: "local-node-1",
        public_addr: "127.0.0.1:25565",
        protocol_version: 2,
        max_rooms: 8,
        max_players: 32,
      }),
    });
    showToast(res.ok ? "本地节点已注册" : "节点注册失败（可能配置了节点令牌）");
    loadLobby();
  });

  el("btn-create-room").addEventListener("click", async () => {
    if (!state.sessionToken) return showToast("请先登录游客身份");
    const res = await fetch("/api/v1/rooms", {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        Authorization: `Bearer ${state.sessionToken}`,
      },
      body: JSON.stringify({ name: "阳光林地房间", seed: 42, max_players: 8 }),
    });
    showToast(res.ok ? "房间已创建" : "创建失败（请先注册节点）");
    loadLobby();
  });

  el("btn-refresh-lobby").addEventListener("click", loadLobby);

  // Engine & Runtimes
  async function loadRuntimes() {
    const res = await fetch("/api/v1/workbench/runtimes");
    if (!res.ok) return;
    const data = await res.json();
    state.runtimes = data.runtimes || [];
    const sel = el("select-runtime");
    sel.textContent = "";
    state.runtimes.forEach((rt) => {
      const opt = document.createElement("option");
      opt.value = rt.id;
      opt.textContent = rt.available ? `${rt.label}` : `${rt.label}（未安装）`;
      opt.disabled = !rt.available;
      if (rt.id === data.default_runtime) opt.selected = true;
      sel.appendChild(opt);
    });
    renderEngineCards();
  }

  function renderEngineCards() {
    const box = el("engine-cards");
    box.textContent = "";
    const c1 = document.createElement("div");
    c1.className = "card";
    const h1 = document.createElement("h3");
    h1.textContent = "核心引擎与 Godot";
    const p1 = document.createElement("p");
    p1.className = "muted";
    p1.textContent = `Rust 核心：${state.catalog.gdext_ready ? "已就绪" : "待编译"} | Godot 项目：${state.catalog.godot_ready ? "已就绪" : "未找到"}`;
    c1.append(h1, p1);
    box.appendChild(c1);

    const c2 = document.createElement("div");
    c2.className = "card";
    const h2 = document.createElement("h3");
    h2.textContent = "本机 AI 引擎";
    const p2 = document.createElement("p");
    p2.className = "muted";
    p2.textContent = state.runtimes.map((r) => `${r.label}: ${r.available ? "可用" : "未检测到"}`).join(" | ");
    c2.append(h2, p2);
    box.appendChild(c2);
  }

  // AI Chat Streaming
  function appendUserMsg(text) {
    const empty = el("chat-empty");
    if (empty) empty.hidden = true;
    const div = document.createElement("div");
    div.className = "msg msg-user";
    div.textContent = text;
    el("chat-messages").appendChild(div);
    el("chat-messages").scrollTop = el("chat-messages").scrollHeight;
  }

  function createAssistantMsg() {
    const wrap = document.createElement("div");
    wrap.className = "msg msg-assistant";
    const thinkDetails = document.createElement("details");
    thinkDetails.className = "msg-thinking";
    thinkDetails.hidden = true;
    const thinkSum = document.createElement("summary");
    thinkSum.textContent = "思考过程";
    const thinkBody = document.createElement("div");
    thinkDetails.append(thinkSum, thinkBody);

    const toolsBox = document.createElement("div");
    const textBody = document.createElement("div");
    wrap.append(thinkDetails, toolsBox, textBody);
    el("chat-messages").appendChild(wrap);
    return { wrap, thinkDetails, thinkBody, toolsBox, textBody, toolsMap: new Map() };
  }

  async function sendChat(prompt) {
    if (!prompt.trim() || state.abortController) return;
    appendUserMsg(prompt);
    const ui = createAssistantMsg();
    const ac = new AbortController();
    state.abortController = ac;
    el("btn-send").disabled = true;
    el("btn-abort").hidden = false;

    try {
      const res = await fetch("/api/v1/workbench/chat/stream", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        signal: ac.signal,
        body: JSON.stringify({
          session_id: state.sessionId,
          runtime: el("select-runtime").value,
          permission: el("select-permission").value,
          prompt,
        }),
      });
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        ui.textBody.textContent = "请求失败：" + (err.message || res.status);
        return;
      }

      const reader = res.body.getReader();
      const dec = new TextDecoder();
      let buf = "";
      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        buf += dec.decode(value, { stream: true });
        const parts = buf.split("\n\n");
        buf = parts.pop() || "";
        for (const chunk of parts) {
          const line = chunk.split("\n").find((l) => l.startsWith("data: "));
          if (!line) continue;
          const ev = JSON.parse(line.slice(6));
          if (ev.session_id) state.sessionId = ev.session_id;
          if (ev.type === "text_delta" && ev.delta) {
            ui.textBody.textContent += ev.delta;
          } else if (ev.type === "thinking_delta" && ev.delta) {
            ui.thinkDetails.hidden = false;
            ui.thinkBody.textContent += ev.delta;
          } else if ((ev.type === "tool_start" || ev.type === "tool_end") && ev.tool) {
            let card = ui.toolsMap.get(ev.tool.id);
            if (!card) {
              card = document.createElement("div");
              card.className = "tool-card";
              ui.toolsMap.set(ev.tool.id, card);
              ui.toolsBox.appendChild(card);
            }
            card.textContent = `${ev.tool.name}${ev.tool.summary ? " · " + ev.tool.summary : ""} [${ev.tool.status}]`;
          } else if (ev.type === "error" && ev.error) {
            ui.textBody.textContent += `\n[错误] ${ev.error}`;
          } else if (ev.type === "done") {
            loadCatalog();
            loadLobby();
          }
          el("chat-messages").scrollTop = el("chat-messages").scrollHeight;
        }
      }
    } catch (err) {
      if (err.name !== "AbortError") {
        ui.textBody.textContent += `\n[连接中断] ${err.message}`;
      }
    } finally {
      state.abortController = null;
      el("btn-send").disabled = false;
      el("btn-abort").hidden = true;
    }
  }

  el("chat-form").addEventListener("submit", (e) => {
    e.preventDefault();
    const input = el("chat-input");
    const val = input.value.trim();
    if (!val) return;
    input.value = "";
    sendChat(val);
  });

  el("chat-input").addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      el("chat-form").requestSubmit();
    }
  });

  el("btn-abort").addEventListener("click", async () => {
    if (state.abortController) state.abortController.abort();
    if (state.sessionId) {
      await fetch("/api/v1/workbench/chat/abort", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ session_id: state.sessionId }),
      }).catch(() => {});
    }
  });

  el("btn-new-chat").addEventListener("click", () => {
    state.sessionId = "";
    el("chat-messages").textContent = "";
    showToast("已开启新对话");
  });

  document.querySelectorAll("#quick-chips .chip").forEach((chip) => {
    chip.addEventListener("click", () => {
      el("chat-input").value = chip.dataset.prompt || "";
      el("chat-input").focus();
    });
  });

  loadRuntimes();
  loadCatalog();
  loadLobby();
})();
